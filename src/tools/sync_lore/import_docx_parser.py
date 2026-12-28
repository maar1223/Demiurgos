"""
import_docx_parser.py — Streaming DOCX image extraction with precise positioning.

Strategy seam for the world importer: reads the DOCX package directly with
``zipfile`` + ``lxml.etree.iterparse`` (bounded memory for large documents),
resolves ``r:embed`` relationships to ``word/media/*`` parts, and returns
ordered ``ImageEntry`` records carrying deterministic structural position
(heading context, paragraph/run/drawing counters, run char offset) plus
inline/anchor metadata. The converted Markdown is enriched with generated
image references at the matching heading/paragraph position, with a
deterministic document-order fallback and a diagnostic when no exact
converted location exists.

Design contract:
- ``anchor_type`` is the closed value ``inline | anchor``.
- Unsupported or unresolved records are never emitted as imported media;
  they produce actionable warnings and body analysis continues (fail-open).
- Header parts and SmartArt are detected as unsupported containers, warned
  about, and omitted from body extraction.
- ``.pdf`` stays on the legacy extractor path; the registry only knows the
  formats that implement the strategy seam (``.docx`` now, ``.epub``/``.odt``
  in Phase 2).
"""

from __future__ import annotations

import posixpath
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Protocol

from lxml import etree

from .schemas import ImageEntry

# ---------------------------------------------------------------------------
# OOXML namespaces
# ---------------------------------------------------------------------------

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_V_NS = "urn:schemas-microsoft-com:vml"
_O_NS = "urn:schemas-microsoft-com:office:office"
# Microsoft Word "Strict Open XML Document" (.docx) uses purl.oclc.org URIs
# for the same elements/attributes. Without these, a Strict Word file looks
# empty (no paragraphs, no drawings) and silently extracts zero images.
_W_NS_STRICT = "http://purl.oclc.org/ooxml/wordprocessingml/main"
_WP_NS_STRICT = "http://purl.oclc.org/ooxml/drawingml/wordprocessingDrawing"
_A_NS_STRICT = "http://purl.oclc.org/ooxml/drawingml/main"
_R_NS_STRICT = "http://purl.oclc.org/ooxml/officeDocument/relationships"
_SVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"

_W = f"{{{_W_NS}}}"
_WP = f"{{{_WP_NS}}}"
_A = f"{{{_A_NS}}}"
_R = f"{{{_R_NS}}}"
_V = f"{{{_V_NS}}}"
_O = f"{{{_O_NS}}}"
_W_STRICT = f"{{{_W_NS_STRICT}}}"
_WP_STRICT = f"{{{_WP_NS_STRICT}}}"
_A_STRICT = f"{{{_A_NS_STRICT}}}"
_SVG = f"{{{_SVG_NS}}}"

DOCUMENT_XML = "word/document.xml"
STYLES_XML = "word/styles.xml"
DOCUMENT_RELS = "word/_rels/document.xml.rels"
MEDIA_PREFIX = "word/media/"

_HEADER_RELS_RE = re.compile(r"^word/_rels/header\d*\.xml\.rels$")
_IMAGE_SUFFIXES = (
    ".png", ".jpg", ".jpeg", ".gif", ".bmp",
    ".tif", ".tiff", ".webp", ".svg", ".emf", ".wmf",
)

_TAG_P = (_W + "p", _W_STRICT + "p")
_TAG_R = (_W + "r", _W_STRICT + "r")
_TAG_T = (_W + "t", _W_STRICT + "t")
_TAG_PSTYLE = (_W + "pStyle", _W_STRICT + "pStyle")
_TAG_INLINE = (_WP + "inline", _WP_STRICT + "inline")
_TAG_ANCHOR = (_WP + "anchor", _WP_STRICT + "anchor")
_TAG_BLIP = (_A + "blip", _A_STRICT + "blip")
_TAG_STYLE = (_W + "style", _W_STRICT + "style")
_TAG_STYLE_NAME = (_W + "name", _W_STRICT + "name")

# Tags the streaming parse listens for. lxml discards every other element as
# it is parsed, so memory stays bounded without clearing the whole tree.
_ITERPARSE_TAGS = (
    *_TAG_P,
    *_TAG_R,
    *_TAG_T,
    *_TAG_PSTYLE,
    *_TAG_INLINE,
    *_TAG_ANCHOR,
    *_TAG_BLIP,
    # Word VML pictures (legacy/compatibility shapes): w:pict + v:imagedata
    # (r:id / o:relid) or a VML fill carrying an image relationship.
    _W + "pict",
    _W_STRICT + "pict",
    _V + "imagedata",
    _V + "fill",
    # Word SVG pictures: the <asvg:svgBlip r:embed> extension inside a:blip.
    _SVG + "svgBlip",
)


