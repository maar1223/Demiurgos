"""World importer — durable SQLite store.

Persists import jobs, candidates, item outcomes, and an event trail, following
the project's ``data/`` SQLite convention (stdlib sqlite3, thread lock,
optimistic revision, unique ``(world, source_hash, normalized_identity)``
dedupe). Leases prevent concurrent intake; recovery re-opens jobs an
interrupted process left mid-flight.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

from state_paths import resolve_state_dir
from import_models import (  # noqa: F401
    Approval,
    ImportJob,
    ImportJobState,
    Candidate,
    ItemOutcome,
    ImagePlacement,
    utcnow_iso,
)
# PR2 (sync-lore-in-importer): the vision content cache persists
# :class:`import_vision.VisionResult` payloads keyed by image SHA-256.
# ``import_vision`` imports only stdlib at module level, so this does not
# pull sync_lore or the assistant-settings chain into the store.
from import_vision import VisionResult

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY, world TEXT NOT NULL, owner_principal TEXT NOT NULL,
    state TEXT NOT NULL, source_kind TEXT NOT NULL DEFAULT 'loose',
    aggregate_uncompressed_bytes INTEGER NOT NULL DEFAULT 0,
    aggregate_compressed_bytes INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '', opaque_token TEXT NOT NULL DEFAULT '',
    lease_owner TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    progress_stage TEXT NOT NULL DEFAULT '', progress_pct INTEGER);
CREATE TABLE IF NOT EXISTS candidates (
    candidate_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, world TEXT NOT NULL,
    -- source_hash cache ownership (cache-survives-job-delete): the job that
    -- INSERTED this row, never reassigned. delete_job reaps only rows the
    -- deleted job both owns AND created, so adopted cache rows survive.
    created_by_job TEXT NOT NULL DEFAULT '',
    normalized_identity TEXT NOT NULL, canonical_id TEXT NOT NULL DEFAULT '',
    source_hash TEXT NOT NULL,
    provenance_json TEXT NOT NULL, content_preview TEXT NOT NULL DEFAULT '',
    display_title TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    frontmatter_json TEXT,
    media_diagnostics_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending', okf_issues_json TEXT NOT NULL DEFAULT '[]',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    images_json TEXT NOT NULL DEFAULT '[]',
    merge_json TEXT,
    replacement_json TEXT,
    target_resolution_json TEXT,
    enrichment_json TEXT,
    enrichment_status TEXT NOT NULL DEFAULT 'disabled',
    section TEXT NOT NULL DEFAULT '',
    section_origin TEXT NOT NULL DEFAULT '',
    section_confidence TEXT NOT NULL DEFAULT '',
    previous_target TEXT NOT NULL DEFAULT '',
    materialized_path TEXT NOT NULL DEFAULT '',
    UNIQUE (world, source_hash, normalized_identity));
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT 'pending', detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
    event TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, principal TEXT NOT NULL,
    revision INTEGER NOT NULL, digest TEXT NOT NULL, token TEXT NOT NULL,
    group_ids_json TEXT NOT NULL DEFAULT '[]',
    included_candidate_ids_json TEXT NOT NULL DEFAULT '[]',
    issued_at TEXT NOT NULL DEFAULT '',
    expires_at TEXT NOT NULL DEFAULT '', consumed INTEGER NOT NULL DEFAULT 0,
    UNIQUE (job_id, token));
-- PR2 (sync-lore-in-importer, Phase 4): persistent vision content cache.
-- Global by design — the key is the SHA-256 of the original image bytes and
-- the result describes image content, not world canon, so it is safe to
-- reuse across worlds and jobs. ``CREATE TABLE IF NOT EXISTS`` keeps the
-- bootstrap idempotent on every open (legacy databases included).
CREATE TABLE IF NOT EXISTS vision_cache (
    hash TEXT PRIMARY KEY,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL);
"""

