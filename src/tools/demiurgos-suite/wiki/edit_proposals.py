"""Pending ficha-edit proposals produced by the assistant (assistant-propose-ficha-edit).

A proposal is never a write: the assistant (through the product MCP tool
``propose_ficha_edit``) only records a validated candidate here. The author
reviews it as a Diff and, on accept, the existing confirmation-gated write
(``edit-confirmation`` + ``save``/``create``) persists it.

Stored at ``<world>/.edits/proposals.json``. The graph indexer only scans
``lore/``, ``personajes/`` and ``referencias/``, so this directory is never
mistaken for an entity.

Fail-open by design: a missing, corrupt or unreadable store means "no pending
proposals", never a crash.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)

STORE_DIR = ".edits"
STORE_NAME = "proposals.json"
SCHEMA_VERSION = 1

_MAX_CONTENT_BYTES = 2 * 1024 * 1024  # same bound as the edit-suggest endpoint

_LOCK = threading.Lock()

_FRONTMATTER_RE = re.compile(r"^---\r?\n([\s\S]*?)^---[ \t]*(?=\r?\n|$)", re.MULTILINE)


def split_frontmatter(raw: str) -> tuple[str, str]:
    """Split a ficha into its raw frontmatter block and body.

    Mirrors ``frontend/src/lib/frontmatter.ts``: the block includes both
    ``---`` delimiters and the newline after the closing one, so it can be
    re-joined byte-for-byte. Content without a leading block is all body.
    """
    match = _FRONTMATTER_RE.match(raw)
    if not match:
        return "", raw
    end = match.end()
    if raw[end:end + 2] == "\r\n":
        end += 2
    elif raw[end:end + 1] == "\n":
        end += 1
    return raw[:end], raw[end:]


def merge_preserving_frontmatter(current_content: str, proposed_content: str) -> str:
    """Keep the on-disk frontmatter and take only the proposed body.

    The assistant never owns ``id``, ``type``, ``schema_version``, ``status``,
    ``provenance`` or ``relaciones``. Whether the model sends a body-only
    payload or a full file, only its body is used; the current frontmatter is
    preserved byte-for-byte.
    """
    current_frontmatter, _ = split_frontmatter(current_content)
    _, proposed_body = split_frontmatter(proposed_content)
    return current_frontmatter + proposed_body


@dataclass(frozen=True)
class EditProposal:
    """One validated, diskless ficha-edit candidate awaiting the author."""

    proposal_id: str
    target: str              # "<section>/<path>", e.g. "personajes/gania.md"
    base_revision: str       # sha256 of the current full file; "" for a new file
    proposed_content: str    # the COMPLETE proposed Markdown (frontmatter included)
    proposed_digest: str     # sha256 of proposed_content
    rationale: str
    is_new_file: bool
    created_at_ms: int


def _path(world_dir: Path) -> Path:
    return Path(world_dir) / STORE_DIR / STORE_NAME


def _as_proposal(entry: dict) -> EditProposal | None:
    proposal_id = entry.get("proposal_id")
    target = entry.get("target")
    proposed_content = entry.get("proposed_content")
    proposed_digest = entry.get("proposed_digest")
    if not all(isinstance(v, str) and v for v in (proposal_id, target, proposed_content, proposed_digest)):
        return None
    base_revision = entry.get("base_revision")
    is_new_file = entry.get("is_new_file")
    created_at_ms = entry.get("created_at_ms")
    return EditProposal(
        proposal_id=proposal_id,
        target=target,
        base_revision=str(base_revision or ""),
        proposed_content=proposed_content,
        proposed_digest=proposed_digest,
        rationale=str(entry.get("rationale") or ""),
        is_new_file=bool(is_new_file),
        created_at_ms=int(created_at_ms) if isinstance(created_at_ms, (int, float)) else 0,
    )


def load_proposals(world_dir: Path) -> list[EditProposal]:
    """All pending proposals, newest first, deduped by target (newest wins)."""
    path = _path(world_dir)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        logger.warning("edits: cannot read proposals at %s: %s", path, exc)
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("edits: corrupt proposals at %s; ignoring", path)
        return []
    entries = data.get("proposals") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    by_target: dict[str, EditProposal] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        proposal = _as_proposal(entry)
        if proposal is None:
            continue
        current = by_target.get(proposal.target)
        if current is None or proposal.created_at_ms >= current.created_at_ms:
            by_target[proposal.target] = proposal
    return sorted(by_target.values(), key=lambda p: p.created_at_ms, reverse=True)


def add_proposal(world_dir: Path, proposal: EditProposal) -> EditProposal:
    """Store a proposal, replacing any older one for the same target."""
    with _LOCK:
        existing = [p for p in load_proposals(world_dir) if p.target != proposal.target]
        _write(world_dir, [*existing, proposal])
    return proposal


def remove_proposal(world_dir: Path, proposal_id_value: str) -> EditProposal | None:
    """Drop a proposal by id; returns it when it existed. Never raises."""
    with _LOCK:
        existing = load_proposals(world_dir)
        removed = next((p for p in existing if p.proposal_id == proposal_id_value), None)
        if removed is None:
            return None
        _write(world_dir, [p for p in existing if p.proposal_id != proposal_id_value])
        return removed


def make_proposal(
    target: str,
    base_revision: str,
    proposed_content: str,
    rationale: str,
    is_new_file: bool,
    *,
    now_ms: int | None = None,
) -> EditProposal:
    """Build a proposal whose digests the server computes (never the caller)."""
    if not proposed_content.strip():
        raise ValueError("proposed content is empty")
    if len(proposed_content.encode("utf-8")) > _MAX_CONTENT_BYTES:
        raise ValueError("proposed content is too large")
    return EditProposal(
        proposal_id=f"edit-{uuid.uuid4().hex}",
        target=target,
        base_revision=base_revision,
        proposed_content=proposed_content,
        proposed_digest=hashlib.sha256(proposed_content.encode("utf-8")).hexdigest(),
        rationale=(rationale or "").strip() or "Proposed edit.",
        is_new_file=is_new_file,
        created_at_ms=int(now_ms if now_ms is not None else time.time() * 1000),
    )


def _write(world_dir: Path, proposals: Iterable[EditProposal]) -> None:
    path = _path(world_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": SCHEMA_VERSION,
        "proposals": [
            asdict(proposal)
            for proposal in sorted(proposals, key=lambda p: p.created_at_ms)
        ],
    }
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