def _rel_attr(elem, name: str) -> str | None:
    """Read one relationship attribute from either OOXML namespace."""
    return elem.get(f"{{{_R_NS}}}{name}") or elem.get(
        f"{{{_R_NS_STRICT}}}{name}"
    )


def _w_attr(elem, name: str) -> str | None:
    """Read one WordprocessingML attribute from either OOXML namespace."""
    return elem.get(f"{{{_W_NS}}}{name}") or elem.get(
        f"{{{_W_NS_STRICT}}}{name}"
    )


def _load_style_names(zf: zipfile.ZipFile, members: set[str]) -> dict[str, str]:
    """Map localized Word styleId → built-in style name from styles.xml.

    Word localizes built-in style IDs in some documents (e.g. ``Ttulo1`` for
    Spanish) while ``styles.xml`` keeps the canonical name (``heading 1``).
    Resolving through this map keeps heading context correct for Word files.
    """
    if STYLES_XML not in members:
        return {}
    try:
        root = etree.fromstring(zf.read(STYLES_XML))
    except (etree.XMLSyntaxError, KeyError, OSError):
        return {}
    names: dict[str, str] = {}
    for style in root.iter():
        if style.tag not in _TAG_STYLE:
            continue
        style_id = _w_attr(style, "styleId")
        if not style_id:
            continue
        for child in style:
            if child.tag in _TAG_STYLE_NAME:
                style_name = _w_attr(child, "val")
                if style_name:
                    names[style_id] = style_name
                break
    return names

# ---------------------------------------------------------------------------
# Contracts
# ---------------------------------------------------------------------------


class ImageExtractionStrategy(Protocol):
    """Format strategy seam: extract positioned images from a source file.

    Implementations declare the extensions they own and return a typed
    ``ExtractionResult``; failures are reported through ``diagnostics`` and
    ``warnings`` so callers can keep body analysis fail-open.
    """

    extensions: frozenset[str]

    def extract(self, source: Path, converted_markdown: str = "") -> ExtractionResult: ...


@dataclass
class ExtractionResult:
    """Typed outcome of a format strategy run."""

    images: list[ImageEntry] = field(default_factory=list)
    markdown: str = ""
    diagnostics: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Extension-keyed strategy registry
# ---------------------------------------------------------------------------

_REGISTRY: dict[str, ImageExtractionStrategy] = {}


def register_strategy(strategy: ImageExtractionStrategy) -> None:
    """Register a strategy under its (lowercased) extensions."""
    for ext in strategy.extensions:
        _REGISTRY[ext.lower()] = strategy


def strategy_for(extension: str) -> ImageExtractionStrategy | None:
    """Return the strategy owning ``extension`` (e.g. ``".docx"``), or None."""
    return _REGISTRY.get(extension.lower())


def registered_extensions() -> frozenset[str]:
    """All extensions currently registered in the strategy registry."""
    return frozenset(_REGISTRY)


def extract_by_extension(source: Path, converted_markdown: str = "") -> ExtractionResult:
    """Dispatch a source file to its strategy by extension.

    Unsupported extensions (including ``.pdf``, which stays on the legacy
    extractor path) yield a typed unsupported result instead of entering the
    DOCX parser.
    """
    strategy = strategy_for(source.suffix)
    if strategy is None:
        return ExtractionResult(
            markdown=converted_markdown,
            diagnostics=[f"no image extraction strategy for '{source.suffix}'"],
        )
    return strategy.extract(source, converted_markdown)


# ---------------------------------------------------------------------------
# Relationship resolution and path safety
# ---------------------------------------------------------------------------


def _parse_relationships(rels_bytes: bytes) -> dict[str, str]:
    """Map relationship Id → target for a ``.rels`` part.

    External targets (``TargetMode="External"``) are skipped — they have no
    package member behind them.
    """
    root = etree.fromstring(rels_bytes)
    rels: dict[str, str] = {}
    for rel in root:
        if not isinstance(rel.tag, str):
            continue
        rid = rel.get("Id")
        target = rel.get("Target")
        if rid and target and rel.get("TargetMode") != "External":
            rels[rid] = target
    return rels


