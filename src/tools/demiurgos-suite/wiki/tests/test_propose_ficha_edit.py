"""Tests for the product MCP tool ``propose_ficha_edit`` (never writes)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

import graph_mcp_server
from edit_proposals import load_proposals


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    mundos = tmp_path / "mundos"
    root = mundos / "Vibrantes"
    (root / "personajes").mkdir(parents=True)
    (root / "personajes" / "ganic.md").write_text(
        "---\ntitle: Ganic\n---\n# Ganic\n\nViejo.\n",
        encoding="utf-8",
        newline="\n",
    )
    monkeypatch.setattr(graph_mcp_server, "_MUNDOS_PATH", mundos)
    monkeypatch.setattr(graph_mcp_server, "_DEFAULT_WORLD", "Vibrantes")
    return root


def test_existing_file_records_a_pending_proposal(world: Path) -> None:
    content = "---\ntitle: Ganic\n---\n# Ganic\n\nNuevo.\n"

    result = graph_mcp_server.propose_ficha_edit(
        "personajes/ganic.md", content, "Update the body."
    )

    assert result["status"] == "pending"
    proposals = load_proposals(world)
    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal.is_new_file is False
    assert proposal.target == "personajes/ganic.md"
    assert proposal.base_revision == hashlib.sha256(
        (world / "personajes" / "ganic.md").read_bytes()
    ).hexdigest()
    assert proposal.proposed_content == content


def test_existing_file_preserves_on_disk_frontmatter(world: Path) -> None:
    current = (
        "---\n"
        "type: Personaje\n"
        "schema_version: 1\n"
        "id: ganic\n"
        "title: Ganic\n"
        "status: proposed\n"
        "provenance:\n"
        "- semantic:run:one\n"
        "relaciones:\n"
        "- hesia-viltri\n"
        "---\n"
        "# Ganic\n\nViejo.\n"
    )
    (world / "personajes" / "ganic.md").write_text(
        current, encoding="utf-8", newline="\n"
    )
    body = "# Ganic\n\nNuevo.\n"

    result = graph_mcp_server.propose_ficha_edit(
        "personajes/ganic.md", body, "Update the body."
    )

    assert result["status"] == "pending"
    proposal = load_proposals(world)[0]
    frontmatter = current[: current.index("# Ganic")]
    assert proposal.proposed_content == frontmatter + body
    for preserved in (
        "type: Personaje",
        "schema_version: 1",
        "id: ganic",
        "status: proposed",
        "semantic:run:one",
        "- hesia-viltri",
    ):
        assert preserved in proposal.proposed_content
    assert proposal.proposed_digest == hashlib.sha256(
        (frontmatter + body).encode("utf-8")
    ).hexdigest()


def test_existing_file_discards_the_model_frontmatter(world: Path) -> None:
    current = (
        "---\ntype: Personaje\nid: ganic\nrelaciones:\n- hesia-viltri\n---\n"
        "# Ganic\n\nViejo.\n"
    )
    (world / "personajes" / "ganic.md").write_text(
        current, encoding="utf-8", newline="\n"
    )
    model_payload = (
        "---\ntype: personaje\nmundo: Vibrantes\ncanon_state: canon\n---\n"
        "# Ganic\n\nNuevo.\n"
    )

    result = graph_mcp_server.propose_ficha_edit(
        "personajes/ganic.md", model_payload, "Update the body."
    )

    assert result["status"] == "pending"
    proposal = load_proposals(world)[0]
    on_disk_frontmatter = current[: current.index("# Ganic")]
    assert proposal.proposed_content == on_disk_frontmatter + "# Ganic\n\nNuevo.\n"
    assert "id: ganic" in proposal.proposed_content
    assert "canon_state" not in proposal.proposed_content
    assert "mundo: Vibrantes" not in proposal.proposed_content


def test_existing_file_rejects_a_frontmatter_only_payload(world: Path) -> None:
    assert "error" in graph_mcp_server.propose_ficha_edit(
        "personajes/ganic.md", "---\ntitle: Ganic\n---\n", "r"
    )
    assert load_proposals(world) == []


def test_new_file_keeps_the_full_content(world: Path) -> None:
    content = "---\ntype: Personaje\ntitle: Nuevo\n---\n# Nuevo\n"

    result = graph_mcp_server.propose_ficha_edit(
        "lore/nuevo.md", content, "Create it."
    )

    assert result["status"] == "pending"
    proposal = load_proposals(world)[0]
    assert proposal.is_new_file is True
    assert proposal.proposed_content == content


def test_new_file_is_flagged_and_not_created(world: Path) -> None:
    result = graph_mcp_server.propose_ficha_edit(
        "lore/nuevo.md", "# Nuevo\n", "Create it."
    )

    assert result["status"] == "pending"
    proposal = load_proposals(world)[0]
    assert proposal.is_new_file is True
    assert proposal.base_revision == ""
    assert not (world / "lore" / "nuevo.md").exists()


def test_invalid_target_is_rejected_and_nothing_is_stored(world: Path) -> None:
    assert "error" in graph_mcp_server.propose_ficha_edit(
        "../etc/passwd.md", "# x", "bad"
    )
    assert "error" in graph_mcp_server.propose_ficha_edit(
        "media/x.md", "# x", "bad"
    )
    assert load_proposals(world) == []


def test_empty_content_is_rejected(world: Path) -> None:
    assert "error" in graph_mcp_server.propose_ficha_edit(
        "personajes/ganic.md", "   ", "r"
    )
    assert load_proposals(world) == []


def test_unknown_world_is_rejected(world: Path) -> None:
    assert "error" in graph_mcp_server.propose_ficha_edit(
        "personajes/ganic.md", "# x", "r", mundo="NoExiste"
    )
    assert load_proposals(world) == []
