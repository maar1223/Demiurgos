"""Structural proposals (create folders / move files) proposed by the assistant.

A proposal is never a write: the MCP tool ``propose_structure_change`` records
a validated, server-digested pending plan here. The author reviews a structural
preview and, on accept, the API revalidates everything under a world-scoped
cross-process lock and applies the plan atomically (journal + rollback), with a
single-use confirmation token bound to the stored proposal. Undo stores the
inverse and verifies that the world still matches the recorded post-state.

Store: ``<world>/.structure/proposals.json`` (pending) and
``<world>/.structure/applied.json`` (bounded history for undo).
The hidden ``.structure`` directory is never scanned by the graph indexer.

Fail-open reads: a missing, corrupt or unreadable store means "no proposals".
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator

from order_manifest import read_order, write_order

logger = logging.getLogger(__name__)

ALLOWED_SECTIONS: tuple[str, ...] = ("lore", "personajes", "referencias")
STORE_DIR = ".structure"
PROPOSALS_NAME = "proposals.json"
APPLIED_NAME = "applied.json"
JOURNAL_DIR = "journals"
SCHEMA_VERSION = 1

MAX_OPERATIONS = 100
MAX_AFFECTED_FILES = 200
MAX_PATH_LEN = 240
MAX_COMPONENT_LEN = 100
MAX_DEPTH = 8
MAX_PENDING = 20
MAX_APPLIED = 10
MAX_RATIONALE_LEN = 500
LOCK_TIMEOUT_SECONDS = 10.0

_RESERVED_WINDOWS_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_WINDOWS_FORBIDDEN = set('<>:"|?*')
_RESERVED_WORLDS = frozenset({"Ideas", "trash"})

_LOCAL_LOCK = threading.RLock()


class StructureError(Exception):
    """Base error for structural proposals and apply."""


class InvalidStructure(StructureError):
    """The plan or an input violates the structural rules."""


class StaleStructure(StructureError):
    """The world changed after the proposal was created."""


class StructureNotFound(StructureError):
    """The proposal or applied record does not exist."""


@dataclass(frozen=True)
class Operation:
    kind: str  # "create_folder" | "move"
    path: str = ""
    source: str = ""
    target: str = ""

    def to_dict(self) -> dict[str, str]:
        if self.kind == "create_folder":
            return {"kind": "create_folder", "path": self.path}
        return {"kind": "move", "from": self.source, "to": self.target}

    @classmethod
    def from_dict(cls, raw: object) -> "Operation | None":
        if not isinstance(raw, dict):
            return None
        kind = raw.get("kind")
        if kind == "create_folder":
            path = raw.get("path")
            if isinstance(path, str) and path:
                return cls(kind="create_folder", path=path)
            return None
        if kind == "move":
            source, target = raw.get("from"), raw.get("to")
            if isinstance(source, str) and isinstance(target, str) and source and target:
                return cls(kind="move", source=source, target=target)
            return None
        return None


@dataclass(frozen=True)
class StructureProposal:
    proposal_id: str
    world: str
    operations: list[Operation]
    rationale: str
    created_at_ms: int
    base_digest: str
    digest: str
    affected_files: int


# ---------------------------------------------------------------------------
# Canonical path grammar + world resolution (shared by MCP and API)
# ---------------------------------------------------------------------------


def _case_key(part: str) -> str:
    return unicodedata.normalize("NFC", part).casefold()


def _validate_component(part: str) -> None:
    if not part or part != part.strip() or part.endswith("."):
        raise InvalidStructure(f"invalid path component: {part!r}")
    if len(part) > MAX_COMPONENT_LEN:
        raise InvalidStructure(f"path component too long: {part[:20]}…")
    if part.startswith((".", "_")):
        raise InvalidStructure(f"hidden or internal name not allowed: {part!r}")
    if any(ord(ch) < 32 or ch in _WINDOWS_FORBIDDEN for ch in part):
        raise InvalidStructure(f"invalid characters in path component: {part!r}")
    if part.split(".")[0].upper() in _RESERVED_WINDOWS_NAMES:
        raise InvalidStructure(f"reserved name not allowed: {part!r}")


def validate_path(raw: object) -> str:
    """Validate and return a canonical world-relative path (POSIX)."""
    if not isinstance(raw, str) or not raw or raw != raw.strip():
        raise InvalidStructure("path must be a non-empty string without outer spaces")
    if "\\" in raw or "\x00" in raw:
        raise InvalidStructure("backslashes and NUL are not allowed")
    if raw.startswith("/") or raw.startswith("~"):
        raise InvalidStructure("absolute paths are not allowed")
    if unicodedata.normalize("NFC", raw) != raw:
        raise InvalidStructure("path must be NFC-normalized")
    if len(raw) > MAX_PATH_LEN:
        raise InvalidStructure("path too long")
    parts = raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise InvalidStructure("invalid path segment")
    if parts[0] not in ALLOWED_SECTIONS:
        raise InvalidStructure(f"section not allowed: {parts[0]!r}")
    if len(parts) < 2:
        raise InvalidStructure("section roots cannot be created or moved")
    if len(parts) - 1 > MAX_DEPTH:
        raise InvalidStructure("path is too deep")
    for part in parts[1:]:
        _validate_component(part)
    return raw


def resolve_world_dir(mundos_path: Path | str, world: object) -> Path:
    """Resolve *world* to a direct, visible child directory of ``mundos/``."""
    if not isinstance(world, str) or not world or world != world.strip():
        raise InvalidStructure("world name is required")
    if "/" in world or "\\" in world or Path(world).name != world:
        raise InvalidStructure("invalid world name")
    if world.startswith((".", "_")) or world in _RESERVED_WORLDS:
        raise InvalidStructure("world is hidden or reserved")
    root = Path(mundos_path).resolve()
    candidate = root / world
    if candidate.is_symlink():
        raise InvalidStructure("world cannot be a symlink")
    resolved = candidate.resolve()
    if resolved.parent != root or not resolved.is_dir():
        raise InvalidStructure(f"unknown world: {world!r}")
    return resolved


def _assert_safe_existing_prefix(root: Path, rel_path: str) -> None:
    """Reject a symlink in any existing component of *rel_path*."""
    parts = rel_path.split("/")
    current = root
    for part in parts:
        current = current / part
        if not os.path.lexists(current):
            return
        if current.is_symlink():
            raise InvalidStructure(f"symlinks are not allowed: {rel_path}")
        if current != root / rel_path and not current.is_dir():
            raise InvalidStructure(f"not a directory on path: {rel_path}")


def _tree_digest(full: Path) -> str:
    """Digest of a directory subtree (relative paths + file content hashes)."""
    entries: list[str] = []
    root_parts = len(full.parts)
    for dirpath, dirnames, filenames in os.walk(full, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file():
                raise InvalidStructure("special files are not allowed")
            rel = "/".join(path.parts[root_parts:])
            entries.append(f"{rel}\0{hashlib.sha256(path.read_bytes()).hexdigest()}")
    payload = "\n".join(entries).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _validate_dir_subtree(full: Path) -> int:
    """Validate a moved directory: only regular ``.md`` files; returns count."""
    count = 0
    root_parts = len(full.parts)
    for dirpath, dirnames, filenames in os.walk(full, followlinks=False):
        for name in sorted(dirnames):
            path = Path(dirpath) / name
            if path.is_symlink():
                raise InvalidStructure("symlinks are not allowed in moved folders")
            _validate_component(name)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file():
                raise InvalidStructure("special files are not allowed in moved folders")
            _validate_component(name)
            if path.suffix != ".md":
                raise InvalidStructure("only .md files can be moved")
            count += 1
        # Defensive: os.walk with followlinks=False never descends into a link.
        _ = root_parts
    return count


def _section_of(path: str) -> str:
    return path.split("/", 1)[0]


def _parent_of(path: str) -> str:
    return path.rsplit("/", 1)[0]


def _basename(path: str) -> str:
    return path.rsplit("/", 1)[1]


def validate_operations(world_dir: Path, operations: list[Operation]) -> int:
    """Validate a complete plan against the current disk; return affected files."""
    root = Path(world_dir).resolve()
    if not operations:
        raise InvalidStructure("a proposal needs at least one operation")
    if len(operations) > MAX_OPERATIONS:
        raise InvalidStructure("too many operations in one proposal")

    creates: list[str] = []
    moves: list[Operation] = []
    for op in operations:
        if op.kind == "create_folder":
            creates.append(validate_path(op.path))
        elif op.kind == "move":
            source = validate_path(op.source)
            target = validate_path(op.target)
            if _section_of(source) != _section_of(target):
                raise InvalidStructure("moves must stay inside one section")
            if source == target:
                raise InvalidStructure("source and destination are identical")
            moves.append(Operation(kind="move", source=source, target=target))
        else:
            raise InvalidStructure(f"unknown operation: {op.kind!r}")

    if len(set(creates)) != len(creates):
        raise InvalidStructure("duplicate folder creation")
    create_set = set(creates)

    sources = [m.source for m in moves]
    targets = [m.target for m in moves]
    if len(set(sources)) != len(sources):
        raise InvalidStructure("duplicate move source")
    for m in moves:
        for other in sources:
            if other != m.source and (
                other.startswith(m.source + "/") or m.source.startswith(other + "/")
            ):
                raise InvalidStructure("overlapping move sources")
            if m.target == other or m.target.startswith(other + "/"):
                raise InvalidStructure("destination cannot be inside a moved source")
        for other in targets:
            if other != m.target and (
                other.startswith(m.target + "/") or m.target.startswith(other + "/")
            ):
                raise InvalidStructure("overlapping move destinations")
        for other in moves:
            if other is not m and (
                m.source == other.target or m.source.startswith(other.target + "/")
            ):
                raise InvalidStructure("move chain is not allowed")
        for created in creates:
            if created == m.source or created.startswith(m.source + "/"):
                raise InvalidStructure("cannot create a folder inside a moved source")

    # Planned destinations per parent (case-insensitive uniqueness).
    planned_keys: dict[str, set[str]] = {}
    for created in creates:
        key = _case_key(_basename(created))
        planned_keys.setdefault(_parent_of(created), set()).add(key)
    for m in moves:
        key = _case_key(_basename(m.target))
        planned_keys.setdefault(_parent_of(m.target), set()).add(key)
        # A name can only appear once per parent; duplicates were added above,
        # so count planned ops below to catch exact/case duplicates.
    planned_flat: list[tuple[str, str]] = [
        (_parent_of(c), _case_key(_basename(c))) for c in creates
    ] + [(_parent_of(m.target), _case_key(_basename(m.target))) for m in moves]
    if len(set((p, k) for p, k in planned_flat)) != len(planned_flat):
        raise InvalidStructure("two operations target the same name")

    def parent_ready(parent_rel: str) -> Path:
        if parent_rel in create_set:
            return root / parent_rel
        _assert_safe_existing_prefix(root, parent_rel)
        parent_full = root / parent_rel
        if not parent_full.is_dir():
            raise InvalidStructure(f"destination folder does not exist: {parent_rel}")
        return parent_full

    total_files = 0

    # Validate creates (parents exist or are created in the same plan).
    for created in sorted(creates, key=lambda p: p.count("/")):
        parent_ready(_parent_of(created))
        full = root / created
        if os.path.lexists(full):
            raise InvalidStructure(f"folder already exists: {created}")
        parent_full = root / _parent_of(created)
        if parent_full.is_dir():
            existing = {_case_key(name) for name in os.listdir(parent_full)}
            if _case_key(_basename(created)) in existing:
                raise InvalidStructure(f"name collision (case-insensitive): {created}")

    # Validate moves against disk.
    for m in moves:
        _assert_safe_existing_prefix(root, m.source)
        src = root / m.source
        if not os.path.lexists(src):
            raise InvalidStructure(f"source does not exist: {m.source}")
        if src.is_symlink():
            raise InvalidStructure("symlinks cannot be moved")
        if src.is_file():
            if src.suffix != ".md":
                raise InvalidStructure("only .md files can be moved")
            if not m.target.endswith(".md"):
                raise InvalidStructure("file moves must keep the .md extension")
            total_files += 1
        elif src.is_dir():
            total_files += _validate_dir_subtree(src)
        else:
            raise InvalidStructure("source is not a regular file or folder")

        parent_ready(_parent_of(m.target))
        dst = root / m.target
        if os.path.lexists(dst):
            raise InvalidStructure(f"destination already exists: {m.target}")
        parent_full = root / _parent_of(m.target)
        if parent_full.is_dir():
            existing = {_case_key(name) for name in os.listdir(parent_full)}
            if _case_key(_basename(m.target)) in existing:
                raise InvalidStructure(
                    f"name collision (case-insensitive): {m.target}"
                )

    if total_files > MAX_AFFECTED_FILES:
        raise InvalidStructure("too many files affected by one proposal")
    return total_files


# ---------------------------------------------------------------------------
# Snapshots / digests
# ---------------------------------------------------------------------------


def _digest_entries(entries: list[dict[str, Any]]) -> str:
    payload = json.dumps(
        entries, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _snapshot_pre(world_dir: Path, operations: Iterable[Operation]) -> list[dict[str, Any]]:
    root = Path(world_dir).resolve()
    entries: list[dict[str, Any]] = []
    for op in sorted(operations, key=lambda o: json.dumps(o.to_dict(), sort_keys=True)):
        if op.kind == "create_folder":
            entries.append(
                {
                    "kind": "create_folder",
                    "path": op.path,
                    "exists": os.path.lexists(root / op.path),
                }
            )
        else:
            src = root / op.source
            dst = root / op.target
            if src.is_file() and not src.is_symlink():
                source_type, source_digest = "file", hashlib.sha256(src.read_bytes()).hexdigest()
            elif src.is_dir() and not src.is_symlink():
                source_type, source_digest = "dir", _tree_digest(src)
            else:
                source_type, source_digest = None, ""
            entries.append(
                {
                    "kind": "move",
                    "from": op.source,
                    "to": op.target,
                    "source_type": source_type,
                    "source_digest": source_digest,
                    "destination_exists": os.path.lexists(dst),
                }
            )
    return entries


def _snapshot_post(world_dir: Path, operations: Iterable[Operation]) -> list[dict[str, Any]]:
    root = Path(world_dir).resolve()
    entries: list[dict[str, Any]] = []
    for op in sorted(operations, key=lambda o: json.dumps(o.to_dict(), sort_keys=True)):
        if op.kind == "create_folder":
            full = root / op.path
            is_dir = full.is_dir() and not full.is_symlink()
            entries.append(
                {
                    "kind": "create_folder",
                    "path": op.path,
                    "is_dir": is_dir,
                    "entries": sorted(p.name for p in full.iterdir()) if is_dir else [],
                }
            )
        else:
            src = root / op.source
            dst = root / op.target
            if dst.is_file() and not dst.is_symlink():
                target_type, target_digest = "file", hashlib.sha256(dst.read_bytes()).hexdigest()
            elif dst.is_dir() and not dst.is_symlink():
                target_type, target_digest = "dir", _tree_digest(dst)
            else:
                target_type, target_digest = None, ""
            entries.append(
                {
                    "kind": "move",
                    "from": op.source,
                    "to": op.target,
                    "source_exists": os.path.lexists(src),
                    "target_type": target_type,
                    "target_digest": target_digest,
                }
            )
    return entries


# ---------------------------------------------------------------------------
# Store + cross-process world lock
# ---------------------------------------------------------------------------


def _store_dir(world_dir: Path) -> Path:
    return Path(world_dir) / STORE_DIR


def _proposals_path(world_dir: Path) -> Path:
    return _store_dir(world_dir) / PROPOSALS_NAME


def _applied_path(world_dir: Path) -> Path:
    return _store_dir(world_dir) / APPLIED_NAME


def _journals_dir(world_dir: Path) -> Path:
    return _store_dir(world_dir) / JOURNAL_DIR


def _atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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


def _try_lock(fh: Any) -> None:
    try:
        import fcntl
    except ImportError:
        fcntl = None  # type: ignore[assignment]
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return
    try:
        import msvcrt
    except ImportError:
        return
    if fh.tell() == 0:
        fh.write(b"\0")
        fh.flush()
    fh.seek(0)
    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)


def _unlock(fh: Any) -> None:
    try:
        import fcntl
    except ImportError:
        fcntl = None  # type: ignore[assignment]
    if fcntl is not None:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        return
    try:
        import msvcrt
    except ImportError:
        return
    try:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


@contextlib.contextmanager
def _locked(world_dir: Path) -> Iterator[None]:
    """Serialize structural mutations for one world across processes."""
    lock_path = _store_dir(world_dir) / ".lock"
    with _LOCAL_LOCK:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lock_path, "a+b")
        acquired = False
        try:
            deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
            while True:
                try:
                    _try_lock(fh)
                    acquired = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise StructureError("world is busy; try again")
                    time.sleep(0.05)
            yield
        finally:
            if acquired:
                _unlock(fh)
            fh.close()


def _read_proposals(world_dir: Path) -> list[StructureProposal]:
    path = _proposals_path(world_dir)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        logger.warning("structure: cannot read proposals at %s: %s", path, exc)
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("structure: corrupt proposals at %s; ignoring", path)
        return []
    entries = data.get("proposals") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    proposals: list[StructureProposal] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        proposal_id = entry.get("proposal_id")
        world = entry.get("world")
        rationale = entry.get("rationale")
        raw_ops = entry.get("operations")
        if not all(isinstance(v, str) and v for v in (proposal_id, world, rationale)):
            continue
        if not isinstance(raw_ops, list):
            continue
        ops = [Operation.from_dict(item) for item in raw_ops]
        if any(op is None for op in ops):
            continue
        digest = entry.get("digest")
        base_digest = entry.get("base_digest")
        if not all(isinstance(v, str) and v for v in (digest, base_digest)):
            continue
        affected = entry.get("affected_files")
        created_at = entry.get("created_at_ms")
        proposals.append(
            StructureProposal(
                proposal_id=proposal_id,
                world=world,
                operations=[op for op in ops if op is not None],
                rationale=rationale,
                created_at_ms=int(created_at) if isinstance(created_at, (int, float)) else 0,
                base_digest=base_digest,
                digest=digest,
                affected_files=int(affected) if isinstance(affected, (int, float)) else 0,
            )
        )
    return sorted(proposals, key=lambda p: p.created_at_ms, reverse=True)


def _write_proposals(world_dir: Path, proposals: Iterable[StructureProposal]) -> None:
    payload = {
        "version": SCHEMA_VERSION,
        "proposals": [
            {
                "proposal_id": p.proposal_id,
                "world": p.world,
                "operations": [op.to_dict() for op in p.operations],
                "rationale": p.rationale,
                "created_at_ms": p.created_at_ms,
                "base_digest": p.base_digest,
                "digest": p.digest,
                "affected_files": p.affected_files,
            }
            for p in sorted(proposals, key=lambda p: p.created_at_ms)
        ],
    }
    _atomic_write_json(_proposals_path(world_dir), payload)


def _read_applied(world_dir: Path) -> list[dict[str, Any]]:
    path = _applied_path(world_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, TypeError, ValueError):
        return []
    records = data.get("records") if isinstance(data, dict) else None
    if not isinstance(records, list):
        return []
    return [rec for rec in records if isinstance(rec, dict)]


def _write_applied(world_dir: Path, records: list[dict[str, Any]]) -> None:
    ordered = sorted(
        records, key=lambda r: int(r.get("applied_at_ms") or 0)
    )[-MAX_APPLIED:]
    _atomic_write_json(
        _applied_path(world_dir), {"version": SCHEMA_VERSION, "records": ordered}
    )


# Public store API (fail-open reads; mutations under the world lock).


def load_proposals(world_dir: Path) -> list[StructureProposal]:
    """All pending structural proposals, newest first (never raises)."""
    return _read_proposals(Path(world_dir))


def load_applied(world_dir: Path) -> list[dict[str, Any]]:
    """Applied structural records, newest first (never raises)."""
    return sorted(
        _read_applied(Path(world_dir)),
        key=lambda r: int(r.get("applied_at_ms") or 0),
        reverse=True,
    )


def get_proposal(world_dir: Path, proposal_id: str) -> StructureProposal | None:
    return next(
        (p for p in _read_proposals(Path(world_dir)) if p.proposal_id == proposal_id),
        None,
    )


def remove_proposal(world_dir: Path, proposal_id: str) -> StructureProposal | None:
    root = Path(world_dir).resolve()
    with _locked(root):
        proposals = _read_proposals(root)
        removed = next((p for p in proposals if p.proposal_id == proposal_id), None)
        if removed is None:
            return None
        _write_proposals(root, [p for p in proposals if p.proposal_id != proposal_id])
        return removed


# ---------------------------------------------------------------------------
# Propose / confirm / apply / undo
# ---------------------------------------------------------------------------


def proposal_digest(world: str, operations: list[Operation], base_digest: str) -> str:
    payload = json.dumps(
        {
            "world": world,
            "operations": [op.to_dict() for op in operations],
            "base_digest": base_digest,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _parse_plan(moves: object, create_folders: object) -> list[Operation]:
    if moves is None:
        moves = []
    if create_folders is None:
        create_folders = []
    if not isinstance(moves, list) or not isinstance(create_folders, list):
        raise InvalidStructure("moves and create_folders must be lists")
    operations: list[Operation] = []
    for item in create_folders:
        operations.append(Operation(kind="create_folder", path=validate_path(item)))
    for item in moves:
        if not isinstance(item, dict):
            raise InvalidStructure("each move must be an object with 'from' and 'to'")
        source = validate_path(item.get("from"))
        target = validate_path(item.get("to"))
        operations.append(Operation(kind="move", source=source, target=target))
    return operations


def propose(
    world_dir: Path,
    world: str,
    moves: object = None,
    create_folders: object = None,
    rationale: str = "",
    *,
    now_ms: int | None = None,
) -> StructureProposal:
    """Validate a plan and store it as a pending proposal (never writes world)."""
    root = Path(world_dir).resolve()
    operations = _parse_plan(moves, create_folders)
    if not isinstance(rationale, str):
        rationale = ""
    rationale = rationale.strip() or "Proposed organization."
    if len(rationale) > MAX_RATIONALE_LEN:
        raise InvalidStructure("rationale is too long")

    with _locked(root):
        affected = validate_operations(root, operations)
        base_digest = _digest_entries(_snapshot_pre(root, operations))
        digest = proposal_digest(world, operations, base_digest)
        proposal = StructureProposal(
            proposal_id=f"org-{uuid.uuid4().hex}",
            world=world,
            operations=operations,
            rationale=rationale,
            created_at_ms=int(now_ms if now_ms is not None else time.time() * 1000),
            base_digest=base_digest,
            digest=digest,
            affected_files=affected,
        )
        existing = _read_proposals(root)
        if len(existing) >= MAX_PENDING:
            raise InvalidStructure(
                "too many pending proposals; review or dismiss one first"
            )
        _write_proposals(root, [*existing, proposal])
        return proposal


def confirm_proposal(world_dir: Path, proposal_id: str) -> StructureProposal:
    """Revalidate the stored proposal against the current world (no mutation)."""
    root = Path(world_dir).resolve()
    with _locked(root):
        proposal = next(
            (p for p in _read_proposals(root) if p.proposal_id == proposal_id), None
        )
        if proposal is None:
            raise StructureNotFound("proposal not found")
        try:
            validate_operations(root, proposal.operations)
        except InvalidStructure as exc:
            raise StaleStructure(f"the world changed: {exc}") from exc
        current = _digest_entries(_snapshot_pre(root, proposal.operations))
        if current != proposal.base_digest:
            raise StaleStructure("the world changed since this proposal was created")
        return proposal


def _rewrite_order_manifests(world_dir: Path, operations: list[Operation]) -> None:
    root = Path(world_dir).resolve()
    by_section: dict[str, list[tuple[str, str]]] = {}
    for op in operations:
        if op.kind != "move":
            continue
        section = _section_of(op.source)
        old_rel = op.source.split("/", 1)[1]
        new_rel = op.target.split("/", 1)[1]
        by_section.setdefault(section, []).append((old_rel, new_rel))
    for section, pairs in by_section.items():
        section_dir = root / section
        existing = read_order(section_dir)
        if not existing:
            continue
        rewritten: list[str] = []
        changed = False
        for entry in existing:
            new_entry = entry
            for old_rel, new_rel in pairs:
                if entry == old_rel:
                    new_entry = new_rel
                    break
                if entry.startswith(old_rel + "/"):
                    new_entry = new_rel + entry[len(old_rel):]
                    break
            if new_entry != entry:
                changed = True
            rewritten.append(new_entry)
        if changed:
            write_order(section_dir, rewritten)


def _step_journal(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write_json(path, payload)


def apply_proposal(world_dir: Path, proposal_id: str) -> dict[str, Any]:
    """Revalidate and apply a pending proposal atomically. Returns the result."""
    root = Path(world_dir).resolve()
    with _locked(root):
        proposals = _read_proposals(root)
        proposal = next((p for p in proposals if p.proposal_id == proposal_id), None)
        if proposal is None:
            raise StructureNotFound("proposal not found")
        try:
            validate_operations(root, proposal.operations)
        except InvalidStructure as exc:
            raise StaleStructure(f"the world changed: {exc}") from exc
        if (
            _digest_entries(_snapshot_pre(root, proposal.operations))
            != proposal.base_digest
        ):
            raise StaleStructure("the world changed since this proposal was created")

        creates = sorted(
            (op for op in proposal.operations if op.kind == "create_folder"),
            key=lambda o: o.path.count("/"),
        )
        moves = [op for op in proposal.operations if op.kind == "move"]
        sections = sorted(
            {_section_of(op.path if op.kind == "create_folder" else op.source) for op in proposal.operations}
        )
        saved_orders = {
            s: ((root / s / "_order.json").is_file(), read_order(root / s))
            for s in sections
        }

        journal_path = _journals_dir(root) / f"{proposal.proposal_id}.json"
        journal: dict[str, Any] = {
            "proposal_id": proposal.proposal_id,
            "world": proposal.world,
            "operations": [op.to_dict() for op in proposal.operations],
            "state": "applying",
            "steps": [],
        }
        _step_journal(journal_path, journal)

        created: list[str] = []
        moved: list[tuple[str, str]] = []
        try:
            for op in creates:
                full = root / op.path
                os.mkdir(full)
                created.append(op.path)
                journal["steps"].append({"kind": "create_folder", "path": op.path})
                _step_journal(journal_path, journal)
            for op in moves:
                src, dst = root / op.source, root / op.target
                os.rename(src, dst)
                moved.append((op.source, op.target))
                journal["steps"].append(
                    {"kind": "move", "from": op.source, "to": op.target}
                )
                _step_journal(journal_path, journal)
            _rewrite_order_manifests(root, proposal.operations)
        except Exception as exc:
            rollback_errors: list[str] = []
            for src_rel, dst_rel in reversed(moved):
                try:
                    os.rename(root / dst_rel, root / src_rel)
                except OSError as rb_exc:
                    rollback_errors.append(f"move {dst_rel}->{src_rel}: {rb_exc}")
            for rel in reversed(created):
                try:
                    (root / rel).rmdir()
                except OSError as rb_exc:
                    rollback_errors.append(f"rmdir {rel}: {rb_exc}")
            for section, (had_order, entries) in saved_orders.items():
                if not had_order:
                    continue
                try:
                    write_order(root / section, entries)
                except OSError as rb_exc:
                    rollback_errors.append(f"order {section}: {rb_exc}")
            if rollback_errors:
                journal["state"] = "rollback_failed"
                journal["rollback_errors"] = rollback_errors
                _step_journal(journal_path, journal)
                raise StructureError(
                    "apply failed and rollback is incomplete; inspect the journal "
                    f"at {journal_path}"
                ) from exc
            journal_path.unlink(missing_ok=True)
            raise StructureError(f"apply failed and was rolled back: {exc}") from exc

        post_digest = _digest_entries(_snapshot_post(root, proposal.operations))
        applied_id = f"applied-{uuid.uuid4().hex}"
        record = {
            "applied_id": applied_id,
            "proposal_id": proposal.proposal_id,
            "world": proposal.world,
            "operations": [op.to_dict() for op in proposal.operations],
            "rationale": proposal.rationale,
            "applied_at_ms": int(time.time() * 1000),
            "post_digest": post_digest,
            "undone_at_ms": None,
        }
        records = _read_applied(root)
        records.append(record)
        _write_applied(root, records)
        _write_proposals(root, [p for p in proposals if p.proposal_id != proposal_id])
        journal_path.unlink(missing_ok=True)
        return {
            "success": True,
            "applied_id": applied_id,
            "proposal_id": proposal.proposal_id,
            "operations": [op.to_dict() for op in proposal.operations],
            "affected_files": proposal.affected_files,
            "undo_available": True,
        }


def get_applied(world_dir: Path, applied_id: str) -> dict[str, Any] | None:
    return next(
        (
            r
            for r in _read_applied(Path(world_dir))
            if r.get("applied_id") == applied_id
        ),
        None,
    )


def _validated_undo_locked(
    root: Path, records: list[dict[str, Any]], record: dict[str, Any]
) -> list[Operation]:
    if record.get("undone_at_ms"):
        raise InvalidStructure("this change was already undone")
    raw_ops = record.get("operations")
    if not isinstance(raw_ops, list):
        raise InvalidStructure("corrupt applied record")
    ops = [Operation.from_dict(item) for item in raw_ops]
    if any(op is None for op in ops):
        raise InvalidStructure("corrupt applied record")
    operations = [op for op in ops if op is not None]
    if _digest_entries(_snapshot_post(root, operations)) != record.get("post_digest"):
        raise StaleStructure("the world changed since this change was applied")
    return operations


def validate_undo(world_dir: Path, applied_id: str) -> dict[str, Any]:
    """Check that an applied change can still be undone (no mutation)."""
    root = Path(world_dir).resolve()
    with _locked(root):
        records = _read_applied(root)
        record = next((r for r in records if r.get("applied_id") == applied_id), None)
        if record is None:
            raise StructureNotFound("applied change not found")
        _validated_undo_locked(root, records, record)
        return record


def undo_applied(world_dir: Path, applied_id: str) -> dict[str, Any]:
    """Reverse an applied structural change if the world still matches it."""
    root = Path(world_dir).resolve()
    with _locked(root):
        records = _read_applied(root)
        record = next((r for r in records if r.get("applied_id") == applied_id), None)
        if record is None:
            raise StructureNotFound("applied change not found")
        operations = _validated_undo_locked(root, records, record)
        creates = [op.path for op in operations if op.kind == "create_folder"]
        moves = [op for op in operations if op.kind == "move"]
        journal_path = _journals_dir(root) / f"undo-{applied_id}.json"
        journal: dict[str, Any] = {
            "applied_id": applied_id,
            "state": "undoing",
            "steps": [],
        }
        _step_journal(journal_path, journal)

        undone_moves: list[tuple[str, str]] = []
        removed_dirs: list[str] = []
        try:
            for op in reversed(moves):
                src, dst = root / op.source, root / op.target
                os.rename(dst, src)
                undone_moves.append((op.source, op.target))
                journal["steps"].append(
                    {"kind": "move", "from": op.target, "to": op.source}
                )
                _step_journal(journal_path, journal)
            for rel in sorted(creates, key=lambda p: p.count("/"), reverse=True):
                os.rmdir(root / rel)
                removed_dirs.append(rel)
                journal["steps"].append({"kind": "rmdir", "path": rel})
                _step_journal(journal_path, journal)
            inverse_moves = [
                Operation(kind="move", source=op.target, target=op.source)
                for op in moves
            ]
            _rewrite_order_manifests(root, inverse_moves)
        except Exception as exc:
            rollback_errors: list[str] = []
            for rel in reversed(removed_dirs):
                try:
                    os.mkdir(root / rel)
                except OSError as rb_exc:
                    rollback_errors.append(f"mkdir {rel}: {rb_exc}")
            for src_rel, dst_rel in reversed(undone_moves):
                try:
                    os.rename(root / src_rel, root / dst_rel)
                except OSError as rb_exc:
                    rollback_errors.append(f"move {src_rel}->{dst_rel}: {rb_exc}")
            if rollback_errors:
                journal["state"] = "undo_rollback_failed"
                journal["rollback_errors"] = rollback_errors
                _step_journal(journal_path, journal)
                raise StructureError(
                    "undo failed and rollback is incomplete; inspect the journal "
                    f"at {journal_path}"
                ) from exc
            journal_path.unlink(missing_ok=True)
            raise StructureError(f"undo failed and was rolled back: {exc}") from exc

        record["undone_at_ms"] = int(time.time() * 1000)
        _write_applied(root, records)
        journal_path.unlink(missing_ok=True)
        return {"success": True, "applied_id": applied_id}
