"""
Entity Graph Index â€” in-memory OKF entity graph with search and file-watch.

Tasks 2.3â€“2.13: EntityGraphIndex class scanning mundos/{mundo}/ for OKF
files, building an entity cache, and exposing search / entity / links queries.

Thread-safe via RLock. Deterministic â€” regex + logic only, no AI.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

# Eager import: rank_bm25 pulls in numpy, whose Windows DLL load can stall
# ~120s when executed lazily inside the MCP event loop (first tool call).
# Loading it at module import time (startup, before the loop/stdio reader
# exist) makes first-call latency ~0s. See mcp-tool-call-hang investigation.
from rank_bm25 import BM25Okapi  # noqa: E402

from . import data_root
from .graph_models import EntityDetail, EntityHit
from .okf_contract import (
    default_canon_state,
    is_canonical_id,
    normalize_canon_state,
    normalize_type,
    shape_for_type,
    wikilink_target,
)
from .okf_contract import validate as okf_validate

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


#: Function words that must never gate the prompt's context injection on
#: their own: they are prefixes of unrelated entity names ("es" -> "Estados",
#: "del" -> "Dvin del Stal 1"), which is how junk fichas reached the prompt.
GATE_STOPWORDS = frozenset(
    """
    a al algo algun alguna algunas alguno algunos ante antes aqui asi cada como
    cómo con contra cual cuál cuales cuando cuándo de del desde donde dónde el él
    ella ellas ello ellos en entre era eran es esa esas ese eso esos esta está
    estaba estas este esto estos fue fueron ha has hasta hay la las le les lo los
    mas más me mi mis mucho muy nada ni no nos nosotros o os otra otras otro otros
    para pero poco por porque que qué quien quién quienes se sea ser si sí sin
    sobre son su sus tambien también tan tanto te tiene tienen todo todos tu tus
    un una unas uno unos y ya yo
    about after again all also am an and any are as at be been before being but by
    can could did do does doing for from had has have he her here his how i if in
    into is it its just me more my no not of on once only or other our out over
    should so some than that the their them then there these they this those to
    too under up very was we were what when where which who why will with would
    you your
    """.split()
)

GATE_MIN_TOKEN_LEN = 3


def gate_tokens(text: str) -> list[str]:
    """Content tokens used to decide whether a query *names* an entity.

    Only these may gate context injection; the full token list is still used
    for scoring, where idf already discounts common words.
    """
    return [
        token
        for token in _tokenize(text)
        if len(token) >= GATE_MIN_TOKEN_LEN and token not in GATE_STOPWORDS
    ]


def _tokenize(text: str) -> list[str]:
    """Lowercase word tokens with punctuation removed.

    Natural-language queries arrive with punctuation ("¿Quién es Ganic?").
    Splitting on whitespace alone turns the last word into ``ganic?``, which
    then matches neither the name prefix nor the BM25 corpus, so a perfect
    entity name silently stops retrieving anything. Query and corpus both go
    through this function so their vocabularies stay comparable.
    """
    return _TOKEN_RE.findall(text.lower())


# ---------------------------------------------------------------------------
# Constants (mirror migrate_okf.py exclusions)
# ---------------------------------------------------------------------------

_EXCLUDE_FILES: set[str] = {
    "_README.md",
    "CHANGELOG.md",
    "_Plantilla_Ficha.md",
    "00_Catalogo_Personajes.md",
}

_EXCLUDE_DIRS: set[str] = {
    "_context",
    "arquetipos",
    "ideas",
    "referencias",
    "wiki",
    ".history",
    ".tmp",
    ".papelera",
}

_SKIP_PREFIXES: tuple[str, ...] = ("_",)

_SCAN_SECTIONS: tuple[str, ...] = ("lore", "personajes", "referencias")

# Wikilink regex: [[Name]]
_RE_WIKILINK = re.compile(r"\[\[([^\]]+)\]\]")

# Frontmatter delimiter detection
_RE_FRONTMATTER_START = re.compile(r"^---\s*$")
_RE_HAS_TYPE = re.compile(r"^type:", re.MULTILINE)


# ---------------------------------------------------------------------------
# EntityGraphIndex
# ---------------------------------------------------------------------------


@dataclass
class GraphReconcileResult:
    """Outcome of a bulk graph reconciliation over a batch of written paths.

    ``processed`` counts paths that were read and parsed into a cache entity
    (or removed from cache because their content is no longer OKF). ``failed``
    lists the paths that could not be read (missing/unreadable). ``batches`` is
    the number of bounded update batches actually processed.
    """

    processed: int = 0
    failed: list[str] = field(default_factory=list)
    batches: int = 0


class EntityGraphIndex:
    """Thread-safe in-memory entity graph. Read-heavy, write on build/update.

    Usage::

        index = EntityGraphIndex()             # auto-detect mundos/ path
        index = EntityGraphIndex(mundos_path)  # explicit path

        n = index.build("vibrantes")           # returns entity count
        hits = index.search("Rhyz")            # â†’ list[EntityHit]
        detail = index.get_entity("personajes/Rhyz_El_Resonante.md")
        index.start_watch("vibrantes")         # live file watching
        index.stop_watch()                     # stop observing
    """

    def __init__(self, mundos_path: Path | None = None) -> None:
        if mundos_path is None:
            # Auto-detect through the data-root resolver (WU-2). The previous
            # ``Path(__file__).resolve().parents[5]`` literal pointed one level
            # ABOVE the repo, so the auto-detected corpus was always a missing
            # directory and the index silently came up empty.
            mundos_path = data_root.resolve_data_root() / "mundos"

        self._mundos_path: Path = mundos_path
        self._lock: threading.RLock = threading.RLock()
        self._cache: dict[str, Any] = {
            "entities": {},
            "dirty": False,
            "last_build": None,
        }
        self._observer: Any = None  # watchdog Observer, set by start_watch()
        self._watch_timestamps: dict[str, float] = {}  # debounce tracking
        self._active_mundo: str | None = None

    # -------------------------------------------------------------------
    # Internal helpers
    # -------------------------------------------------------------------

    @staticmethod
    def _parse_frontmatter(content: str) -> dict[str, Any]:
        """Extract YAML frontmatter block. Returns empty dict if none found.

        Task 2.4.
        """
        lines = content.split("\n")
        if not lines or not _RE_FRONTMATTER_START.match(lines[0]):
            return {}

        # Find closing `---`
        end_idx: int | None = None
        for i in range(1, len(lines)):
            if _RE_FRONTMATTER_START.match(lines[i]):
                end_idx = i
                break

        if end_idx is None:
            return {}

        yaml_block = "\n".join(lines[1:end_idx])
        try:
            parsed = yaml.safe_load(yaml_block)
            if isinstance(parsed, dict):
                return parsed
            return {}
        except yaml.YAMLError:
            return {}

    @staticmethod
    def _has_okf_frontmatter(content: str) -> bool:
        """Quick check: does content have YAML frontmatter with ``type`` field?"""
        if not content.startswith("---\n") and not content.startswith("---\r\n"):
            return False
        # Find closing ---
        end_match = re.search(r"\n---(\n|$)", content[4:])
        if end_match is None:
            return False
        end_pos = 4 + end_match.start()
        frontmatter = content[4:end_pos]
        return bool(_RE_HAS_TYPE.search(frontmatter))

    @staticmethod
    def _extract_wikilinks(body: str) -> list[str]:
        """Extract [[Name]] / [[target|label]] link targets from body text."""
        return [
            wikilink_target(m.group(1))
            for m in _RE_WIKILINK.finditer(body)
        ]

    def _should_skip(self, filepath: Path, section_path: Path) -> bool:
        """Check if a file should be excluded from indexing."""
        if filepath.name in _EXCLUDE_FILES:
            return True
        if filepath.name.startswith(_SKIP_PREFIXES):
            return True

        try:
            relative = filepath.relative_to(section_path)
        except ValueError:
            return True

        for part in relative.parts[:-1]:
            if part in _EXCLUDE_DIRS:
                return True
            if part.startswith(_SKIP_PREFIXES):
                return True
        return False

    def _entity_from_file(
        self, filepath: Path, content: str, rel_path: str
    ) -> dict[str, Any] | None:
        """Parse a single OKF .md file into an entity dict. Returns None if not OKF."""
        fm = self._parse_frontmatter(content)
        if not fm or "type" not in fm:
            return None
        # Non-entity documents (glossaries, indexes, working notes) opt out of
        # the graph explicitly. Without this, a meta document typed as
        # ``concepto`` becomes an unreachable orphan node.
        if fm.get("graph") is False:
            return None

        # Split body text (everything after frontmatter)
        body_start = content.find("---\n", 4)
        if body_start == -1:
            body_start = content.find("---\r\n", 4)
        if body_start == -1:
            body = content
        else:
            body = content[body_start + 4:]

        name = fm.get("title") or filepath.stem.replace("_", " ")
        # importador-auto-frontmatter (3.3): the OKF ``id`` is the canonical
        # importer identity (``::``-qualified). It is the precise relationship
        # key — consistent with ``okf_contract.is_canonical_id`` — so wikilinks
        # and bare ``relaciones`` entries anchored to it resolve exactly.
        raw_id = fm.get("id")
        canonical_id = (
            raw_id if isinstance(raw_id, str) and is_canonical_id(raw_id) else ""
        )
        forward_links = self._extract_wikilinks(body)
        # Also extract from relaciones frontmatter field
        relaciones_raw = fm.get("relaciones", [])
        if isinstance(relaciones_raw, list):
            for rel in relaciones_raw:
                if isinstance(rel, str):
                    m = _RE_WIKILINK.search(rel)
                    if m:
                        link = wikilink_target(m.group(1))
                        if link not in forward_links:
                            forward_links.append(link)
                    else:
                        # A bare canonical-id entry (importer-written OKF):
                        # the relationship identity is the ``id`` itself, not a
                        # display name — recognize and index it directly.
                        bare = rel.strip()
                        if is_canonical_id(bare) and bare not in forward_links:
                            forward_links.append(bare)

        # OKF v1 diagnostics: surface missing minimums on the entity without
        # ever changing what gets indexed (tolerant existing-world behavior).
        validation = okf_validate(content)
        okf_issues = [
            issue.to_dict()
            for issue in validation.issues
            if issue.code in ("missing-minimum", "version")
        ]

        entity: dict[str, Any] = {
            "name": name,
            "id": canonical_id,
            # OKF ficha status (draft|stable); legacy entities without a
            # frontmatter ``status:`` default to draft (BLOQUE 4, D4).
            "status": fm.get("status", "draft"),
            # Derived OKF envelope (okf_contract): ``type`` is normalized
            # (strip + lowercase + alias) and never empty — an absent or
            # unclassifiable type falls back to the tolerant legacy label
            # ``ficha``. ``shape`` is the kernel structural class and
            # ``canon_state`` the world-truth state (an explicit
            # ``canon_state`` wins over the legacy ``status`` default).
            "type": normalize_type(fm.get("type", "")) or "ficha",
            "shape": shape_for_type(fm.get("type", "")),
            "canon_state": (
                normalize_canon_state(fm.get("canon_state"))
                or default_canon_state(fm.get("status"))
            ),
            "path": rel_path,
            "title": fm.get("title", ""),
            "description": fm.get("description", ""),
            "tags": fm.get("tags", []) if isinstance(fm.get("tags"), list) else [],
            "forward_links": forward_links,
            "backlinks": [],
            "relaciones": relaciones_raw if isinstance(relaciones_raw, list) else [],
            "content": body,
            "word_count": len(body.split()),
            "okf_v1": True,
            "okf_issues": okf_issues,
        }
        return entity

    def _scan_mundo(self, mundo: str) -> list[dict[str, Any]]:
        """Walk lore/, personajes/, referencias/ and parse all OKF .md files.

        Returns list of entity dicts. Skips non-OKF, _-prefixed, excluded dirs.

        Task 2.5.
        """
        mundo_path = self._mundos_path / mundo
        if not mundo_path.is_dir():
            return []

        entities: list[dict[str, Any]] = []

        for section in _SCAN_SECTIONS:
            section_path = mundo_path / section
            if not section_path.is_dir():
                continue

            for md_file in sorted(section_path.rglob("*.md")):
                if self._should_skip(md_file, section_path):
                    continue

                try:
                    rel_path = str(md_file.relative_to(mundo_path)).replace("\\", "/")
                except ValueError:
                    continue

                try:
                    content = md_file.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue

                entity = self._entity_from_file(md_file, content, rel_path)
                if entity is not None:
                    entities.append(entity)

        return entities

    def _recompute_backlinks(self) -> None:
        """Rebuild backlinks for all entities. O(n) over all entities.

        Task 2.7.
        Must be called with _lock held.
        """
        # Clear all backlinks
        for entity in self._cache["entities"].values():
            entity["backlinks"] = []

        # Rebuild: for each entity, for each forward_link,
        # add this entity's path to the target's backlinks.
        for source_path, source_entity in self._cache["entities"].items():
            for link_name in source_entity["forward_links"]:
                # Resolve link name â†’ entity path
                target_path = self._resolve_link(link_name)
                if target_path and target_path in self._cache["entities"]:
                    target = self._cache["entities"][target_path]
                    if source_path not in target["backlinks"]:
                        target["backlinks"].append(source_path)

    def _resolve_link(self, link_name: str) -> str | None:
        """Resolve a wikilink name to an entity cache key path.

        The link name comes from [[Name]] syntax â€” it's a display name.
        We match against entity names in the cache (case-insensitive, ignoring underscores).

        Returns the entity path (cache key) or None if unresolved.
        """
        name_lower = link_name.lower().replace("_", " ").strip()
        for path, entity in self._cache["entities"].items():
            # Canonical identity (frontmatter ``id``) is the precise
            # relationship key (importador-auto-frontmatter): match it exactly
            # before falling back to display-name/stem matching.
            ent_id = entity.get("id") or ""
            if ent_id and ent_id == link_name:
                return path
            entity_name_lower = entity["name"].lower().replace("_", " ").strip()
            if entity_name_lower == name_lower:
                return path

            # Also try matching the filename stem
            file_stem = Path(path).stem.lower().replace("_", " ").strip()
            if file_stem == name_lower:
                return path

        return None

    def _resolve_link_candidates(self, link_name: str) -> list[str]:
        """Return ALL entity paths a wikilink name can match.

        Like ``_resolve_link`` but non-greedy: used to surface ambiguous
        references instead of silently choosing the first match.
        """
        name_lower = link_name.lower().replace("_", " ").strip()
        matches: list[str] = []
        for path, entity in self._cache["entities"].items():
            # Canonical identity (frontmatter ``id``) matches exactly first.
            ent_id = entity.get("id") or ""
            if ent_id and ent_id == link_name:
                matches.append(path)
                continue
            entity_name_lower = entity["name"].lower().replace("_", " ").strip()
            if entity_name_lower == name_lower:
                matches.append(path)
                continue
            file_stem = Path(path).stem.lower().replace("_", " ").strip()
            if file_stem == name_lower:
                matches.append(path)
        return matches

    def okf_validation(self, entity_path: str):
        """Validate a cached entity against the current graph (reference-aware).

        Read-only: reads the source file and resolves its wikilinks against
        the cache so ambiguous/unresolved references surface.  Returns the
        contract ``OkfValidation`` or None when the entity is not cached or
        its source is unreadable.
        """
        mundo = self._active_mundo
        if mundo is None:
            return None
        with self._lock:
            if entity_path not in self._cache["entities"]:
                return None
        full = self._mundos_path / mundo / entity_path
        try:
            content = full.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        with self._lock:
            return okf_validate(content, resolve=self._resolve_link_candidates)

    def _path_from_absolute(self, abs_path: str, mundo: str) -> str | None:
        """Convert an absolute filesystem path to a relative path from mundo root."""
        try:
            mundo_path = self._mundos_path / mundo
            rel = Path(abs_path).relative_to(mundo_path)
            return str(rel).replace("\\", "/")
        except ValueError:
            return None

    def _handle_moved(
        self, src_path: str, dest_path: str, mundo: str, is_directory: bool
    ) -> None:
        """Refresh the cache after a file or directory move event.

        A file move is a delete at the source path plus a create at the
        destination. A directory move changes every child path, so a full
        rebuild is the safe refresh; if the rebuild fails the cache is flagged
        dirty so the next explicit rebuild recovers it.
        """
        if is_directory:
            try:
                self.build(mundo)
            except Exception:
                with self._lock:
                    self._cache["dirty"] = True
            return
        self._watch_callback(src_path, mundo, "deleted")
        self._watch_callback(dest_path, mundo, "created")

    def _watch_callback(self, abs_path: str, mundo: str, event_type: str) -> None:
        """Called by watchdog on file events. Debounced with simple time check.

        Task 2.12 internal.
        """
        now = time.time()
        last = self._watch_timestamps.get(abs_path, 0)
        if now - last < 0.5:  # 500 ms debounce
            return
        self._watch_timestamps[abs_path] = now

        # Note: update() and cache mutations acquire _lock internally
        if event_type == "deleted":
            rel_path = self._path_from_absolute(abs_path, mundo)
            if rel_path is None:
                return
            with self._lock:
                if rel_path in self._cache["entities"]:
                    del self._cache["entities"][rel_path]
                    self._recompute_backlinks()
                    self._cache["dirty"] = True
        else:
            # created or modified
            self.update(abs_path, mundo)

    # -------------------------------------------------------------------
    # Lifecycle
    # -------------------------------------------------------------------

    def build(self, mundo: str) -> int:
        """Full scan â†’ populate cache â†’ recompute backlinks. Returns entity count.

        Task 2.6.
        """
        entities = self._scan_mundo(mundo)

        with self._lock:
            self._cache["entities"] = {}
            for entity in entities:
                self._cache["entities"][entity["path"]] = entity
            self._recompute_backlinks()
            self._cache["dirty"] = False
            self._cache["last_build"] = datetime.now(timezone.utc).isoformat()
            self._active_mundo = mundo

        return len(entities)

    def update(self, file_path: str, mundo: str) -> None:
        """Re-read a single file and update its cache entry. Recomputes backlinks.

        Read-only: never writes back to the corpus files.

        Task 2.8.
        """
        path = Path(file_path)

        if path.suffix.lower() != ".md":
            return

        mundo_path = self._mundos_path / mundo
        try:
            rel_path = str(path.relative_to(mundo_path)).replace("\\", "/")
        except ValueError:
            return

        # Read and parse
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return

        entity = self._entity_from_file(path, content, rel_path)

        with self._lock:
            if entity is not None:
                # Preserve backlinks from previous entry if it existed
                prev = self._cache["entities"].get(rel_path)
                if prev:
                    entity["backlinks"] = prev.get("backlinks", [])
                self._cache["entities"][rel_path] = entity
            else:
                # Not OKF â€” remove if previously cached
                if rel_path in self._cache["entities"]:
                    del self._cache["entities"][rel_path]

            self._recompute_backlinks()
            self._cache["dirty"] = True

    def update_many(
        self, paths: list[str], mundo: str, batch_size: int = 100
    ) -> GraphReconcileResult:
        """Bulk-reconcile many written fichas in bounded batches (slice 3, IM-3.1).

        Processes ``paths`` in chunks of ``batch_size``. For each batch it
        re-reads the files, updates the affected cache entries, and recomputes
        backlinks once for that batch. Unreadable (missing/OSError/
        UnicodeDecodeError) paths are collected in ``failed`` and never stop
        the remaining batch from being reconciled. Thread-safe: ``_lock`` is
        held for the duration of each batch so concurrent readers see a
        consistent cache state.

        Idempotent: re-running with the same ``paths`` yields an identical
        cache state (entity backlinks are derived deterministically from the
        same on-disk content).

        Read-only: never writes back to the corpus files.
        """
        if not paths:
            return GraphReconcileResult(processed=0, failed=[], batches=0)

        mundo_path = self._mundos_path / mundo
        processed = 0
        failed: list[str] = []
        batches = 0
        any_changed = False

        for start in range(0, len(paths), max(1, batch_size)):
            batch = paths[start : start + batch_size]
            batch_changed = False
            with self._lock:
                for raw in batch:
                    path = Path(raw)
                    if path.suffix.lower() != ".md":
                        continue
                    try:
                        rel_path = str(path.relative_to(mundo_path)).replace("\\", "/")
                    except ValueError:
                        # Path is not under the world root; cannot index it.
                        continue
                    try:
                        content = path.read_text(encoding="utf-8")
                    except (OSError, UnicodeDecodeError):
                        failed.append(rel_path)
                        continue

                    entity = self._entity_from_file(path, content, rel_path)
                    if entity is not None:
                        prev = self._cache["entities"].get(rel_path)
                        if prev:
                            entity["backlinks"] = prev.get("backlinks", [])
                        self._cache["entities"][rel_path] = entity
                        processed += 1
                        batch_changed = True
                    else:
                        # Not OKF — remove if previously cached.
                        if rel_path in self._cache["entities"]:
                            del self._cache["entities"][rel_path]
                            batch_changed = True

                if batch_changed:
                    self._recompute_backlinks()
                    any_changed = True
            batches += 1

        if any_changed:
            self._cache["dirty"] = True

        return GraphReconcileResult(
            processed=processed, failed=failed, batches=batches
        )

    def start_watch(self, mundo: str) -> None:
        """Start watchdog observer on mundos/{mundo}/{lore,personajes}.

        Debounce 500ms. On create/modify â†’ update(). On delete â†’ remove entity.

        Task 2.12.
        """
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError:
            raise ImportError(
                "watchdog is required for file watching. "
                "Install with: pip install watchdog"
            )

        mundo_path = self._mundos_path / mundo
        if not mundo_path.is_dir():
            return

        # Build handler as a closure to avoid extra class
        indexer_ref = self  # noqa: F841 â€” captured by closure below

        class _WorldFileHandler(FileSystemEventHandler):
            def on_created(inner_self, event):  # noqa: N805
                if not event.is_directory:
                    indexer_ref._watch_callback(
                        event.src_path, mundo, "created"
                    )

            def on_modified(inner_self, event):  # noqa: N805
                if not event.is_directory:
                    indexer_ref._watch_callback(
                        event.src_path, mundo, "modified"
                    )

            def on_deleted(inner_self, event):  # noqa: N805
                if not event.is_directory:
                    indexer_ref._watch_callback(
                        event.src_path, mundo, "deleted"
                    )

            def on_moved(inner_self, event):  # noqa: N805
                indexer_ref._handle_moved(
                    event.src_path,
                    event.dest_path,
                    mundo,
                    bool(getattr(event, "is_directory", False)),
                )

        observer = Observer()
        watched = False
        for section in _SCAN_SECTIONS:
            section_path = mundo_path / section
            if section_path.is_dir():
                observer.schedule(
                    _WorldFileHandler(), str(section_path), recursive=True
                )
                watched = True

        if watched:
            observer.start()
            self._observer = observer
            self._active_mundo = mundo

    def stop_watch(self) -> None:
        """Stop the watchdog observer. Safe to call multiple times.

        Task 2.13.
        """
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=2)
            self._observer = None

    # -------------------------------------------------------------------
    # Query
    # -------------------------------------------------------------------

    def search(
        self, query: str, filters: dict[str, Any] | None = None
    ) -> list[EntityHit]:
        """Search the entity graph by prefix + BM25.

        1. Tokenize query â†’ prefix match on entity name (score +10 per token).
        2. BM25Okapi over (title + description + tags) corpus.
        3. Merge scores, apply filters, sort desc, limit 20.

        Thread-safe.

        Task 2.9.
        """
        filters = filters or {}
        tokens = _tokenize(query)
        has_tokens = bool(tokens)
        # Exact identity lookup: portable wikilink targets are filename stems
        # (which may contain underscores), so a raw stem query must match the
        # entity even when its display name uses spaces/punctuation.
        query_key = query.strip().lower().replace("_", " ")

        # Empty query with no filters â†’ fast return
        if not has_tokens and not filters:
            return []

        with self._lock:
            entities = list(self._cache["entities"].values())
            if not entities:
                return []

            # --- Build corpus for BM25 ---
            corpus: list[list[str]] = []
            entity_paths: list[str] = []
            for ent in entities:
                tags_raw = ent.get("tags", [])
                tags_str = [t for t in tags_raw if isinstance(t, str)]
                doc = (
                    f"{ent['title']} {ent['description']} "
                    + " ".join(tags_str)
                )
                corpus.append(_tokenize(doc))
                entity_paths.append(ent["path"])

            # Build BM25 index (only if we have search tokens)
            # rank_bm25 is imported eagerly at module top — loading numpy
            # lazily here would stall the MCP event loop on first call.
            if has_tokens:
                if any(corpus):
                    try:
                        bm25 = BM25Okapi(corpus)
                        bm25_scores: list[float] = bm25.get_scores(tokens)
                    except ImportError:
                        bm25_scores = [0.0] * len(entities)
                else:
                    # Degenerate corpus: every entity lacks indexable
                    # title/description/tags → BM25Okapi raises
                    # ZeroDivisionError (empty term frequency dict). Skip BM25
                    # and keep name-prefix matching (score +10 per token).
                    bm25_scores = [0.0] * len(entities)
            else:
                bm25_scores = [0.0] * len(entities)

            # --- Compute final scores ---
            hits: list[EntityHit] = []
            for ent, bm25_score in zip(entities, bm25_scores):
                # Prefix match: each query token as prefix of entity name
                prefix_score = 0.0
                name_lower = ent["name"].lower()
                for token in tokens:
                    if name_lower.startswith(token):
                        prefix_score += 10.0
                    else:
                        # Also check individual words in the name
                        for word in name_lower.split():
                            if word.startswith(token):
                                prefix_score += 10.0
                                break

                exact_score = 0.0
                ent_id = ent.get("id") or ""
                name_key = name_lower.replace("_", " ").strip()
                stem_key = Path(ent["path"]).stem.lower().replace("_", " ").strip()
                if query_key and (
                    ent_id == query.strip()
                    or name_key == query_key
                    or stem_key == query_key
                ):
                    exact_score = 100.0

                total_score = prefix_score + bm25_score + exact_score

                # Skip entities with zero relevance when there are search tokens
                if has_tokens and total_score <= 0:
                    continue

                # Apply filters
                if not self._apply_filters(ent, filters):
                    continue

                hits.append(
                    EntityHit(
                        name=ent["name"],
                        type=ent["type"],
                        path=ent["path"],
                        title=ent["title"],
                        description=ent["description"],
                        tags=ent.get("tags", []),
                        link_count=len(ent.get("forward_links", []))
                        + len(ent.get("backlinks", [])),
                        score=total_score,
                        shape=ent.get("shape"),
                        canon_state=ent.get("canon_state"),
                    )
                )

            # Sort by score descending, then by name ascending as tiebreaker
            hits.sort(key=lambda h: (-h.score, h.name.lower()))
            return hits[:20]

    @staticmethod
    def _apply_filters(entity: dict[str, Any], filters: dict[str, Any]) -> bool:
        """Check if entity matches the given filters."""
        # Type filter
        if "type" in filters and filters["type"]:
            if entity.get("type", "").lower() != filters["type"].lower():
                return False

        # Tag filter (single tag)
        if "tag" in filters and filters["tag"]:
            entity_tags = [t.lower() for t in entity.get("tags", [])]
            if filters["tag"].lower() not in entity_tags:
                return False

        # Tags filter (list)
        if "tags" in filters and filters["tags"]:
            required = [t.lower() for t in filters["tags"]]
            entity_tags = [t.lower() for t in entity.get("tags", [])]
            if not all(t in entity_tags for t in required):
                return False

        return True

    def entities(self) -> list[dict[str, Any]]:
        """Enumerate ALL indexed entities, in cache insertion order (read-only).

        Unlike ``search`` this never filters, scores or truncates: it returns
        a shallow copy of every cached entity dict under the index lock,
        preserving the ``_scan_mundo`` build order (section order, sorted
        files). It is the only reliable "give me the whole world" query —
        ``search("*")`` and ``search("")`` both return ``[]`` by design
        (zero-token / zero-score fast paths), so grounding and id-enumeration
        callers MUST use this method (R-IM-03/06). Thread-safe; the returned
        dicts are copies and must not be mutated back into the cache.
        """
        with self._lock:
            return [dict(entity) for entity in self._cache["entities"].values()]

    def get_entity(self, path: str) -> EntityDetail | None:
        """Return full entity with backlinks and forward links.

        Task 2.10.
        """
        with self._lock:
            ent = self._cache["entities"].get(path)
            if ent is None:
                return None

            return EntityDetail(
                name=ent["name"],
                id=ent.get("id", ""),
                status=ent.get("status", "draft"),
                type=ent["type"],
                path=ent["path"],
                title=ent["title"],
                description=ent["description"],
                tags=ent.get("tags", []),
                content=ent.get("content", ""),
                forward_links=ent.get("forward_links", []),
                backlinks=ent.get("backlinks", []),
                relaciones=ent.get("relaciones", []),
                word_count=ent.get("word_count", 0),
                shape=ent.get("shape"),
                canon_state=ent.get("canon_state"),
            )

    def get_links(
        self,
        entity_path: str | None = None,
        kind: str = "forward",
    ) -> list[dict[str, Any]]:
        """Query the link graph.

        Kind variants:

        - ``"backlinks"`` â€” entities that link TO entity_path. Requires entity_path.
        - ``"forward"`` â€” entities that entity_path links TO. Requires entity_path.
        - ``"dead"`` â€” wikilinks that don't resolve to any entity. Returns
          ``[{source: entity_path, target: link_name}]``.
        - ``"orphans"`` â€” entities with no incoming AND no outgoing links.
        - ``"hubs"`` â€” top 20 entities with most total links.
        - ``"suggest"`` â€” entities sharing tags with entity_path but NOT linked.
          Requires entity_path.

        Task 2.11.
        """
        kind = kind.lower()

        with self._lock:
            if kind == "backlinks":
                return self._get_backlinks(entity_path)
            elif kind == "forward":
                return self._get_forward_links(entity_path)
            elif kind == "dead":
                return self._get_dead_links()
            elif kind == "orphans":
                return self._get_orphans()
            elif kind == "hubs":
                return self._get_hubs()
            elif kind == "suggest":
                return self._get_suggestions(entity_path)
            else:
                raise ValueError(
                    f"Unknown link kind: {kind!r}. "
                    f"Expected: backlinks, forward, dead, orphans, hubs, suggest"
                )

    def _get_backlinks(self, entity_path: str | None) -> list[dict[str, Any]]:
        """Entities that link TO entity_path."""
        if entity_path is None:
            raise ValueError("entity_path is required for backlinks")
        ent = self._cache["entities"].get(entity_path)
        if ent is None:
            return []
        result: list[dict[str, Any]] = []
        for backlink_path in ent.get("backlinks", []):
            linked = self._cache["entities"].get(backlink_path)
            if linked:
                result.append(
                    {
                        "name": linked["name"],
                        "type": linked["type"],
                        "path": linked["path"],
                    }
                )
        return result

    def _get_forward_links(self, entity_path: str | None) -> list[dict[str, Any]]:
        """Entities that entity_path links TO."""
        if entity_path is None:
            raise ValueError("entity_path is required for forward links")
        ent = self._cache["entities"].get(entity_path)
        if ent is None:
            return []
        result: list[dict[str, Any]] = []
        for link_name in ent.get("forward_links", []):
            target_path = self._resolve_link(link_name)
            if target_path and target_path in self._cache["entities"]:
                target = self._cache["entities"][target_path]
                result.append(
                    {
                        "name": target["name"],
                        "type": target["type"],
                        "path": target["path"],
                    }
                )
            else:
                result.append(
                    {
                        "name": link_name,
                        "type": "?",
                        "path": None,
                    }
                )
        return result

    def _get_dead_links(self) -> list[dict[str, Any]]:
        """Wikilinks that don't resolve to any entity in the index."""
        result: list[dict[str, Any]] = []
        for ent in self._cache["entities"].values():
            for link_name in ent.get("forward_links", []):
                target_path = self._resolve_link(link_name)
                if target_path is None or target_path not in self._cache["entities"]:
                    result.append(
                        {
                            "source": ent["path"],
                            "source_name": ent["name"],
                            "target": link_name,
                        }
                    )
        return result

    def _get_orphans(self) -> list[dict[str, Any]]:
        """Entities with no incoming AND no outgoing links."""
        result: list[dict[str, Any]] = []
        for ent in self._cache["entities"].values():
            if not ent.get("forward_links") and not ent.get("backlinks"):
                result.append(
                    {
                        "name": ent["name"],
                        "type": ent["type"],
                        "path": ent["path"],
                    }
                )
        return result

    def _get_hubs(self, n: int = 20) -> list[dict[str, Any]]:
        """Top N entities with most total links (forward + backlinks)."""
        scored: list[tuple[dict[str, Any], int]] = [
            (
                {
                    "name": ent["name"],
                    "type": ent["type"],
                    "path": ent["path"],
                },
                len(ent.get("forward_links", [])) + len(ent.get("backlinks", [])),
            )
            for ent in self._cache["entities"].values()
        ]
        scored.sort(key=lambda x: -x[1])
        return [s[0] for s in scored[:n]]

    def _get_suggestions(self, entity_path: str | None) -> list[dict[str, Any]]:
        """Entities sharing tags with entity_path but NOT already linked."""
        if entity_path is None:
            raise ValueError("entity_path is required for suggestions")

        ent = self._cache["entities"].get(entity_path)
        if ent is None:
            return []

        my_tags = set(t.lower() for t in ent.get("tags", []))
        if not my_tags:
            return []

        my_forward = set(ent.get("forward_links", []))
        # Also check who I'm linked FROM (backlinks)
        my_backlink_entities: set[str] = set()
        for other_ent in self._cache["entities"].values():
            if entity_path in other_ent.get("forward_links", []):
                my_backlink_entities.add(other_ent["path"])

        result: list[dict[str, Any]] = []
        for other_ent in self._cache["entities"].values():
            if other_ent["path"] == entity_path:
                continue

            # Already linked (outgoing or incoming)?
            other_name = other_ent["name"]
            if other_name in my_forward:
                continue
            if other_ent["path"] in my_backlink_entities:
                continue
            # Also check if I appear in their forward links
            my_name = ent["name"]
            if my_name in other_ent.get("forward_links", []):
                continue

            # Share tags?
            other_tags = set(t.lower() for t in other_ent.get("tags", []))
            shared = my_tags & other_tags
            if shared:
                result.append(
                    {
                        "name": other_ent["name"],
                        "type": other_ent["type"],
                        "path": other_ent["path"],
                        "shared_tags": sorted(shared),
                    }
                )

        # Sort by number of shared tags descending
        result.sort(key=lambda r: -len(r.get("shared_tags", [])))
        return result[:20]

    # -------------------------------------------------------------------
    # Status / introspection
    # -------------------------------------------------------------------

    def get_entity_names(self) -> set[str]:
        """Return the set of all canonical entity names currently in the cache.

        Thread-safe snapshot for auto-tag entity resolution.
        """
        with self._lock:
            return {ent["name"] for ent in self._cache["entities"].values()}

    @property
    def entity_count(self) -> int:
        """Number of entities currently in cache."""
        with self._lock:
            return len(self._cache["entities"])

    @property
    def dirty(self) -> bool:
        """Has the cache been modified since last build?"""
        with self._lock:
            return self._cache["dirty"]

    @property
    def last_build(self) -> str | None:
        """ISO 8601 timestamp of last full build."""
        with self._lock:
            return self._cache["last_build"]
