# -*- coding: utf-8 -*-
"""Whole-world DOCX export — one navigable Word document per world.

Shape (S1–S6 of ``odd/tasks/world-docx-export.md``):

- One document titled with the world name, three level-1 sections in fixed
  order ``lore`` → ``personajes`` → ``referencias`` (an empty section emits
  no heading).
- One level-2 heading per ficha (frontmatter ``title``, else first H1, else
  file stem) in the section's tree order (``_order.json`` manifest first,
  then folders before files, then case-insensitive name). Internal/bookkeeping
  entries (``.``/``_`` prefix) and non-``.md`` files are skipped. Ficha bodies
  are included without frontmatter and with their headings demoted two
  levels; a leading H1 repeating the ficha title is dropped.
- Every ficha ends with a **Conexiones** block: real internal Word hyperlinks
  to the fichas targeted by its body wikilinks and its ``relaciones:``
  frontmatter (deduplicated, self-references and out-of-document targets
  excluded). Body wikilinks degrade to plain text, as in single-ficha DOCX.
- Anchors are assigned explicitly in the pandoc JSON AST (``ficha-<n>``) so
  duplicate titles and accented titles never collide or break links; the
  document carries a Word TOC field (levels 1–2).
- Images reuse the existing media resolver through ``resolve_image`` and
  degrade to ``[imagen no disponible]`` when unresolvable.

The pandoc binary path is injected by the caller (``pandoc`` argument); this
module never downloads anything itself.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

import docx_export
from okf_contract import wikilink_target
from order_manifest import read_order

SECTION_ORDER: tuple[str, ...] = ("lore", "personajes", "referencias")

SECTION_LABELS: dict[str, dict[str, str]] = {
    "es": {
        "lore": "Lore",
        "personajes": "Personajes",
        "referencias": "Referencias",
    },
    "en": {
        "lore": "Lore",
        "personajes": "Characters",
        "referencias": "References",
    },
}

CONNECTIONS_LABELS: dict[str, str] = {"es": "Conexiones", "en": "Connections"}
TOC_TITLES: dict[str, str] = {"es": "Contenido", "en": "Contents"}

PANDOC_WORLD_TIMEOUT_SECONDS = 300

_CONNECTION_MARKER_RE = re.compile(r"^@@CONN:(\d+)@@$")
_FRONTMATTER_START_RE = re.compile(r"^---\s*$")
_ATX_HEADING_RE = re.compile(r"^(#{1,6})([ \t]+.*)$")
_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_LEADING_H1_RE = re.compile(r"^#\s+(.+?)\s*#*\s*$")
_BODY_H1_SEARCH_RE = re.compile(r"^#\s+(.+?)\s*#*\s*$", re.MULTILINE)

ImageResolver = Callable[[str], "Path | None"]


@dataclass
class Ficha:
    """One markdown ficha included in the world document."""

    index: int
    path: str  # mundo-relative POSIX path, e.g. "lore/ciudad/foo.md"
    section: str
    title: str
    frontmatter: dict[str, Any] = field(default_factory=dict)
    body: str = ""
    stem: str = ""


def _normalize_language(language: str | None) -> str:
    return "en" if str(language or "").strip().lower().startswith("en") else "es"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().casefold()


def _split_frontmatter(content: str) -> tuple[dict[str, Any], str]:
    """Split a leading YAML frontmatter block from a ficha body."""
    lines = content.splitlines(keepends=True)
    if not lines or not _FRONTMATTER_START_RE.match(lines[0].rstrip("\r\n")):
        return {}, content
    end_idx: int | None = None
    for i in range(1, len(lines)):
        if _FRONTMATTER_START_RE.match(lines[i].rstrip("\r\n")):
            end_idx = i
            break
    if end_idx is None:
        return {}, content
    raw_yaml = "".join(lines[1:end_idx])
    try:
        parsed = yaml.safe_load(raw_yaml)
    except yaml.YAMLError:
        parsed = None
    frontmatter = parsed if isinstance(parsed, dict) else {}
    return frontmatter, "".join(lines[end_idx + 1 :])


def _clean_title(raw: str) -> str:
    return re.sub(r"\s+", " ", str(raw)).strip()


def _resolve_title(
    frontmatter: dict[str, Any], body: str, path: Path
) -> str:
    raw_title = frontmatter.get("title")
    if isinstance(raw_title, str) and raw_title.strip():
        return _clean_title(raw_title)
    match = _BODY_H1_SEARCH_RE.search(body)
    if match and match.group(1).strip():
        return _clean_title(match.group(1))
    return path.stem.replace("_", " ").strip() or path.stem


def _iter_section_files(section_dir: Path) -> list[Path]:
    """Section markdown files in tree order (same rules as the tree API)."""
    order = read_order(section_dir)
    order_index = {path: i for i, path in enumerate(order)}
    dir_index: dict[str, int] = {}
    for path, i in order_index.items():
        parts = path.split("/")
        for depth in range(1, len(parts)):
            dir_index.setdefault("/".join(parts[:depth]), i)

    def _walk(dir_path: Path, base: Path) -> list[Path]:
        out: list[Path] = []
        try:
            entries = list(dir_path.iterdir())
        except OSError:
            return out

        def _index_of(entry: Path) -> int:
            rel = entry.relative_to(base).as_posix()
            return order_index.get(rel, dir_index.get(rel, len(order)))

        filtered = [
            entry
            for entry in entries
            if not entry.name.startswith(".")
            and not entry.name.startswith("_")
            and not entry.is_symlink()
        ]
        filtered.sort(
            key=lambda entry: (
                _index_of(entry),
                0 if entry.is_dir() else 1,
                entry.name.lower(),
            )
        )
        for entry in filtered:
            if entry.is_dir():
                out.extend(_walk(entry, base))
            elif entry.is_file() and entry.suffix.lower() == ".md":
                out.append(entry)
        return out

    return _walk(section_dir, section_dir)


def collect_fichas(world_dir: Path) -> list[Ficha]:
    """Collect every exported ficha in document order (section -> tree)."""
    world_root = Path(world_dir)
    fichas: list[Ficha] = []
    for section in SECTION_ORDER:
        section_dir = world_root / section
        if not section_dir.is_dir():
            continue
        for path in _iter_section_files(section_dir):
            try:
                raw = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            frontmatter, body = _split_frontmatter(raw)
            rel = path.relative_to(world_root).as_posix()
            fichas.append(
                Ficha(
                    index=len(fichas),
                    path=rel,
                    section=section,
                    title=_resolve_title(frontmatter, body, path),
                    frontmatter=frontmatter,
                    body=body,
                    stem=path.stem,
                )
            )
    return fichas


# ---------------------------------------------------------------------------
# Connections (wikilinks + relaciones) -> internal link targets
# ---------------------------------------------------------------------------


def _extract_raw_targets(ficha: Ficha) -> list[str]:
    targets: list[str] = []
    body = ficha.body
    for match in docx_export._WIKILINK_RE.finditer(body):
        targets.append(wikilink_target(match.group(1)))
    for match in docx_export._LINKED_WIKI_RE.finditer(body):
        targets.append(match.group(2)[len("wiki://") :])
    for match in docx_export._BARE_WIKI_RE.finditer(body):
        targets.append(match.group(1))
    relaciones = ficha.frontmatter.get("relaciones")
    entries: list[Any] = (
        [relaciones]
        if isinstance(relaciones, str)
        else relaciones if isinstance(relaciones, list) else []
    )
    for entry in entries:
        if not isinstance(entry, str) or not entry.strip():
            continue
        link_match = docx_export._WIKILINK_RE.search(entry)
        if link_match:
            targets.append(wikilink_target(link_match.group(1)))
        else:
            targets.append(entry.strip())
    return targets


def _build_lookup(fichas: list[Ficha]) -> dict[str, list[int]]:
    lookup: dict[str, list[int]] = {}
    for ficha in fichas:
        keys: set[str] = set()

        def _add(value: str) -> None:
            norm = _norm(value)
            if norm:
                keys.add(norm)

        _add(ficha.title)
        raw_id = ficha.frontmatter.get("id")
        if isinstance(raw_id, str):
            _add(raw_id)
        _add(ficha.stem)
        _add(ficha.path)
        if ficha.path.endswith(".md"):
            _add(ficha.path[:-3])
        section_rel = ficha.path.split("/", 1)[1] if "/" in ficha.path else ficha.path
        _add(section_rel)
        if section_rel.endswith(".md"):
            _add(section_rel[:-3])
        _add(Path(ficha.path).name)
        for key in keys:
            lookup.setdefault(key, []).append(ficha.index)
    return lookup


def _resolve_target(
    raw_target: str, lookup: dict[str, list[int]], source: int
) -> int | None:
    target = str(raw_target).strip()
    if target.lower().startswith("wiki://"):
        target = target[len("wiki://") :]
    candidates = [target]
    if target.endswith(".md"):
        candidates.append(target[:-3])
    else:
        candidates.append(target + ".md")
    for candidate in candidates:
        indices = lookup.get(_norm(candidate))
        if not indices:
            continue
        for index in indices:
            if index != source:
                return index
    return None


def resolve_connections(fichas: list[Ficha]) -> dict[int, list[int]]:
    """Map each ficha index to its ordered unique target ficha indices."""
    lookup = _build_lookup(fichas)
    connections: dict[int, list[int]] = {}
    for ficha in fichas:
        ordered: list[int] = []
        for raw in _extract_raw_targets(ficha):
            target = _resolve_target(raw, lookup, ficha.index)
            if target is not None and target not in ordered:
                ordered.append(target)
        if ordered:
            connections[ficha.index] = ordered
    return connections


# ---------------------------------------------------------------------------
# Markdown assembly
# ---------------------------------------------------------------------------


def _strip_leading_title_heading(body: str, title: str) -> str:
    lines = body.splitlines(keepends=True)
    for i, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if not stripped.strip():
            continue
        match = _LEADING_H1_RE.match(stripped)
        if match and _norm(match.group(1)) == _norm(title):
            return "".join(lines[i + 1 :]).lstrip("\r\n")
        break
    return body


def _demote_headings(markdown: str) -> str:
    """Shift ATX headings two levels down (H1 body -> H3), skipping fences."""
    out: list[str] = []
    fence: str | None = None
    for line in markdown.splitlines(keepends=True):
        raw = line.rstrip("\r\n")
        ending = line[len(raw) :]
        if fence is not None:
            close_re = (
                rf"^\s{{0,3}}{re.escape(fence[0])}{{{len(fence)},}}\s*$"
            )
            if re.match(close_re, raw):
                fence = None
            out.append(line)
            continue
        fence_match = _FENCE_RE.match(raw)
        if fence_match:
            fence = fence_match.group(1)
            out.append(line)
            continue
        heading_match = _ATX_HEADING_RE.match(raw)
        if heading_match:
            level = min(6, len(heading_match.group(1)) + 2)
            out.append("#" * level + heading_match.group(2) + ending)
            continue
        out.append(line)
    return "".join(out)


def _prepare_body(body: str, title: str, resolve_image: ImageResolver) -> str:
    stripped = _strip_leading_title_heading(body, title)
    demoted = _demote_headings(stripped)
    return docx_export._preprocess_markdown(demoted, resolve_image)


def assemble_markdown(
    fichas: list[Ficha],
    *,
    resolve_image: ImageResolver,
    language: str = "es",
) -> tuple[str, dict[int, list[int]]]:
    """Build the combined GFM document and the resolved connection map."""
    lang = _normalize_language(language)
    section_labels = SECTION_LABELS[lang]
    connections_label = CONNECTIONS_LABELS[lang]
    connections = resolve_connections(fichas)
    parts: list[str] = []
    for section in SECTION_ORDER:
        section_fichas = [f for f in fichas if f.section == section]
        if not section_fichas:
            continue
        parts.append(f"# {section_labels[section]}\n")
        for ficha in section_fichas:
            title = _clean_title(ficha.title).replace("\n", " ")
            parts.append(f"\n## {title}\n\n")
            body = _prepare_body(ficha.body, ficha.title, resolve_image)
            parts.append(body.rstrip("\n"))
            parts.append("\n\n")
            targets = connections.get(ficha.index, [])
            if targets:
                parts.append(f"**{connections_label}**\n\n")
                for target in targets:
                    parts.append(f"- @@CONN:{target}@@\n")
                parts.append("\n")
    return "".join(parts).strip() + "\n" if parts else "", connections


# ---------------------------------------------------------------------------
# Pandoc JSON AST post-processing: anchors + internal links
# ---------------------------------------------------------------------------


def _text_inlines(text: str) -> list[dict[str, Any]]:
    words = str(text).split()
    if not words:
        return [{"t": "Str", "c": ""}]
    inlines: list[dict[str, Any]] = []
    for i, word in enumerate(words):
        if i:
            inlines.append({"t": "Space"})
        inlines.append({"t": "Str", "c": word})
    return inlines


def _walk_replace_connections(
    node: Any, fichas: list[Ficha], anchors: dict[int, str]
) -> None:
    if isinstance(node, list):
        for idx, item in enumerate(node):
            if isinstance(item, dict) and item.get("t") == "Str":
                match = _CONNECTION_MARKER_RE.match(str(item.get("c", "")))
                if match:
                    target = int(match.group(1))
                    anchor = anchors.get(target)
                    if anchor is not None and 0 <= target < len(fichas):
                        title = _clean_title(fichas[target].title)
                        node[idx] = {
                            "t": "Link",
                            "c": [
                                ["", [], []],
                                _text_inlines(title),
                                [f"#{anchor}", ""],
                            ],
                        }
                        continue
            _walk_replace_connections(item, fichas, anchors)
    elif isinstance(node, dict):
        for value in node.values():
            _walk_replace_connections(value, fichas, anchors)


def assign_anchors_and_links(
    ast: dict[str, Any], fichas: list[Ficha]
) -> None:
    """Assign unique ``ficha-<n>`` ids to level-2 headers and wire links."""
    blocks = ast.get("blocks")
    if not isinstance(blocks, list):
        return
    anchors: dict[int, str] = {}
    cursor = 0
    for block in blocks:
        if not isinstance(block, dict) or block.get("t") != "Header":
            continue
        payload = block.get("c")
        if not isinstance(payload, list) or len(payload) < 2:
            continue
        level = payload[0]
        if level == 2 and cursor < len(fichas):
            anchor = f"ficha-{cursor}"
            attr = payload[1]
            if isinstance(attr, list) and attr:
                attr[0] = anchor
            anchors[cursor] = anchor
            cursor += 1
    _walk_replace_connections(blocks, fichas, anchors)


# ---------------------------------------------------------------------------
# Pandoc invocation
# ---------------------------------------------------------------------------


def _run_pandoc(
    pandoc: str,
    args: list[str],
    stdin: bytes,
    *,
    timeout: int,
) -> bytes:
    try:
        proc = subprocess.run(
            [pandoc, *args],
            input=stdin,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"pandoc timed out after {timeout}s") from exc
    except OSError as exc:
        raise RuntimeError(f"pandoc failed to start: {exc}") from exc
    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"pandoc conversion failed: {stderr or 'unknown error'}")
    return proc.stdout


def export_world_docx(
    world_dir: Path,
    world_name: str,
    *,
    pandoc: str,
    resolve_image: ImageResolver,
    resource_paths: list[Path] | None = None,
    language: str = "es",
    timeout: int = PANDOC_WORLD_TIMEOUT_SECONDS,
) -> bytes:
    """Render the whole world as a navigable DOCX and return its bytes."""
    lang = _normalize_language(language)
    fichas = collect_fichas(world_dir)
    markdown, connections = assemble_markdown(
        fichas, resolve_image=resolve_image, language=lang
    )
    ast_bytes = _run_pandoc(
        pandoc,
        ["-f", "gfm", "-t", "json"],
        markdown.encode("utf-8"),
        timeout=timeout,
    )
    try:
        ast = json.loads(ast_bytes.decode("utf-8"))
    except ValueError as exc:
        raise RuntimeError(f"pandoc returned invalid JSON: {exc}") from exc
    if not isinstance(ast, dict):
        raise RuntimeError("pandoc returned an unexpected JSON AST")
    assign_anchors_and_links(ast, fichas)

    args = [
        "-f",
        "json",
        "-t",
        "docx",
        "--toc",
        "--toc-depth=2",
        "--metadata",
        f"title={world_name}",
        "--metadata",
        f"toc-title={TOC_TITLES[lang]}",
    ]
    for rp in resource_paths or []:
        args += ["--resource-path", Path(rp).as_posix()]
    args += ["-o", "-"]
    return _run_pandoc(
        pandoc,
        args,
        json.dumps(ast, ensure_ascii=False).encode("utf-8"),
        timeout=timeout,
    )


__all__ = [
    "CONNECTIONS_LABELS",
    "Ficha",
    "PANDOC_WORLD_TIMEOUT_SECONDS",
    "SECTION_LABELS",
    "SECTION_ORDER",
    "TOC_TITLES",
    "assemble_markdown",
    "assign_anchors_and_links",
    "collect_fichas",
    "export_world_docx",
    "resolve_connections",
]
