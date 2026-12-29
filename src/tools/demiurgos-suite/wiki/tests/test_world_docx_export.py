# -*- coding: utf-8 -*-
"""Whole-world DOCX export (S1–S6, S9): assembly, connections, anchors, pandoc."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest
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
    markdown, connections = wdx.assemble_markdown(
        fichas, resolve_image=resolve_image, language="es"
    )

    assert markdown.index("# Lore") < markdown.index("# Personajes")
    assert markdown.index("# Personajes") < markdown.index("# Referencias")
    assert "## Alfa" in markdown
    assert "# Alfa\n" not in markdown.replace("## Alfa\n", "")
    assert "#### Subtítulo" in markdown
    assert "\n## Subtítulo\n" not in markdown
    assert f"![foto](<{resolved_image.as_posix()}>)"
    assert "#center-lg" not in markdown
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
        wdx.collect_fichas(world), resolve_image=lambda _src: None, language="en"
    )
    assert "# Lore" in markdown
    assert "# Characters" in markdown
    assert "# References" in markdown
    assert "**Connections**" in markdown
    assert "Conexiones" not in markdown


def test_assemble_markdown_empty_when_world_has_no_fichas(tmp_path: Path) -> None:
    markdown, connections = wdx.assemble_markdown(
        [], resolve_image=lambda _src: None
    )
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
    markdown, connections = wdx.assemble_markdown(
        fichas, resolve_image=lambda _src: None
    )
    # Duplicate title "Ficha" resolves deterministically to the first match.
    assert connections[0] == [1]

    ast = {
        "pandoc-api-version": [1, 23],
        "meta": {},
        "blocks": [
            {"t": "Header", "c": [1, ["lore", [], []], [{"t": "Str", "c": "Lore"}]]},
            {"t": "Header", "c": [2, ["teón-el-cartógrafo", [], []], [{"t": "Str", "c": "Teón"}]]},
            {"t": "Header", "c": [2, ["ficha", [], []], [{"t": "Str", "c": "Ficha"}]]},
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
    first_ast = {
        "pandoc-api-version": [1, 23],
        "meta": {},
        "blocks": [
            {"t": "Header", "c": [1, ["lore", [], []], [{"t": "Str", "c": "Lore"}]]},
            {"t": "Header", "c": [2, ["alfa", [], []], [{"t": "Str", "c": "Alfa"}]]},
            {
                "t": "BulletList",
                "c": [[{"t": "Plain", "c": [{"t": "Str", "c": "@@CONN:1@@"}]}]],
            },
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
