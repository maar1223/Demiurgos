"""RED/durable contract tests for the SQLite-backed GuidedSessionStore.

Covers: 30-day TTL, immutable methodology/version snapshot pinning, and the
guarantee that operational tokens/digests/authorizations are never serialized.
Pending proposals survive a durable restart only through revalidation; legacy
or unknown sessions fail closed without any silent migration.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_WIKI = Path(__file__).resolve().parents[1]
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

from guided_character_protocol import (  # noqa: E402
    GuidedRequest,
    GuidedResponse,
    MessageType,
    Outcome,
    PROTOCOL_VERSION,
)
import guided_session_store  # noqa: E402
from guided_session_store import (  # noqa: E402
    GuidedSessionStore,
    MethodologySnapshot,
    SESSION_TTL,
    default_db_path,
)


def _snapshot(version: str = "builtin") -> MethodologySnapshot:
    return MethodologySnapshot(
        skill_id="guided-character-v1",
        skill_version=version,
        compiled_contract_digest="contract-digest-v1",
    )


def _request(session_id: str, auth: str, revision: int = 0) -> GuidedRequest:
    return GuidedRequest(
        PROTOCOL_VERSION, "req-1", session_id, "nec", revision, auth,
        "I need a character",
    )


def _delta_response(request: GuidedRequest) -> GuidedResponse:
    return GuidedResponse(
        PROTOCOL_VERSION, request.request_id, request.session_id,
        request.base_revision, Outcome.DELTA,
        provenance=("test:run",),
        delta={"name": "Pert", "desire": "freedom"},
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def test_session_younger_than_ttl_survives_durable_restart(tmp_path: Path) -> None:
    db = tmp_path / "sessions.sqlite3"
    first = GuidedSessionStore(db)
    first.create("s-1", "nec", "author-1", methodology_snapshot=_snapshot())
    first.close()

    restarted = GuidedSessionStore(db)
    state = restarted.recover("s-1", "author-1")
    assert state is not None
    assert state.revision == 0
    assert state.world == "nec"
    assert restarted.requires_revalidation("s-1", "author-1") is False


def test_commit_persists_the_author_turn_across_restart(tmp_path: Path) -> None:
    """The Author's message must survive a durable restart with the session."""
    db = tmp_path / "sessions.sqlite3"
    first = GuidedSessionStore(db)
    first.create("s-1", "nec", "author-1")
    req = dataclasses.replace(
        _request("s-1", "author-1", 0),
        author_input="Ganic came from outside",
    )
    response = GuidedResponse(
        PROTOCOL_VERSION, req.request_id, req.session_id, req.base_revision,
        Outcome.QUESTION, question="Where from?",
    )
    committed = first.commit(req, response)
    assert committed is not None
    first.close()

    restarted = GuidedSessionStore(db)
    recovered = restarted.recover("s-1", "author-1")
    assert recovered is not None
    author_texts = [
        message.content.get("text")
        for message in recovered.messages
        if message.message_type is MessageType.AUTHOR_INPUT
    ]
    assert author_texts == ["Ganic came from outside"]


def test_confirmation_turn_does_not_duplicate_the_original_author_input(
    tmp_path: Path,
) -> None:
    """The confirmation re-send must not store the seed input twice."""
    store = GuidedSessionStore(tmp_path / "sessions.sqlite3")
    store.create("s-1", "nec", "author-1")
    store.begin_confirmation("s-1", "author-1", "Create Rhyz's wife", "Start? (yes/no)")
    resolved = store.resolve_confirmation("s-1", "author-1", 1, True, "")
    assert resolved is not None
    req = dataclasses.replace(
        _request("s-1", "author-1", 2),
        author_input="Create Rhyz's wife",
    )
    response = GuidedResponse(
        PROTOCOL_VERSION, req.request_id, req.session_id, req.base_revision,
        Outcome.QUESTION, question="What drives her?",
    )
    committed = store.commit(req, response)
    assert committed is not None
    author_texts = [
        message.content.get("text")
        for message in committed.messages
        if message.message_type is MessageType.AUTHOR_INPUT
    ]
    assert author_texts.count("Create Rhyz's wife") == 1
    assert "confirmed" in author_texts


def test_default_configuration_resolves_to_durable_local_path(monkeypatch, tmp_path: Path) -> None:
    """The no-argument default must be a stable file, never ``:memory:``."""
    default = tmp_path / "data" / "guided-sessions.sqlite3"
    monkeypatch.setattr(guided_session_store, "default_db_path", lambda: default)

    resolved = default_db_path()
    # Portable: on Windows Path renders backslashes, so compare components
    # rather than a forward-slash suffix.
    assert resolved.parent.name == "data"
    assert resolved.name == "guided-sessions.sqlite3"
    assert ":memory:" not in str(resolved)

    store = GuidedSessionStore()
    assert store._db_path == str(default)  # noqa: SLF001
    assert default.exists()
    store.close()