def _normalize_package_path(target: str) -> str | None:
    """Normalize an OPC relationship target into a safe package member path.

    OPC targets are relative to the part directory (``word/``); a leading
    ``/`` is package-relative. Returns ``None`` when the path escapes the
    package (``..`` traversal past the package root).
    """
    raw = target.replace("\\", "/").strip()
    if not raw:
        return None
    if raw.startswith("/"):
        candidate = PurePosixPath(raw.lstrip("/"))
    else:
        candidate = PurePosixPath("word") / raw
    depth = 0
    for part in candidate.parts:
        if part == "..":
            depth -= 1
            if depth < 0:
                return None
        elif part not in ("", "."):
            depth += 1
    if depth <= 0:
        return None
    return posixpath.normpath(candidate.as_posix())


# ---------------------------------------------------------------------------
# Heading helpers
# ---------------------------------------------------------------------------


def _is_heading_style(style: str) -> bool:
    """True when an OOXML ``w:pStyle`` value denotes a heading or title."""
    v = style.strip().lower()
    return v == "title" or "heading" in v


def _heading_level(style: str) -> int:
    """Heading level from a style value: ``Heading1`` → 1, ``Title`` → 1."""
    m = re.search(r"(\d+)\s*$", style)
    return int(m.group(1)) if m else 1


# ---------------------------------------------------------------------------
# DOCX strategy
# ---------------------------------------------------------------------------


