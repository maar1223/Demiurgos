"""Tests for the MCP structure-proposal tool and index refresh on moves."""

from __future__ import annotations

from pathlib import Path

import pytest

import graph_mcp_server
import structure_proposals as sp
from wiki.graph_indexer import EntityGraphIndex


def _write_okf(world: Path, rel: str, name: str) -> Path:
    target = world / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"---\ntype: lugar\ntitle: {name}\n---\n# {name}\n", encoding="utf-8"
    )
    return target


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    mundos = tmp_path / "mundos"
    root = mundos / "Testworld"
    _write_okf(root, "lore/a.md", "Alpha")
    _write_okf(root, "lore/b.md", "Beta")
    monkeypatch.setattr(graph_mcp_server, "_MUNDOS_PATH", mundos)
    monkeypatch.setattr(graph_mcp_server, "_DEFAULT_WORLD", "Testworld")
    return root


def test_propose_structure_change_records_pending_and_never_writes(world: Path) -> None:
    result = graph_mcp_server.propose_structure_change(
        create_folders=["lore/geografia"],
        moves=[{"from": "lore/a.md", "to": "lore/geografia/a.md"}],
        rationale="Group the geography fichas.",
    )

    assert result["status"] == "pending"
    assert result["world"] == "Testworld"
    assert result["counts"] == {"create_folders": 1, "moves": 1}
    assert result["affected_files"] == 1
    assert not (world / "lore" / "geografia").exists()
    assert (world / "lore" / "a.md").exists()
    pending = sp.load_proposals(world)
    assert [p.proposal_id for p in pending] == [result["proposal_id"]]


def test_propose_structure_change_rejects_traversal_and_bad_targets(world: Path) -> None:
    bad_worlds = ["../Testworld", ".hidden", "Testworld/x"]
    for world_name in bad_worlds:
        result = graph_mcp_server.propose_structure_change(
            create_folders=["lore/x"], mundo=world_name
        )
        assert "error" in result
    assert graph_mcp_server.propose_structure_change(
        create_folders=[],
        moves=[{"from": "lore/../a.md", "to": "lore/x.md"}],
    ).get("error")
    assert graph_mcp_server.propose_structure_change(
        create_folders=[],
        moves=[{"from": "lore/a.md", "to": "personajes/a.md"}],
    ).get("error")
    assert graph_mcp_server.propose_structure_change(
        create_folders=[], moves=[], rationale="empty"
    ).get("error")


def test_index_refreshes_a_moved_file(world: Path) -> None:
    index = EntityGraphIndex(world.parent)
    assert index.build("Testworld") == 2
    assert index.get_entity("lore/a.md") is not None

    applied = sp.apply_proposal(
        world,
        sp.propose(
            world,
            "Testworld",
            moves=[{"from": "lore/a.md", "to": "lore/a-moved.md"}],
            rationale="move",
        ).proposal_id,
    )
    assert applied["success"] is True
    index._handle_moved(
        str(world / "lore" / "a.md"),
        str(world / "lore" / "a-moved.md"),
        "Testworld",
        is_directory=False,
    )
    assert index.get_entity("lore/a.md") is None
    assert index.get_entity("lore/a-moved.md") is not None


def test_index_rebuilds_after_a_directory_move(world: Path) -> None:
    index = EntityGraphIndex(world.parent)
    assert index.build("Testworld") == 2

    sp.apply_proposal(
        world,
        sp.propose(
            world,
            "Testworld",
            create_folders=["lore/geografia"],
            moves=[{"from": "lore/a.md", "to": "lore/geografia/a.md"}],
            rationale="move into folder",
        ).proposal_id,
    )
    index._handle_moved(
        str(world / "lore"), str(world / "lore"), "Testworld", is_directory=True
    )
    assert index.get_entity("lore/a.md") is None
    assert index.get_entity("lore/geografia/a.md") is not None
