"""Tests for structural (folder/move) proposals — propose, gate, apply, undo."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import structure_proposals as sp
from order_manifest import read_order, write_order


@pytest.fixture()
def world(tmp_path: Path) -> Path:
    root = tmp_path / "mundos" / "Testworld"
    (root / "lore" / "sub").mkdir(parents=True)
    (root / "personajes").mkdir(parents=True)
    (root / "lore" / "a.md").write_text("# A\n", encoding="utf-8")
    (root / "lore" / "b.md").write_text("# B\n", encoding="utf-8")
    (root / "lore" / "sub" / "c.md").write_text("# C\n", encoding="utf-8")
    (root / "personajes" / "p.md").write_text("# P\n", encoding="utf-8")
    return root


def _propose(world: Path, *, moves=None, create_folders=None, rationale="Organize"):
    return sp.propose(
        world,
        "Testworld",
        moves=moves or [],
        create_folders=create_folders or [],
        rationale=rationale,
    )


def test_propose_records_pending_without_touching_disk(world: Path) -> None:
    proposal = _propose(
        world,
        create_folders=["lore/geografia"],
        moves=[{"from": "lore/a.md", "to": "lore/geografia/a.md"}],
    )

    assert not (world / "lore" / "geografia").exists()
    assert (world / "lore" / "a.md").exists()
    pending = sp.load_proposals(world)
    assert [p.proposal_id for p in pending] == [proposal.proposal_id]
    assert pending[0].digest == proposal.digest
    assert pending[0].affected_files == 1
    stored = (world / ".structure" / "proposals.json").read_text(encoding="utf-8")
    assert proposal.proposal_id in stored


def test_two_proposals_with_the_same_target_coexist(world: Path) -> None:
    first = _propose(world, moves=[{"from": "lore/a.md", "to": "lore/a1.md"}])
    second = _propose(world, moves=[{"from": "lore/a.md", "to": "lore/a2.md"}])
    assert {p.proposal_id for p in sp.load_proposals(world)} == {
        first.proposal_id,
        second.proposal_id,
    }


@pytest.mark.parametrize(
    "bad",
    [
        "lore/../a.md",
        "/lore/a.md",
        "lore\\a.md",
        "lore/.hidden.md",
        "lore/_private.md",
        "lore/CON.md",
        "lore/a.md.",
        "lore/a.md ",
        "lore/cafe\u0301.md",  # NFD, must be NFC
        "lore/",
        "lore",
        "media/a.md",
        "otra/a.md",
        "lore/a:b.md",
    ],
)
def test_invalid_paths_are_rejected(world: Path, bad: str) -> None:
    with pytest.raises(sp.InvalidStructure):
        sp.validate_path(bad)


def test_cross_section_move_is_rejected(world: Path) -> None:
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore/a.md", "to": "personajes/a.md"}])


def test_section_root_move_is_rejected(world: Path) -> None:
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore", "to": "personajes/lore"}])


def test_non_markdown_file_cannot_be_moved(world: Path) -> None:
    (world / "lore" / "cover.png").write_bytes(b"png")
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore/cover.png", "to": "lore/geografia/cover.png"}])


def test_directory_with_non_markdown_child_cannot_be_moved(world: Path) -> None:
    (world / "lore" / "sub" / "img.png").write_bytes(b"png")
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore/sub", "to": "lore/sub2"}])


def test_symlink_source_is_rejected(world: Path) -> None:
    try:
        os.symlink(world / "lore" / "b.md", world / "lore" / "link.md")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unsupported")
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore/link.md", "to": "lore/link2.md"}])


def test_symlink_parent_is_rejected(world: Path) -> None:
    try:
        os.symlink(world / "personajes", world / "lore" / "linked")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unsupported")
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore/a.md", "to": "lore/linked/a.md"}])


def test_existing_destination_is_rejected(world: Path) -> None:
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore/a.md", "to": "lore/b.md"}])


def test_case_only_rename_is_rejected(world: Path) -> None:
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore/a.md", "to": "lore/A.md"}])


def test_case_insensitive_collision_with_existing_entry_is_rejected(world: Path) -> None:
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore/a.md", "to": "lore/B.md"}])


def test_too_many_operations_are_rejected(world: Path) -> None:
    creates = [f"lore/f{i}" for i in range(101)]
    with pytest.raises(sp.InvalidStructure):
        _propose(world, create_folders=creates)


def test_too_many_affected_files_are_rejected(world: Path) -> None:
    bulk = world / "lore" / "bulk"
    bulk.mkdir()
    for i in range(201):
        (bulk / f"f{i}.md").write_text("# x\n", encoding="utf-8")
    with pytest.raises(sp.InvalidStructure):
        _propose(world, moves=[{"from": "lore/bulk", "to": "lore/bulk2"}])


def test_confirmation_is_stale_when_source_content_changed(world: Path) -> None:
    proposal = _propose(world, moves=[{"from": "lore/a.md", "to": "lore/a2.md"}])
    (world / "lore" / "a.md").write_text("# changed\n", encoding="utf-8")
    with pytest.raises(sp.StaleStructure):
        sp.confirm_proposal(world, proposal.proposal_id)
    with pytest.raises(sp.StaleStructure):
        sp.apply_proposal(world, proposal.proposal_id)
    assert (world / "lore" / "a.md").exists()
    assert not (world / "lore" / "a2.md").exists()
    assert sp.get_proposal(world, proposal.proposal_id) is not None


def test_apply_moves_files_updates_order_and_records_history(world: Path) -> None:
    write_order(world / "lore", ["a.md", "b.md", "sub/c.md"])
    proposal = _propose(
        world,
        create_folders=["lore/geografia"],
        moves=[
            {"from": "lore/a.md", "to": "lore/geografia/a.md"},
            {"from": "lore/sub", "to": "lore/sub-moved"},
        ],
    )

    result = sp.apply_proposal(world, proposal.proposal_id)

    assert result["success"] is True
    assert (world / "lore" / "geografia" / "a.md").read_text(encoding="utf-8") == "# A\n"
    assert not (world / "lore" / "a.md").exists()
    assert (world / "lore" / "sub-moved" / "c.md").exists()
    assert not (world / "lore" / "sub").exists()
    assert read_order(world / "lore") == ["geografia/a.md", "b.md", "sub-moved/c.md"]
    assert sp.load_proposals(world) == []
    applied = sp.load_applied(world)
    assert [r["applied_id"] for r in applied] == [result["applied_id"]]
    assert applied[0]["proposal_id"] == proposal.proposal_id
    assert not (world / ".structure" / "journals" / f"{proposal.proposal_id}.json").exists()


def test_apply_rolls_back_every_step_on_failure(
    world: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proposal = _propose(
        world,
        create_folders=["lore/geografia"],
        moves=[
            {"from": "lore/a.md", "to": "lore/geografia/a.md"},
            {"from": "lore/b.md", "to": "lore/geografia/b.md"},
        ],
    )
    real_rename = os.rename
    calls = {"n": 0}

    def flaky_rename(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        return real_rename(src, dst)

    monkeypatch.setattr(sp.os, "rename", flaky_rename)

    with pytest.raises(sp.StructureError):
        sp.apply_proposal(world, proposal.proposal_id)

    assert (world / "lore" / "a.md").exists()
    assert (world / "lore" / "b.md").exists()
    assert not (world / "lore" / "geografia").exists()
    assert sp.get_proposal(world, proposal.proposal_id) is not None
    assert sp.load_applied(world) == []
    assert not (world / ".structure" / "journals" / f"{proposal.proposal_id}.json").exists()


def test_undo_restores_tree_and_order(world: Path) -> None:
    write_order(world / "lore", ["a.md", "b.md"])
    proposal = _propose(
        world,
        create_folders=["lore/geografia"],
        moves=[{"from": "lore/a.md", "to": "lore/geografia/a.md"}],
    )
    applied = sp.apply_proposal(world, proposal.proposal_id)

    undone = sp.undo_applied(world, applied["applied_id"])

    assert undone["success"] is True
    assert (world / "lore" / "a.md").exists()
    assert not (world / "lore" / "geografia").exists()
    assert read_order(world / "lore") == ["a.md", "b.md"]
    assert sp.load_applied(world)[0].get("undone_at_ms")


def test_undo_refuses_when_world_changed_after_apply(world: Path) -> None:
    proposal = _propose(
        world,
        create_folders=["lore/geografia"],
        moves=[{"from": "lore/a.md", "to": "lore/geografia/a.md"}],
    )
    applied = sp.apply_proposal(world, proposal.proposal_id)
    (world / "lore" / "geografia" / "a.md").write_text("# edited\n", encoding="utf-8")

    with pytest.raises(sp.StaleStructure):
        sp.undo_applied(world, applied["applied_id"])
    assert (world / "lore" / "geografia" / "a.md").exists()


def test_undo_refuses_second_time(world: Path) -> None:
    proposal = _propose(world, moves=[{"from": "lore/a.md", "to": "lore/a2.md"}])
    applied = sp.apply_proposal(world, proposal.proposal_id)
    sp.undo_applied(world, applied["applied_id"])
    with pytest.raises(sp.InvalidStructure):
        sp.undo_applied(world, applied["applied_id"])


def test_world_resolver_rejects_traversal_hidden_and_symlinks(tmp_path: Path) -> None:
    mundos = tmp_path / "mundos"
    (mundos / "OK").mkdir(parents=True)
    (mundos / ".hidden").mkdir()
    (mundos / "_private").mkdir()
    (mundos / "Ideas").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    assert sp.resolve_world_dir(mundos, "OK") == (mundos / "OK").resolve()
    for bad in ("../outside", ".hidden", "_private", "Ideas", "OK/..", "", "OK\\x"):
        with pytest.raises(sp.InvalidStructure):
            sp.resolve_world_dir(mundos, bad)
    try:
        os.symlink(outside, mundos / "linked")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unsupported")
    with pytest.raises(sp.InvalidStructure):
        sp.resolve_world_dir(mundos, "linked")


def test_remove_proposal_only_removes_that_id(world: Path) -> None:
    first = _propose(world, moves=[{"from": "lore/a.md", "to": "lore/a1.md"}])
    second = _propose(world, moves=[{"from": "lore/b.md", "to": "lore/b1.md"}])
    removed = sp.remove_proposal(world, first.proposal_id)
    assert removed is not None and removed.proposal_id == first.proposal_id
    assert [p.proposal_id for p in sp.load_proposals(world)] == [second.proposal_id]
