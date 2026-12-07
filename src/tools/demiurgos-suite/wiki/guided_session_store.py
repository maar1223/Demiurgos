"""Durable guided-session store backed by stdlib SQLite.

The hybrid persistence contract from the session-durability slice: persist
messages, candidate, phase, revision, references, and the methodology/version
snapshot for recovery up to ``SESSION_TTL`` (30 days); discard expired sessions;
fail closed for stale or legacy authority. Operational tokens, proposal digests,
and one-time authorizations are NEVER serialized: they stay ephemeral in the
server's in-memory confirmation/proposal stores, so a restart invalidates them
(non-inheritable). Pending proposals recovered from durable storage are marked
for revalidation and must be re-requested/revalidated before they can be
serialized again.

Mechanism choice: stdlib ``sqlite3`` with a single file-backed database.
``db_path`` selects the location; when it is ``None`` the store resolves the
durable default ``<state dir>/guided-sessions.sqlite3`` (the same
state-directory convention as ``idea-capture.sqlite3``), so sessions survive a
restart without any environment override. ``db_path=":memory:"`` remains
available explicitly for hermetic use. SQLite is the smallest
repository-compatible local durable store: zero new dependencies, atomic row
writes, and a single-file snapshot that survives restart. A thread lock guards
the single connection; ``check_same_thread=False`` lets the FastAPI thread pool
and event loop share it.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from state_paths import resolve_state_dir
from guided_character_domain import (
    accept_proposal as domain_accept_proposal,
    apply_delta,
    reject_proposal as domain_reject_proposal,
)
from guided_character_protocol import (
    CandidateState,
    DELIBERATE_INTENT,
    GuidedRequest,
    GuidedResponse,
    MessageType,
    MethodologySnapshot,
    Outcome,
    SessionState,
    TurnDecision,
    TypedMessage,
    should_record_author_input,
)


SESSION_TTL = timedelta(days=30)

SCHEMA_VERSION = 1
"""On-disk schema generation. Bump it whenever a migration is not reversible."""


_UNSET = object()
"""Sentinel: an omitted undo snapshot preserves the stored one."""


class GuidedSchemaTooNew(RuntimeError):
    """The database was written by a newer build; refuse to migrate it down."""

_SCHEMA = """
CREATE TABLE IF NOT EXISTS guided_sessions (
    session_id TEXT PRIMARY KEY,
    world TEXT NOT NULL,
    phase TEXT NOT NULL,
    revision INTEGER NOT NULL,
    owner_binding TEXT NOT NULL,
    messages_json TEXT NOT NULL,
    pending_question TEXT,
    candidate_json TEXT NOT NULL,
    reference_context TEXT NOT NULL DEFAULT '',
    reference_name TEXT,
    relation_goal TEXT NOT NULL DEFAULT '',
    confirmation_input TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL,
    turn_decision_json TEXT NOT NULL DEFAULT '',
    depth TEXT NOT NULL,
    path TEXT NOT NULL DEFAULT 'explore',
    skipped_fields_json TEXT NOT NULL DEFAULT '[]',
    settled_fields_json TEXT,
    fork_root_id TEXT NOT NULL DEFAULT '',
    fork_number INTEGER NOT NULL DEFAULT 0,
    methodology_snapshot_json TEXT,
    undo_state_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revalidation_required INTEGER NOT NULL DEFAULT 0
)
"""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def default_db_path() -> Path:
    """Durable default for the guided-sessions database.

    Resolved from the data root on every call (WU-2), never at import time, so
    the store recovers across a restart without requiring the optional
    ``DEMIURGOS_GUIDED_SESSIONS_DB`` override while the suite stays hermetic.
    """
    return resolve_state_dir() / "guided-sessions.sqlite3"


class GuidedSessionStore:
    """Durable SQLite implementation of the guided-session store contract.

    Mirrors the revision/authorization checks of the protocol's in-memory store
    but persists every mutation. ``recover`` marks sessions that hold
    unconfirmed proposals AND were not created/updated by this process as
    requiring revalidation (a durable restart), so stale pending proposals can
    never be trusted without fresh validation.
    """

    def __init__(
        self,
        db_path: str | Path | None = None,
        binding_normalizer: Callable[[str], str] | None = None,
    ) -> None:
        if db_path is None:
            db_path = default_db_path()
        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        # Maps a caller-supplied authorization binding to its durable form. The
        # API passes the installation's stable identity so a per-login principal
        # id does not strand the session on the next re-login; the default
        # identity keeps direct store users (tests, tools) unchanged.
        self._normalize_binding = binding_normalizer or (lambda value: value)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            self._db_path, check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        # Forward migrations are one-way: an older build (a launcher rollback)
        # must refuse a newer database loudly instead of silently ALTERing it.
        self._guard_schema_version()
        self._conn.execute(_SCHEMA)
        self._migrate()
        self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self._conn.commit()
        # Session ids created or mutated by THIS process. A session absent from
        # this set at recovery time came from durable storage (a restart).
        self._in_process: set[str] = set()
        self.discard_expired()

    # -- public lifecycle ---------------------------------------------------

    def create(
        self,
        session_id: str,
        world: str,
        authorization_binding: str,
        reference_context: str = "",
        reference_name: str | None = None,
        relation_goal: str = "",
        mode: str = "full",
        depth: str = "standard",
        path: str = "explore",
        methodology_snapshot: MethodologySnapshot | None = None,
    ) -> SessionState:
        authorization_binding = self._normalize_binding(authorization_binding)
        if len(reference_context) > 4_000 or len(relation_goal) > 4_000:
            raise ValueError("reference context exceeds the bounded budget")
        if mode not in {"full", "fast"} or depth not in {"standard", "fundamental"}:
            raise ValueError("invalid guided mode")
        if path not in {"", "explore", "fields"}:
            raise ValueError("invalid guided path")
        with self._lock:
            if self._read_row(session_id, authorization_binding) is not None:
                raise ValueError("session already exists")
            state = SessionState(
                session_id=session_id,
                world=world,
                phase="conversation",
                revision=0,
                authorization_binding=authorization_binding,
                reference_context=reference_context,
                reference_name=reference_name,
                relation_goal=relation_goal,
                mode=mode,
                depth=depth,
                path=path,
                methodology_snapshot=methodology_snapshot,
            )
            self._write_state(state, revalidation_required=0)
            self._in_process.add(session_id)
        return deepcopy(state)

    def fork(
        self,
        source_id: str,
        authorization_binding: str,
        new_id: str,
        *,
        methodology_snapshot: MethodologySnapshot | None = None,
        pending_question: str | None = None,
        decision: "TurnDecision | None" = None,
    ) -> SessionState | None:
        """Create a NEW durable session that copies the source draft (S4/S6).

        The source row is only read; the fork is written with the copied draft,
        a fresh transcript at revision 0, and the route-computed pending
        question/decision. Lineage is ``source.fork_root_id or
        source.session_id`` and the number is ``MAX(fork_number)+1`` among rows
        whose ``fork_root_id`` is that root (the root row itself stores ``""``).
        """
        authorization_binding = self._normalize_binding(authorization_binding)
        with self._lock:
            row = self._read_row(source_id, authorization_binding)
            if row is None:
                return None
            source = self._deserialize_row(row)
            root = source.fork_root_id or source.session_id
            number_row = self._conn.execute(
                "SELECT MAX(fork_number) AS max_number FROM guided_sessions "
                "WHERE fork_root_id = ?",
                (root,),
            ).fetchone()
            number = int((number_row["max_number"] if number_row else 0) or 0) + 1
            state = SessionState(
                session_id=new_id,
                world=source.world,
                phase="conversation",
                revision=0,
                authorization_binding=source.authorization_binding,
                messages=[],
                pending_question=pending_question,
                candidate=deepcopy(source.candidate),
                reference_context=source.reference_context,
                reference_name=source.reference_name,
                relation_goal=source.relation_goal,
                confirmation_input="",
                mode=source.mode,
                depth=source.depth,
                path=source.path,
                skipped_fields=list(source.skipped_fields),
                settled_fields=list(source.settled_fields),
                methodology_snapshot=(
                    methodology_snapshot or source.methodology_snapshot
                ),
                turn_decision=decision,
                fork_root_id=root,
                fork_number=number,
            )
            self._write_state(state, revalidation_required=0)
            self._in_process.add(new_id)
            return deepcopy(state)

    def recover(
        self,
        session_id: str,
        authorization_binding: str,
        now: datetime | None = None,
    ) -> SessionState | None:
        now = now or _utcnow()
        with self._lock:
            self._discard_expired(now)
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            if (
                session_id not in self._in_process
                and bool(state.candidate.proposals)
                and state.phase != "complete"
            ):
                self._set_revalidation(session_id, True)
            return deepcopy(state)

    def revalidate_pending(
        self,
        session_id: str,
        authorization_binding: str,
        base_revision: int,
        now: datetime | None = None,
    ) -> SessionState | None:
        """Mark an unconfirmed pending proposal for revalidation after a restart.

        Fails closed (returns None) for unknown sessions, wrong principal,
        expired TTL, stale revision, or a completed session. When the session
        holds unconfirmed proposals that were not produced in this process, the
        durable record is flagged so serialization requires a fresh re-request.
        """
        now = now or _utcnow()
        with self._lock:
            self._discard_expired(now)
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            if state.revision != base_revision or state.phase == "complete":
                return None
            if session_id not in self._in_process and bool(state.candidate.proposals):
                self._set_revalidation(session_id, True)
            return deepcopy(state)

    def requires_revalidation(self, session_id: str, authorization_binding: str) -> bool:
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            return bool(row["revalidation_required"]) if row is not None else False

    def methodology_snapshot(
        self, session_id: str, authorization_binding: str
    ) -> MethodologySnapshot | None:
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            return self._deserialize_snapshot(row["methodology_snapshot_json"])

    def discard_expired(self, now: datetime | None = None) -> int:
        now = now or _utcnow()
        with self._lock:
            return self._discard_expired(now)

    def delete_for_world(self, world: str) -> int:
        """Drop every durable session bound to *world*; returns the number removed.

        Used when a world is deleted or purged so its guided sessions stop
        resolving (associated data hidden/cleaned per world-delete spec). The
        matching in-process ids are cleared too so recovery cannot resurrect
        them.
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT session_id FROM guided_sessions WHERE world = ?",
                (world,),
            ).fetchall()
            doomed = [row["session_id"] for row in rows]
            if doomed:
                self._conn.execute(
                    "DELETE FROM guided_sessions WHERE world = ?", (world,),
                )
                self._conn.commit()
                self._in_process.difference_update(doomed)
            return len(doomed)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- state mutations (protocol-compatible) ------------------------------

    def begin_confirmation(
        self, session_id: str, authorization_binding: str,
        author_input: str, question: str,
    ) -> SessionState | None:
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            if state.revision != 0:
                return None
            next_state = deepcopy(state)
            next_state.phase = "confirmation"
            next_state.revision = 1
            next_state.confirmation_input = author_input
            next_state.pending_question = question
            next_state.messages.extend((
                TypedMessage(MessageType.AUTHOR_INPUT, {"text": author_input}, next_state.revision),
                TypedMessage(MessageType.ASSISTANT_RESPONSE, {"text": question}, next_state.revision),
            ))
            self._write_state(next_state, undo_state_json=None)
            self._in_process.add(session_id)
            return deepcopy(next_state)

    def resolve_confirmation(
        self, session_id: str, authorization_binding: str, base_revision: int,
        accepted: bool | None, clarification: str,
    ) -> SessionState | None:
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            if state.revision != base_revision:
                return None
            next_state = deepcopy(state)
            next_state.revision += 1
            if accepted is True:
                next_state.phase = "conversation"
                next_state.pending_question = None
                next_state.messages.append(TypedMessage(MessageType.AUTHOR_INPUT, {"text": "confirmed"}, next_state.revision))
            elif accepted is False:
                next_state.phase = "complete"
                next_state.pending_question = None
                next_state.confirmation_input = ""
                next_state.messages.append(TypedMessage(MessageType.ASSISTANT_RESPONSE, {"text": clarification}, next_state.revision))
            else:
                next_state.pending_question = clarification
                next_state.messages.append(TypedMessage(MessageType.ASSISTANT_RESPONSE, {"text": clarification}, next_state.revision))
            self._write_state(next_state, undo_state_json=None)
            self._in_process.add(session_id)
            return deepcopy(next_state)

    def commit(
        self,
        request: GuidedRequest,
        response: GuidedResponse,
        decision: "TurnDecision | None" = None,
        settle: str | None = None,
        corrections: Mapping[str, Any] | None = None,
        undo_state: "SessionState | None" = None,
    ) -> SessionState | None:
        with self._lock:
            row = self._read_row(request.session_id, request.authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            if state.revision != request.base_revision:
                return None
            next_state = deepcopy(state)
            if settle and next_state.path == "fields" and settle not in next_state.settled_fields:
                next_state.settled_fields.append(settle)
            if not next_state.reference_context and request.reference_context:
                next_state.reference_context = request.reference_context[:request.context_budget]
                next_state.reference_name = request.reference_name
                next_state.relation_goal = request.relation_goal
            if should_record_author_input(next_state, request.author_input):
                next_state.messages.append(TypedMessage(
                    MessageType.AUTHOR_INPUT, {"text": request.author_input},
                    next_state.revision,
                ))
            next_state.revision += 1
            content: dict[str, object] = {}
            if response.question:
                content["question"] = response.question
            if response.synthesis:
                content["synthesis"] = response.synthesis
            if response.answer:
                # S2: the exploration answer is its own block, rendered before
                # the synthesis by the public message view.
                content["answer"] = response.answer
            if response.intent:
                content["intent"] = response.intent
            if response.outcome is Outcome.DELTA and response.delta:
                content.update(dict(response.delta))
            next_state.messages.append(TypedMessage(
                MessageType.ASSISTANT_RESPONSE if response.outcome is Outcome.QUESTION else MessageType.PROPOSAL,
                content,
                next_state.revision,
            ))
            next_state.pending_question = response.question
            if decision is not None:
                # S2: the decision the turn made, recorded with the turn itself.
                next_state.turn_decision = decision
            if response.observations:
                # Internal notes, never user-facing proposals. A deliberate
                # turn's facts are brainstorming: they land in notes and never
                # satisfy the completeness gate (S3).
                if response.intent == DELIBERATE_INTENT:
                    next_state.candidate.notes.update(dict(response.observations))
                else:
                    next_state.candidate.observations.update(dict(response.observations))
            if response.outcome is Outcome.DELTA and response.delta:
                apply_delta(next_state.candidate, response.delta, response.provenance)
            elif response.provenance:
                next_state.candidate.provenance.extend(response.provenance)
            if corrections and response.outcome is not Outcome.DELTA:
                # S2: corrections to already-settled fields are proposals with
                # their own provenance. A DELTA already applied its whole delta.
                apply_delta(next_state.candidate, corrections, ("guided:correction",))
            # A fresh committed proposal supersedes any pending revalidation.
            # The snapshot is the state at the START of the user turn, so a
            # path/level answer restores the choice card it answered (those
            # turns mutate the state before committing). It is written in this
            # same transaction, so an edit either restores a fully consistent
            # state or does nothing.
            undo_payload = json.dumps(
                self._state_columns(undo_state if undo_state is not None else state),
                ensure_ascii=False, separators=(",", ":"),
            )
            self._write_state(
                next_state, revalidation_required=0,
                undo_state_json=undo_payload,
            )
            self._in_process.add(request.session_id)
            return deepcopy(next_state)

    def restore_last_turn(
        self, session_id: str, authorization_binding: str, base_revision: int,
    ) -> SessionState | None:
        """Undo the last committed turn once (S7/S8).

        Fails closed (returns ``None``) for unknown sessions, a foreign
        binding, a stale revision, a missing/legacy snapshot, or a snapshot
        that is not exactly one revision behind the current state. A
        successful restore consumes the snapshot, so a second edit is
        unavailable until the next ``commit`` writes a new one.
        """
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            if state.revision != base_revision:
                return None
            raw = row["undo_state_json"]
            if not raw:
                return None
            try:
                payload = json.loads(raw)
            except (TypeError, ValueError):
                return None
            if not isinstance(payload, dict):
                return None
            if payload.get("session_id") != session_id:
                return None
            if self._normalize_binding(str(payload.get("owner_binding") or "")) != (
                self._normalize_binding(authorization_binding)
            ):
                return None
            try:
                restored = self._deserialize_row(payload)
            except (KeyError, TypeError, ValueError):
                return None
            if restored.revision + 1 != base_revision:
                return None
            if restored.world != state.world:
                return None
            # A restored edit is always a live conversation turn, never a
            # confirmation seed or a completed draft.
            restored.phase = "conversation"
            restored.confirmation_input = ""
            self._write_state(
                restored, revalidation_required=0, undo_state_json=None,
            )
            self._in_process.add(session_id)
            return deepcopy(restored)

    def accept_proposal(
        self, session_id: str, authorization_binding: str,
        base_revision: int, key: str,
    ) -> SessionState | None:
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            if state.revision != base_revision:
                return None
            next_state = deepcopy(state)
            domain_accept_proposal(next_state.candidate, key)
            next_state.revision += 1
            next_state.messages.append(TypedMessage(MessageType.ACCEPTANCE, {"key": key}, next_state.revision))
            self._write_state(next_state, undo_state_json=None)
            self._in_process.add(session_id)
            return deepcopy(next_state)

    def reject_proposal(
        self, session_id: str, authorization_binding: str,
        base_revision: int, key: str,
    ) -> SessionState | None:
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            if state.revision != base_revision:
                return None
            next_state = deepcopy(state)
            domain_reject_proposal(next_state.candidate, key)
            next_state.revision += 1
            next_state.messages.append(TypedMessage(MessageType.REJECTION, {"key": key}, next_state.revision))
            self._write_state(next_state, undo_state_json=None)
            self._in_process.add(session_id)
            return deepcopy(next_state)

    # -- low-level persistence helpers (call under self._lock) --------------

    def _read_row(self, session_id: str, authorization_binding: str) -> sqlite3.Row | None:
        row = self._conn.execute(
            "SELECT * FROM guided_sessions WHERE session_id = ?", (session_id,),
        ).fetchone()
        if row is None:
            return None
        # Compare in durable form on BOTH sides: a row written before the
        # normalization existed still carries the old per-login binding, so the
        # upgraded process adopts it instead of returning None (HTTP 401).
        if self._normalize_binding(row["owner_binding"]) != self._normalize_binding(
            authorization_binding
        ):
            return None
        return row

    def _discard_expired(self, now: datetime) -> int:
        cutoff = (now - SESSION_TTL).isoformat()
        cursor = self._conn.execute(
            "DELETE FROM guided_sessions WHERE updated_at < ?", (cutoff,),
        )
        self._conn.commit()
        return max(0, cursor.rowcount)

    def _set_revalidation(self, session_id: str, flag: bool) -> None:
        self._conn.execute(
            "UPDATE guided_sessions SET revalidation_required = ?, updated_at = ? "
            "WHERE session_id = ?",
            (1 if flag else 0, _utcnow().isoformat(), session_id),
        )
        self._conn.commit()

    def _state_columns(self, state: SessionState) -> dict[str, Any]:
        """Serialize every column ``_deserialize_row`` reads back.

        One serializer feeds both the live row write and the one-step undo
        snapshot, so a restored turn can never drift from what was persisted.
        """
        return {
            "session_id": state.session_id,
            "world": state.world,
            "phase": state.phase,
            "revision": state.revision,
            "owner_binding": state.authorization_binding,
            "messages_json": json.dumps([
                {
                    "message_type": message.message_type.value,
                    "content": dict(message.content),
                    "revision": message.revision,
                }
                for message in state.messages
            ], ensure_ascii=False, separators=(",", ":")),
            "pending_question": state.pending_question,
            "candidate_json": json.dumps({
                "accepted_canon": state.candidate.accepted_canon,
                "proposals": state.candidate.proposals,
                "observations": state.candidate.observations,
                "notes": state.candidate.notes,
                "unknowns": state.candidate.unknowns,
                "rumors": state.candidate.rumors,
                "conflicts": state.candidate.conflicts,
                "unresolved_references": state.candidate.unresolved_references,
                "provenance": state.candidate.provenance,
            }, ensure_ascii=False, separators=(",", ":")),
            "reference_context": state.reference_context,
            "reference_name": state.reference_name,
            "relation_goal": state.relation_goal,
            "confirmation_input": state.confirmation_input,
            "mode": state.mode,
            "depth": state.depth,
            "path": state.path,
            "skipped_fields_json": json.dumps(state.skipped_fields),
            "settled_fields_json": json.dumps(state.settled_fields),
            "fork_root_id": state.fork_root_id,
            "fork_number": state.fork_number,
            "methodology_snapshot_json": (
                json.dumps(state.methodology_snapshot.as_dict(), separators=(",", ":"))
                if state.methodology_snapshot is not None else None
            ),
            "turn_decision_json": (
                json.dumps(
                    state.turn_decision.as_dict(),
                    ensure_ascii=False, separators=(",", ":"),
                )
                if state.turn_decision is not None else ""
            ),
        }

    def _write_state(
        self,
        state: SessionState,
        revalidation_required: bool | None = None,
        undo_state_json: str | None | object = _UNSET,
    ) -> None:
        now = _utcnow().isoformat()
        columns = self._state_columns(state)
        messages_json = columns["messages_json"]
        candidate_json = columns["candidate_json"]
        snapshot_json = columns["methodology_snapshot_json"]
        decision_json = columns["turn_decision_json"]
        if revalidation_required is None:
            current = self._conn.execute(
                "SELECT revalidation_required FROM guided_sessions WHERE session_id = ?",
                (state.session_id,),
            ).fetchone()
            flag = current["revalidation_required"] if current is not None else 0
        else:
            flag = 1 if revalidation_required else 0
        if undo_state_json is _UNSET:
            current = self._conn.execute(
                "SELECT undo_state_json FROM guided_sessions WHERE session_id = ?",
                (state.session_id,),
            ).fetchone()
            undo_state_json = current["undo_state_json"] if current is not None else None
        self._conn.execute(
            """
            INSERT INTO guided_sessions (
                session_id, world, phase, revision, owner_binding,
                messages_json, pending_question, candidate_json,
                reference_context, reference_name, relation_goal,
                confirmation_input, mode, depth, path, skipped_fields_json,
                settled_fields_json, fork_root_id, fork_number,
                methodology_snapshot_json, turn_decision_json, undo_state_json,
                created_at, updated_at, revalidation_required
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                world = excluded.world,
                phase = excluded.phase,
                revision = excluded.revision,
                owner_binding = excluded.owner_binding,
                messages_json = excluded.messages_json,
                pending_question = excluded.pending_question,
                candidate_json = excluded.candidate_json,
                reference_context = excluded.reference_context,
                reference_name = excluded.reference_name,
                relation_goal = excluded.relation_goal,
                confirmation_input = excluded.confirmation_input,
                mode = excluded.mode,
                depth = excluded.depth,
                path = excluded.path,
                skipped_fields_json = excluded.skipped_fields_json,
                settled_fields_json = excluded.settled_fields_json,
                fork_root_id = excluded.fork_root_id,
                fork_number = excluded.fork_number,
                methodology_snapshot_json = excluded.methodology_snapshot_json,
                turn_decision_json = excluded.turn_decision_json,
                undo_state_json = excluded.undo_state_json,
                updated_at = excluded.updated_at,
                revalidation_required = excluded.revalidation_required
            """,
            (
                state.session_id, state.world, state.phase, state.revision,
                state.authorization_binding, messages_json, state.pending_question,
                candidate_json, state.reference_context, state.reference_name,
                state.relation_goal, state.confirmation_input, state.mode,
                state.depth, state.path, json.dumps(state.skipped_fields),
                json.dumps(state.settled_fields), state.fork_root_id,
                state.fork_number,
                snapshot_json, decision_json, undo_state_json, now, now, flag,
            ),
        )
        self._conn.commit()

    def _guard_schema_version(self) -> None:
        version = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            self._conn.close()
            raise GuidedSchemaTooNew(
                "guided session database schema "
                f"v{version} is newer than this build supports (v{SCHEMA_VERSION}); "
                "refusing to migrate it",
            )

    def _add_column(self, columns: set[str], name: str, ddl: str) -> bool:
        """Add one column unless it is already there, tolerating a lost race.

        Two processes (or two stores opened at once before the lock landed) can
        both read a stale column list and both run the same ALTER. The loser
        gets ``duplicate column name``, which is a success for this purpose.
        """
        if name in columns:
            return False
        try:
            self._conn.execute(ddl)
        except sqlite3.OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise
            return False
        columns.add(name)
        return True

    def _migrate(self) -> None:
        """Additive migration for databases created before the path columns (S1)."""
        columns = {
            str(row["name"])
            for row in self._conn.execute("PRAGMA table_info(guided_sessions)")
        }
        self._add_column(
            columns, "path",
            "ALTER TABLE guided_sessions ADD COLUMN path TEXT NOT NULL DEFAULT 'explore'",
        )
        self._add_column(
            columns, "skipped_fields_json",
            "ALTER TABLE guided_sessions ADD COLUMN skipped_fields_json TEXT NOT NULL DEFAULT '[]'",
        )
        self._add_column(
            columns, "turn_decision_json",
            "ALTER TABLE guided_sessions ADD COLUMN turn_decision_json TEXT NOT NULL DEFAULT ''",
        )
        # Additive and reversible: the column is NULLABLE on purpose, so a row
        # written before settlement existed is distinguishable from a new row's
        # explicit '[]' and can be backfilled on read. An older build ignores the
        # unknown column instead of losing data, so SCHEMA_VERSION stays 1.
        self._add_column(
            columns, "settled_fields_json",
            "ALTER TABLE guided_sessions ADD COLUMN settled_fields_json TEXT",
        )
        # S6 (guided-session-fork): durable lineage columns. NOT NULL with safe
        # defaults so legacy rows read as the root (``""``/``0``) instead of
        # forging a fork; the CREATE TABLE above carries the same defaults for
        # fresh databases.
        self._add_column(
            columns, "fork_root_id",
            "ALTER TABLE guided_sessions ADD COLUMN fork_root_id TEXT NOT NULL DEFAULT ''",
        )
        self._add_column(
            columns, "fork_number",
            "ALTER TABLE guided_sessions ADD COLUMN fork_number INTEGER NOT NULL DEFAULT 0",
        )
        # S7 (edit-last-message): one-step undo snapshot. Nullable so legacy
        # rows read as "not editable" instead of forging an undo point; an
        # older build ignores the unknown column, so SCHEMA_VERSION stays 1.
        self._add_column(
            columns, "undo_state_json",
            "ALTER TABLE guided_sessions ADD COLUMN undo_state_json TEXT",
        )

    def set_path(
        self, session_id: str, authorization_binding: str, path: str,
    ) -> SessionState | None:
        """Pin the chosen creation path once the author answers the first turn."""
        authorization_binding = self._normalize_binding(authorization_binding)
        if path not in {"explore", "fields"}:
            return None
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            next_state = deepcopy(state)
            next_state.path = path
            self._write_state(next_state, undo_state_json=None)
            self._in_process.add(session_id)
            return next_state

    def set_level(
        self, session_id: str, authorization_binding: str, level: str,
    ) -> SessionState | None:
        """Pin the author's narrative-level choice (it drives the field plan).

        The level lives in ``accepted_canon["nivel"]`` so the existing
        ``resolve_candidate_nivel`` / plan machinery reads it with no schema
        change; ``nivel`` is already excluded from the rendered extras.
        """
        authorization_binding = self._normalize_binding(authorization_binding)
        if level not in {"1º", "2º", "3º"}:
            return None
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            next_state = deepcopy(state)
            next_state.candidate.accepted_canon["nivel"] = level
            self._write_state(next_state, undo_state_json=None)
            self._in_process.add(session_id)
            return next_state

    def skip_field(
        self, session_id: str, authorization_binding: str, field_key: str,
    ) -> SessionState | None:
        """Record one explicitly skipped questionnaire field (idempotent)."""
        authorization_binding = self._normalize_binding(authorization_binding)
        if not field_key:
            return None
        with self._lock:
            row = self._read_row(session_id, authorization_binding)
            if row is None:
                return None
            state = self._deserialize_row(row)
            if state.path != "fields":
                return None
            next_state = deepcopy(state)
            if field_key not in next_state.skipped_fields:
                next_state.skipped_fields.append(field_key)
                self._write_state(next_state, undo_state_json=None)
            self._in_process.add(session_id)
            return next_state

    def _deserialize_snapshot(self, raw: str | None) -> MethodologySnapshot | None:
        if not raw:
            return None
        payload = json.loads(raw)
        return MethodologySnapshot(
            skill_id=payload.get("skill_id"),
            skill_version=payload.get("skill_version"),
            compiled_contract_digest=payload.get("compiled_contract_digest"),
            flow_type=payload.get("flow_type"),
            profile=(
                payload.get("profile")
                if isinstance(payload.get("profile"), dict) else None
            ),
        )

    def _deserialize_row(self, row: Mapping[str, Any]) -> SessionState:
        messages = [
            TypedMessage(
                MessageType(item["message_type"]),
                dict(item["content"]),
                item["revision"],
            )
            for item in json.loads(row["messages_json"])
        ]
        candidate = json.loads(row["candidate_json"])
        candidate_state = CandidateState(
            accepted_canon=candidate.get("accepted_canon", {}),
            proposals=candidate.get("proposals", {}),
            observations=candidate.get("observations", {}),
            notes=candidate.get("notes", {}),
            unknowns=candidate.get("unknowns", []),
            rumors=candidate.get("rumors", []),
            conflicts=candidate.get("conflicts", []),
            unresolved_references=candidate.get("unresolved_references", []),
            provenance=candidate.get("provenance", []),
        )
        return SessionState(
            session_id=row["session_id"],
            world=row["world"],
            phase=row["phase"],
            revision=row["revision"],
            authorization_binding=row["owner_binding"],
            messages=messages,
            pending_question=row["pending_question"],
            candidate=candidate_state,
            reference_context=row["reference_context"],
            reference_name=row["reference_name"],
            relation_goal=row["relation_goal"],
            confirmation_input=row["confirmation_input"],
            mode=row["mode"],
            depth=row["depth"],
            path=row["path"],
            skipped_fields=json.loads(row["skipped_fields_json"] or "[]"),
            settled_fields=self._settled_fields(row, candidate_state),
            methodology_snapshot=self._deserialize_snapshot(row["methodology_snapshot_json"]),
            turn_decision=TurnDecision.from_mapping(
                json.loads(row["turn_decision_json"] or "{}")
            ),
            fork_root_id=str(row["fork_root_id"] or ""),
            fork_number=int(row["fork_number"] or 0),
        )

    def _settled_fields(self, row: Mapping[str, Any], candidate: CandidateState) -> list[str]:
        """Settlement list, backfilled from value coverage for legacy rows.

        ``NULL`` means the row predates the column: it was written when any
        value in the candidate advanced the cursor, so the previous rule is
        replayed once and then persisted. ``'[]'`` is a new row that has not
        settled anything yet.
        """
        raw = row["settled_fields_json"]
        if raw is None:
            from guided_character_body import legacy_settled_fields

            return legacy_settled_fields(candidate)
        return [str(key) for key in json.loads(raw or "[]")]
