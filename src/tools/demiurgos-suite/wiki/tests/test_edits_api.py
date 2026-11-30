"""Tests for GET /api/{mundo}/edits/pending and POST /edits/dismiss (thin surface)."""

from __future__ import annotations

from pathlib import Path

import pytest

import api_server
from edit_proposals import make_proposal


def _proposal(target: str, created: int):
    return make_proposal(target, "a" * 64, "# x\n", "r", False, now_ms=created)


@pytest.fixture()
def world(tmp_path: Path) -> Path:
    root = tmp_path / "Vibrantes"
    root.mkdir()
    return root


def test_pending_filters_by_since_and_exposes_proposed_content(
    monkeypatch: pytest.MonkeyPatch, world: Path
) -> None:
    monkeypatch.setattr(api_server, "_resolve_mundo_dir", lambda _m: world)
    monkeypatch.setattr(
        api_server,
        "load_edit_proposals",
        lambda _p: [_proposal("lore/old.md", 1000), _proposal("lore/new.md", 2000)],
    )

    response = api_server.edits_pending("Vibrantes", since=1500)

    assert [item["target"] for item in response["items"]] == ["lore/new.md"]
    item = response["items"][0]
    assert item["proposed_content"] == "# x\n"
    assert len(item["proposed_digest"]) == 64


def test_dismiss_removes_by_id(monkeypatch: pytest.MonkeyPatch, world: Path) -> None:
    monkeypatch.setattr(api_server, "_resolve_mundo_dir", lambda _m: world)
    seen: dict[str, str] = {}

    def fake_remove(_p: Path, proposal_id: str):
        seen["id"] = proposal_id
        return object()

    monkeypatch.setattr(api_server, "remove_edit_proposal", fake_remove)

    assert api_server.edits_dismiss("Vibrantes", {"proposal_id": "edit-1"}) == {
        "removed": True
    }
    assert seen["id"] == "edit-1"
