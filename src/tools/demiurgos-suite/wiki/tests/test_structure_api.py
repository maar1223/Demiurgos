"""API tests for structural proposals (list, dismiss, gated apply, undo)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api_server
import structure_proposals as sp


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    mundos = tmp_path / "mundos"
    world = mundos / "test_mundo"
    (world / "lore").mkdir(parents=True)
    (world / "lore" / "a.md").write_text("# A\n", encoding="utf-8")
    (world / "lore" / "b.md").write_text("# B\n", encoding="utf-8")
    monkeypatch.setattr(api_server, "MUNDOS_DIR", mundos)
    monkeypatch.setattr(api_server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda request: api_server.EditPrincipal("tester"),
    )
    api_server._graph_indices.clear()
    api_server._confirmation_store.clear()
    return TestClient(api_server.app, client=("127.0.0.1", 50000))


def _world(client: TestClient) -> Path:
    return api_server.MUNDOS_DIR / "test_mundo"


def _proposal(client: TestClient, **kwargs) -> sp.StructureProposal:
    return sp.propose(
        _world(client),
        "test_mundo",
        moves=kwargs.get("moves", [{"from": "lore/a.md", "to": "lore/a2.md"}]),
        create_folders=kwargs.get("create_folders", []),
        rationale="Organize",
    )


def _confirm(client: TestClient, proposal_id: str, **kwargs):
    return client.post(
        "/api/test_mundo/structure/confirmation",
        json={"proposal_id": proposal_id},
        **kwargs,
    )


def _apply(client: TestClient, proposal_id: str, token: str):
    return client.post(
        "/api/test_mundo/structure/apply",
        json={"proposal_id": proposal_id, "token": token},
    )


def test_pending_list_and_dismiss(client: TestClient) -> None:
    proposal = _proposal(
        client,
        create_folders=["lore/geografia"],
        moves=[{"from": "lore/a.md", "to": "lore/geografia/a.md"}],
    )

    listed = client.get("/api/test_mundo/structure/proposals")
    assert listed.status_code == 200
    body = listed.json()
    assert body["count"] == 1
    item = body["items"][0]
    assert item["proposal_id"] == proposal.proposal_id
    assert item["counts"] == {"create_folders": 1, "moves": 1}
    assert item["affected_files"] == 1
    assert item["operations"] == [
        {"kind": "create_folder", "path": "lore/geografia"},
        {"kind": "move", "from": "lore/a.md", "to": "lore/geografia/a.md"},
    ]

    dismissed = client.post(
        "/api/test_mundo/structure/dismiss",
        json={"proposal_id": proposal.proposal_id},
    )
    assert dismissed.status_code == 200
    assert dismissed.json() == {"removed": True}
    assert client.get("/api/test_mundo/structure/proposals").json()["count"] == 0
    assert (_world(client) / "lore" / "a.md").exists()


def test_confirmation_apply_undo_flow(client: TestClient) -> None:
    proposal = _proposal(
        client,
        create_folders=["lore/geografia"],
        moves=[{"from": "lore/a.md", "to": "lore/geografia/a.md"}],
    )

    confirmed = _confirm(client, proposal.proposal_id)
    assert confirmed.status_code == 200, confirmed.text
    token = confirmed.json()["token"]
    assert confirmed.json()["digest"] == proposal.digest

    api_server._graph_indices["test_mundo"] = object()
    applied = _apply(client, proposal.proposal_id, token)
    assert applied.status_code == 200, applied.text
    applied_body = applied.json()
    assert applied_body["success"] is True
    assert (_world(client) / "lore" / "geografia" / "a.md").exists()
    assert not (_world(client) / "lore" / "a.md").exists()
    assert "test_mundo" not in api_server._graph_indices
    assert client.get("/api/test_mundo/structure/proposals").json()["count"] == 0

    undo_conf = client.post(
        "/api/test_mundo/structure/undo-confirmation",
        json={"applied_id": applied_body["applied_id"]},
    )
    assert undo_conf.status_code == 200, undo_conf.text
    undone = client.post(
        "/api/test_mundo/structure/undo",
        json={
            "applied_id": applied_body["applied_id"],
            "token": undo_conf.json()["token"],
        },
    )
    assert undone.status_code == 200, undone.text
    assert (_world(client) / "lore" / "a.md").exists()
    assert not (_world(client) / "lore" / "geografia").exists()

    second = client.post(
        "/api/test_mundo/structure/undo-confirmation",
        json={"applied_id": applied_body["applied_id"]},
    )
    assert second.status_code == 400


def test_confirmation_and_apply_require_a_principal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    proposal = _proposal(client)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda request: None)
    assert _confirm(client, proposal.proposal_id).status_code == 401
    assert _apply(client, proposal.proposal_id, "token").status_code == 401
    assert client.post(
        "/api/test_mundo/structure/undo-confirmation",
        json={"applied_id": "missing"},
    ).status_code == 401


def test_token_is_bound_to_principal_and_proposal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    proposal = _proposal(client)
    token = _confirm(client, proposal.proposal_id).json()["token"]

    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda request: api_server.EditPrincipal("other"),
    )
    assert _apply(client, proposal.proposal_id, token).status_code == 403

    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda request: api_server.EditPrincipal("tester"),
    )
    applied = _apply(client, proposal.proposal_id, token)
    assert applied.status_code == 200

    # Replay of the burned token is refused.
    assert _apply(client, proposal.proposal_id, token).status_code == 404


def test_wrong_token_is_rejected(client: TestClient) -> None:
    proposal = _proposal(client)
    assert _apply(client, proposal.proposal_id, "not-a-token").status_code == 403
    assert _apply(client, proposal.proposal_id, "").status_code == 400


def test_stale_confirmation_and_apply_return_409(client: TestClient) -> None:
    proposal = _proposal(client)
    token = _confirm(client, proposal.proposal_id).json()["token"]
    (_world(client) / "lore" / "a.md").write_text("# changed\n", encoding="utf-8")

    assert _confirm(client, proposal.proposal_id).status_code == 409
    assert _apply(client, proposal.proposal_id, token).status_code == 409
    assert (_world(client) / "lore" / "a.md").write_text("# changed\n", encoding="utf-8")
    assert not (_world(client) / "lore" / "a2.md").exists()
    assert client.get("/api/test_mundo/structure/proposals").json()["count"] == 1


def test_dismiss_does_not_touch_the_world(client: TestClient) -> None:
    proposal = _proposal(client)
    assert client.post(
        "/api/test_mundo/structure/dismiss",
        json={"proposal_id": proposal.proposal_id},
    ).json()["removed"] is True
    assert (_world(client) / "lore" / "a.md").exists()
    assert client.get("/api/test_mundo/structure/proposals").json()["count"] == 0