class DocxImageExtractionStrategy:
    """Streaming DOCX image extraction with precise structural positioning."""

    extensions = frozenset({".docx"})

    def extract(self, source: Path, converted_markdown: str = "") -> ExtractionResult:
        """Open the DOCX package, extract positioned body images, enrich markdown."""
        if not source.exists():
            return ExtractionResult(
                markdown=converted_markdown,
                diagnostics=[f"source not found: {source}"],
            )
        try:
            zf = zipfile.ZipFile(str(source))
        except (zipfile.BadZipFile, OSError) as exc:
            return ExtractionResult(
                markdown=converted_markdown,
                diagnostics=[f"cannot open DOCX {source.name}: {exc}"],
            )

        with zf:
            warnings: list[str] = []
            diagnostics: list[str] = []
            members = set(zf.namelist())

            self._warn_unsupported_containers(zf, members, warnings)

            rels: dict[str, str] = {}
            if DOCUMENT_RELS not in members:
                warnings.append(
                    f"missing {DOCUMENT_RELS}: relationships cannot be resolved; "
                    "no images extracted from body"
                )
            else:
                try:
                    rels = _parse_relationships(zf.read(DOCUMENT_RELS))
                except etree.XMLSyntaxError as exc:
                    warnings.append(
                        f"malformed {DOCUMENT_RELS}: {exc}; no images extracted from body"
                    )

            images: list[ImageEntry] = []
            style_names = _load_style_names(zf, members)
            if DOCUMENT_XML not in members:
                warnings.append(f"missing {DOCUMENT_XML}: no body images extracted")
            else:
                try:
                    images = self._parse_document(
                        zf, members, rels, source.name, warnings,
                        style_names=style_names,
                    )
                except etree.XMLSyntaxError as exc:
                    warnings.append(
                        f"malformed {DOCUMENT_XML}: {exc}; no body images extracted"
                    )
                except zipfile.BadZipFile as exc:
                    warnings.append(f"unreadable DOCX package: {exc}")

            markdown, inject_diags = inject_image_refs(converted_markdown, images)
            diagnostics.extend(inject_diags)

            # A silent zero-image result on a package full of media hides a
            # format gap (e.g. an unrecognized shape). Surface it as actionable
            # context instead of pretending the document had no images.
            media_parts = [
                member for member in members
                if member.startswith(MEDIA_PREFIX)
                and PurePosixPath(member).suffix.lower() in _IMAGE_SUFFIXES
            ]
            if media_parts and not images:
                warnings.append(
                    f"{MEDIA_PREFIX} contains {len(media_parts)} image(s) but no "
                    "image references were recognized in document shapes; no "
                    "images extracted"
                )

            return ExtractionResult(
                images=images,
                markdown=markdown,
                diagnostics=diagnostics,
                warnings=warnings,
            )

    # -- streaming document.xml parse --------------------------------------

    def _parse_document(
        self,
        zf: zipfile.ZipFile,
        members: set[str],
        rels: dict[str, str],
        source_name: str,
        warnings: list[str],
        *,
        style_names: dict[str, str] | None = None,
    ) -> list[ImageEntry]:
        """Stream ``word/document.xml`` tracking paragraph/run/drawing state.

        Uses ``lxml.etree.iterparse`` with a tag filter: non-matching elements
        are discarded as they are parsed, and every matching element is
        cleared at its end event, keeping memory bounded for very large
        documents. ``r:embed`` references are captured at the ``a:blip``
        start event into a pending per-drawing list (the subtree is discarded
        before the drawing ends) and resolved when the ``wp:inline`` /
        ``wp:anchor`` end event fires.
        """
        images: list[ImageEntry] = []
        paragraph_index = -1
        run_index = -1
        drawing_index = 0
        run_char_count = 0
        paragraph_parts: list[str] = []
        paragraph_style: str | None = None
        heading_stack: list[str] = []
        pending_drawing: dict[str, object] | None = None
        pending_pict: dict[str, object] | None = None
        seen_run_images: set[tuple[int, int, str]] = set()

        def _resolve_pending(
            pending: dict[str, object], anchor_type: str
        ) -> None:
            # A drawing INSIDE a heading paragraph belongs to THAT heading:
            # the heading text is only pushed onto ``heading_stack`` when the
            # paragraph ENDS, which fires after its drawings resolve — so
            # compute the effective stack now (previous headings + this
            # paragraph's own text at its heading level).
            drawing_stack = heading_stack
            if paragraph_style and _is_heading_style(paragraph_style):
                level = max(1, _heading_level(paragraph_style))
                heading_text = "".join(paragraph_parts).strip()
                if heading_text:
                    drawing_stack = heading_stack[: level - 1] + [heading_text]
            self._resolve_drawing(
                zf=zf,
                anchor_type=anchor_type,
                r_ids=list(pending["r_ids"]),
                paragraph_index=paragraph_index,
                run_index=run_index,
                run_offset=run_char_count,
                drawing_index=max(0, drawing_index - 1),
                heading_stack=drawing_stack,
                paragraph_parts=paragraph_parts,
                source_name=source_name,
                members=members,
                rels=rels,
                images=images,
                warnings=warnings,
                seen_run_images=seen_run_images,
            )

        with zf.open(DOCUMENT_XML) as xml_stream:
            context = etree.iterparse(
                xml_stream, events=("start", "end"), tag=_ITERPARSE_TAGS
            )
            resolved_style_names = style_names or {}
            for event, elem in context:
                tag = elem.tag
                if event == "start":
                    if tag in _TAG_P:
                        paragraph_index += 1
                        run_index = -1
                        drawing_index = 0
                        run_char_count = 0
                        paragraph_parts = []
                        paragraph_style = None
                    elif tag in _TAG_R:
                        run_index += 1
                        run_char_count = 0
                    elif tag in _TAG_T:
                        text = elem.text or ""
                        paragraph_parts.append(text)
                        run_char_count += len(text)
                    elif tag in _TAG_PSTYLE:
                        raw_style = _w_attr(elem, "val")
                        paragraph_style = (
                            resolved_style_names.get(raw_style, raw_style)
                            if raw_style else None
                        )
                    elif tag in _TAG_INLINE or tag in _TAG_ANCHOR:
                        drawing_index += 1
                        pending_drawing = {
                            "anchor_type": "inline" if tag in _TAG_INLINE else "anchor",
                            "r_ids": [],
                        }
                    elif tag in _TAG_BLIP:
                        if pending_drawing is not None:
                            rid = _rel_attr(elem, "embed") or _rel_attr(
                                elem, "link"
                            )
                            if rid is not None:
                                r_ids = pending_drawing["r_ids"]
                                assert isinstance(r_ids, list)
                                r_ids.append(rid)
                    elif tag == _SVG + "svgBlip":
                        # Word SVG pictures: use the SVG only when the outer
                        # a:blip carried no raster fallback.
                        if pending_drawing is not None:
                            r_ids = pending_drawing["r_ids"]
                            assert isinstance(r_ids, list)
                            if not r_ids:
                                rid = _rel_attr(elem, "embed")
                                if rid is not None:
                                    r_ids.append(rid)
                    elif tag in (_W + "pict", _W_STRICT + "pict"):
                        drawing_index += 1
                        pending_pict = {"r_ids": []}
                    elif tag == _V + "imagedata":
                        if pending_pict is not None:
                            rid = (
                                _rel_attr(elem, "id")
                                or _rel_attr(elem, "embed")
                                or elem.get(_O + "relid")
                            )
                            if rid is not None:
                                r_ids = pending_pict["r_ids"]
                                assert isinstance(r_ids, list)
                                r_ids.append(rid)
                    elif tag == _V + "fill":
                        if pending_pict is not None:
                            rid = _rel_attr(elem, "id")
                            if rid is not None:
                                r_ids = pending_pict["r_ids"]
                                assert isinstance(r_ids, list)
                                if rid not in r_ids:
                                    r_ids.append(rid)
                else:  # end
                    if tag in _TAG_P:
                        text = "".join(paragraph_parts).strip()
                        if paragraph_style and _is_heading_style(paragraph_style):
                            level = max(1, _heading_level(paragraph_style))
                            heading_stack = heading_stack[: level - 1] + [text]
                    elif tag in _TAG_INLINE or tag in _TAG_ANCHOR:
                        if pending_drawing is not None:
                            _resolve_pending(
                                pending_drawing,
                                str(pending_drawing["anchor_type"]),
                            )
                        pending_drawing = None
                    elif tag in (_W + "pict", _W_STRICT + "pict"):
                        if pending_pict is not None:
                            _resolve_pending(pending_pict, "anchor")
                        pending_pict = None

                    # Bound memory: matching elements stay in the tree until
                    # their parent ends, so drop them and their already closed
                    # siblings once processed.
                    elem.clear()
                    while elem.getprevious() is not None:
                        parent = elem.getparent()
                        if parent is None:
                            break
                        del parent[0]

        return images

    # -- drawing resolution ------------------------------------------------

    def _resolve_drawing(
        self,
        *,
        zf: zipfile.ZipFile,
        anchor_type: str,
        r_ids: list[str | None],
        paragraph_index: int,
        run_index: int,
        run_offset: int,
        drawing_index: int,
        heading_stack: list[str],
        paragraph_parts: list[str],
        source_name: str,
        members: set[str],
        rels: dict[str, str],
        images: list[ImageEntry],
        warnings: list[str],
        seen_run_images: set[tuple[int, int, str]] | None = None,
    ) -> None:
        """Resolve every captured ``r:embed`` reference into an ImageEntry."""
        if not r_ids:
            return  # chart/shape drawing without a raster — not an image

        section_context = "".join(paragraph_parts).strip()[:200]
        heading_path = " > ".join(h for h in heading_stack if h)
        if not section_context and heading_stack:
            section_context = heading_stack[-1]
        structural_path = (
            f"body/p[{paragraph_index}]/r[{run_index}]/{anchor_type}[{drawing_index}]"
        )

        successes = 0
        failures: list[str] = []
        for rid in r_ids:
            if rid is None:
                failures.append("linked (external) image is not embedded; skipped")
                continue

            target = rels.get(rid)
            if target is None:
                failures.append(f"relationship rId '{rid}' not found; skipped")
                continue

            member = _normalize_package_path(target)
            if member is None:
                failures.append(
                    f"relationship rId '{rid}' escapes the package ('{target}'); skipped"
                )
                continue
            if not member.startswith(MEDIA_PREFIX):
                failures.append(
                    f"relationship rId '{rid}' resolves outside {MEDIA_PREFIX} "
                    f"('{target}'); skipped"
                )
                continue
            if member not in members:
                failures.append(f"media part '{member}' missing from package; skipped")
                continue

            # AlternateContent can carry the same picture twice (DrawingML
            # Choice + VML Fallback) in one run; keep the first resolution.
            dedupe_key = (paragraph_index, run_index, member)
            if seen_run_images is not None:
                if dedupe_key in seen_run_images:
                    continue
                seen_run_images.add(dedupe_key)

            try:
                image_bytes = zf.read(member)
            except Exception as exc:
                failures.append(f"failed to read '{member}': {exc}; skipped")
                continue

            images.append(
                ImageEntry(
                    id=str(uuid.uuid4()),
                    source_file=source_name,
                    context_text=section_context,
                    filename=_unique_filename(
                        _readable_stem(heading_path, PurePosixPath(member).stem),
                        PurePosixPath(member).suffix or ".png",
                        images,
                    ),
                    image_bytes=image_bytes,
                    document_order=len(images) + 1,
                    paragraph_index=paragraph_index,
                    run_index=run_index,
                    run_offset=run_offset,
                    drawing_index=drawing_index,
                    anchor_type=anchor_type,
                    structural_path=structural_path,
                    heading_path=heading_path,
                    section_context=section_context,
                )
            )
            successes += 1

        if failures and successes:
            # Partial failure inside one drawing: attach the note to the
            # entries that did resolve so the failure stays actionable.
            for img in images[-successes:]:
                img.warnings.extend(failures)
        elif failures:
            warnings.extend(failures)

    # -- unsupported containers --------------------------------------------

    def _warn_unsupported_containers(
        self, zf: zipfile.ZipFile, members: set[str], warnings: list[str]
    ) -> None:
        """Emit actionable warnings for header images and SmartArt diagrams."""
        for part in sorted(m for m in members if _HEADER_RELS_RE.match(m)):
            try:
                rels = _parse_relationships(zf.read(part))
            except (etree.XMLSyntaxError, KeyError) as exc:
                warnings.append(f"header relationships '{part}' unreadable: {exc}")
                continue
            image_targets = sorted(
                t for t in rels.values() if t.lower().endswith(_IMAGE_SUFFIXES)
            )
            if image_targets:
                shown = ", ".join(image_targets[:3])
                more = "..." if len(image_targets) > 3 else ""
                warnings.append(
                    f"header part '{part}' embeds {len(image_targets)} image(s) "
                    f"({shown}{more}) — headers are not supported; skipped"
                )
        for part in sorted(m for m in members if m.startswith("word/diagrams/")):
            warnings.append(
                f"SmartArt diagram '{part}' is not supported; skipped"
            )


