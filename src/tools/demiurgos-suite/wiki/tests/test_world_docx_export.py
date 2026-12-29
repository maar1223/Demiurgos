# -*- coding: utf-8 -*-
"""Whole-world DOCX export (S1–S6, S9): assembly, connections, anchors, pandoc."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image
from fastapi.testclient import TestClient

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
_SUITE = _WIKI.parent
for _p in (str(_WIKI), str(_SUITE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import api_server  # noqa: E402
import pandoc_runtime  # noqa: E402
import world_docx_export as wdx  # noqa: E402


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _minimal_docx_bytes() -> bytes:
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body>'
        "<w:p><w:r><w:t>body</w:t></w:r></w:p>"
        "<w:sectPr/></w:body></w:document>"
    )
    buf = io.BytesIO()
    info = zipfile.ZipInfo("word/document.xml", date_time=(2020, 1, 1, 0, 0, 0))
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(info, document)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# collect_fichas: sections, tree order, exclusions, title fallback
# ---------------------------------------------------------------------------


def test_collect_fichas_orders_sections_respects_manifest_and_excludes_internal(
    tmp_path: Path,
) -> None:
    world = tmp_path / "world"
    _write(
        world / "lore" / "_order.json",
        json.dumps(["dos.md", "sub/uno.md"]) + "\n",
    )
    _write(
        world / "lore" / "dos.md",
        "---\ntitle: Dos\ntype: lugar\n---\n# Dos\n\nCuerpo de Dos.\n",
    )
    _write(world / "lore" / "sub" / "uno.md", "# Uno\n\nCuerpo de Uno.\n")
    _write(world / "lore" / "extra.md", "\nSin frontmatter ni encabezado.\n")
    # Excluded: internal/hidden/underscore entries, non-markdown and symlinks.
    _write(world / "lore" / "_oculto.md", "# Oculto\n")
    _write(world / "lore" / ".history" / "viejo.md", "# Viejo\n")
    _write(world / "lore" / ".relations" / "rechazado.md", "# No\n")
    _write(world / "lore" / "notas.txt", "texto\n")
    (world / "lore" / "imagen.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (world / "lore" / "link.md").symlink_to(world / "lore" / "dos.md")
    _write(world / "personajes" / "heroe.md", "---\ntitle: Héroe\n---\n# Héroe\n")
    _write(
        world / "referencias" / "ref.md",
        "---\ntitle: Ref\ngraph: false\n---\n# Ref\n",
    )

    fichas = wdx.collect_fichas(world)

    assert [f.path for f in fichas] == [
        "lore/dos.md",
        "lore/sub/uno.md",
        "lore/extra.md",
        "personajes/heroe.md",
        "referencias/ref.md",
    ]
    assert [f.section for f in fichas] == [
        "lore",
        "lore",
        "lore",
        "personajes",
        "referencias",
    ]
    assert [f.title for f in fichas] == ["Dos", "Uno", "extra", "Héroe", "Ref"]
    assert [f.index for f in fichas] == [0, 1, 2, 3, 4]
    assert "title: Dos" not in fichas[0].body
    assert "# Dos" in fichas[0].body
    assert fichas[4].frontmatter.get("graph") is False


def test_bold_body_h1_matching_title_is_stripped(tmp_path: Path) -> None:
    world = tmp_path / "world"
    _write(
        world / "lore" / "origen.md",
        "---\ntitle: El Origen | Breve Historia\n---\n"
        "# **El Origen | Breve Historia**\n\nTexto.\n",
    )
    markdown, _ = wdx.assemble_markdown(wdx.collect_fichas(world))
    assert markdown.count("El Origen | Breve Historia") == 1
    assert "## El Origen | Breve Historia" in markdown
    assert "### **" not in markdown


def test_collect_fichas_nests_folders_with_matching_parent_ficha(
    tmp_path: Path,
) -> None:
    world = tmp_path / "world"
    _write(
        world / "lore" / "_order.json",
        json.dumps(
            [
                "padre/padre.md",
                "padre/hija.md",
                "padre/sub/sub.md",
                "padre/sub/nieta.md",
                "grupo/suelta.md",
            ]
        )
        + "\n",
    )
    _write(world / "lore" / "padre" / "padre.md", "---\ntitle: Padre\n---\n# Padre\n")
    _write(world / "lore" / "padre" / "hija.md", "---\ntitle: Hija\n---\n# Hija\n")
    _write(
        world / "lore" / "padre" / "sub" / "sub.md",
        "---\ntitle: Sub\n---\n# Sub\n",
    )
    _write(
        world / "lore" / "padre" / "sub" / "nieta.md",
        "---\ntitle: Nieta\n---\n# Nieta\n",
    )
    _write(
        world / "lore" / "grupo" / "suelta.md",
        "---\ntitle: Suelta\n---\n# Suelta\n",
    )

    fichas = wdx.collect_fichas(world)

    assert [(f.path, f.level) for f in fichas] == [
        ("lore/padre/padre.md", 2),
        ("lore/padre/hija.md", 3),
        ("lore/padre/sub/sub.md", 3),
        ("lore/padre/sub/nieta.md", 4),
        ("lore/grupo/suelta.md", 2),
    ]


def test_empty_heading_lines_are_dropped_from_body(tmp_path: Path) -> None:
    world = tmp_path / "world"
    _write(
        world / "lore" / "a.md",
        "---\ntitle: Alfa\n---\n"
        "# Alfa\n\nTexto.\n\n##\n\n## ****\n\n####\n\n### Válido\n\nMás.\n",
    )
    markdown, _ = wdx.assemble_markdown(wdx.collect_fichas(world))
    lines = [line.strip() for line in markdown.splitlines()]
    assert "##" not in lines
    assert "####" not in lines
    assert "## ****" not in lines
    assert "##### Válido" in lines


def test_collect_fichas_missing_sections_are_skipped(tmp_path: Path) -> None:
    world = tmp_path / "world"
    _write(world / "lore" / "a.md", "# A\n")
    assert [f.path for f in wdx.collect_fichas(world)] == ["lore/a.md"]


# ---------------------------------------------------------------------------
# assemble_markdown: headings, images, connections
# ---------------------------------------------------------------------------


def test_assemble_markdown_sections_demotion_images_and_connections(
    tmp_path: Path,
) -> None:
    world = tmp_path / "world"
    _write(
        world / "lore" / "alfa.md",
        "---\ntitle: Alfa\ntype: lugar\n---\n"
        "# Alfa\n\n"
        "## Subtítulo\n\n"
        "![foto](wiki/media/f.png#center-lg)\n\n"
        "Texto con [[Beta]], [[Beta|alias]], [[Fantasma]] y wiki://beta-id.\n\n"
        "```md\n# no tocar\n```\n",
    )
    _write(
        world / "personajes" / "beta.md",
        "---\ntitle: Beta\nid: beta-id\nrelaciones:\n  - '[[Alfa]]'\n  - '[[Fantasma]]'\n---\n"
        "# Beta\n\nCuerpo de Beta.\n",
    )
    _write(world / "referencias" / "ref.md", "---\ntitle: Ref\n---\n# Ref\n")
    resolved_image = Path("/abs/media/f.png")

    def resolve_image(src: str) -> Path | None:
        return resolved_image if src == "wiki/media/f.png" else None

    fichas = wdx.collect_fichas(world)
    markdown, connections = wdx.assemble_markdown(fichas, language="es")

    assert markdown.index("# Lore") < markdown.index("# Personajes")
    assert markdown.index("# Personajes") < markdown.index("# Referencias")
    assert "## Alfa" in markdown
    assert "# Alfa\n" not in markdown.replace("## Alfa\n", "")
    assert "#### Subtítulo" in markdown
    assert "\n## Subtítulo\n" not in markdown
    # Image suffix/path resolution moved to the AST pass (prepare_images_in_ast);
    # the assembled markdown keeps the original image reference.
    assert "![foto](wiki/media/f.png#center-lg)" in markdown
    assert "[[Beta]]" not in markdown
    assert "[[Beta|alias]]" not in markdown
    assert "Fantasma" in markdown  # unresolved wikilink degrades to text
    assert "type: lugar" not in markdown
    assert "# no tocar" in markdown  # fenced code untouched

    # Alfa -> Beta only once (duplicates and unresolvable target dropped).
    assert connections[0] == [1]
    # Beta -> Alfa only (frontmatter relaciones, self absent).
    assert connections[1] == [0]
    assert 2 not in connections
    assert markdown.count("**Conexiones**") == 2
    assert markdown.count("- @@CONN:1@@") == 1
    assert markdown.count("- @@CONN:0@@") == 1
    # Conexiones block appears before the next ficha heading.
    assert markdown.index("**Conexiones**") < markdown.index("## Beta")


def test_assemble_markdown_english_labels(tmp_path: Path) -> None:
    world = tmp_path / "world"
    _write(
        world / "lore" / "alfa.md",
        "---\ntitle: Alfa\n---\n# Alfa\n\n[[Beta]]\n",
    )
    _write(world / "personajes" / "beta.md", "---\ntitle: Beta\n---\n# Beta\n")
    _write(world / "referencias" / "ref.md", "---\ntitle: Ref\n---\n# Ref\n")

    markdown, _ = wdx.assemble_markdown(
        wdx.collect_fichas(world), language="en"
    )
    assert "# Lore" in markdown
    assert "# Characters" in markdown
    assert "# References" in markdown
    assert "**Connections**" in markdown
    assert "Conexiones" not in markdown


def test_assemble_markdown_empty_when_world_has_no_fichas(tmp_path: Path) -> None:
    markdown, connections = wdx.assemble_markdown([])
    assert markdown == ""
    assert connections == {}


# ---------------------------------------------------------------------------
# assign_anchors_and_links: unique ids, duplicate/accented titles
# ---------------------------------------------------------------------------


def test_assign_anchors_and_links_uses_unique_ids_and_titles(
    tmp_path: Path,
) -> None:
    world = tmp_path / "world"
    _write(
        world / "lore" / "a.md", "---\ntitle: Teón el cartógrafo\n---\n# Teón el cartógrafo\n\n[[Ficha]]\n"
    )
    _write(
        world / "lore" / "b.md", "---\ntitle: Ficha\n---\n# Ficha\n\n[[Teón el cartógrafo]]\n"
    )
    _write(
        world / "personajes" / "c.md", "---\ntitle: Ficha\n---\n# Ficha\n"
    )
    fichas = wdx.collect_fichas(world)
    markdown, connections = wdx.assemble_markdown(fichas)
    # Duplicate title "Ficha" resolves deterministically to the first match.
    assert connections[0] == [1]

    def marker(index: int) -> dict:
        return {"t": "Para", "c": [{"t": "Str", "c": f"@@FICHA:{index}@@"}]}

    ast = {
        "pandoc-api-version": [1, 23],
        "meta": {},
        "blocks": [
            {"t": "Header", "c": [1, ["lore", [], []], [{"t": "Str", "c": "Lore"}]]},
            marker(0),
            {"t": "Header", "c": [2, ["teón-el-cartógrafo", [], []], [{"t": "Str", "c": "Teón"}]]},
            marker(1),
            {"t": "Header", "c": [2, ["ficha", [], []], [{"t": "Str", "c": "Ficha"}]]},
            marker(2),
            {"t": "Header", "c": [2, ["ficha-1", [], []], [{"t": "Str", "c": "Ficha"}]]},
            {
                "t": "BulletList",
                "c": [[{"t": "Plain", "c": [{"t": "Str", "c": "@@CONN:1@@"}]}]],
            },
        ],
    }

    wdx.assign_anchors_and_links(ast, fichas)

    headers = [b for b in ast["blocks"] if b["t"] == "Header" and b["c"][0] == 2]
    anchors = [b["c"][1][0] for b in headers]
    assert anchors == ["ficha-0", "ficha-1", "ficha-2"]
    plain = ast["blocks"][4]["c"][0][0]["c"][0]
    assert plain["t"] == "Link"
    assert plain["c"][2] == ["#ficha-1", ""]
    label = " ".join(
        token["c"] if token["t"] == "Str" else " " for token in plain["c"][1]
    ).strip()
    assert label == "Ficha"
    assert markdown  # assembled document exists


# ---------------------------------------------------------------------------
# export_world_docx: pandoc two-pass invocation
# ---------------------------------------------------------------------------


def test_export_world_docx_runs_json_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = tmp_path / "world"
    _write(world / "lore" / "a.md", "---\ntitle: Alfa\n---\n# Alfa\n\n[[Beta]]\n")
    _write(world / "personajes" / "b.md", "---\ntitle: Beta\n---\n# Beta\n")
    def marker(index: int) -> dict:
        return {"t": "Para", "c": [{"t": "Str", "c": f"@@FICHA:{index}@@"}]}

    first_ast = {
        "pandoc-api-version": [1, 23],
        "meta": {},
        "blocks": [
            {"t": "Header", "c": [1, ["lore", [], []], [{"t": "Str", "c": "Lore"}]]},
            marker(0),
            {"t": "Header", "c": [2, ["alfa", [], []], [{"t": "Str", "c": "Alfa"}]]},
            {
                "t": "BulletList",
                "c": [[{"t": "Plain", "c": [{"t": "Str", "c": "@@CONN:1@@"}]}]],
            },
            marker(1),
            {"t": "Header", "c": [2, ["beta", [], []], [{"t": "Str", "c": "Beta"}]]},
        ],
    }
    docx_bytes = _minimal_docx_bytes()
    run = Mock(
        side_effect=[
            subprocess.CompletedProcess(["pandoc"], 0, stdout=json.dumps(first_ast).encode(), stderr=b""),
            subprocess.CompletedProcess(["pandoc"], 0, stdout=docx_bytes, stderr=b""),
        ]
    )
    monkeypatch.setattr(wdx, "subprocess", Mock(run=run, TimeoutExpired=subprocess.TimeoutExpired))

    result = wdx.export_world_docx(
        world,
        "Mundo Prueba",
        pandoc="/tools/pandoc",
        resolve_image=lambda _src: None,
        resource_paths=[tmp_path / "media"],
        language="es",
    )

    assert result == docx_bytes
    assert run.call_count == 2
    first_cmd = run.call_args_list[0].args[0]
    assert first_cmd == ["/tools/pandoc", "-f", "gfm", "-t", "json"]
    assert b"## Alfa" in run.call_args_list[0].kwargs["input"]

    second_cmd = run.call_args_list[1].args[0]
    assert second_cmd[:7] == [
        "/tools/pandoc",
        "-f",
        "json",
        "-t",
        "docx",
        "--toc",
        "--toc-depth=2",
    ]
    assert "--metadata" in second_cmd
    assert "title=Mundo Prueba" in second_cmd
    assert "toc-title=Contenido" in second_cmd
    assert "--resource-path" in second_cmd
    assert second_cmd[-2:] == ["-o", "-"]
    second_ast = json.loads(run.call_args_list[1].kwargs["input"].decode("utf-8"))
    second_headers = [
        b for b in second_ast["blocks"] if b["t"] == "Header" and b["c"][0] == 2
    ]
    assert [h["c"][1][0] for h in second_headers] == ["ficha-0", "ficha-1"]
    link = second_ast["blocks"][2]["c"][0][0]["c"][0]
    assert link["t"] == "Link"
    assert link["c"][2] == ["#ficha-1", ""]


def test_export_world_docx_raises_on_pandoc_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = tmp_path / "world"
    _write(world / "lore" / "a.md", "# A\n")
    run = Mock(
        return_value=subprocess.CompletedProcess(
            ["pandoc"], 1, stdout=b"", stderr=b"boom"
        )
    )
    monkeypatch.setattr(wdx, "subprocess", Mock(run=run, TimeoutExpired=subprocess.TimeoutExpired))
    with pytest.raises(RuntimeError, match="boom"):
        wdx.export_world_docx(
            world,
            "Mundo",
            pandoc="/tools/pandoc",
            resolve_image=lambda _src: None,
        )


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")
def test_export_world_docx_real_pandoc_links_and_bookmarks(
    tmp_path: Path,
) -> None:
    world = tmp_path / "world"
    _write(
        world / "lore" / "a.md",
        "---\ntitle: Teón el cartógrafo\n---\n# Teón el cartógrafo\n\nMira a [[Ficha]].\n",
    )
    _write(
        world / "personajes" / "b.md",
        "---\ntitle: Ficha\n---\n# Ficha\n\nVuelve a [[Teón el cartógrafo]].\n",
    )
    _write(world / "referencias" / "r.md", "---\ntitle: Ref\n---\n# Ref\n")

    data = wdx.export_world_docx(
        world,
        "Mundo Real",
        pandoc=shutil.which("pandoc") or "pandoc",
        resolve_image=lambda _src: None,
    )
    assert zipfile.is_zipfile(io.BytesIO(data))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    bookmarks = re.findall(r'<w:bookmarkStart[^>]*w:name="([^"]+)"', xml)
    anchors = re.findall(r'<w:hyperlink[^>]*w:anchor="([^"]+)"', xml)
    assert "ficha-0" in bookmarks and "ficha-1" in bookmarks
    assert "ficha-1" in anchors and "ficha-0" in anchors
    assert "Conexiones" in xml
    assert "Contenido" in xml  # localized TOC heading


# ---------------------------------------------------------------------------
# Image layout (S5/S10): suffix presets, contain fit, alignment, floats
# ---------------------------------------------------------------------------


def _write_test_image(path: Path, size: tuple[int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (120, 80, 40)).save(path)


def _image_node(src: str, alt: str = "img") -> dict:
    return {
        "t": "Image",
        "c": [["", [], []], [{"t": "Str", "c": alt}], [src, ""]],
    }


def test_parse_image_suffix_and_fit_dimension_rules() -> None:
    assert wdx.parse_image_suffix("wiki/media/foto.jpg#right-sm") == (
        "wiki/media/foto.jpg",
        "right",
        "sm",
        True,
    )
    assert wdx.parse_image_suffix("wiki/media/foto.jpg#center-lg") == (
        "wiki/media/foto.jpg",
        "center",
        "lg",
        True,
    )
    assert wdx.parse_image_suffix("wiki/media/foto.jpg#sm") == (
        "wiki/media/foto.jpg",
        None,
        "sm",
        True,
    )
    assert wdx.parse_image_suffix("wiki/media/foto.jpg#left") == (
        "wiki/media/foto.jpg",
        "left",
        "md",
        True,
    )
    assert wdx.parse_image_suffix("wiki/media/foto.jpg") == (
        "wiki/media/foto.jpg",
        None,
        "md",
        False,
    )
    assert wdx.parse_image_suffix("wiki/media/foto.jpg#blue") == (
        "wiki/media/foto.jpg#blue",
        None,
        "md",
        False,
    )

    landscape = (15.875, 10.582)
    assert wdx.fit_image_dimension_cm(landscape, "md", None) == ("width", "8.00cm")
    assert wdx.fit_image_dimension_cm((13.229, 26.458), "md", None) == (
        "height",
        "7.50cm",
    )
    assert wdx.fit_image_dimension_cm((2.646, 2.117), "md", None) == (
        "width",
        "2.65cm",
    )
    assert wdx.fit_image_dimension_cm(landscape, "lg", None) == (
        "height",
        "7.50cm",
    )
    assert wdx.fit_image_dimension_cm((13.229, 26.458), "sm", "right") == (
        "height",
        "4.00cm",
    )
    assert wdx.fit_image_dimension_cm(landscape, "lg", "right") == (
        "width",
        "6.40cm",
    )
    assert wdx.fit_image_dimension_cm(None, "md", None) == ("width", "8.00cm")
    assert wdx.fit_image_dimension_cm(None, "lg", "left") == ("width", "6.40cm")


def test_prepare_images_in_ast_sizes_resolves_and_replaces_missing(
    tmp_path: Path,
) -> None:
    media = tmp_path / "media"
    _write_test_image(media / "land.png", (600, 400))
    _write_test_image(media / "port.png", (500, 1000))
    _write_test_image(media / "small.png", (100, 80))
    paths = {
        name: media / name for name in ("land.png", "port.png", "small.png")
    }

    def resolve_image(src: str) -> Path | None:
        candidate = paths.get(Path(src).name)
        return candidate if candidate and candidate.is_file() else None

    ast = {
        "pandoc-api-version": [1, 23],
        "meta": {},
        "blocks": [
            {"t": "Para", "c": [_image_node("wiki/media/land.png")]},
            {
                "t": "Para",
                "c": [_image_node("wiki/media/port.png#right-sm")],
            },
            {"t": "Para", "c": [_image_node("wiki/media/land.png#sm")]},
            {"t": "Para", "c": [_image_node("wiki/media/small.png")]},
            {
                "t": "Para",
                "c": [_image_node("wiki/media/land.png#center-lg")],
            },
            {"t": "Para", "c": [_image_node("wiki/media/missing.png")]},
        ],
    }

    plan = wdx.prepare_images_in_ast(ast, resolve_image)

    assert plan == [
        {"align": "", "size": "md", "leading": False},
        {"align": "right", "size": "sm", "leading": False},
        {"align": "", "size": "sm", "leading": False},
        {"align": "", "size": "md", "leading": False},
        {"align": "center", "size": "lg", "leading": False},
    ]
    blocks = ast["blocks"]

    def node_of(index: int) -> dict:
        return blocks[index]["c"][0]

    expected_dims = [
        (0, "width", "8.00cm"),
        (1, "height", "4.00cm"),
        (2, "width", "4.00cm"),
        (3, "width", "2.65cm"),
        (4, "height", "7.50cm"),
    ]
    for index, dim_name, dim_value in expected_dims:
        node = node_of(index)
        assert node["t"] == "Image"
        assert node["c"][2][0] == paths[
            {0: "land.png", 1: "port.png", 2: "land.png", 3: "small.png", 4: "land.png"}[index]
        ].as_posix()
        assert node["c"][0][2] == [[dim_name, dim_value]]
    assert blocks[5]["c"][0] == {"t": "Str", "c": "[imagen no disponible]"}


def test_prepare_images_in_ast_marks_only_first_ficha_block_as_leading(
    tmp_path: Path,
) -> None:
    media = tmp_path / "media"
    _write_test_image(media / "port.png", (500, 1000))
    path = media / "port.png"

    def resolve(_src: str) -> Path:
        return path

    ast = {
        "blocks": [
            {
                "t": "Header",
                "c": [2, ["ficha-0", [], []], [{"t": "Str", "c": "Alfa"}]],
            },
            {"t": "Para", "c": [_image_node("wiki/media/port.png#right-sm")]},
            {"t": "Para", "c": [{"t": "Str", "c": "Texto"}]},
            {"t": "Para", "c": [_image_node("wiki/media/port.png#right-sm")]},
        ]
    }
    plan = wdx.prepare_images_in_ast(ast, resolve)
    assert [entry["leading"] for entry in plan] == [True, False]


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")
def test_export_world_docx_real_pandoc_leading_side_image_floats(
    tmp_path: Path,
) -> None:
    world = tmp_path / "world"
    media = world / "wiki" / "media"
    _write_test_image(media / "port.png", (500, 1000))
    _write(
        world / "lore" / "a.md",
        "---\ntitle: Alfa\n---\n# Alfa\n\n"
        "![portrait](wiki/media/port.png#right-sm)\n\n"
        "Texto largo de la ficha.\n",
    )

    def resolve_image(src: str) -> Path | None:
        candidate = media / Path(src).name
        return candidate if candidate.is_file() else None

    data = wdx.export_world_docx(
        world,
        "Mundo Flotante",
        pandoc=shutil.which("pandoc") or "pandoc",
        resolve_image=resolve_image,
    )
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    ET.fromstring(xml)
    anchors = re.findall(r"<wp:anchor\b[^>]*>.*?</wp:anchor>", xml, re.DOTALL)
    assert len(anchors) == 1
    assert "<wp:align>right</wp:align>" in anchors[0]
    assert '<wp:wrapSquare wrapText="bothSides"/>' in anchors[0]
    assert "<wp:inline" not in xml
    anchor_paragraph = next(
        paragraph
        for paragraph in re.findall(
            r"<w:p\b[^>]*>.*?</w:p>", xml, re.DOTALL
        )
        if "<wp:anchor" in paragraph
    )
    assert "<w:jc" not in anchor_paragraph


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")
def test_export_world_docx_real_pandoc_image_boxes_alignment_and_floats(
    tmp_path: Path,
) -> None:
    world = tmp_path / "world"
    media = world / "wiki" / "media"
    _write_test_image(media / "land.png", (600, 400))
    _write_test_image(media / "port.png", (500, 1000))
    _write_test_image(media / "small.png", (100, 80))
    _write(
        world / "lore" / "a.md",
        "---\ntitle: Alfa\n---\n# Alfa\n\n"
        "![landscape](wiki/media/land.png)\n\n"
        "![portrait](wiki/media/port.png#right-sm)\n\n"
        "Texto antes ![inline](wiki/media/land.png#sm) texto después.\n\n"
        "![tiny](wiki/media/small.png)\n\n"
        "![large](wiki/media/land.png#center-lg)\n",
    )

    def resolve_image(src: str) -> Path | None:
        candidate = media / Path(src).name
        return candidate if candidate.is_file() else None

    data = wdx.export_world_docx(
        world,
        "Mundo Imagenes",
        pandoc=shutil.which("pandoc") or "pandoc",
        resolve_image=resolve_image,
    )
    assert zipfile.is_zipfile(io.BytesIO(data))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    ET.fromstring(xml)  # well-formed XML

    extents = [
        (int(match.group(1)) / 360000, int(match.group(2)) / 360000)
        for match in re.finditer(
            r'<wp:extent cx="(\d+)" cy="(\d+)"\s*/>', xml
        )
    ]
    expected = [
        (8.0, 5.33),
        (2.0, 4.0),
        (4.0, 2.67),
        (2.65, 2.12),
        (11.25, 7.5),
    ]
    assert len(extents) == len(expected)
    for (width, height), (exp_w, exp_h) in zip(extents, expected):
        assert abs(width - exp_w) < 0.08, (extents, expected)
        assert abs(height - exp_h) < 0.08, (extents, expected)

    # No floating anchors: Word does not paginate anchored shapes and clips
    # them at the page edge, so every image stays inline and block-aligned.
    assert "<wp:anchor" not in xml
    assert len(re.findall(r"<wp:inline\b", xml)) == 5
    assert xml.count('<w:jc w:val="center"/>') == 3
    assert xml.count('<w:jc w:val="right"/>') == 1

    right_paragraph = next(
        paragraph
        for paragraph in re.findall(
            r"<w:p\b[^>]*>.*?</w:p>", xml, re.DOTALL
        )
        if '<w:jc w:val="right"/>' in paragraph
    )
    assert 'descr="portrait"' in right_paragraph


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")
def test_export_world_docx_real_pandoc_nested_folder_headings_and_breaks(
    tmp_path: Path,
) -> None:
    world = tmp_path / "world"
    _write(
        world / "lore" / "_order.json",
        json.dumps(
            [
                "padre/padre.md",
                "padre/hija.md",
                "padre/sub/sub.md",
                "padre/sub/nieta.md",
                "grupo/suelta.md",
            ]
        )
        + "\n",
    )
    _write(world / "lore" / "padre" / "padre.md", "---\ntitle: Padre\n---\n# Padre\n\nTexto.\n")
    _write(world / "lore" / "padre" / "hija.md", "---\ntitle: Hija\n---\n# Hija\n\nTexto.\n")
    _write(world / "lore" / "padre" / "sub" / "sub.md", "---\ntitle: Sub\n---\n# Sub\n\nTexto.\n")
    _write(world / "lore" / "padre" / "sub" / "nieta.md", "---\ntitle: Nieta\n---\n# Nieta\n\nTexto.\n")
    _write(world / "lore" / "grupo" / "suelta.md", "---\ntitle: Suelta\n---\n# Suelta\n\nTexto.\n")

    data = wdx.export_world_docx(
        world,
        "Mundo Jerarquia",
        pandoc=shutil.which("pandoc") or "pandoc",
        resolve_image=lambda _src: None,
    )
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    ET.fromstring(xml)

    headings: list[tuple[str, str, bool]] = []
    for paragraph in re.findall(r"<w:p\b[^>]*>.*?</w:p>", xml, re.DOTALL):
        style_match = re.search(
            r'<w:pStyle\b[^>]*\bw:val="(Heading[1-6])"[^>]*/>', paragraph
        )
        if style_match is None:
            continue
        text = "".join(
            re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", paragraph)
        )
        headings.append(
            (
                style_match.group(1),
                text,
                "<w:pageBreakBefore/>" in paragraph,
            )
        )

    assert headings == [
        ("Heading1", "Lore", True),
        ("Heading2", "Padre", False),
        ("Heading3", "Hija", True),
        ("Heading3", "Sub", True),
        ("Heading4", "Nieta", True),
        ("Heading2", "Suelta", True),
    ]
    assert 'w:dirty="true"' in xml  # TOC field present


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")
def test_export_world_docx_real_pandoc_page_breaks_per_ficha(
    tmp_path: Path,
) -> None:
    world = tmp_path / "world"
    _write(world / "lore" / "a.md", "---\ntitle: Alfa\n---\n# Alfa\n\nTexto.\n")
    _write(world / "lore" / "b.md", "---\ntitle: Beta\n---\n# Beta\n\nTexto.\n")
    _write(
        world / "personajes" / "p.md",
        "---\ntitle: Persona\n---\n# Persona\n\nTexto.\n",
    )
    _write(
        world / "referencias" / "r.md",
        "---\ntitle: Ref\n---\n# Ref\n\nTexto.\n",
    )

    data = wdx.export_world_docx(
        world,
        "Mundo Paginas",
        pandoc=shutil.which("pandoc") or "pandoc",
        resolve_image=lambda _src: None,
    )
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    ET.fromstring(xml)

    headings: list[tuple[str, str, bool]] = []
    for paragraph in re.findall(r"<w:p\b[^>]*>.*?</w:p>", xml, re.DOTALL):
        style_match = re.search(
            r'<w:pStyle\b[^>]*\bw:val="(Heading[12])"[^>]*/>', paragraph
        )
        if style_match is None:
            continue
        text = "".join(
            re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", paragraph)
        )
        headings.append(
            (
                style_match.group(1),
                text,
                "<w:pageBreakBefore/>" in paragraph,
            )
        )

    assert headings == [
        ("Heading1", "Lore", True),
        ("Heading2", "Alfa", False),
        ("Heading2", "Beta", True),
        ("Heading1", "Personajes", True),
        ("Heading2", "Persona", False),
        ("Heading1", "Referencias", True),
        ("Heading2", "Ref", False),
    ]


# ---------------------------------------------------------------------------
# HTTP routes — world export and pandoc prepare/status
# ---------------------------------------------------------------------------


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    mundos = tmp_path / "mundos"
    world = mundos / "Mundo"
    _write(
        world / "lore" / "a.md",
        "---\ntitle: Alfa\n---\n# Alfa\n\n[[Beta]]\n",
    )
    _write(world / "personajes" / "b.md", "---\ntitle: Beta\n---\n# Beta\n")
    monkeypatch.setattr(api_server, "MUNDOS_DIR", mundos)
    monkeypatch.setattr(api_server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(api_server, "STATE_DIR", tmp_path / "state")
    monkeypatch.delenv("DEMIURGOS_AUTH_MODE", raising=False)
    with api_server._local_session_lock:
        api_server._local_sessions.clear()
    return TestClient(api_server.app, client=("127.0.0.1", 50000))


def test_export_world_docx_route_returns_docx_and_forwards_options(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    docx_bytes = _minimal_docx_bytes()
    captured: dict[str, object] = {}

    def fake_export(world_dir, world_name, **kwargs):
        captured["world_dir"] = world_dir
        captured["world_name"] = world_name
        captured.update(kwargs)
        return docx_bytes

    monkeypatch.setattr(pandoc_runtime, "resolve_pandoc", lambda **_kw: Path("/usr/bin/pandoc"))
    monkeypatch.setattr(api_server.world_docx_export, "export_world_docx", fake_export)

    response = client.get("/api/Mundo/export/world.docx", params={"lang": "en"})

    assert response.status_code == 200
    assert response.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert 'filename="Mundo.docx"' in response.headers["content-disposition"]
    assert zipfile.is_zipfile(io.BytesIO(response.content))
    assert captured["world_name"] == "Mundo"
    assert Path(captured["world_dir"]).name == "Mundo"
    assert captured["pandoc"] == "/usr/bin/pandoc"
    assert captured["language"] == "en"
    assert callable(captured["resolve_image"])
    assert isinstance(captured["resource_paths"], list)


def test_export_world_docx_route_unknown_world_404(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(**_kw):
        raise AssertionError("pandoc must not be resolved for an unknown world")

    monkeypatch.setattr(pandoc_runtime, "resolve_pandoc", forbidden)
    response = client.get("/api/NoExiste/export/world.docx")
    assert response.status_code == 404


def test_export_world_docx_route_preparing_converter_returns_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    prepare = Mock(return_value={"state": "downloading"})
    monkeypatch.setattr(pandoc_runtime, "resolve_pandoc", lambda **_kw: None)
    monkeypatch.setattr(pandoc_runtime, "prepare_pandoc", prepare)
    response = client.get("/api/Mundo/export/world.docx")
    assert response.status_code == 503
    assert "conversor" in response.json()["detail"]
    prepare.assert_called_once()
    assert "install_root" in prepare.call_args.kwargs
    assert "state_dir" in prepare.call_args.kwargs


def test_pandoc_prepare_and_status_routes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    prepare = Mock(return_value={"state": "downloading"})
    status = Mock(return_value={"state": "ready"})
    monkeypatch.setattr(pandoc_runtime, "prepare_pandoc", prepare)
    monkeypatch.setattr(pandoc_runtime, "status_payload", status)

    prepared = client.post("/api/export/pandoc/prepare")
    assert prepared.status_code == 200
    assert prepared.json()["state"] == "downloading"
    prepare.assert_called_once()

    fetched = client.get("/api/export/pandoc/status")
    assert fetched.status_code == 200
    assert fetched.json()["state"] == "ready"
    status.assert_called_once()
