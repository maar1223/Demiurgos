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
        "---\ntitle: Ganic\n---\n# Ganic\n\nViejo.\n", encoding="utf-8"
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
