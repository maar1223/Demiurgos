# -*- coding: utf-8 -*-
"""Whole-world DOCX export — one navigable Word document per world.

Shape (S1–S6 of ``odd/tasks/world-docx-export.md``):

- One document titled with the world name, three level-1 sections in fixed
  order ``lore`` → ``personajes`` → ``referencias`` (an empty section emits
  no heading).
- One heading per ficha (frontmatter ``title``, else first H1, else file
  stem) in the section's tree order (``_order.json`` manifest first, then
  folders before files, then case-insensitive name). A folder whose name
  matches one of its ``.md`` files is a parent pillar: that ficha heads the
  folder at the current heading level and its siblings/nested folders move
  one level deeper (folders without a matching ficha don't add a level).
  Internal/bookkeeping entries (``.``/``_`` prefix) and non-``.md`` files are
  skipped. Ficha bodies are included without frontmatter and with their
  headings shifted below the ficha heading (body H1 -> ficha level + 1); a
  leading H1 repeating the ficha title is dropped.
- Every ficha ends with a **Conexiones** block: real internal Word hyperlinks
  to the fichas targeted by its body wikilinks and its ``relaciones:``
  frontmatter (deduplicated, self-references and out-of-document targets
  excluded). Body wikilinks degrade to plain text, as in single-ficha DOCX.
- Anchors are assigned explicitly in the pandoc JSON AST (``ficha-<n>``) so
  duplicate titles and accented titles never collide or break links; the
  document carries a Word TOC field (levels 1–2).
- Images reuse the existing media resolver through ``resolve_image`` and
  degrade to ``[imagen no disponible]`` when unresolvable. They are fitted
  proportionally (never cropped or upscaled) into the editor's CSS presets
  (``#sm`` 4x4 cm, default/md 8x7.5 cm, ``#lg`` 13.2x7.5 cm). ``#left`` /
  ``#right`` images that are the first body block of a ficha float with
  ``wrapSquare`` (safe: every ficha starts a new page, so they sit near the
  page top); side images later in a ficha stay block-aligned because Word
  does not paginate floating shapes and clips them at the page edge. Every
  other image alone in a paragraph is centered by default. Each section
  starts a new page and each ficha after the first starts a new page
  (``pageBreakBefore``).

The pandoc binary path is injected by the caller (``pandoc`` argument); this
module never downloads anything itself.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import zipfile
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

# Image layout (world DOCX S5/S10). The three boxes mirror the editor's CSS
# presets (150/300/500 px at 96 dpi -> 4.0/7.9/13.2 cm); the 7.5 cm height cap
# is one third of a Letter text block (9 in), so a figure never eats more than
# a third of the page and leaves two thirds for prose on A4 and Letter alike.
IMAGE_PRESET_BOXES_CM: dict[str, tuple[float, float]] = {
    "sm": (4.0, 4.0),
    "md": (8.0, 7.5),
    "lg": (13.2, 7.5),
}
IMAGE_SIDE_MAX_WIDTH_CM = 6.4
IMAGE_CSS_DPI = 96.0

_CONNECTION_MARKER_RE = re.compile(r"^@@CONN:(\d+)@@$")
_FICHA_MARKER_RE = re.compile(r"^@@FICHA:(\d+)@@$")
_FRONTMATTER_START_RE = re.compile(r"^---\s*$")
_ATX_HEADING_RE = re.compile(r"^(#{1,6})([ \t]+.*)$")
_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_LEADING_H1_RE = re.compile(r"^#\s+(.+?)\s*#*\s*$")
_BODY_H1_SEARCH_RE = re.compile(r"^#\s+(.+?)\s*#*\s*$", re.MULTILINE)
_EMPTY_HEADING_RE = re.compile(
    r"^\s{0,3}#{1,6}(?:[ \t]*[*_`~]*[ \t]*)?$"
)
_IMAGE_SUFFIX_RE = re.compile(r"#(?P<suffix>[A-Za-z]+(?:-[A-Za-z]+)*)$")

_PARAGRAPH_RE = re.compile(r"<w:p\b[^>]*>.*?</w:p>", re.DOTALL)
_DRAWING_RE = re.compile(r"<w:drawing\b[^>]*>.*?</w:drawing>", re.DOTALL)
_PSTYLE_RE = re.compile(r'<w:pStyle\b[^>]*\bw:val="([^"]+)"[^>]*/>')
_FICHA_BOOKMARK_BEFORE_RE = re.compile(
    r'<w:bookmarkStart\b[^>]*\bw:name="ficha-\d+"[^>]*/>\s*$'
)
_INLINE_RE = re.compile(r"<wp:inline\b([^>]*)>(.*?)</wp:inline>", re.DOTALL)
_INLINE_BODY_RE = re.compile(
    r"\s*(<wp:extent\b[^>]*/>)\s*(<wp:effectExtent\b[^>]*/>)?\s*(.*)",
    re.DOTALL,
)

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
    level: int = 2  # Word heading level: 2 top-level, deeper in folder pillars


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


def _plain_heading_text(raw: str) -> str:
    """Heading text without Markdown emphasis wrappers (``**Foo**``)."""
    text = re.sub(r"\*\*|__|\*|`", "", str(raw))
    return _norm(text)


def _resolve_title(
    frontmatter: dict[str, Any], body: str, path: Path
) -> str:
    raw_title = frontmatter.get("title")
    if isinstance(raw_title, str) and raw_title.strip():
        return _clean_title(raw_title)
    match = _BODY_H1_SEARCH_RE.search(body)
    if match and match.group(1).strip():
        return _clean_title(re.sub(r"\*\*|__|\*|`", "", match.group(1)))
    return path.stem.replace("_", " ").strip() or path.stem


def _iter_section_entries(section_dir: Path) -> list[tuple[Path, int]]:
    """Section markdown files as ``(path, heading_level)`` in tree order.

    A folder whose name matches one of its markdown files is a parent pillar:
    that ficha heads the folder at the current level and the folder's other
    entries (files and nested folders) move one heading level deeper. Folders
    without a matching ficha do not add a heading level.
    """
    order = read_order(section_dir)
    order_index = {path: i for i, path in enumerate(order)}
    dir_index: dict[str, int] = {}
    for path, i in order_index.items():
        parts = path.split("/")
        for depth in range(1, len(parts)):
            dir_index.setdefault("/".join(parts[:depth]), i)
    order_len = len(order)
    out: list[tuple[Path, int]] = []

    def _ordered_entries(dir_path: Path) -> list[Path]:
        try:
            raw_entries = list(dir_path.iterdir())
        except OSError:
            return []
        entries = [
            entry
            for entry in raw_entries
            if not entry.name.startswith(".")
            and not entry.name.startswith("_")
            and not entry.is_symlink()
        ]

        def _index_of(entry: Path) -> int:
            rel = entry.relative_to(section_dir).as_posix()
            return order_index.get(rel, dir_index.get(rel, order_len))

        entries.sort(
            key=lambda entry: (
                _index_of(entry),
                0 if entry.is_dir() else 1,
                entry.name.lower(),
            )
        )
        return entries

    def _walk(dir_path: Path, ficha_level: int, *, is_section_root: bool) -> None:
        entries = _ordered_entries(dir_path)
        child_level = ficha_level
        if not is_section_root:
            parent_ficha = next(
                (
                    entry
                    for entry in entries
                    if entry.is_file()
                    and entry.suffix.lower() == ".md"
                    and entry.stem == dir_path.name
                ),
                None,
            )
            if parent_ficha is not None:
                out.append((parent_ficha, ficha_level))
                entries = [
                    entry for entry in entries if entry != parent_ficha
                ]
                child_level = min(6, ficha_level + 1)
        for entry in entries:
            if entry.is_dir():
                _walk(entry, child_level, is_section_root=False)
            elif entry.is_file() and entry.suffix.lower() == ".md":
                out.append((entry, child_level))

    _walk(section_dir, 2, is_section_root=True)
    return out


def collect_fichas(world_dir: Path) -> list[Ficha]:
    """Collect every exported ficha in document order (section -> tree)."""
    world_root = Path(world_dir)
    fichas: list[Ficha] = []
    for section in SECTION_ORDER:
        section_dir = world_root / section
        if not section_dir.is_dir():
            continue
        for path, level in _iter_section_entries(section_dir):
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
                    level=level,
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
        if match and _plain_heading_text(match.group(1)) == _plain_heading_text(
            title
        ):
            return "".join(lines[i + 1 :]).lstrip("\r\n")
        break
    return body


def _demote_headings(markdown: str, shift: int = 2) -> str:
    """Shift ATX headings down so body H1 sits under the ficha heading.

    ``shift = ficha.level``: body H1 becomes ficha_level + 1, skipping fences.
    """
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
        if _EMPTY_HEADING_RE.match(raw):
            out.append(ending)
            continue
        heading_match = _ATX_HEADING_RE.match(raw)
        if heading_match:
            level = min(6, len(heading_match.group(1)) + shift)
            out.append("#" * level + heading_match.group(2) + ending)
            continue
        out.append(line)
    return "".join(out)


def _prepare_body(body: str, title: str, ficha_level: int = 2) -> str:
    stripped = _strip_leading_title_heading(body, title)
    demoted = _demote_headings(stripped, shift=ficha_level)
    return docx_export._degrade_wikilinks(demoted)


def assemble_markdown(
    fichas: list[Ficha],
    *,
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
            marker = f"@@FICHA:{ficha.index}@@"
            heading_level = max(1, min(6, ficha.level))
            parts.append(f"\n{marker}\n\n")
            parts.append(f"{'#' * heading_level} {title}\n\n")
            body = _prepare_body(ficha.body, ficha.title, ficha.level)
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
# Pandoc JSON AST post-processing: image sizing + alignment
# ---------------------------------------------------------------------------


def parse_image_suffix(src: str) -> tuple[str, str | None, str, bool]:
    """Split the editor's ``#align-size`` suffix from an image path.

    Returns ``(clean_src, align, size, has_suffix)`` where ``align`` is one of
    ``left``/``right``/``center`` or None and ``size`` is ``sm``/``md``/``lg``.
    """
    match = _IMAGE_SUFFIX_RE.search(src)
    if match is None:
        return src, None, "md", False
    tokens = [token.lower() for token in match.group("suffix").split("-")]
    if not all(
        token in docx_export._ALIGN_SUFFIXES or token in docx_export._SIZE_SUFFIXES
        for token in tokens
    ):
        return src, None, "md", False
    align = next(
        (token for token in tokens if token in docx_export._ALIGN_SUFFIXES), None
    )
    size = next(
        (token for token in reversed(tokens) if token in docx_export._SIZE_SUFFIXES),
        "md",
    )
    return src[: match.start()], align, size, True


def _intrinsic_image_cm(path: Path) -> tuple[float, float] | None:
    """Natural image size in cm at 96 dpi, or None when unreadable."""
    try:
        from PIL import Image

        with Image.open(path) as image:
            width_px, height_px = image.size
    except Exception:  # noqa: BLE001 — unreadable image degrades to box width
        return None
    if width_px <= 0 or height_px <= 0:
        return None
    return (
        width_px / IMAGE_CSS_DPI * 2.54,
        height_px / IMAGE_CSS_DPI * 2.54,
    )


def fit_image_dimension_cm(
    natural_cm: tuple[float, float] | None,
    size: str,
    align: str | None,
) -> tuple[str, str]:
    """Pick the single pandoc dimension attribute for an image.

    ``contain`` inside the preset box, preserving aspect ratio; never upscale.
    Returns ``(attr_name, attr_value)`` e.g. ``("width", "8.00cm")``. Pandoc
    derives the other dimension from the intrinsic ratio, so one explicit
    dimension keeps proportions exact.
    """
    box_w, box_h = IMAGE_PRESET_BOXES_CM.get(size, IMAGE_PRESET_BOXES_CM["md"])
    if align in ("left", "right"):
        box_w = min(box_w, IMAGE_SIDE_MAX_WIDTH_CM)
    if natural_cm is None:
        return "width", f"{box_w:.2f}cm"
    natural_w, natural_h = natural_cm
    scale_w = box_w / natural_w
    scale_h = box_h / natural_h
    if min(1.0, scale_w, scale_h) >= 1.0:
        return "width", f"{natural_w:.2f}cm"
    if scale_w <= scale_h:
        return "width", f"{box_w:.2f}cm"
    return "height", f"{box_h:.2f}cm"


def _single_image_in_paragraph(block: Any) -> dict[str, Any] | None:
    if not isinstance(block, dict) or block.get("t") != "Para":
        return None
    inlines = block.get("c")
    if not isinstance(inlines, list):
        return None
    images = [
        node
        for node in inlines
        if isinstance(node, dict) and node.get("t") == "Image"
    ]
    if len(images) != 1:
        return None
    for node in inlines:
        if node is images[0]:
            continue
        if isinstance(node, dict) and node.get("t") in (
            "Space",
            "SoftBreak",
            "LineBreak",
        ):
            continue
        if isinstance(node, dict) and node.get("t") == "Str" and not str(
            node.get("c", "")
        ).strip():
            continue
        return None
    return images[0]


def _empty_paragraph(block: Any) -> bool:
    if not isinstance(block, dict) or block.get("t") != "Para":
        return False
    inlines = block.get("c")
    if not isinstance(inlines, list):
        return False
    return all(
        isinstance(node, dict)
        and (
            node.get("t") in ("Space", "SoftBreak", "LineBreak")
            or (
                node.get("t") == "Str"
                and not str(node.get("c", "")).strip()
            )
        )
        for node in inlines
    )


def _leading_image_ids(ast: dict[str, Any]) -> set[int]:
    """Image nodes that are the first body content block of their ficha.

    Those start at the top of a page (each ficha begins on a new page), so the
    only Word-safe floating side images are these.
    """
    blocks = ast.get("blocks")
    if not isinstance(blocks, list):
        return set()
    ids: set[int] = set()
    expecting_first = False
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("t") == "Header":
            payload = block.get("c")
            if isinstance(payload, list) and payload and payload[0] == 2:
                expecting_first = True
            continue
        if not expecting_first:
            continue
        if _empty_paragraph(block):
            continue
        image = _single_image_in_paragraph(block)
        if image is not None:
            ids.add(id(image))
        expecting_first = False
    return ids


def prepare_images_in_ast(
    ast: dict[str, Any], resolve_image: ImageResolver
) -> list[dict[str, Any]]:
    """Resolve images and stamp size attributes in the pandoc AST.

    Rewrites each ``Image`` target to its absolute disk path (suffix removed),
    adds the fitted ``width``/``height`` attribute, and returns an ordered plan
    ``{"align", "size", "leading"}`` for the DOCX post-processing pass.
    Unresolvable images become the ``[imagen no disponible]`` placeholder and
    are not in the plan.
    """
    plan: list[dict[str, Any]] = []
    leading_ids = _leading_image_ids(ast)

    def _handle_image(node: dict[str, Any]) -> dict[str, Any]:
        payload = node.get("c")
        if not isinstance(payload, list) or len(payload) < 3:
            return node
        attr, _inlines, target = payload[0], payload[1], payload[2]
        if not isinstance(target, list) or not target:
            return node
        raw_src = str(target[0])
        clean_src, align, size, _has_suffix = parse_image_suffix(raw_src)
        resolved = resolve_image(clean_src)
        if resolved is None:
            return {"t": "Str", "c": docx_export.IMAGE_PLACEHOLDER}
        natural = _intrinsic_image_cm(Path(resolved))
        dim_name, dim_value = fit_image_dimension_cm(natural, size, align)
        target[0] = Path(resolved).as_posix()
        if len(target) < 2:
            target.append("")
        if isinstance(attr, list) and len(attr) >= 3 and isinstance(attr[2], list):
            attr[2] = [
                kv
                for kv in attr[2]
                if not (
                    isinstance(kv, list)
                    and kv
                    and kv[0] in ("width", "height")
                )
            ]
            attr[2].append([dim_name, dim_value])
        plan.append(
            {
                "align": align or "",
                "size": size,
                "leading": id(node) in leading_ids,
            }
        )
        return node

    def _walk(node: Any) -> None:
        if isinstance(node, list):
            for index, item in enumerate(node):
                if isinstance(item, dict) and item.get("t") == "Image":
                    node[index] = _handle_image(item)
                else:
                    _walk(item)
        elif isinstance(node, dict):
            if node.get("t") == "Image":
                return
            for value in node.values():
                _walk(value)

    blocks = ast.get("blocks")
    if isinstance(blocks, list):
        _walk(blocks)
    return plan


def _insert_ppr_child(
    paragraph: str, child: str, *, after_pstyle: bool = False
) -> str:
    ppr = re.search(r"<w:pPr>(.*?)</w:pPr>", paragraph, re.DOTALL)
    if ppr is not None:
        inner = ppr.group(1)
        if after_pstyle:
            style = _PSTYLE_RE.search(inner)
            if style is not None:
                inner = inner[: style.end()] + child + inner[style.end() :]
            else:
                inner = child + inner
        else:
            rpr = re.search(r"<w:rPr\b", inner)
            if rpr is not None:
                inner = inner[: rpr.start()] + child + inner[rpr.start() :]
            else:
                inner += child
        return (
            paragraph[: ppr.start()]
            + f"<w:pPr>{inner}</w:pPr>"
            + paragraph[ppr.end() :]
        )
    empty_ppr = re.search(r"<w:pPr\s*/>", paragraph)
    if empty_ppr is not None:
        return (
            paragraph[: empty_ppr.start()]
            + f"<w:pPr>{child}</w:pPr>"
            + paragraph[empty_ppr.end() :]
        )
    opening = re.search(r"<w:p\b[^>]*>", paragraph)
    if opening is None:
        return paragraph
    return (
        paragraph[: opening.end()]
        + f"<w:pPr>{child}</w:pPr>"
        + paragraph[opening.end() :]
    )


def _with_alignment(paragraph: str, value: str) -> str:
    if re.search(r"<w:jc\b", paragraph):
        return paragraph
    return _insert_ppr_child(paragraph, f'<w:jc w:val="{value}"/>')


def _with_page_break_before(paragraph: str) -> str:
    if re.search(r"<w:pageBreakBefore\b", paragraph):
        return paragraph
    return _insert_ppr_child(
        paragraph, "<w:pageBreakBefore/>", after_pstyle=True
    )


def _apply_page_breaks(xml: str) -> str:
    """Start each section on a new page; each ficha after the first too."""
    out: list[str] = []
    last = 0
    pending_first_ficha = False
    for paragraph_match in _PARAGRAPH_RE.finditer(xml):
        paragraph = paragraph_match.group(0)
        prefix = xml[last : paragraph_match.start()]
        style_match = _PSTYLE_RE.search(paragraph)
        style = style_match.group(1) if style_match else ""
        if _FICHA_BOOKMARK_BEFORE_RE.search(prefix):
            if pending_first_ficha:
                pending_first_ficha = False
            else:
                paragraph = _with_page_break_before(paragraph)
        elif style == "Heading1":
            paragraph = _with_page_break_before(paragraph)
            pending_first_ficha = True
        out.append(xml[last : paragraph_match.start()])
        out.append(paragraph)
        last = paragraph_match.end()
    out.append(xml[last:])
    return "".join(out)


def _anchor_drawing(drawing: str, align: str) -> str:
    """Convert an inline Word drawing into a square-wrapped float."""
    inline = _INLINE_RE.search(drawing)
    if inline is None:
        return drawing
    body = _INLINE_BODY_RE.match(inline.group(2))
    if body is None:
        return drawing
    extent = body.group(1)
    effect = body.group(2) or ""
    rest = body.group(3)
    anchor = (
        '<wp:anchor distT="0" distB="0" distL="114300" distR="114300" '
        'simplePos="0" relativeHeight="251658240" behindDoc="0" locked="0" '
        'layoutInCell="1" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="column">'
        f"<wp:align>{align}</wp:align>"
        "</wp:positionH>"
        '<wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset></wp:positionV>'
        f"{extent}{effect}"
        '<wp:wrapSquare wrapText="bothSides"/>'
        f"{rest}"
        "</wp:anchor>"
    )
    return drawing[: inline.start()] + anchor + drawing[inline.end() :]


def _apply_image_plan_to_paragraph(
    paragraph: str, entries: list[dict[str, Any]]
) -> str:
    drawings = list(_DRAWING_RE.finditer(paragraph))
    if not drawings or len(entries) != len(drawings):
        return paragraph
    updated = paragraph
    if (
        len(entries) == 1
        and entries[0].get("align") in ("left", "right")
        and entries[0].get("leading")
    ):
        drawing = drawings[0]
        updated = (
            paragraph[: drawing.start()]
            + _anchor_drawing(drawing.group(0), entries[0]["align"])
            + paragraph[drawing.end() :]
        )
    without_drawings = _DRAWING_RE.sub("", updated)
    visible_text = re.sub(r"<[^>]+>", "", without_drawings)
    if visible_text.strip() != "":
        return updated
    if len(entries) == 1:
        align = entries[0].get("align", "")
        if align in ("left", "right"):
            if entries[0].get("leading"):
                return updated
            return _with_alignment(updated, align)
    return _with_alignment(updated, "center")


def _apply_image_plan_to_xml(
    xml: str, plan: list[dict[str, Any]]
) -> str:
    out: list[str] = []
    last = 0
    plan_index = 0
    for paragraph_match in _PARAGRAPH_RE.finditer(xml):
        paragraph = paragraph_match.group(0)
        drawings = list(_DRAWING_RE.finditer(paragraph))
        if drawings:
            end_index = plan_index + len(drawings)
            if end_index > len(plan):
                raise RuntimeError(
                    "DOCX image plan has fewer entries than exported drawings"
                )
            entries = plan[plan_index:end_index]
            plan_index = end_index
            paragraph = _apply_image_plan_to_paragraph(paragraph, entries)
        out.append(xml[last : paragraph_match.start()])
        out.append(paragraph)
        last = paragraph_match.end()
    if plan_index != len(plan):
        raise RuntimeError(
            "DOCX image plan does not match the exported drawings"
        )
    out.append(xml[last:])
    return "".join(out)


def _postprocess_docx(
    docx_bytes: bytes, plan: list[dict[str, Any]]
) -> bytes:
    """Apply page breaks and image paragraph alignment to the DOCX."""
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zin:
        try:
            xml = zin.read("word/document.xml").decode("utf-8")
        except KeyError as exc:
            raise RuntimeError("DOCX is missing word/document.xml") from exc
        new_xml = _apply_page_breaks(xml)
        if plan:
            new_xml = _apply_image_plan_to_xml(new_xml, plan)
        if new_xml == xml:
            return docx_bytes
        encoded = new_xml.encode("utf-8")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                if info.filename == "word/document.xml":
                    data = encoded
                else:
                    data = zin.read(info.filename)
                zout.writestr(info, data)
        return buffer.getvalue()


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
    """Assign ``ficha-<n>`` ids to ficha headers and wire internal links.

    Ficha headers are the Header blocks preceded by an ``@@FICHA:<n>@@``
    marker paragraph emitted by ``assemble_markdown``; this keeps body
    subheadings (which share Word heading levels with nested fichas) out of
    the anchor mapping.
    """
    blocks = ast.get("blocks")
    if not isinstance(blocks, list):
        return
    anchors: dict[int, str] = {}
    kept: list[Any] = []
    pending_index: int | None = None
    for block in blocks:
        if isinstance(block, dict) and block.get("t") == "Para":
            inlines = block.get("c")
            if (
                isinstance(inlines, list)
                and len(inlines) == 1
                and isinstance(inlines[0], dict)
                and inlines[0].get("t") == "Str"
            ):
                marker_match = _FICHA_MARKER_RE.match(
                    str(inlines[0].get("c", ""))
                )
                if marker_match is not None:
                    pending_index = int(marker_match.group(1))
                    continue
        if (
            pending_index is not None
            and isinstance(block, dict)
            and block.get("t") == "Header"
        ):
            payload = block.get("c")
            if isinstance(payload, list) and len(payload) >= 2:
                anchor = f"ficha-{pending_index}"
                attr = payload[1]
                if isinstance(attr, list) and attr:
                    attr[0] = anchor
                anchors[pending_index] = anchor
            pending_index = None
        kept.append(block)
    ast["blocks"] = kept
    _walk_replace_connections(kept, fichas, anchors)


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
    markdown, connections = assemble_markdown(fichas, language=lang)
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
    image_plan = prepare_images_in_ast(ast, resolve_image)

    toc_depth = max((ficha.level for ficha in fichas), default=2)
    toc_depth = max(2, min(6, toc_depth))
    args = [
        "-f",
        "json",
        "-t",
        "docx",
        "--toc",
        f"--toc-depth={toc_depth}",
        "--metadata",
        f"title={world_name}",
        "--metadata",
        f"toc-title={TOC_TITLES[lang]}",
    ]
    for rp in resource_paths or []:
        args += ["--resource-path", Path(rp).as_posix()]
    args += ["-o", "-"]
    docx_bytes = _run_pandoc(
        pandoc,
        args,
        json.dumps(ast, ensure_ascii=False).encode("utf-8"),
        timeout=timeout,
    )
    return _postprocess_docx(docx_bytes, image_plan)


__all__ = [
    "CONNECTIONS_LABELS",
    "Ficha",
    "IMAGE_PRESET_BOXES_CM",
    "PANDOC_WORLD_TIMEOUT_SECONDS",
    "SECTION_LABELS",
    "SECTION_ORDER",
    "TOC_TITLES",
    "assemble_markdown",
    "assign_anchors_and_links",
    "collect_fichas",
    "export_world_docx",
    "fit_image_dimension_cm",
    "parse_image_suffix",
    "prepare_images_in_ast",
    "resolve_connections",
]