# Bootstrap migration: SQLite cannot ALTER TABLE ADD COLUMN with a default
# for legacy databases created before slice 2. Each block is idempotent; the
# column is added once, then the pragma confirms the schema is current.
_BOOTSTRAP_COLUMNS = (
    ("images_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("merge_json", "TEXT"),
    ("replacement_json", "TEXT"),
    ("target_resolution_json", "TEXT"),
    ("enrichment_json", "TEXT"),
    ("enrichment_status", "TEXT NOT NULL DEFAULT 'disabled'"),
    # importador-auto-frontmatter (Phase 2): ficha metadata columns. Each is
    # added idempotently so legacy databases bootstrap on every open; the
    # UNIQUE (world, source_hash, normalized_identity) constraint is retained.
    ("canonical_id", "TEXT NOT NULL DEFAULT ''"),
    ("display_title", "TEXT NOT NULL DEFAULT ''"),
    ("summary", "TEXT NOT NULL DEFAULT ''"),
    ("frontmatter_json", "TEXT"),
    ("media_diagnostics_json", "TEXT NOT NULL DEFAULT '[]'"),
    # Classifier (BLOQUE 1 piece 1): author-chosen target section on the
    # candidate. Legacy rows default to ``""`` → resolve_target falls through
    # to the legacy source-path branch (zero behavior change).
    ("section", "TEXT NOT NULL DEFAULT ''"),
    ("section_origin", "TEXT NOT NULL DEFAULT ''"),
    ("section_confidence", "TEXT NOT NULL DEFAULT ''"),
    ("previous_target", "TEXT NOT NULL DEFAULT ''"),
    # Tree-aware materialized path (import folder rule): the exact target
    # computed at analysis. Legacy rows default to ``""`` → resolve_target
    # falls back to the folder-per-heading per-segment derivation.
    ("materialized_path", "TEXT NOT NULL DEFAULT ''"),
    # Cache ownership (cache-survives-job-delete): the job that created the
    # row. Legacy rows default to ``''`` and are backfilled to their current
    # ``job_id`` in ``_bootstrap_columns`` — for legacy data the current owner
    # IS the best-known creator, which reproduces the pre-fix delete semantics
    # exactly (delete_job reaped every row WHERE job_id=J).
    ("created_by_job", "TEXT NOT NULL DEFAULT ''"),
)

# Analysis-progress columns added idempotently to the ``jobs`` table for
# legacy databases (see ``_bootstrap_job_columns``).
_JOB_BOOTSTRAP_COLUMNS = (
    ("progress_stage", "TEXT NOT NULL DEFAULT ''"),
    ("progress_pct", "INTEGER"),
    # Classifier (BLOQUE 1 piece 1): author-chosen per-file sections,
    # persisted as JSON. Legacy rows default to ``{}`` (empty map → every
    # candidate falls through to the legacy resolve_target branch).
    ("sections_json", "TEXT NOT NULL DEFAULT '{}'"),
    # Order manifest (world-importer-doc-order): reimport marker set during
    # analysis when a candidate matches an existing (source_hash,
    # normalized_identity) row. Legacy rows default to 0 (not a reimport).
    ("reimport", "INTEGER NOT NULL DEFAULT 0"),
)


def default_db_path() -> Path:
    """Default import-jobs database, resolved from the data root (WU-2).

    Resolved on every call — never at import time — so the suite can point
    ``DEMIURGOS_DATA_ROOT`` at a throwaway root instead of the repo ``data/``.
    """
    return resolve_state_dir() / "import-jobs.sqlite3"


def _json(obj: Any) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False)


def _unjson(raw: str) -> Any:
    import json
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return []


def _encode_cursor(created_at: str, job_id: str) -> str:
    """Encode the (created_at, job_id) DESC tuple key as an opaque cursor.

    The cursor is opaque to clients: it is a URL-safe base64 payload of
    ``{"c": created_at, "j": job_id}``. Padding is stripped so cursors stay
    compact; ``_decode_cursor`` restores it before decoding.
    """
    import base64
    import json

    payload = json.dumps({"c": created_at, "j": job_id},
                         separators=(",", ":"), ensure_ascii=True)
    return base64.urlsafe_b64encode(
        payload.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> tuple[str, str]:
    """Decode an opaque cursor back into the (created_at, job_id) tuple key.

    Validates the payload shape — never trust the client. A malformed cursor
    raises ``ValueError`` so callers can return HTTP 400 instead of silently
    returning the wrong page.
    """
    import base64
    import json

    pad = "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode(cursor + pad).decode("utf-8")
        payload = json.loads(raw)
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"malformed cursor: {exc}") from exc
    if (not isinstance(payload, dict)
            or set(payload.keys()) != {"c", "j"}):
        raise ValueError("cursor must encode exactly {c, j} keys")
    return str(payload["c"]), str(payload["j"])


class ImportJobStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        if db_path is None:
            db_path = default_db_path()
        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        self._bootstrap_columns()
        self._bootstrap_job_columns()

    def _bootstrap_job_columns(self) -> None:
        """Idempotently add analysis-progress columns to legacy job rows.

        Runs on every open so old ``import-jobs.sqlite3`` databases get the
        new nullable ``progress_*`` columns without a destructive migration.
        Legacy rows deserialize to ``""``/``None``.
        """
        with self._lock:
            existing = {
                row["name"] for row in self._conn.execute(
                    "PRAGMA table_info(jobs)").fetchall()
            }
            for name, decl in _JOB_BOOTSTRAP_COLUMNS:
                if name in existing:
                    continue
                self._conn.execute(
                    f"ALTER TABLE jobs ADD COLUMN {name} {decl}")
            self._conn.commit()

    def _bootstrap_columns(self) -> None:
        """Idempotently add nullable enrichment columns to legacy databases.

        Each column is added only when the live pragma doesn't already report
        it, so the migration is safe to run on every open. Defaults match the
        in-memory schema: ``enrichment_json`` NULL, ``enrichment_status``
        ``"disabled"``. Slice 2 contract: legacy rows deserialize to
        ``None``/``disabled`` and downstream code MUST treat absence as
        "no suggestions".
        """
        with self._lock:
            existing = {
                row["name"] for row in self._conn.execute(
                    "PRAGMA table_info(candidates)").fetchall()
            }
            for name, decl in _BOOTSTRAP_COLUMNS:
                if name in existing:
                    continue
                self._conn.execute(
                    f"ALTER TABLE candidates ADD COLUMN {name} {decl}")
            # Approvals created before per-candidate selection existed lack the
            # included-candidate scope; default '[]' keeps legacy semantics
            # (execute all candidates).
            approval_columns = {
                row["name"] for row in self._conn.execute(
                    "PRAGMA table_info(approvals)").fetchall()
            }
            if "included_candidate_ids_json" not in approval_columns:
                self._conn.execute(
                    "ALTER TABLE approvals ADD COLUMN included_candidate_ids_json "
                    "TEXT NOT NULL DEFAULT '[]'")
            # Cache ownership backfill: legacy rows (created before the
            # ``created_by_job`` column existed) default to ``''``. Their
            # current owner is the best-known creator, and backfilling it
            # reproduces the pre-fix delete semantics exactly — delete_job
            # reaped every row WHERE job_id=J, and a backfilled row still
            # matches ``job_id=J AND created_by_job=J``. Rows the store
            # inserted after the fix carry their true creator and are never
            # touched here. Idempotent: only '' rows are rewritten.
            if "created_by_job" in existing:
                # Legacy backfill: on the first post-fix open of a legacy DB the
                # ALTER above adds the column but `existing` was captured before
                # it, so this UPDATE runs on the *next* open. Until then rows
                # stay `''` and never match `job_id=? AND created_by_job=?`, so
                # delete_job preserves everything — conservative, never loses
                # cache. Converges on the second open; documented intentionally.
                self._conn.execute(
                    "UPDATE candidates SET created_by_job=job_id"
                    " WHERE created_by_job='' AND job_id != ''")
            self._conn.commit()

    # -- jobs --------------------------------------------------------------

    def create_job(self, job: ImportJob, *, lease_owner: str | None = None) -> ImportJob:
        with self._lock:
            self._conn.execute(
                "INSERT INTO jobs (job_id, world, owner_principal, state, source_kind,"
                " aggregate_uncompressed_bytes, aggregate_compressed_bytes, file_count,"
                " revision, error, opaque_token, lease_owner, created_at, updated_at,"
                " progress_stage, progress_pct, sections_json, reimport)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job.job_id, job.world, job.owner_principal, job.state.value,
                 job.source_kind, job.aggregate_uncompressed_bytes,
                 job.aggregate_compressed_bytes, job.file_count, job.revision,
                 job.error, job.opaque_token, lease_owner, job.created_at, job.updated_at,
                 job.progress_stage, job.progress_pct, _json(job.sections),
                 1 if job.reimport else 0),
            )
            self._conn.commit()
            return self.get_job(job.job_id)

    def get_job(self, job_id: str) -> ImportJob | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
        return self._job_from_row(row) if row else None

    def _job_from_row(self, row: sqlite3.Row) -> ImportJob:
        try:
            progress_stage = row["progress_stage"]
            progress_pct = row["progress_pct"]
        except (IndexError, KeyError):
            progress_stage, progress_pct = "", None
        # Classifier (BLOQUE 1 piece 1): ``sections_json`` was added via
        # idempotent bootstrap; legacy rows may predate it. Defensive read
        # defaults to ``{}`` (empty map → legacy resolve_target branch).
        try:
            sections_raw = row["sections_json"]
        except (IndexError, KeyError):
            sections_raw = "{}"
        sections = _unjson(sections_raw)
        if not isinstance(sections, dict):
            sections = {}
        # Order manifest (world-importer-doc-order): ``reimport`` was added
        # via idempotent bootstrap; legacy rows predate it and default to 0.
        try:
            reimport = bool(row["reimport"])
        except (IndexError, KeyError):
            reimport = False
        return ImportJob(
            job_id=row["job_id"], world=row["world"],
            owner_principal=row["owner_principal"],
            state=ImportJobState(row["state"]), source_kind=row["source_kind"],
            aggregate_uncompressed_bytes=row["aggregate_uncompressed_bytes"],
            aggregate_compressed_bytes=row["aggregate_compressed_bytes"],
            file_count=row["file_count"], revision=row["revision"],
            error=row["error"], opaque_token=row["opaque_token"],
            created_at=row["created_at"], updated_at=row["updated_at"],
            progress_stage=progress_stage, progress_pct=progress_pct,
            sections=sections, reimport=reimport,
        )

    def update_job(self, job_id: str, *, expected_revision: int | None,
                   **fields: Any) -> ImportJob:
        """Optimistic revision-guarded update; raises ValueError on mismatch."""
        _ALLOWED = {"state", "source_kind", "aggregate_uncompressed_bytes",
                    "aggregate_compressed_bytes", "file_count", "error",
                    "opaque_token", "lease_owner", "progress_stage",
                    "progress_pct", "reimport"}
        with self._lock:
            row = self._conn.execute(
                "SELECT revision FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(job_id)
            if expected_revision is not None and expected_revision != row["revision"]:
                raise ValueError(
                    f"stale revision {expected_revision} != {row['revision']} ({job_id})")
            sets, values = [], []
            for key, value in fields.items():
                if key not in _ALLOWED:
                    raise ValueError(f"unsupported job field: {key}")
                value = value.value if isinstance(value, ImportJobState) else value
                sets.append(f"{key}=?"); values.append(value)
            sets.append("revision=revision+1"); sets.append("updated_at=?")
            values.append(utcnow_iso()); values.append(job_id)
            self._conn.execute(
                f"UPDATE jobs SET {', '.join(sets)} WHERE job_id=?", values)
            self._conn.commit()
            return self.get_job(job_id)

    def update_progress(self, job_id: str, stage: str,
                        pct: int | None) -> None:
        """Persist a coarse analysis-progress checkpoint without a revision bump.

        Called from the synchronous ``analyze`` request thread while the job
        is being processed. ``pct`` is an honest coarse estimate or ``None``
        for indeterminate phases. It deliberately does not guard on the
        revision (so a long analysis can keep reporting while the lease is
        held) and does not bump ``revision``.
        """
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET progress_stage=?, progress_pct=?, updated_at=?"
                " WHERE job_id=?",
                (stage, pct, utcnow_iso(), job_id))
            self._conn.commit()

    def list_jobs(self, *, principal: str, world: str, limit: int = 50,
                  cursor: str | None = None) -> tuple[list[ImportJob], str | None]:
        """Principal-scoped, cursor-paginated job history (slice 2, IM-2.2)."""
        try:
            requested = int(limit)
        except (TypeError, ValueError):
            requested = 50
        if requested <= 0:
            requested = 50  # treat invalid as the default, not zero
        bounded = max(1, min(requested, 100))
        params: list[Any] = [principal, world]
        where = "owner_principal=? AND world=?"
        if cursor:
            try:
                ca, jid = _decode_cursor(cursor)
            except ValueError as exc:
                raise ValueError(f"invalid cursor: {exc}") from exc
            where += " AND (created_at < ? OR (created_at = ? AND job_id < ?))"
            params.extend([ca, ca, jid])
        params.append(bounded + 1)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM jobs WHERE {where}"
                f" ORDER BY created_at DESC, job_id DESC LIMIT ?",
                params,
            ).fetchall()
        has_more = len(rows) > bounded
        jobs = [self._job_from_row(r) for r in rows[:bounded]]
        next_cursor: str | None = None
        if has_more and jobs:
            last = jobs[-1]
            next_cursor = _encode_cursor(last.created_at, last.job_id)
        return jobs, next_cursor

    def delete_job(self, job_id: str) -> None:
        """Delete a job and the cascade rows it created (terminal reaping).

        The candidates table doubles as the world's ``source_hash`` enrichment
        cache. A re-import that hits the cache reassigns the row's ``job_id``
        (``reassign_candidate_to_job``) but ``created_by_job`` stays pinned to
        the job that INSERTED the row. Deleting a re-import job must therefore
        reap only the candidates it created — ``job_id=? AND created_by_job=?``
        — so adopted cache rows (fichas already materialized under ``mundos/``)
        survive and a later import does not re-run Hermes.
        """
        with self._lock:
            self._conn.execute(
                "DELETE FROM items WHERE candidate_id IN"
                " (SELECT candidate_id FROM candidates"
                " WHERE job_id=? AND created_by_job=?)",
                (job_id, job_id),
            )
            self._conn.execute(
                "DELETE FROM candidates WHERE job_id=? AND created_by_job=?",
                (job_id, job_id))
            self._conn.execute(
                "DELETE FROM events WHERE job_id=?", (job_id,))
            self._conn.execute(
                "DELETE FROM approvals WHERE job_id=?", (job_id,))
            self._conn.execute(
                "DELETE FROM jobs WHERE job_id=?", (job_id,))
            self._conn.commit()

    def find_stale_nonterminal(self, cutoff_iso: str) -> list[ImportJob]:
        """Jobs in {pending, review} with no lease, untouched since *cutoff_iso*.

        These are the dead non-terminal candidates the spool reaper reclaims:
        nothing is streaming or processing them (``lease_owner IS NULL``) and
        they have not been updated since the cutoff. ``updated_at`` is stored
        as ISO-8601 UTC, so the lexicographic comparison is a correct
        chronological one. ``lease_owner`` is DB-only (not on ``ImportJob``),
        so this filter lives in SQL.
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE state IN ('pending','review')"
                " AND lease_owner IS NULL AND updated_at < ?",
                (cutoff_iso,),
            ).fetchall()
        return [self._job_from_row(r) for r in rows]

    def find_reapable_nonterminal(self) -> list[ImportJob]:
        """Jobs in {pending, review} with no lease — the reaper's Pass 1 set.

        Unlike ``find_stale_nonterminal`` this does NOT filter on
        ``updated_at``: the spool reaper decides per job whether it is
        reclaimable by age (older than TTL) OR by being inaccessible (its
        ``world`` no longer exists under ``mundos/``). A young job for a
        deleted world is stranded and unreachable from the UI, so it must
        still be reclaimed immediately rather than waiting out a TTL that its
        owner can never act on.
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE state IN ('pending','review')"
                " AND lease_owner IS NULL",
            ).fetchall()
        return [self._job_from_row(r) for r in rows]

    def find_terminal_jobs(self) -> list[ImportJob]:
        """Jobs in terminal states {cancelled, failed, completed, rolled_back}.

        Used by the spool reaper's Pass 2 to re-attempt cleanup of leftover
        spool dirs for already-terminated jobs (the job row is kept).
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE state IN"
                " ('cancelled','failed','completed','rolled_back')",
            ).fetchall()
        return [self._job_from_row(r) for r in rows]

    def delete_jobs_for_world(self, world: str) -> int:
        """Delete every import job bound to *world*; returns the number removed.
        Manual cascade (items -> candidates -> events -> approvals -> jobs).
        Used when a world is deleted or purged so its import jobs stop resolving.
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT job_id FROM jobs WHERE world=?", (world,),
            ).fetchall()
            doomed = [row["job_id"] for row in rows]
            for job_id in doomed:
                self._conn.execute(
                    "DELETE FROM items WHERE candidate_id IN"
                    " (SELECT candidate_id FROM candidates WHERE job_id=?)",
                    (job_id,),
                )
                self._conn.execute(
                    "DELETE FROM candidates WHERE job_id=?", (job_id,))
                self._conn.execute(
                    "DELETE FROM events WHERE job_id=?", (job_id,))
                self._conn.execute(
                    "DELETE FROM approvals WHERE job_id=?", (job_id,))
                self._conn.execute(
                    "DELETE FROM jobs WHERE job_id=?", (job_id,))
            self._conn.commit()
            return len(doomed)

    # -- candidates --------------------------------------------------------

    def find_candidate(self, world: str, source_hash: str,
                       normalized_identity: str) -> Candidate | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM candidates WHERE world=? AND source_hash=? AND"
                " normalized_identity=?", (world, source_hash, normalized_identity),
            ).fetchone()
        return self._candidate_from_row(row) if row else None

    def add_candidate(self, candidate: Candidate) -> Candidate:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO candidates (candidate_id, job_id,"
                " created_by_job, world,"
                " normalized_identity, canonical_id, source_hash,"
                " provenance_json, content_preview,"
                " display_title, summary, frontmatter_json, media_diagnostics_json,"
                " status, okf_issues_json, size_bytes, images_json, merge_json,"
                " replacement_json, target_resolution_json,"
                " enrichment_json, enrichment_status, section,"
                " section_origin, section_confidence, previous_target,"
                " materialized_path)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (candidate.candidate_id, candidate.job_id, candidate.job_id,
                 candidate.world,
                 candidate.normalized_identity, candidate.canonical_id,
                 candidate.source_hash,
                 candidate.provenance.model_dump_json(), candidate.content_preview,
                 candidate.display_title, candidate.summary,
                 candidate.frontmatter.model_dump_json()
                 if candidate.frontmatter else None,
                 _json([m.model_dump() for m in candidate.media_diagnostics]),
                 candidate.status, _json(candidate.okf_issues), candidate.size_bytes,
                 _json([i.model_dump() for i in candidate.images]),
                 candidate.merge.model_dump_json() if candidate.merge else None,
                 candidate.replacement.model_dump_json()
                 if candidate.replacement else None,
                 _json(candidate.target_resolution)
                 if candidate.target_resolution else None,
                 _json(candidate.enrichment_json)
                 if candidate.enrichment_json is not None else None,
                 candidate.enrichment_status,
                 candidate.section,
                 candidate.section_origin,
                 candidate.section_confidence,
                 candidate.previous_target,
                 candidate.materialized_path),
            )
            self._conn.commit()
        return (self.find_candidate(candidate.world, candidate.source_hash,
                                    candidate.normalized_identity) or candidate)

    def update_candidate_enrichment(self, candidate_id: str,
                                    enrichment_json: list[dict] | None,
                                    enrichment_status: str) -> None:
        """Persist the enrichment JSON list + status onto one candidate.

        Called by the analyze flow after the optional Hermes batch. The
        candidate's deterministic identity/digest is untouched; only the
        advisory fields are written. Idempotent: re-running enrichment
        overwrites the prior payload.
        """
        with self._lock:
            self._conn.execute(
                "UPDATE candidates SET enrichment_json=?, enrichment_status=?"
                " WHERE candidate_id=?",
                (_json(enrichment_json) if enrichment_json is not None else None,
                 enrichment_status, candidate_id),
            )
            self._conn.commit()

    def update_candidate_funnel(self, candidate_id: str,
                                candidate: Candidate) -> None:
        """Persist importador-auto-frontmatter ficha metadata on an existing row.

        Called when a re-import persists fresh funnel output onto an already-
        existing candidate row. Only the advisory fields (``canonical_id``,
        ``display_title``, ``summary``, ``frontmatter_json``,
        ``media_diagnostics_json``) are written; identity/digest/body are
        untouched. Idempotent.
        """
        with self._lock:
            self._conn.execute(
                "UPDATE candidates SET canonical_id=?, display_title=?, summary=?,"
                " frontmatter_json=?, media_diagnostics_json=?"
                " WHERE candidate_id=?",
                (candidate.canonical_id, candidate.display_title,
                 candidate.summary,
                 candidate.frontmatter.model_dump_json()
                 if candidate.frontmatter else None,
                 _json([m.model_dump() for m in candidate.media_diagnostics]),
                 candidate_id),
            )
            self._conn.commit()

    def update_candidate_section(self, candidate_id: str,
                                 candidate: Candidate) -> None:
        """Persist the per-ficha classifier section + recompute target on an
        existing row (re-import that already exists).

        The author's section choice is authoritative (BLOQUE 1 piece 1) and
        ``target_resolution`` derives from it. A re-import of the same content
        (same world + source_hash + normalized_identity) hits the existing row;
        the other ``update_candidate_*`` methods deliberately leave ``section``
        and ``target_resolution_json`` untouched, so without this write the
        stale (pre-fix) ``section=''`` row survives and every ficha falls into
        "requires your decision" (unknown section). The tree-aware
        ``materialized_path`` is persisted alongside so execute-time
        re-resolution (``resolve_target`` on the store row) materializes the
        SAME path review showed. Only the advisory fields are written;
        identity/digest/body are untouched. Idempotent.
        """
        with self._lock:
            self._conn.execute(
                "UPDATE candidates SET section=?, target_resolution_json=?,"
                " materialized_path=?, section_origin=?, section_confidence=?,"
                " previous_target=? WHERE candidate_id=?",
                (candidate.section,
                 _json(candidate.target_resolution)
                 if candidate.target_resolution else None,
                 candidate.materialized_path,
                 candidate.section_origin,
                 candidate.section_confidence,
                 candidate.previous_target,
                 candidate_id),
            )
            self._conn.commit()

    def apply_review_sections(
        self, job_id: str, expected_revision: int, candidates: list[Candidate]
    ) -> ImportJob:
        """Persist review section changes + job revision bump atomically.

        One transaction: either every reviewed candidate row and the job
        revision commit together, or nothing changes. A stale expected_revision
        raises ValueError so the caller maps it to 409 (busy) instead of 500.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT revision FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(job_id)
            if int(row["revision"]) != int(expected_revision):
                raise ValueError(
                    f"stale revision {expected_revision} != {row['revision']} ({job_id})")
            for candidate in candidates:
                self._conn.execute(
                    "UPDATE candidates SET section=?, target_resolution_json=?,"
                    " materialized_path=?, section_origin=?, section_confidence=?,"
                    " previous_target=?, status=?, okf_issues_json=?"
                    " WHERE candidate_id=?",
                    (
                        candidate.section,
                        _json(candidate.target_resolution)
                        if candidate.target_resolution else None,
                        candidate.materialized_path,
                        candidate.section_origin,
                        candidate.section_confidence,
                        candidate.previous_target,
                        candidate.status,
                        _json(candidate.okf_issues),
                        candidate.candidate_id,
                    ),
                )
            self._conn.execute(
                "UPDATE jobs SET revision=revision+1, updated_at=? WHERE job_id=?",
                (utcnow_iso(), job_id),
            )
            self._conn.commit()
            return self.get_job(job_id)

    def update_candidate_review(self, candidate_id: str,
                                status: str,
                                okf_issues: list[dict]) -> None:
        """Persist review status + advisory issues recomputed at review time."""
        with self._lock:
            self._conn.execute(
                "UPDATE candidates SET status=?, okf_issues_json=?"
                " WHERE candidate_id=?",
                (status, _json(okf_issues), candidate_id),
            )
            self._conn.commit()

    def reassign_candidate_to_job(self, candidate_id: str,
                                  new_job_id: str) -> None:
        """Re-point a candidate at a different job (cache-hit re-import).

        The UNIQUE constraint on ``(world, source_hash, normalized_identity)``
        prevents inserting a duplicate row for the same content. When a
        re-import hits the enrichment cache, we reuse the existing candidate
        row but update its ``job_id`` so ``candidates_for(new_job_id)``
        returns it for review/execute. The prior job loses the candidate
        from its review surface — acceptable because the prior job already
        completed or was superseded by this re-import.

        ``created_by_job`` (the job that INSERTED the row) is deliberately
        untouched: it records cache ownership so ``delete_job`` can reap only
        the candidates a deleted job created, preserving the world's
        ``source_hash`` cache for adopted rows.
        """
        with self._lock:
            self._conn.execute(
                "UPDATE candidates SET job_id=? WHERE candidate_id=?",
                (new_job_id, candidate_id))
            self._conn.commit()

    def update_candidate_content(self, candidate_id: str,
                                 content_preview: str) -> None:
        """Update the content preview of an existing candidate.

        Used when a candidate was previously created with empty content
        (e.g., before markitdown was installed) and a re-import extracts
        the actual content. Only updates if the new content is non-empty.
        """
        if not content_preview:
            return
        with self._lock:
            self._conn.execute(
                "UPDATE candidates SET content_preview=? WHERE candidate_id=?",
                (content_preview, candidate_id))
            self._conn.commit()

    def update_candidate_images(self, candidate_id: str,
                                images: list[ImagePlacement]) -> None:
        """Backfill the image placements of an existing candidate.

        Mirrors ``update_candidate_content`` for the media bundle: a
        candidate created while media extraction was unavailable (e.g.,
        before python-docx was installed) carries ``images_json = []`` even
        though a re-import now extracts real images. A re-import that finds
        the same (world, source_hash, identity) reassigns the row; this
        update persists the newly extracted placements so review/execute
        see them. Only updates when the new list is non-empty.
        """
        if not images:
            return
        with self._lock:
            self._conn.execute(
                "UPDATE candidates SET images_json=? WHERE candidate_id=?",
                (_json([i.model_dump() for i in images]), candidate_id))
            self._conn.commit()

    def update_suggestion_state(self, candidate_id: str, suggestion_id: str,
                                review_state: str) -> bool:
        """Toggle the ``review_state`` of one suggestion inside the JSON list.

        Returns True when the suggestion was found and updated, False when
        no matching candidate/suggestion exists. The JSON list is decoded,
        patched in place, and re-serialized; the row's other fields are
        untouched.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT enrichment_json FROM candidates WHERE candidate_id=?",
                (candidate_id,)).fetchone()
            if row is None or not row["enrichment_json"]:
                return False
            try:
                payload = _unjson(row["enrichment_json"])
            except (TypeError, ValueError):
                return False
            if not isinstance(payload, list):
                return False
            updated = False
            for entry in payload:
                if isinstance(entry, dict) and entry.get("id") == suggestion_id:
                    entry["review_state"] = review_state
                    updated = True
                    break
            if not updated:
                return False
            self._conn.execute(
                "UPDATE candidates SET enrichment_json=? WHERE candidate_id=?",
                (_json(payload), candidate_id))
            self._conn.commit()
            return True

    def candidates_for(self, job_id: str) -> list[Candidate]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM candidates WHERE job_id=?", (job_id,)
            ).fetchall()
        return [self._candidate_from_row(r) for r in rows]

    def _candidate_from_row(self, row: sqlite3.Row) -> Candidate:
        from import_models import Provenance
        images = [
            __import__("import_models", fromlist=["ImagePlacement"])
            .ImagePlacement.model_validate(i)
            for i in _unjson(row["images_json"])
        ]
        merge = None
        if row["merge_json"]:
            merge = __import__("import_models", fromlist=["MergeDecision"]) \
                .MergeDecision.model_validate_json(row["merge_json"])
        replacement = None
        if row["replacement_json"]:
            replacement = __import__("import_models", fromlist=["ReplacementRecord"]) \
                .ReplacementRecord.model_validate_json(row["replacement_json"])
        target_resolution = None
        # ``target_resolution_json`` was added in slice 1; legacy rows may
        # not have the column (older databases). Use a defensive lookup.
        try:
            tr_json = row["target_resolution_json"]
        except (IndexError, KeyError):
            tr_json = None
        if tr_json:
            target_resolution = _unjson(tr_json)
        # Slice 2: enrichment columns are nullable; legacy rows must
        # deserialize to ``None``/``disabled`` and never raise.
        try:
            ej_raw = row["enrichment_json"]
            es_raw = row["enrichment_status"]
        except (IndexError, KeyError):
            ej_raw, es_raw = None, "disabled"
        enrichment_json = _unjson(ej_raw) if ej_raw else None
        if not isinstance(enrichment_json, list):
            enrichment_json = None
        # importador-auto-frontmatter (Phase 2): ficha metadata columns were
        # added via idempotent bootstrap; legacy rows may predate them.
        try:
            canonical_id = row["canonical_id"]
            display_title = row["display_title"]
            summary = row["summary"]
            fm_raw = row["frontmatter_json"]
            md_raw = row["media_diagnostics_json"]
        except (IndexError, KeyError):
            canonical_id, display_title, summary, fm_raw, md_raw = "", "", "", None, "[]"
        # Classifier (BLOQUE 1 piece 1): ``section`` column added via
        # idempotent bootstrap; legacy rows default to ``""`` (→ the legacy
        # resolve_target source-path branch).
        try:
            section = row["section"]
        except (IndexError, KeyError):
            section = ""
        try:
            section_origin = row["section_origin"]
        except (IndexError, KeyError):
            section_origin = ""
        try:
            section_confidence = row["section_confidence"]
        except (IndexError, KeyError):
            section_confidence = ""
        try:
            previous_target = row["previous_target"]
        except (IndexError, KeyError):
            previous_target = ""
        # Tree-aware materialized path (import folder rule): added via
        # idempotent bootstrap; legacy rows default to ``""`` (→ the
        # folder-per-heading resolve_target fallback).
        try:
            materialized_path = row["materialized_path"]
        except (IndexError, KeyError):
            materialized_path = ""
        frontmatter = None
        if fm_raw:
            from import_models import FrontmatterCandidate
            try:
                frontmatter = FrontmatterCandidate.model_validate(_unjson(fm_raw))
            except Exception:  # noqa: BLE001 — advisory metadata, never fatal
                frontmatter = None
        try:
            media_diagnostics = [
                __import__("import_models", fromlist=["MediaDiagnostic"])
                .MediaDiagnostic.model_validate(m)
                for m in _unjson(md_raw or "[]")
            ]
        except Exception:  # noqa: BLE001 — advisory metadata, never fatal
            media_diagnostics = []
        return Candidate(
            candidate_id=row["candidate_id"], job_id=row["job_id"],
            world=row["world"], normalized_identity=row["normalized_identity"],
            canonical_id=canonical_id, source_hash=row["source_hash"],
            provenance=Provenance.model_validate_json(row["provenance_json"]),
            content_preview=row["content_preview"], status=row["status"],
            display_title=display_title, summary=summary,
            frontmatter=frontmatter, media_diagnostics=media_diagnostics,
            okf_issues=_unjson(row["okf_issues_json"]), size_bytes=row["size_bytes"],
            images=images, merge=merge, replacement=replacement,
            target_resolution=target_resolution,
            enrichment_json=enrichment_json,
            enrichment_status=es_raw or "disabled",
            section=section,
            section_origin=section_origin,
            section_confidence=section_confidence,
            previous_target=previous_target,
            materialized_path=materialized_path)

    # -- items / events ----------------------------------------------------

    def add_item(self, item: ItemOutcome) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO items (item_id, candidate_id, outcome, detail,"
                " created_at) VALUES (?,?,?,?,?)",
                (item.item_id, item.candidate_id, item.outcome, item.detail,
                 item.created_at or ""),
            )
            self._conn.commit()

    def add_event(self, job_id: str, event: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO events (job_id, event, at) VALUES (?,?,?)",
                (job_id, event, utcnow_iso()))
            self._conn.commit()

    # -- observability ------------------------------------------------------

    def observability(self, opaque_token: str) -> dict | None:
        """Structured, redacted observability keyed by the opaque job ID.

        The opaque token is the job-observability key operators hold
        out-of-band; the public REST surface never returns it
        (``ImportJob.model_dump_redacted`` strips it). The returned payload is
        redacted: no content previews, no candidate internals, no approval
        tokens or digests — only job identity, state, bounds/accounting,
        timestamps, the event trail, and per-outcome item counts. Returns None
        when no job carries the given opaque token.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE opaque_token=?", (opaque_token,)
            ).fetchone()
            if row is None:
                return None
            events = self._conn.execute(
                "SELECT event, at FROM events WHERE job_id=? ORDER BY event_id",
                (row["job_id"],),
            ).fetchall()
            outcomes = self._conn.execute(
                "SELECT outcome, COUNT(*) AS n FROM items i"
                " JOIN candidates c ON c.candidate_id=i.candidate_id"
                " WHERE c.job_id=? GROUP BY outcome",
                (row["job_id"],),
            ).fetchall()
            approvals = self._conn.execute(
                "SELECT COUNT(*) AS n FROM approvals WHERE job_id=?",
                (row["job_id"],),
            ).fetchone()
        return {
            "job_id": row["job_id"],
            "world": row["world"],
            "state": row["state"],
            "source_kind": row["source_kind"],
            "file_count": row["file_count"],
            "aggregate_uncompressed_bytes": row["aggregate_uncompressed_bytes"],
            "aggregate_compressed_bytes": row["aggregate_compressed_bytes"],
            "revision": row["revision"],
            "error": row["error"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "events": [{"event": e["event"], "at": e["at"]} for e in events],
            "item_outcomes": {o["outcome"]: o["n"] for o in outcomes},
            "approval_count": (approvals["n"] if approvals else 0),
        }

    # -- leases / recovery -------------------------------------------------

    def acquire_lease(self, job_id: str, owner: str,
                      expected_state: ImportJobState) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT state, lease_owner FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if row is None or row["state"] != expected_state.value:
                return False
            if row["lease_owner"] is not None and row["lease_owner"] != owner:
                return False
            self._conn.execute(
                "UPDATE jobs SET lease_owner=? WHERE job_id=?", (owner, job_id))
            self._conn.commit()
            return True

    def release_lease(self, job_id: str, owner: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET lease_owner=NULL WHERE job_id=? AND lease_owner=?",
                (job_id, owner))
            self._conn.commit()

    def recover_interrupted(self, world: str) -> int:
        """Re-open in-progress jobs with no live lease (a restart)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT job_id FROM jobs WHERE world=? AND state IN (?,?,?)"
                " AND lease_owner IS NULL",
                (world, "intaking", "analyzing", "executing")).fetchall()
            for row in rows:
                self._conn.execute(
                    "UPDATE jobs SET state='pending', lease_owner=NULL,"
                    " revision=revision+1, updated_at=? WHERE job_id=?",
                    (utcnow_iso(), row["job_id"]))
            self._conn.commit()
            return len(rows)

    # -- approvals ---------------------------------------------------------

    def save_approval(self, approval: Approval) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO approvals (approval_id, job_id, principal, revision,"
                " digest, token, group_ids_json, included_candidate_ids_json,"
                " issued_at, expires_at, consumed)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (approval.approval_id, approval.job_id, approval.principal,
                 approval.revision, approval.digest, approval.token,
                 _json(approval.group_ids),
                 _json(approval.included_candidate_ids),
                 approval.issued_at,
                 approval.expires_at, 1 if approval.consumed else 0),
            )
            self._conn.commit()

    def find_approval(self, job_id: str, token: str) -> Approval | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM approvals WHERE job_id=? AND token=?", (job_id, token)
            ).fetchone()
        return self._approval_from_row(row) if row else None

    def mark_approval_consumed(self, job_id: str, token: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE approvals SET consumed=1 WHERE job_id=? AND token=?",
                (job_id, token))
            self._conn.commit()

    def _approval_from_row(self, row: sqlite3.Row) -> Approval:
        return Approval(
            approval_id=row["approval_id"], job_id=row["job_id"],
            principal=row["principal"], revision=row["revision"],
            digest=row["digest"], token=row["token"],
            group_ids=_unjson(row["group_ids_json"]),
            included_candidate_ids=_unjson(
                row["included_candidate_ids_json"]
                if "included_candidate_ids_json" in row.keys()
                else "[]"),
            issued_at=row["issued_at"], expires_at=row["expires_at"],
            consumed=bool(row["consumed"]),
        )

    def items_for(self, candidate_id: str) -> list[ItemOutcome]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM items WHERE candidate_id=?", (candidate_id,)
            ).fetchall()
        return [
            ItemOutcome(item_id=r["item_id"], candidate_id=r["candidate_id"],
                        outcome=r["outcome"], detail=r["detail"])
            for r in rows
        ]

    # -- vision cache (PR2, sync-lore-in-importer) --------------------------

    def vision_cache_lookup(self, image_hash: str) -> VisionResult | None:
        """Return the cached vision result for an image hash, or ``None``.

        The cache is global by design: the key is the SHA-256 of the
        original image bytes and the result describes image content, not
        world canon, so it is safe to reuse across worlds and jobs. Missing
        or corrupt rows degrade to ``None`` so the vision flow stays
        fail-open (a corrupt cache entry never blocks an import).
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT result_json FROM vision_cache WHERE hash=?", (image_hash,)
            ).fetchone()
        if row is None:
            return None
        try:
            return VisionResult.from_json_dict(_unjson(row["result_json"]), image_hash)
        except Exception:  # noqa: BLE001 — cache is advisory, never fatal
            return None

    def vision_cache_store(self, image_hash: str, result: VisionResult) -> None:
        """Persist a vision result keyed by the image SHA-256.

        Idempotent: re-storing the same hash replaces the prior row (the
        freshest analysis wins). Only successful analyses reach the cache —
        callers must never store failures.
        """
        payload = result.to_json_dict()
        payload["image_hash"] = payload.get("image_hash") or image_hash
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO vision_cache (hash, result_json, created_at)"
                " VALUES (?,?,?)",
                (image_hash, _json(payload), utcnow_iso()),
            )
            self._conn.commit()