# ---------------------------------------------------------------------------
# Markdown reference injection
# ---------------------------------------------------------------------------


def _normalize_heading(text: str) -> str:
    """Normalized heading text for matching: markdown image refs dropped,
    lowercased, collapsed spaces, and emphasis/inline markers stripped.

    markitdown wraps docx headings in bold (``## **Sold (Nivel 1)**``) and —
    when the docx heading paragraph embeds an image — glues its reference to
    the heading line (``# **Áyagars | Reptiles Vibrantes**![](data:...)``).
    Both the ``*``/``_``/inline markers AND the ``![alt](dest)`` image ref
    must be stripped so the converted heading matches the docx-parser
    ``heading_path`` component (``Áyagars | Reptiles Vibrantes``) instead of
    every image falling through to "no markdown heading match" and being
    dumped at the end of the document.
    """
    cleaned = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    cleaned = re.sub(r"[*_`~]", "", cleaned)
    return " ".join(cleaned.strip().lower().split())


def _is_heading_line(line: str) -> bool:
    """True when a Markdown line is an ATX heading."""
    return bool(re.match(r"^\s{0,3}#{1,6}\s", line))


def _markdown_heading_spans(lines: list[str]) -> list[tuple[int, int, str, int]]:
    """Return ``(line_index, level, normalized_text, span_end)`` per heading.

    ``span_end`` is the first line that starts a heading of the same or a
    higher level (or the end of the document).
    """
    heads: list[tuple[int, int, str]] = []
    for i, line in enumerate(lines):
        m = re.match(r"^\s{0,3}(#{1,6})\s+(.*)$", line)
        if m:
            heads.append((i, len(m.group(1)), _normalize_heading(m.group(2))))
    spans: list[tuple[int, int, str, int]] = []
    for idx, (i, lvl, text) in enumerate(heads):
        end = len(lines)
        for j in range(idx + 1, len(heads)):
            if heads[j][1] <= lvl:
                end = heads[j][0]
                break
        spans.append((i, lvl, text, end))
    return spans


