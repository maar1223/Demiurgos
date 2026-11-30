"""Tests for the pending ficha-edit proposal store (assistant-propose-ficha-edit)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import edit_proposals
from edit_proposals import (
    EditProposal,
    add_proposal,
    load_proposals,
    make_proposal,
    remove_proposal,
)


def _proposal(target: str = "personajes/ganic.md", *, created: int = 1000) -> EditProposal:
    return make_proposal(
        target,
        "a" * 64,
        "---\ntitle: Ganic\n---\n# Ganic\n",
        "Fix the year.",
        False,
        now_ms=created,
    )


def test_roundtrip_and_proposed_digest(tmp_path: Path) -> None:
    proposal = _proposal()

    add_proposal(tmp_path, proposal)
    loaded = load_proposals(tmp_path)

    assert len(loaded) == 1
    assert loaded[0].proposal_id == proposal.proposal_id
    assert loaded[0].proposed_content == proposal.proposed_content
    assert loaded[0].proposed_digest == hashlib.sha256(
        proposal.proposed_content.encode("utf-8")
    ).hexdigest()


def test_newer_proposal_for_the_same_target_wins(tmp_path: Path) -> None:
    add_proposal(tmp_path, _proposal(created=1000))
    newer = _proposal(created=2000)
    add_proposal(tmp_path, newer)

    loaded = load_proposals(tmp_path)

    assert [p.proposal_id for p in loaded] == [newer.proposal_id]


def test_different_targets_coexist_newest_first(tmp_path: Path) -> None:
    old = _proposal("lore/a.md", created=1000)
    new = _proposal("personajes/b.md", created=2000)
    add_proposal(tmp_path, old)
    add_proposal(tmp_path, new)

    loaded = load_proposals(tmp_path)

    assert [p.target for p in loaded] == ["personajes/b.md", "lore/a.md"]


def test_remove_proposal(tmp_path: Path) -> None:
    proposal = _proposal()
    add_proposal(tmp_path, proposal)

    removed = remove_proposal(tmp_path, proposal.proposal_id)
    assert removed is not None
    assert load_proposals(tmp_path) == []

    assert remove_proposal(tmp_path, "missing") is None


def test_corrupt_store_fails_open(tmp_path: Path) -> None:
    path = tmp_path / edit_proposals.STORE_DIR / edit_proposals.STORE_NAME
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")

    assert load_proposals(tmp_path) == []


def test_make_proposal_rejects_empty_content() -> None:
    try:
        make_proposal("personajes/x.md", "", "   ", "r", True)
    except ValueError:
        pass
    else:  # pragma: no cover - the assertion message is the point
        raise AssertionError("empty content must be rejected")


def test_store_is_atomic_json(tmp_path: Path) -> None:
    add_proposal(tmp_path, _proposal())
    path = tmp_path / edit_proposals.STORE_DIR / edit_proposals.STORE_NAME
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == edit_proposals.SCHEMA_VERSION
    assert isinstance(data["proposals"], list)