def test_default_configuration_recovers_across_two_instances(monkeypatch, tmp_path: Path) -> None:
    """Two stores built with the default (no db_path) share the same durable
    file, so a session created by one survives a restart opened by the other."""
    default = tmp_path / "data" / "guided-sessions.sqlite3"
    monkeypatch.setattr(guided_session_store, "default_db_path", lambda: default)

    first = GuidedSessionStore()
    first.create("s-default-1", "nec", "author-1", methodology_snapshot=_snapshot())
    first.close()

    restarted = GuidedSessionStore()
    state = restarted.recover("s-default-1", "author-1")
    assert state is not None
    assert state.revision == 0
    assert state.world == "nec"
    assert restarted.methodology_snapshot("s-default-1", "author-1") == _snapshot()
    restarted.close()


def test_explicit_memory_path_still_supported(monkeypatch, tmp_path: Path) -> None:
    """``db_path=":memory:"`` remains an explicit hermetic escape hatch and is
    NOT upgraded to a recoverable session (two instances cannot share it)."""
    default = tmp_path / "data" / "guided-sessions.sqlite3"
    monkeypatch.setattr(guided_session_store, "default_db_path", lambda: default)

    first = GuidedSessionStore(":memory:")
    assert first._db_path == ":memory:"  # noqa: SLF001
    first.create("s-mem-1", "nec", "author-1", methodology_snapshot=_snapshot())
    first.close()

    second = GuidedSessionStore(":memory:")
    assert second.recover("s-mem-1", "author-1") is None
    second.close()


def test_immutable_methodology_snapshot_is_pinned_at_create(tmp_path: Path) -> None:
    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    snapshot = _snapshot("builtin")
    store.create("s-1", "nec", "author-1", methodology_snapshot=snapshot)
    request = _request("s-1", "author-1")
    state = store.commit(request, _delta_response(request))
    assert state is not None and state.revision == 1

    pinned = store.methodology_snapshot("s-1", "author-1")
    assert pinned == snapshot
    assert pinned.skill_id == "guided-character-v1"
    assert pinned.skill_version == "builtin"
    assert pinned.compiled_contract_digest == "contract-digest-v1"
    assert pinned.as_dict() == {
        "skill_id": "guided-character-v1",
        "skill_version": "builtin",
        "compiled_contract_digest": "contract-digest-v1",
        "flow_type": None,
    }

    restarted = GuidedSessionStore(db)
    assert restarted.methodology_snapshot("s-1", "author-1") == snapshot


def test_snapshot_is_frozen_and_never_rewritten(tmp_path: Path) -> None:
    snapshot = _snapshot("builtin")
    with pytest.raises(dataclasses.FrozenInstanceError):
        snapshot.skill_version = "v2"  # type: ignore[misc]

    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    store.create("s-1", "nec", "author-1", methodology_snapshot=snapshot)
    request = _request("s-1", "author-1")
    store.commit(request, _delta_response(request))
    store.accept_proposal("s-1", "author-1", 1, "name")
    assert store.methodology_snapshot("s-1", "author-1") == _snapshot("builtin")


def test_session_older_than_ttl_is_discarded_and_fails_closed(tmp_path: Path) -> None:
    assert SESSION_TTL == timedelta(days=30)
    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    store.create("s-1", "nec", "author-1", methodology_snapshot=_snapshot())
    far_future = _now() + timedelta(days=31)

    restarted = GuidedSessionStore(db)
    assert restarted.recover("s-1", "author-1", now=far_future) is None
    assert restarted.revalidate_pending("s-1", "author-1", 0, now=far_future) is None
    assert restarted.requires_revalidation("s-1", "author-1") is False


def test_discard_expired_removes_rows(tmp_path: Path) -> None:
    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    store.create("s-1", "nec", "author-1")
    store.create("s-2", "nec", "author-1")
    store.create("s-3", "nec", "author-1")

    pruned = store.discard_expired(now=_now() + timedelta(days=31))
    assert pruned == 3
    assert store.recover("s-1", "author-1") is None
    assert store.recover("s-2", "author-1") is None
    assert store.recover("s-3", "author-1") is None