def _markdown_heading_paths(
    headings: list[tuple[int, int, str, int]],
) -> list[str]:
    """Ancestry-qualified normalized path per markdown heading span.

    Each path is the ``" > "``-joined chain of ancestor heading texts (same
    semantics as the DOCX parser's ``heading_stack``: a heading attaches
    under the nearest preceding heading of strictly smaller level). Matching
    an image against the FULL path — not only its deepest component — keeps
    repeated child headings (``Forma Base`` under every Stal) landing in
    THEIR OWN section instead of all resolving to the first match (BUG 2).
    """
    stack: list[tuple[int, str]] = []
    paths: list[str] = []
    for _line_idx, level, text, _end in headings:
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, text))
        paths.append(" > ".join(component for _lvl, component in stack))
    return paths


def _lcs_len(a: list[str], b: list[str]) -> int:
    """Length of the longest common subsequence of two component chains.

    Components are compared after ``_normalize_heading``, so both chains are
    already lowercase and marker-free. Used to rank candidate headings for an
    image: markitdown can flatten a docx heading level (``Forma Base >
    Forma Descentrada`` in the DOCX becomes two sibling ``####`` headings in
    the markdown) or insert intermediate levels, so exact chain equality is
    too strict — the ranking tolerates dropped/extra components on either
    side while still preferring the chain that shares the MOST ancestors.
    """
    m, n = len(a), len(b)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            if a[i - 1] == b[j - 1]:
                dp[i][j] = dp[i - 1][j - 1] + 1
            else:
                dp[i][j] = max(dp[i - 1][j], dp[i][j - 1])
    return dp[m][n]


