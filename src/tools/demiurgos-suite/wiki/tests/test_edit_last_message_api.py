"""API contract for replacing the last assistant turn (S8/S10).

The endpoint performs the server-side rewind only; the existing ask/stream
boundary then reruns the edited text. These tests pin the rewind semantics:
chat truncates conversation memory, guided restores its one-step snapshot and
soft-deletes that turn's observations, and every stale/legacy/fail-closed case
is a typed error instead of a silent success.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

_WIKI = Path(__file__).resolve().parents[1]
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

import api_server  # noqa: E402
from assistant_memory_store import AssistantMemoryStore  # noqa: E402
from conversation_memory_store import ConversationMemoryStore  # noqa: E402
from guided_character_protocol import (  # noqa: E402
    GuidedRequest,
    GuidedResponse,
    Outcome,
    PROTOCOL_VERSION,
)
from guided_session_store import GuidedSessionStore as DurableGuidedSessionStore  # noqa: E402

client = TestClient(api_server.app)
WORLD = "vibrantes"


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    world_dir = tmp_path / WORLD
    (world_dir / "lore").mkdir(parents=True)
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda _request: api_server.EditPrincipal("author-1"),
    )
    sessions = DurableGuidedSessionStore(":memory:")
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", sessions)
    memory = ConversationMemoryStore(":memory:")
    monkeypatch.setattr(api_server, "_CONVERSATION_MEMORY", memory)
    assistant = AssistantMemoryStore(":memory:")
    monkeypatch.setattr(api_server, "_ASSISTANT_MEMORY", assistant)
    return SimpleNamespace(
        sessions=sessions, memory=memory, assistant=assistant, tmp=tmp_path,
    )


def _commit_turn(sessions: GuidedSessionStore, author: str = "author-1"):
    sessions.create("guided-1", WORLD, author)
    request = GuidedRequest(
        PROTOCOL_VERSION, "req-1", "guided-1", WORLD, 0, author,
        "She came from the coast",
    )
    response = GuidedResponse(
        PROTOCOL_VERSION, request.request_id, request.session_id,
        request.base_revision, Outcome.DELTA,
        provenance=("test:run",), delta={"name": "Pert"},
    )
    committed = sessions.commit(request, response)
    assert committed is not None and committed.revision == 1
    return committed


def _post(payload: dict):
    return client.post(f"/api/{WORLD}/ai/edit-last", json=payload)


def test_chat_rewind_truncates_the_last_exchange(env: SimpleNamespace) -> None:
    env.memory.add_turn("chat-1", WORLD, "user", "first")
    env.memory.add_turn("chat-1", WORLD, "assistant", "answer one")
    env.memory.add_turn("chat-1", WORLD, "user", "editing me")
    env.memory.add_turn("chat-1", WORLD, "assistant", "answer two")

    response = _post({"session_id": "chat-1", "prompt": "edited text"})

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert [turn.content for turn in env.memory.get_recent_turns("chat-1")] == [
        "first", "answer one",
    ]


def test_guided_rewind_restores_the_previous_revision(env: SimpleNamespace) -> None:
    _commit_turn(env.sessions)

    response = _post({
        "session_id": "chat-1",
        "prompt": "edited text",
        "guided_session_id": "guided-1",
        "base_revision": 1,
    })

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["guided_state"]["revision"] == 0
    restored = env.sessions.recover("guided-1", "author-1")
    assert restored is not None
    assert restored.revision == 0
    assert restored.candidate.accepted_canon == {}


def test_guided_rewind_rejects_a_stale_revision(env: SimpleNamespace) -> None:
    _commit_turn(env.sessions)

    response = _post({
        "prompt": "edited text",
        "guided_session_id": "guided-1",
        "base_revision": 0,
    })

    assert response.status_code == 409
    assert response.json()["code"] == "revision_conflict"


def test_guided_rewind_is_unavailable_without_a_snapshot(
    env: SimpleNamespace,
) -> None:
    env.sessions.create("guided-1", WORLD, "author-1")

    response = _post({
        "prompt": "edited text",
        "guided_session_id": "guided-1",
        "base_revision": 0,
    })

    assert response.status_code == 409
    assert response.json()["code"] == "edit_unavailable"


def test_guided_rewind_soft_deletes_the_turn_observations(
    env: SimpleNamespace,
) -> None:
    _commit_turn(env.sessions)
    entry = env.assistant.upsert(
        world=WORLD,
        kind="fact",
        topic_key=f"world/{WORLD}/observation/old",
        statement="old: observed in the replaced turn",
        confidence=0.6,
        status="proposal",
        source_session="guided-1",
        source_turn="1",
    )

    response = _post({
        "prompt": "edited text",
        "guided_session_id": "guided-1",
        "base_revision": 1,
    })

    assert response.status_code == 200
    assert env.assistant.get(entry.id).deleted_at is not None


def test_guided_rewind_requires_authentication(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: None)

    response = _post({
        "prompt": "edited text",
        "guided_session_id": "guided-1",
        "base_revision": 1,
    })

    assert response.status_code == 401


def test_unknown_guided_session_is_rejected(env: SimpleNamespace) -> None:
    response = _post({
        "prompt": "edited text",
        "guided_session_id": "missing",
        "base_revision": 1,
    })

    assert response.status_code == 401


def test_empty_prompt_is_rejected(env: SimpleNamespace) -> None:
    response = _post({"session_id": "chat-1", "prompt": "   "})

    assert response.status_code == 422