def _collect_keys(value: object, forbidden: set[str], keys: set[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if any(word in key.lower() for word in forbidden):
                keys.add(key)
            _collect_keys(item, forbidden, keys)
    elif isinstance(value, list):
        for item in value:
            _collect_keys(item, forbidden, keys)


def test_no_token_digest_or_authorization_serialization(tmp_path: Path) -> None:
    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    store.create(
        "s-1", "nec", "author-1",
        methodology_snapshot=_snapshot(), relation_goal="New character: sister of Rhyz",
    )
    store.begin_confirmation("s-1", "author-1", "Create Rhyz's sister", "Start? (yes/no)")
    request = _request("s-1", "author-1", revision=1)
    store.commit(request, _delta_response(request))

    conn = sqlite3.connect(str(db))
    columns = [row[1] for row in conn.execute("PRAGMA table_info(guided_sessions)")]
    conn.close()

    forbidden_column = {"token", "digest", "authorization"}
    for column in columns:
        assert not any(word in column.lower() for word in forbidden_column), column

    row = store._read_row("s-1", "author-1")  # noqa: SLF001
    assert row is not None
    # Operational state (messages + candidate) must never carry token/digest/
    # authorization keys. The methodology snapshot's compiled-contract digest is
    # contract identity, not an operational artifact, and is exempt.
    forbidden_keys: set[str] = set()
    for blob in ("messages_json", "candidate_json"):
        _collect_keys(json.loads(row[blob]), forbidden_column, forbidden_keys)
    assert forbidden_keys == set()

    recovered = store.recover("s-1", "author-1")
    assert recovered is not None
    assert "token" not in recovered.candidate.accepted_canon
    assert not any("digest" in key.lower() for key in recovered.candidate.proposals)


def test_revalidate_pending_marks_unconfirmed_proposal_after_restart(tmp_path: Path) -> None:
    db = tmp_path / "sessions.sqlite3"
    first = GuidedSessionStore(db)
    first.create("s-1", "nec", "author-1", methodology_snapshot=_snapshot())
    request = _request("s-1", "author-1")
    state = first.commit(request, _delta_response(request))
    assert state is not None and state.candidate.proposals
    assert first.requires_revalidation("s-1", "author-1") is False
    first.close()

    restarted = GuidedSessionStore(db)
    revalidated = restarted.revalidate_pending("s-1", "author-1", state.revision)
    assert revalidated is not None
    assert restarted.requires_revalidation("s-1", "author-1") is True

    fresh = restarted.commit(_request("s-1", "author-1", revision=state.revision), _delta_response(_request("s-1", "author-1", revision=state.revision)))
    assert fresh is not None
    assert restarted.requires_revalidation("s-1", "author-1") is False


def test_revalidate_pending_fails_closed_on_stale_revision(tmp_path: Path) -> None:
    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    store.create("s-1", "nec", "author-1")
    request = _request("s-1", "author-1")
    store.commit(request, _delta_response(request))
    assert store.revalidate_pending("s-1", "author-1", 0) is None


def test_revalidate_pending_fails_closed_on_wrong_principal(tmp_path: Path) -> None:
    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    store.create("s-1", "nec", "author-1")
    assert store.revalidate_pending("s-1", "other", 0) is None
    assert store.recover("s-1", "other") is None


def test_unknown_or_legacy_session_fails_closed_without_migration(tmp_path: Path) -> None:
    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    assert store.recover("legacy-session-1", "author-1") is None
    assert store.revalidate_pending("legacy-session-1", "author-1", 0) is None
    assert store.requires_revalidation("legacy-session-1", "author-1") is False
    assert store.methodology_snapshot("legacy-session-1", "author-1") is None

    conn = sqlite3.connect(str(db))
    count = conn.execute("SELECT COUNT(*) FROM guided_sessions").fetchone()[0]
    conn.close()
    assert count == 0


def test_flow_profile_pin_round_trips(tmp_path: Path) -> None:
    """S1/S8: the resolved profile is pinned with the snapshot and survives reload."""
    from guided_flow import GuidedFlowDeclaration, resolve_profile

    profile = resolve_profile(GuidedFlowDeclaration.from_mapping({
        "flow_id": "guided-system",
        "entity_type": "sistema",
        "ui_copy_key": "system",
        "index": True,
        "intent": {"terms": ["sistema"], "verbs": ["crear"]},
    }))
    assert profile is not None
    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    snapshot = MethodologySnapshot(
        skill_id="narrative-system-creation",
        skill_version="1.1",
        compiled_contract_digest="digest",
        flow_type="guided-system",
        profile=profile.as_dict(),
    )
    store.create("s-profile", "nec", "author-1", methodology_snapshot=snapshot)

    restarted = GuidedSessionStore(db)
    pinned = restarted.methodology_snapshot("s-profile", "author-1")
    assert pinned is not None
    assert pinned.profile == profile.as_dict()
    assert pinned.as_dict()["profile"] == profile.as_dict()


def test_path_and_skipped_fields_round_trip(tmp_path: Path) -> None:
    """S1/S2: the chosen path and the skipped fields survive a durable restart."""
    store = GuidedSessionStore(db_path=tmp_path / "guided.sqlite3")
    store.create("s-path", "vibrantes", "author", path="fields")
    skipped = store.skip_field("s-path", "author", "apodo")
    assert skipped is not None and skipped.skipped_fields == ["apodo"]
    # Idempotent.
    assert store.skip_field("s-path", "author", "apodo").skipped_fields == ["apodo"]

    recovered = store.recover("s-path", "author")
    assert recovered is not None
    assert recovered.path == "fields"
    assert recovered.skipped_fields == ["apodo"]


def test_explore_sessions_ignore_skip_and_default_to_explore(tmp_path: Path) -> None:
    store = GuidedSessionStore(db_path=tmp_path / "guided.sqlite3")
    store.create("s-explore", "vibrantes", "author")
    assert store.recover("s-explore", "author").path == "explore"
    assert store.skip_field("s-explore", "author", "apodo") is None


def test_invalid_path_is_rejected(tmp_path: Path) -> None:
    store = GuidedSessionStore(db_path=tmp_path / "guided.sqlite3")
    with pytest.raises(ValueError):
        store.create("s-bogus", "vibrantes", "author", path="bogus")


def test_legacy_database_is_migrated_without_losing_sessions(tmp_path: Path) -> None:
    """S1: a pre-path database gains the columns with safe defaults."""
    db = tmp_path / "legacy.sqlite3"
    now = datetime.now(timezone.utc).isoformat()
    con = sqlite3.connect(db)
    con.execute(
        """
        CREATE TABLE guided_sessions (
            session_id TEXT PRIMARY KEY, world TEXT NOT NULL, phase TEXT NOT NULL,
            revision INTEGER NOT NULL, owner_binding TEXT NOT NULL,
            messages_json TEXT NOT NULL, pending_question TEXT,
            candidate_json TEXT NOT NULL, reference_context TEXT NOT NULL DEFAULT '',
            reference_name TEXT, relation_goal TEXT NOT NULL DEFAULT '',
            confirmation_input TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL,
            depth TEXT NOT NULL, methodology_snapshot_json TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            revalidation_required INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    con.execute(
        "INSERT INTO guided_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "legacy", "vibrantes", "conversation", 0, "author", "[]", None,
            "{}", "", None, "", "", "full", "standard", None, now, now, 0,
        ),
    )
    con.commit()
    con.close()

    store = GuidedSessionStore(db_path=db)
    recovered = store.recover("legacy", "author")
    assert recovered is not None
    assert recovered.path == "explore"
    assert recovered.skipped_fields == []
    assert recovered.settled_fields == []


def test_legacy_migration_preserves_existing_session_data(tmp_path: Path) -> None:
    """S1/T3: the additive migration keeps the pre-path row's data intact."""
    db = tmp_path / "legacy-data.sqlite3"
    now = datetime.now(timezone.utc).isoformat()
    con = sqlite3.connect(db)
    con.execute(
        """
        CREATE TABLE guided_sessions (
            session_id TEXT PRIMARY KEY, world TEXT NOT NULL, phase TEXT NOT NULL,
            revision INTEGER NOT NULL, owner_binding TEXT NOT NULL,
            messages_json TEXT NOT NULL, pending_question TEXT,
            candidate_json TEXT NOT NULL, reference_context TEXT NOT NULL DEFAULT '',
            reference_name TEXT, relation_goal TEXT NOT NULL DEFAULT '',
            confirmation_input TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL,
            depth TEXT NOT NULL, methodology_snapshot_json TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            revalidation_required INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    con.execute(
        "INSERT INTO guided_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "legacy", "vibrantes", "conversation", 3, "author",
            '[{"message_type":"author_input","content":{"text":"hola"},"revision":1}]',
            None, '{"accepted_canon":{"nombre":{"value":"Ganic"}}}',
            "ctx", "Rhyz", "goal", "", "fast", "fundamental", None, now, now, 0,
        ),
    )
    con.commit()
    con.close()

    recovered = GuidedSessionStore(db_path=db).recover("legacy", "author")
    assert recovered is not None
    assert recovered.path == "explore" and recovered.skipped_fields == []
    # S6: a row written before the column existed resumes with the previous
    # value-coverage rule backfilled, so it never restarts from field 1.
    assert recovered.settled_fields == ["nombre"]
    assert recovered.candidate.accepted_canon["nombre"]["value"] == "Ganic"
    assert recovered.mode == "fast" and recovered.depth == "fundamental"
    assert recovered.reference_name == "Rhyz" and recovered.revision == 3
    assert recovered.messages[0].content["text"] == "hola"


def test_settled_fields_survive_a_restart(tmp_path: Path) -> None:
    """S6: settlement is durable, not a per-process cursor."""
    db = tmp_path / "guided.sqlite3"
    store = GuidedSessionStore(db_path=db)
    store.create("s-settle", "vibrantes", "author", path="fields")
    state = store.recover("s-settle", "author")
    assert state is not None and state.settled_fields == []
    request = GuidedRequest(
        PROTOCOL_VERSION, "req-1", "s-settle", "vibrantes", state.revision, "author",
        "Hesia Viltri", guided_path="fields", field_key="nombre",
    )
    response = GuidedResponse(
        PROTOCOL_VERSION, "req-1", "s-settle", state.revision, Outcome.QUESTION,
        question="Apodo. Un sobrenombre que diga algo.",
    )
    committed = store.commit(request, response, settle="nombre")
    assert committed is not None and committed.settled_fields == ["nombre"]

    restarted = GuidedSessionStore(db_path=db).recover("s-settle", "author")
    assert restarted is not None and restarted.settled_fields == ["nombre"]


def test_migrate_tolerates_a_column_added_by_a_concurrent_process(tmp_path) -> None:
    """A lost ALTER race is success: the column a second writer added is there.

    Two processes can read the same stale column list and both run the same
    ALTER (2026-11-18 desktop report: ``duplicate column name``). The loser must
    not fail the boot.
    """
    store = GuidedSessionStore(tmp_path / "guided.sqlite")

    added = store._add_column(
        set(),
        "turn_decision_json",
        "ALTER TABLE guided_sessions ADD COLUMN turn_decision_json TEXT NOT NULL DEFAULT ''",
    )

    assert added is False
    columns = {
        str(row["name"])
        for row in store._conn.execute("PRAGMA table_info(guided_sessions)")
    }
    assert "turn_decision_json" in columns


_LEGACY_DDL = """
CREATE TABLE guided_sessions (
    session_id TEXT PRIMARY KEY, world TEXT NOT NULL, phase TEXT NOT NULL,
    revision INTEGER NOT NULL, owner_binding TEXT NOT NULL,
    messages_json TEXT NOT NULL, pending_question TEXT,
    candidate_json TEXT NOT NULL, reference_context TEXT NOT NULL DEFAULT '',
    reference_name TEXT, relation_goal TEXT NOT NULL DEFAULT '',
    confirmation_input TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL,
    depth TEXT NOT NULL, methodology_snapshot_json TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    revalidation_required INTEGER NOT NULL DEFAULT 0
)
"""


@pytest.mark.parametrize(
    "ddl",
    [
        "ALTER TABLE guided_sessions ADD COLUMN broken TEXT NOT NULL DEFAULT",
        "ALTER TABLE no_such_table ADD COLUMN x TEXT",
        "this is not sql",
    ],
)
def test_add_column_reraises_every_non_duplicate_operational_error(tmp_path, ddl) -> None:
    store = GuidedSessionStore(tmp_path / "guided.sqlite")
    with pytest.raises(sqlite3.OperationalError) as excinfo:
        store._add_column(set(), "broken", ddl)
    assert "duplicate column name" not in str(excinfo.value).lower()


def test_concurrent_open_of_one_legacy_db_never_raises(tmp_path) -> None:
    import threading

    db = tmp_path / "legacy-concurrent.sqlite3"
    con = sqlite3.connect(db)
    con.execute(_LEGACY_DDL)
    con.commit()
    con.close()

    failures: list[str] = []
    barrier = threading.Barrier(4)

    def worker():
        try:
            barrier.wait(timeout=5)
            GuidedSessionStore(db)
        except BaseException as exc:
            failures.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert failures == []
    assert not any(t.is_alive() for t in threads)


def test_refuses_a_database_written_by_a_newer_build(tmp_path) -> None:
    """A rollback must fail loudly, never migrate a newer schema downwards."""
    db = tmp_path / "future.sqlite3"
    con = sqlite3.connect(db)
    con.execute("PRAGMA user_version = 99")
    con.commit()
    con.close()

    with pytest.raises(guided_session_store.GuidedSchemaTooNew) as excinfo:
        GuidedSessionStore(db)

    assert "newer than this build" in str(excinfo.value)


def test_fresh_database_records_the_schema_version(tmp_path) -> None:
    store = GuidedSessionStore(tmp_path / "fresh.sqlite3")
    version = int(store._conn.execute("PRAGMA user_version").fetchone()[0])
    assert version == guided_session_store.SCHEMA_VERSION


def test_reopening_a_current_database_keeps_its_version(tmp_path) -> None:
    db = tmp_path / "reopen.sqlite3"
    GuidedSessionStore(db)
    store = GuidedSessionStore(db)
    version = int(store._conn.execute("PRAGMA user_version").fetchone()[0])
    assert version == guided_session_store.SCHEMA_VERSION


def test_a_new_row_with_only_a_mention_is_not_backfilled_after_restart(tmp_path: Path) -> None:
    """S6: '[]' marks a new row; only NULL (legacy) rows are backfilled."""
    from guided_character_body import current_field

    db = tmp_path / "mention-only.sqlite3"
    store = GuidedSessionStore(db_path=db)
    store.create("s-mention-only", "vibrantes", "author", path="fields")
    state = store.recover("s-mention-only", "author")
    assert state is not None
    request = GuidedRequest(
        PROTOCOL_VERSION, "req-1", "s-mention-only", "vibrantes", state.revision,
        "author", "menciono el apodo", guided_path="fields", field_key="nombre",
    )
    response = GuidedResponse(
        PROTOCOL_VERSION, "req-1", "s-mention-only", state.revision, Outcome.QUESTION,
        question="Nombre. ¿Cómo se llama?", observations={"apodo": "Dos Llaves"},
    )
    committed = store.commit(request, response)
    assert committed is not None and committed.settled_fields == []

    restarted = GuidedSessionStore(db_path=db).recover("s-mention-only", "author")
    assert restarted is not None and restarted.settled_fields == []
    field, progress = current_field(
        restarted.candidate, restarted.skipped_fields, restarted.settled_fields,
    )
    assert field is not None and field.key == "nombre" and progress["index"] == 1


def test_durable_store_applies_a_correction_to_an_already_settled_field(
    tmp_path: Path,
) -> None:
    """S2/S7: the durable commit applies corrections exactly like the memory one."""
    import asyncio

    from guided_character_body import current_field, questionnaire_fields
    from guided_character_protocol import Capabilities, continue_session

    db = tmp_path / "corrections.sqlite3"
    store = GuidedSessionStore(db_path=db)
    store.create("s-corrections", "vibrantes", "author", path="fields")

    settled: list[str] = []
    for field in questionnaire_fields("1º"):
        state = store.recover("s-corrections", "author")
        assert state is not None
        seed_request = GuidedRequest(
            PROTOCOL_VERSION, "seed", "s-corrections", "vibrantes", state.revision,
            "author", "valor", guided_path="fields", field_key=field.key,
        )
        seed_response = GuidedResponse(
            PROTOCOL_VERSION, "seed", "s-corrections", state.revision,
            Outcome.QUESTION, question="next",
        )
        assert store.commit(seed_request, seed_response, settle=field.key) is not None
        settled.append(field.key)
        if field.key == "fortalezas":
            break

    state = store.recover("s-corrections", "author")
    assert state is not None
    current, progress = current_field(
        state.candidate, state.skipped_fields, state.settled_fields,
    )
    assert current is not None and current.key == "debilidades"

    async def provider(req: GuidedRequest, _token: object) -> dict:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "request_id": req.request_id,
            "session_id": req.session_id,
            "outcome": "delta",
            "delta": {"fortalezas": "una voluntad de hierro"},
        }

    request = GuidedRequest(
        PROTOCOL_VERSION, "req-correction", "s-corrections", "vibrantes",
        state.revision, "author", "corrige fortalezas", guided_path="fields",
        field_key="debilidades", field_progress=progress,
    )
    capabilities = Capabilities(PROTOCOL_VERSION, True, True, True, 90_000)
    response, committed = asyncio.run(continue_session(
        store, provider, request, capabilities,
    ))
    assert committed is not None
    from guided_character_body import field_for
    assert response.question == field_for("1º", "debilidades").question
    assert committed.candidate.proposals["fortalezas"]["value"] == "una voluntad de hierro"
    assert committed.candidate.proposals["fortalezas"]["provenance"] == [
        "guided:correction",
    ]
    assert "fortalezas" not in committed.candidate.observations
    assert committed.settled_fields == settled
    assert committed.turn_decision is not None
    assert committed.turn_decision.corrected_fields == (
        {"key": "fortalezas", "label": "Fortalezas"},
    )

    restarted = GuidedSessionStore(db_path=db).recover("s-corrections", "author")
    assert restarted is not None
    assert restarted.candidate.proposals["fortalezas"]["value"] == "una voluntad de hierro"
    assert restarted.turn_decision is not None
    assert restarted.turn_decision.corrected_fields == (
        {"key": "fortalezas", "label": "Fortalezas"},
    )


# ---------------------------------------------------------------------------
# Guided session fork (S4/S6): durable lineage, numbering, and legacy rows
# ---------------------------------------------------------------------------


def _fork_durable_source(store: GuidedSessionStore) -> object:
    store.create(
        "source-1", "vibrantes", "author",
        reference_context="Hesia vive en el puerto.", reference_name="Hesia",
        relation_goal="hermana", mode="fast", depth="fundamental", path="fields",
    )
    for key in ("nombre", "apodo"):
        state = store.recover("source-1", "author")
        assert state is not None
        store.commit(
            GuidedRequest(
                PROTOCOL_VERSION, "seed", "source-1", "vibrantes", state.revision,
                "author", "valor", guided_path="fields", field_key=key,
            ),
            GuidedResponse(
                PROTOCOL_VERSION, "seed", "source-1", state.revision, Outcome.DELTA,
                delta={key: f"{key}-value"}, provenance=("test",),
            ),
            settle=key,
        )
    store.skip_field("source-1", "author", "edad")
    source = store.recover("source-1", "author")
    assert source is not None
    return source


def _durable_fork_cursor(source):
    from guided_character_body import current_field
    from guided_character_protocol import TurnDecision, field_question_text

    field, progress = current_field(
        source.candidate, source.skipped_fields, source.settled_fields,
    )
    assert field is not None
    question = field_question_text(progress)
    decision = TurnDecision(
        kind="field", question=question, field_key=field.key,
        field_label=field.label, field_progress=dict(progress),
        source="server", revision=0,
    )
    return field, progress, question, decision


def test_durable_fork_copies_the_draft_and_survives_a_reopen(tmp_path: Path) -> None:
    """S4/S6: the fork is durable and the source row is untouched."""
    from guided_character_protocol import MethodologySnapshot

    db = tmp_path / "fork.sqlite3"
    store = GuidedSessionStore(db_path=db)
    source = _fork_durable_source(store)
    field, progress, question, decision = _durable_fork_cursor(source)
    snapshot = MethodologySnapshot(
        skill_id="narrative-character-creation",
        skill_version="1.0",
        compiled_contract_digest="digest-1.0",
        flow_type="guided-character",
    )

    forked = store.fork(
        "source-1", "author", "fork-1",
        methodology_snapshot=snapshot, pending_question=question, decision=decision,
    )
    assert forked is not None
    assert forked.revision == 0 and forked.messages == []
    assert forked.fork_root_id == "source-1" and forked.fork_number == 1
    assert store.recover("source-1", "author") == source

    store.close()
    reopened = GuidedSessionStore(db_path=db)
    try:
        restarted = reopened.recover("fork-1", "author")
        assert restarted is not None
        assert restarted.revision == 0 and restarted.phase == "conversation"
        assert restarted.messages == []
        assert restarted.candidate == source.candidate
        assert restarted.settled_fields == ["nombre", "apodo"]
        assert restarted.skipped_fields == ["edad"]
        assert restarted.path == "fields"
        assert restarted.mode == "fast" and restarted.depth == "fundamental"
        assert restarted.reference_context == "Hesia vive en el puerto."
        assert restarted.reference_name == "Hesia"
        assert restarted.relation_goal == "hermana"
        assert restarted.pending_question == question
        assert restarted.turn_decision == decision
        assert restarted.methodology_snapshot == snapshot
        assert restarted.fork_root_id == "source-1"
        assert restarted.fork_number == 1
    finally:
        reopened.close()


def test_durable_fork_numbering_survives_a_reopen(tmp_path: Path) -> None:
    """S6: MAX(fork_number)+1 within the root is persisted, not per-process."""
    db = tmp_path / "fork-numbering.sqlite3"
    store = GuidedSessionStore(db_path=db)
    _fork_durable_source(store)
    first = store.fork("source-1", "author", "fork-1")
    second = store.fork("source-1", "author", "fork-2")
    assert first is not None and first.fork_number == 1
    assert second is not None and second.fork_number == 2
    store.close()

    reopened = GuidedSessionStore(db_path=db)
    try:
        third = reopened.fork("source-1", "author", "fork-3")
        assert third is not None
        assert third.fork_number == 3
        assert third.fork_root_id == "source-1"
    finally:
        reopened.close()


def test_legacy_rows_read_as_fork_root_zero(tmp_path: Path) -> None:
    """S6: a row written before the fork columns reads as the root row."""
    db = tmp_path / "legacy-fork.sqlite3"
    now = datetime.now(timezone.utc).isoformat()
    con = sqlite3.connect(db)
    con.execute(
        """
        CREATE TABLE guided_sessions (
            session_id TEXT PRIMARY KEY, world TEXT NOT NULL, phase TEXT NOT NULL,
            revision INTEGER NOT NULL, owner_binding TEXT NOT NULL,
            messages_json TEXT NOT NULL, pending_question TEXT,
            candidate_json TEXT NOT NULL, reference_context TEXT NOT NULL DEFAULT '',
            reference_name TEXT, relation_goal TEXT NOT NULL DEFAULT '',
            confirmation_input TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL,
            depth TEXT NOT NULL, methodology_snapshot_json TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            revalidation_required INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    con.execute(
        "INSERT INTO guided_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "legacy", "vibrantes", "conversation", 0, "author", "[]", None,
            "{}", "", None, "", "", "full", "standard", None, now, now, 0,
        ),
    )
    con.commit()
    con.close()

    store = GuidedSessionStore(db_path=db)
    try:
        recovered = store.recover("legacy", "author")
        assert recovered is not None
        assert recovered.fork_root_id == ""
        assert recovered.fork_number == 0
    finally:
        store.close()


def test_deliberate_turn_stores_notes_not_gate_facts(tmp_path: Path) -> None:
    """A brainstorming turn keeps its ideas as notes the gate ignores (S3)."""
    from guided_character_domain import candidate_minimum_complete

    db = tmp_path / "sessions.sqlite3"
    store = GuidedSessionStore(db)
    store.create("s-1", "nec", "author-1")
    request = _request("s-1", "author-1", 0)
    response = GuidedResponse(
        PROTOCOL_VERSION, request.request_id, request.session_id, request.base_revision,
        Outcome.QUESTION, question="¿Seguimos?",
        observations={"idea": "una guerrera"},
        intent="deliberate",
    )
    committed = store.commit(request, response)
    assert committed is not None
    assert committed.candidate.notes == {"idea": "una guerrera"}
    assert committed.candidate.observations == {}
    assert candidate_minimum_complete(committed.candidate) is False
    store.close()

    restarted = GuidedSessionStore(db)
    recovered = restarted.recover("s-1", "author-1")
    assert recovered is not None
    assert recovered.candidate.notes == {"idea": "una guerrera"}
    assert recovered.candidate.observations == {}


class TestRestoreLastTurn:
    """S7/S10: a one-step undo snapshot lets the last turn be replaced."""

    def _committed(self, store: GuidedSessionStore):
        store.create("s-1", "nec", "author-1")
        request = _request("s-1", "author-1", 0)
        response = _delta_response(request)
        committed = store.commit(request, response)
        assert committed is not None
        assert committed.revision == 1
        return committed

    def test_restores_the_pre_turn_state_once(self, tmp_path: Path) -> None:
        store = GuidedSessionStore(tmp_path / "sessions.sqlite3")
        self._committed(store)

        restored = store.restore_last_turn("s-1", "author-1", 1)

        assert restored is not None
        assert restored.revision == 0
        assert restored.messages == []
        assert restored.candidate.accepted_canon == {}
        # The one-step undo is consumed: a second edit is unavailable.
        assert store.restore_last_turn("s-1", "author-1", 1) is None
        store.close()

    def test_restores_the_path_chosen_during_the_same_turn(
        self, tmp_path: Path,
    ) -> None:
        store = GuidedSessionStore(tmp_path / "sessions.sqlite3")
        store.create("s-1", "nec", "author-1")
        store.set_path("s-1", "author-1", "fields")
        request = _request("s-1", "author-1", 0)
        assert store.commit(request, _delta_response(request)) is not None

        restored = store.restore_last_turn("s-1", "author-1", 1)

        assert restored is not None
        assert restored.path == "fields"
        assert restored.revision == 0
        store.close()

    def test_rejects_a_stale_revision(self, tmp_path: Path) -> None:
        store = GuidedSessionStore(tmp_path / "sessions.sqlite3")
        self._committed(store)

        assert store.restore_last_turn("s-1", "author-1", 0) is None
        store.close()

    def test_rejects_a_foreign_binding(self, tmp_path: Path) -> None:
        store = GuidedSessionStore(tmp_path / "sessions.sqlite3")
        self._committed(store)

        assert store.restore_last_turn("s-1", "someone-else", 1) is None
        store.close()

    def test_unavailable_without_a_snapshot(self, tmp_path: Path) -> None:
        store = GuidedSessionStore(tmp_path / "sessions.sqlite3")
        store.create("s-1", "nec", "author-1")

        assert store.restore_last_turn("s-1", "author-1", 0) is None
        store.close()

    def test_a_non_commit_mutation_clears_the_snapshot(
        self, tmp_path: Path,
    ) -> None:
        db = tmp_path / "sessions.sqlite3"
        store = GuidedSessionStore(db)
        request = _request("s-1", "author-1", 0)
        response = GuidedResponse(
            PROTOCOL_VERSION, request.request_id, request.session_id,
            request.base_revision, Outcome.DELTA,
            provenance=("test:run",), delta={"name": "Pert"},
        )
        store.create("s-1", "nec", "author-1")
        committed = store.commit(request, response)
        assert committed is not None
        assert committed.candidate.proposals

        key = next(iter(committed.candidate.proposals))
        accepted = store.accept_proposal("s-1", "author-1", committed.revision, key)
        assert accepted is not None

        assert store.restore_last_turn("s-1", "author-1", accepted.revision) is None
        store.close()

    def test_old_schema_database_gains_the_undo_column(self, tmp_path: Path) -> None:
        db = tmp_path / "sessions.sqlite3"
        first = GuidedSessionStore(db)
        first.close()
        con = sqlite3.connect(db)
        con.execute("ALTER TABLE guided_sessions DROP COLUMN undo_state_json")
        con.commit()
        con.close()

        migrated = GuidedSessionStore(db)
        columns = {
            str(row["name"])
            for row in migrated._conn.execute("PRAGMA table_info(guided_sessions)")
        }
        assert "undo_state_json" in columns
        migrated.close()

    def test_legacy_row_without_a_snapshot_is_not_editable(self, tmp_path: Path) -> None:
        db = tmp_path / "sessions.sqlite3"
        store = GuidedSessionStore(db)
        store.create("s-1", "nec", "author-1")
        con = sqlite3.connect(db)
        con.execute("UPDATE guided_sessions SET undo_state_json = NULL")
        con.commit()
        con.close()
        # A row that predates the snapshot (NULL) is not editable.
        reopened = GuidedSessionStore(db)
        assert reopened.restore_last_turn("s-1", "author-1", 0) is None
        reopened.close()
        store.close()

    def test_explicit_undo_state_predates_same_turn_mutations(
        self, tmp_path: Path,
    ) -> None:
        """A path/level answer restores the choice card it answered (S5/S7)."""
        store = GuidedSessionStore(tmp_path / "sessions.sqlite3")
        store.create("s-1", "nec", "author-1", path="")
        turn_start = store.recover("s-1", "author-1")
        assert turn_start is not None and turn_start.path == ""
        # The path answer mutates the state before the next commit lands.
        store.set_path("s-1", "author-1", "fields")
        request = _request("s-1", "author-1", 0)
        assert store.commit(
            request, _delta_response(request), undo_state=turn_start,
        ) is not None

        restored = store.restore_last_turn("s-1", "author-1", 1)

        assert restored is not None
        assert restored.path == ""
        assert restored.pending_question is None
        store.close()