def _match_heading_section(
    img_path: str,
    headings: list[tuple[int, int, str, int]],
    full_paths: list[str],
) -> int | None:
    """Best markdown heading index for an image's NORMALIZED heading path.

    Tolerant ancestry match: the image's deepest component must equal the
    heading's own normalized text, and candidate headings are ranked by how
    many of the image's components appear in the same order inside the
    heading's full ancestry path (``_lcs_len``). This keeps repeated child
    headings (``Forma Base`` under every Stal) landing in THEIR OWN section
    — the candidate whose ancestry contains the image's own ancestors wins —
    tolerates markitdown flattening or inserting intermediate levels, and
    still resolves unique leaf headings whose converted ancestry differs
    (only candidate). First occurrence wins ties (document order).
    """
    img_comps = [c for c in img_path.split(" > ") if c.strip()]
    if not img_comps:
        return None
    deepest = img_comps[-1]
    best_idx: int | None = None
    best_score = -1
    for idx, (full, (_i, _lvl, text, _end)) in enumerate(zip(full_paths, headings)):
        if text != deepest:
            continue
        md_comps = [c for c in full.split(" > ") if c.strip()]
        score = _lcs_len(img_comps, md_comps)
        if score > best_score:
            best_score, best_idx = score, idx
    return best_idx


# Characters that break filenames on Windows / markdown image destinations /
# URLs. They are dropped (not replaced) so readable names stay short.
_RE_ILLEGAL_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|()\[\]{}\x00-\x1f]')
_MAX_READABLE_STEM = 150


def _readable_stem(heading_path: str, fallback: str) -> str:
    """Derive a readable, filesystem/markdown-safe image stem from a heading path.

    Convention: ``_`` separates heading LEVELS (hierarchy) and ``-`` replaces the
    spaces within a heading's words — so an image under ``A > B`` becomes
    ``B_A`` (the image's own heading first, then its parent, read left-to-right).
    Illegal filename characters are dropped (no spaces, ``#``, ``|``,
    parentheses), keeping the name portable across exports and usable as a
    markdown image destination. Only the last two heading levels are kept (the
    image's own section + its immediate parent); a lone heading keeps just
    itself. Falls back to *fallback* when there is no heading at all.
    """
    components = [c.strip() for c in heading_path.split(" > ") if c.strip()]
    if not components:
        return fallback
    parts = components[-2:]  # [parent, child] in the ``a > b`` heading path
    # User-facing order: the image's own heading (child) first, then its parent.
    names = list(reversed(parts)) if len(parts) >= 2 else parts
    tokens = []
    for name in names:
        clean = _RE_ILLEGAL_FILENAME_CHARS.sub("", name)
        clean = re.sub(r"\s+", "-", clean).strip("-")
        if clean:
            tokens.append(clean)
    stem = "_".join(tokens)
    if not stem:
        return fallback
    return stem[:_MAX_READABLE_STEM].rstrip(" -_") or fallback


def _unique_filename(
    stem: str, suffix: str, images: list[ImageEntry]
) -> str:
    """Disambiguate *stem* against filenames already assigned to *images*.

    Two images under the same heading would otherwise collide in the gallery
    (the second is skipped as ``dest.exists()``). Append ``-2``, ``-3`` …
    (case-insensitive) so every file is both readable and unique.
    """
    existing = {PurePosixPath(i.filename or "").name.lower() for i in images}
    candidate = f"{stem}{suffix}"
    if candidate.lower() not in existing:
        return candidate
    n = 2
    while f"{stem}-{n}{suffix}".lower() in existing:
        n += 1
    return f"{stem}-{n}{suffix}"


def _image_ref(img: ImageEntry) -> str:
    """Markdown reference for a positioned image entry.

    Flat convention ``media/<filename>``: matches the spool layout
    (``<spool_dir>/media/<filename>``), the execution-time gallery lookup,
    and the media endpoint's importer path (``media/x.png`` →
    ``wiki/media/x.png``), so the written ficha renders without rewriting.
    """
    stem = PurePosixPath(img.filename or "image").stem
    return f"![{stem}](media/{img.filename})"


# A line that is EXACTLY one inline image reference (``![alt](dest)``) —
# used to isolate injected image refs on their own line (block isolation).
_RE_IMAGE_REF_LINE = re.compile(r"^!\[[^\]]*\]\([^)]*\)$")


def _isolate_image_ref_lines(lines: list[str]) -> list[str]:
    """Ensure every image reference line (``![alt](media/file)``) sits ALONE
    with a blank line BEFORE and AFTER (isolated block).

    Existing blank lines are reused — never duplicated: a reference that
    already sits next to a blank line keeps it. Two consecutive references
    receive exactly one blank line between them; a reference at the document
    start gets no leading blank (nothing to separate from) and a trailing
    reference gets a trailing blank (consistent "after" edge). Lines that
    embed an image inside prose (``text ![x](y) more``) are untouched.
    """
    out: list[str] = []
    n = len(lines)
    for i, line in enumerate(lines):
        if _RE_IMAGE_REF_LINE.match(line.strip()) is None:
            out.append(line)
            continue
        if out and out[-1].strip():
            out.append("")  # blank BEFORE (never duplicated)
        out.append(line)
        nxt = lines[i + 1].strip() if i + 1 < n else None
        if nxt is None or nxt:
            out.append("")  # blank AFTER (never duplicated)
    return out


def inject_image_refs(
    markdown: str, images: list[ImageEntry]
) -> tuple[str, list[str]]:
    """Inject ``![alt](media/filename)`` references into converted Markdown.

    Deterministic, line-based strategy:
    1. Each image is matched to the markdown heading whose ancestry path
       (``parent > child``) best matches the image ``heading_path`` —
       ``_match_heading_section`` requires the DEEPEST component to be equal
       and ranks candidates by how many of the image's ancestors appear in
       the same order in the heading's full path. Repeated child headings
       (``Forma Base`` under every Stal) therefore land in THEIR OWN Stal's
       section (never the first occurrence, BUG 2), while markitdown
       flattening/insertion of intermediate levels and unique leaf headings
       whose converted ancestry differs (``Dvex del Stal N``) still resolve.
    2. Within a section, refs are inserted after the section's paragraph lines
       in document order (one ref per paragraph). When the section runs out
       of paragraph lines, the remaining refs are appended at the section end
       with a diagnostic.
    3. Images without a heading match are appended at the end of the document
       in document order, with a diagnostic naming the missing heading.
    4. Every injected reference is isolated on its OWN line: a blank line
       before and after (existing blanks are reused, never duplicated), so
       each image renders as a standalone block in the ficha.

    Returns ``(updated_markdown, diagnostics)``.
    """
    if not images:
        return markdown, []
    if not markdown.strip():
        return "\n".join(_image_ref(i) for i in images), []

    diagnostics: list[str] = []
    lines = markdown.split("\n")
    headings = _markdown_heading_spans(lines)
    full_paths = _markdown_heading_paths(headings)

    sections: list[list[ImageEntry]] = [[] for _ in headings]
    unmatched: list[ImageEntry] = []
    for img in images:
        img_path = _normalize_heading(img.heading_path or "")
        section_idx = _match_heading_section(img_path, headings, full_paths)
        if section_idx is not None:
            sections[section_idx].append(img)
        else:
            unmatched.append(img)

    insertions: list[tuple[int, str]] = []  # (line index to insert AFTER, ref)
    for idx, section_images in enumerate(sections):
        if not section_images:
            continue
        h_idx, _lvl, text, span_end = headings[idx]
        para_lines = [
            i
            for i in range(h_idx + 1, span_end)
            if lines[i].strip() and not _is_heading_line(lines[i])
        ]
        for n, img in enumerate(section_images):
            ref = _image_ref(img)
            if n < len(para_lines):
                insertions.append((para_lines[n], ref))
            else:
                diagnostics.append(
                    f"image {img.document_order} ('{img.filename}'): no exact paragraph "
                    f"position in section '{text}'; appended at section end"
                )
                insertions.append((span_end - 1, ref))

    for img in unmatched:
        diagnostics.append(
            f"image {img.document_order} ('{img.filename}'): no markdown heading match "
            f"for '{img.heading_path or '(no heading)'}'; appended in document order"
        )
        insertions.append((len(lines) - 1, _image_ref(img)))

    # Insert from the end backwards so earlier line indices stay valid.
    for line_idx, ref in sorted(insertions, key=lambda x: x[0], reverse=True):
        lines.insert(line_idx + 1, ref)

    # Isolate every injected image reference on its own line: a blank line
    # before and after (block isolation; existing blanks are never duplicated).
    lines = _isolate_image_ref_lines(lines)

    return "\n".join(lines), diagnostics


# Register the DOCX strategy at import time.
register_strategy(DocxImageExtractionStrategy())