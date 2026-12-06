"""PR5-A route and public contract smoke tests."""

from pathlib import Path
import asyncio
from datetime import datetime, timedelta, timezone
import json
import shutil
import sys
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

_WIKI = Path(__file__).resolve().parents[1]
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

import api_server  # noqa: E402
from semantic_intent import SemanticTarget  # noqa: E402
from guided_character_protocol import (  # noqa: E402
    Capabilities,
    CandidateState,
    GuidedRequest,
    GuidedResponse,
    GuidedSessionStore,
    ErrorCode,
    MessageType,
    Outcome,
    PROTOCOL_VERSION,
    MethodologySnapshot,
    SessionState,
    StructuredError,
    TypedMessage,
)
from guided_character_provider import HermesGuidedProvider  # noqa: E402
from contract_projection import project_contract_markdown  # noqa: E402
from hermes_profile_config import resolve_skills_dir  # noqa: E402
from methodology_library import MethodologyLibrary  # noqa: E402
from methodology_seed import install_seeds  # noqa: E402
from skill_materializer import revision_marker_path  # noqa: E402
from skill_renderer import CO_CREATION_RULES_BLOCK  # noqa: E402

REPO_ROOT = _WIKI.parents[3]
SEED_ROOT = REPO_ROOT / "data" / "methodology" / "seeds"


client = TestClient(api_server.app)


@pytest.fixture(autouse=True)
def _isolate_methodology_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep guided tests off the real repo methodology store.

    The guided start route snapshots the active methodology, which lazy-inits
    the server library; without isolation the first such call would construct
    AND seed the real ``data/methodology/library.json`` (this module shares
    one module-level TestClient across tests). A fresh empty tmp library keeps
    the builtin runtime and the repo store untouched (S6 guard).
    """
    monkeypatch.setattr(
        api_server,
        "_METHODOLOGY_LIBRARY",
        MethodologyLibrary(tmp_path / "data" / "methodology" / "library.json"),
    )

ROUTES = {
    ("GET", "/api/{mundo}/guided-character/session/{session_id}"),
    ("POST", "/api/{mundo}/guided-character/session"),
    ("POST", "/api/{mundo}/guided-character/turn"),
    ("POST", "/api/{mundo}/guided-character/consent/accept"),
    ("POST", "/api/{mundo}/guided-character/consent/decline"),
    ("POST", "/api/{mundo}/guided-character/proposal/accept"),
    ("POST", "/api/{mundo}/guided-character/proposal/reject"),
    ("POST", "/api/{mundo}/guided-character/proposal/serialize"),
    ("POST", "/api/{mundo}/guided-character/index/retry"),
}


def test_route_map_registers_frontend_paths_and_methods() -> None:
    actual = {
        (method, route.path)
        for route in api_server.app.routes
        if hasattr(route, "methods")
        for method in route.methods
        if route.path.startswith("/api/{mundo}/guided-character")
    }
    assert actual == ROUTES


def test_routes_fail_closed_with_stable_auth_error(monkeypatch) -> None:
    monkeypatch.delenv("DEMIURGOS_AUTH_MODE", raising=False)
    calls = [
        ("get", "/api/nec/guided-character/session/session-1", None),
        ("post", "/api/nec/guided-character/session", {"author_input": "Create a character"}),
        ("post", "/api/nec/guided-character/turn", {"session_id": "s", "base_revision": 0, "author_input": "x"}),
        ("post", "/api/nec/guided-character/consent/accept", {"token": "ct-deadbeef"}),
        ("post", "/api/nec/guided-character/consent/decline", {"token": "ct-deadbeef"}),
        ("post", "/api/nec/guided-character/proposal/accept", {"session_id": "s", "base_revision": 0, "key": "x"}),
        ("post", "/api/nec/guided-character/proposal/reject", {"session_id": "s", "base_revision": 0, "key": "x"}),
        ("post", "/api/nec/guided-character/proposal/serialize", {"session_id": "s", "base_revision": 0}),
        ("post", "/api/nec/guided-character/index/retry", {"session_id": "s", "base_revision": 0}),
    ]
    for method, path, body in calls:
        response = getattr(client, method)(path, json=body) if body else getattr(client, method)(path)
        assert response.status_code == 401
        assert response.json() == {
            "detail": "Authentication required.",
            "code": "unauthorized",
            "message": "Authentication required.",
            "retryable": False,
        }


def test_error_mapping_and_authenticated_unavailable_envelope(monkeypatch) -> None:
    assert api_server._GUIDED_ERROR_STATUS[ErrorCode.REVISION_CONFLICT] == 409
    assert api_server._GUIDED_ERROR_STATUS[ErrorCode.UNAUTHORIZED] == 401
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("test-author"))
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", None)
    response = client.post("/api/nec/guided-character/session", json={"author_input": "Create a character"})
    assert response.status_code == 503
    assert response.json()["code"] == "capability_unavailable"
    assert response.json()["retryable"] is True


def test_public_state_envelope_excludes_backend_provenance() -> None:
    state = SessionState("s", "nec", "conversation", 1, "author")
    state.messages.append(TypedMessage(MessageType.ASSISTANT_RESPONSE, {"question": "What drives them?"}, 1))
    state.candidate = CandidateState(proposals={"desire": {"value": "freedom"}}, provenance=["secret-run"])
    payload = api_server._guided_public_state(state)
    assert set(payload) == {
        "protocol_version", "session_id", "world", "phase", "revision",
        "pending_question", "pending_kind", "level", "messages", "candidate",
        "proposal", "reference", "mode", "depth", "methodology",
        "can_save_partial",
    }
    assert payload["pending_kind"] == ""
    assert payload["level"] == ""
    assert "provenance" not in payload["candidate"]
    assert payload["messages"] == [{"role": "assistant", "content": "What drives them?"}]


def test_internal_guided_turn_reuses_verified_reference_across_turns(monkeypatch, tmp_path) -> None:
    captured = []

    async def provider(request, _token):
        captured.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "What drives them?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(
        api_server,
        "_named_reference_context",
        lambda _world, _prompt: ("Verified reference: Rhyz El Resonante\nFacts: Resonates.", False, "Rhyz El Resonante"),
    )
    semantic_runs = _SemanticRuns(
            {
                "state": "require_confirmation", "response": "¿Creo este personaje?",
                "request_id": "r-1", "session_id": "s-1", "guided": True,
                "guided_explicitness": "imperative",
                "target": {"kind": "flow", "id": "guided-character"},
                "continuation": {"outcome": "question", "question": "¿Creo este personaje?"},
            },
            {"state": "allow", "response": "ok", "request_id": "r-2", "session_id": "s-1", "guided": False},
            {"state": "allow", "response": "ok", "request_id": "r-3", "session_id": "s-1", "guided": False},
        )
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    first = client.post("/api/vibrantes/ai/ask", json={"prompt": "quiero crear al hermano de Rhyz"})
    assert first.status_code == 200
    first_state = first.json()["guided_state"]
    assert first_state["reference"]["name"] == "Rhyz El Resonante"
    assert first_state["reference"]["verified"] is True
    # S11: the session opens with the creation-path question; the reference is
    # already bound to the session and survives the path/level turns.
    assert first_state["path"] == ""
    assert first_state["pending_kind"] == "path"

    path_state = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "1", "session_id": "chat-1",
        "guided_session_id": first_state["session_id"],
        "guided_revision": first_state["revision"],
    })
    assert path_state.status_code == 200
    assert path_state.json()["guided_state"]["pending_kind"] == "level"

    levelled = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "1", "session_id": "chat-1",
        "guided_session_id": path_state.json()["guided_state"]["session_id"],
        "guided_revision": path_state.json()["guided_state"]["revision"],
    })
    assert levelled.status_code == 200
    accepted_state = levelled.json()["guided_state"]
    assert accepted_state["level"] == "1º"

    with monkeypatch.context() as context:
        normal = AsyncMock(return_value="Rhyz fulfills a resonant role.")
        context.setattr(api_server, "_run_hermes", normal)
        second = client.post("/api/vibrantes/ai/ask", json={
            "prompt": "¿qué papel cumple Rhyz?",
            "session_id": "chat-1",
            "guided_session_id": accepted_state["session_id"],
            "guided_revision": accepted_state["revision"],
        })
    assert second.status_code == 200
    # The verified reference is reused across turns on the guarded provider
    # path; the factual shortcut is gone, so no plain-chat call happens.
    assert len(captured) == 2
    assert captured[1].reference_context == first_state["reference"]["context"]
    assert second.json()["guided_session_id"] == first_state["session_id"]
    assert second.json()["guided_revision"] == accepted_state["revision"] + 1
    normal.assert_not_awaited()


def test_authenticated_adapter_commits_delta_and_accepts_one_proposal(monkeypatch, tmp_path) -> None:
    async def provider(request, _token):
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "delta",
            "delta": {"name": "Aria", "desire": "freedom"},
            "provenance": ["provider:run-1"],
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(api_server, "_named_reference_context", lambda *_args: ("", False, None))
    _guided_semantic_allow(monkeypatch, count=1)

    response = client.post("/api/vibrantes/guided-character/session", json={"level": "1º", "author_input": "Create a character"})
    assert response.status_code == 200
    session = response.json()
    assert session["revision"] == 1
    assert session["candidate"]["proposals"]["desire"]["certainty"] == "proposed"


def test_fast_guided_start_exposes_server_owned_mode_and_keeps_proposal_diskless(monkeypatch, tmp_path) -> None:
    captured = []

    async def provider(request, _token):
        captured.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "delta",
            "delta": {"desire": "freedom"},
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=1)

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º",
        "author_input": "Create a character quickly with only fundamentals",
    })
    assert started.status_code == 200
    session = started.json()
    assert session["mode"] == "fast"
    assert session["depth"] == "fundamental"
    assert captured[0].guided_mode == "fast"
    assert captured[0].question_depth == "fundamental"
    serialized = client.post("/api/vibrantes/guided-character/proposal/serialize", json={
        "session_id": session["session_id"], "base_revision": session["revision"],
        "slug": "fast-character", "title": "Fast Character",
    })
    assert serialized.status_code == 200
    assert serialized.json()["is_new_file"] is True
    assert not list((tmp_path / "vibrantes").rglob("*.md"))
    accepted = client.post("/api/vibrantes/guided-character/proposal/accept", json={
        "session_id": session["session_id"], "base_revision": 1, "key": "desire",
    })
    assert accepted.status_code == 200
    assert accepted.json()["candidate"]["accepted_canon"]["desire"]["certainty"] == "accepted"


def test_guided_start_accepts_descriptive_character_seeds(monkeypatch, tmp_path) -> None:
    async def provider(request, _token):
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "What drives them?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=2)

    for seed in ("Un guerrero de las sombras", "Un personaje llamado Aria"):
        response = client.post("/api/vibrantes/guided-character/session", json={"author_input": seed})
        assert response.status_code == 200
        assert response.json()["revision"] == 1


def test_vague_backstory_delta_keeps_asking_one_focused_question(monkeypatch, tmp_path) -> None:
    """A rough backstory/scene must NOT become a proposal in full guided mode.

    The provider returns a delta after a vague description; the server-owned
    completeness gate converts it into exactly one focused question, so the
    author keeps building the character one turn at a time.
    """
    calls = []

    async def provider(request, _token):
        calls.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "delta",
            "delta": {"relation": "brother of Rhyz", "age": "~30", "scene": "a storm at sea"},
        }

    monkeypatch.setenv("DEMIURGOS_LANGUAGE", "es")
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(
        api_server, "_named_reference_context",
        lambda *_args: ("Verified reference: Rhyz\nFacts: Patient tactician.", False, "Rhyz"),
    )
    _guided_semantic_allow(monkeypatch, count=2)

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º",
        "author_input": "quiero crear al hermano de Rhyz",
    })
    assert started.status_code == 200
    assert started.json()["phase"] == "confirmation"
    assert calls == []

    confirmed = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": started.json()["session_id"],
        "base_revision": started.json()["revision"],
        "author_input": "sí",
    })
    assert confirmed.status_code == 200
    session = confirmed.json()
    assert session["phase"] == "conversation"
    assert session["proposal"] is None
    assert session["candidate"]["proposals"] == {}
    assert session["candidate"]["accepted_canon"] == {"nivel": "1º"}
    assert session["pending_question"] and session["pending_question"].count("?") == 1
    assert len(calls) == 1


def test_vague_backstory_turn_never_produces_diff_after_rough_description(monkeypatch, tmp_path) -> None:
    """Multi-turn regression: after a vague scene the server keeps asking, so the
    frontend never receives a proposal/diff to review."""
    calls = []

    async def provider(request, _token):
        calls.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "delta",
            "delta": {"backstory": "raised in the storm"},
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=2)

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º",
        "author_input": "Create a character",
    })
    assert started.status_code == 200
    assert started.json()["pending_question"] and "?" in started.json()["pending_question"]

    turned = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": started.json()["session_id"],
        "base_revision": started.json()["revision"],
        "author_input": "Raised in the storm, quiet and patient",
    })
    assert turned.status_code == 200
    assert turned.json()["proposal"] is None
    assert turned.json()["candidate"]["proposals"] == {}
    assert turned.json()["pending_question"] and "?" in turned.json()["pending_question"]
    assert len(calls) == 2


def test_complete_candidate_still_reaches_proposal_across_turns(monkeypatch, tmp_path) -> None:
    """Once identity + desire are present, a later delta is admitted as a proposal."""
    calls = []

    async def provider(request, _token):
        calls.append(request)
        if request.base_revision == 0:
            delta = {"name": "Pert", "desire": "freedom"}
        else:
            delta = {"fear": "the storm"}
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "delta",
            "delta": delta,
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=2)

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º",
        "author_input": "Create a character",
    })
    assert started.status_code == 200
    assert started.json()["candidate"]["proposals"]["name"]["value"] == "Pert"

    turned = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": started.json()["session_id"],
        "base_revision": started.json()["revision"],
        "author_input": "he fears the storm",
    })
    assert turned.status_code == 200
    assert "fear" in turned.json()["candidate"]["proposals"]
    assert turned.json()["proposal"] is not None
    assert len(calls) == 2


def test_relationship_start_requires_confirmation_and_acceptance_enters_provider(monkeypatch, tmp_path) -> None:
    calls = []

    async def provider(request, _token):
        calls.append(request.author_input)
        return {
            "protocol_version": request.protocol_version, "request_id": request.request_id,
            "session_id": request.session_id, "outcome": "question", "question": "What drives them?",
        }

    monkeypatch.setenv("DEMIURGOS_LANGUAGE", "es")
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(api_server, "_named_reference_context", lambda *_args: ("", False, None))
    _guided_semantic_allow(monkeypatch, count=3)

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º", "author_input": "Quiero crear la esposa de Rhyz"})
    assert started.status_code == 200
    session = started.json()
    assert session["phase"] == "confirmation"
    assert session["pending_question"] == (
        "Puedo preparar una propuesta guiada para este personaje relacionado. "
        "¿Comenzamos las preguntas? (sí/no)"
    )
    assert session["candidate"]["proposals"] == {}
    assert calls == []

    ambiguous = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": session["session_id"], "base_revision": 1, "author_input": "maybe",
    })
    assert ambiguous.status_code == 200
    assert ambiguous.json()["phase"] == "confirmation"
    assert ambiguous.json()["pending_question"] == (
        "Por favor, responde sí para comenzar la propuesta guiada del personaje o no para cancelarla."
    )
    assert calls == []

    accepted = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": session["session_id"], "base_revision": 2, "author_input": "sí",
    })
    assert accepted.status_code == 200
    assert accepted.json()["phase"] == "conversation"
    assert calls == ["Quiero crear la esposa de Rhyz"]


def test_relationship_confirmation_decline_is_terminal_and_non_mutating(monkeypatch, tmp_path) -> None:
    async def provider(*_args):
        raise AssertionError("provider must not run after decline")

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setenv("DEMIURGOS_LANGUAGE", "es")
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(api_server, "_named_reference_context", lambda *_args: ("", False, None))
    _guided_semantic_allow(monkeypatch, count=3)
    started = client.post("/api/vibrantes/guided-character/session", json={"author_input": "Create Rhyz's spouse"}).json()
    declined = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": started["session_id"], "base_revision": 1, "author_input": "no",
    })
    assert declined.status_code == 200
    assert declined.json()["phase"] == "complete"
    assert declined.json()["messages"][-1]["content"] == "No se inició ninguna propuesta de personaje."
    assert declined.json()["candidate"]["proposals"] == {}

    repeated = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": started["session_id"], "base_revision": declined.json()["revision"], "author_input": "yes",
    })
    assert repeated.status_code == 200
    assert repeated.json() == declined.json()


def test_relationship_goal_survives_confirmation_and_multi_turn(monkeypatch, tmp_path) -> None:
    requests = []

    async def provider(request, _token):
        requests.append(request)
        return {
            "protocol_version": request.protocol_version, "request_id": request.request_id,
            "session_id": request.session_id, "outcome": "question", "question": "What drives them?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setenv("DEMIURGOS_LANGUAGE", "es")
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(
        api_server, "_named_reference_context",
        lambda *_args: ("Verified reference: Rhyz\nFacts: Patient tactician.", False, "Rhyz"),
    )
    _guided_semantic_allow(monkeypatch, count=3)

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º",
        "author_input": "quiero crear al hermano de Rhyz",
    })
    assert started.status_code == 200
    session = started.json()
    assert session["phase"] == "confirmation"
    assert session["reference"]["goal"] == "Nuevo personaje: hermano de Rhyz"
    assert requests == []

    confirmed = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": session["session_id"], "base_revision": 1, "author_input": "sí",
    })
    assert confirmed.status_code == 200
    assert len(requests) == 1
    assert requests[0].reference_name == "Rhyz"
    assert requests[0].relation_goal == "Nuevo personaje: hermano de Rhyz"

    turned = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": session["session_id"],
        "base_revision": confirmed.json()["revision"],
        "author_input": "Su deseo secreto es la libertad",
    })
    assert turned.status_code == 200
    assert len(requests) == 2
    assert requests[1].relation_goal == requests[0].relation_goal == "Nuevo personaje: hermano de Rhyz"
    assert turned.json()["reference"]["goal"] == "Nuevo personaje: hermano de Rhyz"


def test_english_relation_goal_follows_configured_language(monkeypatch, tmp_path) -> None:
    requests = []

    async def provider(request, _token):
        requests.append(request)
        return {
            "protocol_version": request.protocol_version, "request_id": request.request_id,
            "session_id": request.session_id, "outcome": "question", "question": "What drives them?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setenv("DEMIURGOS_LANGUAGE", "en")
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(
        api_server, "_named_reference_context",
        lambda *_args: ("Verified reference: Rhyz\nFacts: Patient tactician.", False, "Rhyz"),
    )
    _guided_semantic_allow(monkeypatch, count=2)

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º",
        "author_input": "quiero crear al hermano de Rhyz",
    })
    assert started.status_code == 200
    assert started.json()["phase"] == "confirmation"
    assert started.json()["reference"]["goal"] == "New character: brother of Rhyz"
    assert requests == []

    confirmed = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": started.json()["session_id"], "base_revision": 1, "author_input": "yes",
    })
    assert confirmed.status_code == 200
    assert requests and requests[0].relation_goal == "New character: brother of Rhyz"


def test_plain_character_start_never_invents_a_relation(monkeypatch, tmp_path) -> None:
    requests = []

    async def provider(request, _token):
        requests.append(request)
        return {
            "protocol_version": request.protocol_version, "request_id": request.request_id,
            "session_id": request.session_id, "outcome": "question", "question": "What drives them?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(api_server, "_named_reference_context", lambda *_args: ("", False, None))
    _guided_semantic_allow(monkeypatch, count=1)

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º",
        "author_input": "Create a character",
    })
    assert started.status_code == 200
    session = started.json()
    assert session["phase"] == "conversation"
    assert session["reference"]["goal"] is None
    assert len(requests) == 1
    assert requests[0].relation_goal == ""


def test_relationship_prompt_on_ai_ask_does_not_fall_through_to_prose(monkeypatch, tmp_path) -> None:
    async def provider(*_args):
        raise AssertionError("the guided provider must wait for confirmation")

    prose = AsyncMock(return_value="Invented character prose")
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setenv("DEMIURGOS_LANGUAGE", "es")
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(api_server, "_named_reference_context", lambda *_args: ("", False, None))
    monkeypatch.setattr(api_server, "_run_hermes", prose)
    semantic_runs = _SemanticRuns({
        "state": "require_confirmation", "response": "¿Creo este personaje?",
        "request_id": "r-1", "session_id": "s-1", "guided": True,
        "guided_explicitness": "imperative",
        "target": {"kind": "flow", "id": "guided-character"},
        "continuation": {"outcome": "question", "question": "¿Creo este personaje?"},
    })
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    response = client.post("/api/vibrantes/ai/ask", json={"prompt": "I want to create Rhyz's wife"})

    assert response.status_code == 200
    # S4/S11: an imperative continuation opens the named flow with the
    # creation-path question; it never falls through to invented prose.
    assert "Antes de empezar" in response.json()["response"]
    assert response.json()["guided_state"]["path"] == ""
    assert response.json()["guided_state"]["pending_kind"] == "path"
    prose.assert_not_awaited()


def test_server_owned_copy_follows_configured_language_in_both_entry_paths(monkeypatch, tmp_path) -> None:
    async def provider(*_args):
        raise AssertionError("provider must not run before the server-owned questions")

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)

    def setup():
        monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
        monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
        monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
        monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
        monkeypatch.setattr(api_server, "_named_reference_context", lambda *_args: ("", False, None))
        semantic_runs = _SemanticRuns(
        {
            "state": "require_confirmation", "response": "¿Creo este personaje?",
            "request_id": "r-1", "session_id": "s-1", "guided": True,
            "guided_explicitness": "imperative",
            "target": {"kind": "flow", "id": "guided-character"},
            "continuation": {"outcome": "question", "question": "¿Creo este personaje?"},
        },
        {"state": "allow", "response": "ok", "request_id": "r-2", "session_id": "s-1", "guided": False},
        {"state": "allow", "response": "ok", "request_id": "r-3", "session_id": "s-1", "guided": False},
    )
        monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    setup()
    monkeypatch.setenv("DEMIURGOS_LANGUAGE", "es")
    spanish_with_english_prompt = client.post(
        "/api/vibrantes/guided-character/session",
        json={"author_input": "I want to create Rhyz's brother"},
    ).json()
    assert spanish_with_english_prompt["pending_question"] == (
        "Puedo preparar una propuesta guiada para este personaje relacionado. "
        "¿Comenzamos las preguntas? (sí/no)"
    )
    spanish_ambiguous = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": spanish_with_english_prompt["session_id"], "base_revision": 1, "author_input": "maybe",
    }).json()
    assert spanish_ambiguous["pending_question"] == (
        "Por favor, responde sí para comenzar la propuesta guiada del personaje o no para cancelarla."
    )
    spanish_declined = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": spanish_with_english_prompt["session_id"], "base_revision": 2, "author_input": "no",
    }).json()
    assert spanish_declined["messages"][-1]["content"] == "No se inició ninguna propuesta de personaje."

    setup()
    monkeypatch.setenv("DEMIURGOS_LANGUAGE", "en")
    english_with_spanish_prompt = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "crea esa cosa",
    }).json()
    # S11: the /ai/ask entry opens with the creation-path question, whose copy
    # follows the configured language too.
    assert english_with_spanish_prompt["response"].startswith("Before we start:")
    assert english_with_spanish_prompt["guided_state"]["path"] == ""
    assert english_with_spanish_prompt["guided_state"]["pending_kind"] == "path"
    english_path_answered = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "1",
        "guided_session_id": english_with_spanish_prompt["guided_session_id"],
        "guided_revision": english_with_spanish_prompt["guided_revision"],
    }).json()
    assert english_path_answered["guided_state"]["pending_kind"] == "level"
    assert english_path_answered["guided_state"]["pending_question"].startswith(
        "What narrative level does this character occupy:"
    )


def test_guided_start_normalizes_structured_question_for_public_state(monkeypatch, tmp_path) -> None:
    class Runs:
        async def start(self, request):
            self.request = request
            return "run-1"

        async def events(self, _run_id):
            payload = {
                "version": "guided-character-v1",
                "request_id": self.request.request_id,
                "session_id": self.request.session_id,
                "outcome": "question",
                "question": {
                    "text": "What drives them?",
                    "options": ["Freedom", "Power"],
                    "allow_custom": True,
                    "provenance": "private",
                },
                "provenance": ["private-provider-run"],
            }
            yield {"event": "run.completed", "run_id": "run-1", "output": json.dumps(payload)}

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", HermesGuidedProvider(Runs()))
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=1)

    response = client.post("/api/vibrantes/guided-character/session", json={"level": "1º", "author_input": "Create a character"})

    assert response.status_code == 200
    assert response.json()["pending_question"] == (
        "What drives them?\n\nOptions:\n- Freedom\n- Power\n\nCustom answers are allowed."
    )
    assert "private" not in response.text


def test_guided_start_rejects_explicit_edit_requests(monkeypatch, tmp_path) -> None:
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    sessions = GuidedSessionStore()
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", sessions)
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", object())
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=10)

    for edit_term in (
        "edit", "editar", "existing", "existente", "modify", "modificar",
        "update", "actualizar", "change", "cambiar",
    ):
        response = client.post(
            "/api/vibrantes/guided-character/session",
            json={"author_input": f"{edit_term} the existing character Aria"},
        )
        assert response.status_code == 422
        assert response.json()["detail"] == "New-character intent is required."

    assert sessions.recover("guided-missing", "author-1") is None


def test_adapter_rejects_stale_transition_without_mutation(monkeypatch) -> None:
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    state = api_server._GUIDED_SESSIONS.create("guided-1", "vibrantes", "author-1")
    response = client.post("/api/vibrantes/guided-character/proposal/accept", json={
        "session_id": state.session_id, "base_revision": 1, "key": "desire",
    })
    assert response.status_code == 409
    assert api_server._GUIDED_SESSIONS.recover("guided-1", "author-1").revision == 0


def test_serialization_is_owned_revision_bound_and_diskless(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    (tmp_path / "vibrantes" / "personajes").mkdir(parents=True)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    sessions = GuidedSessionStore()
    state = sessions.create("guided-1", "vibrantes", "author-1")
    state.candidate.proposals["desire"] = {"value": "freedom", "certainty": "proposed"}
    sessions._sessions[state.session_id] = state
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", sessions)

    response = client.post("/api/vibrantes/guided-character/proposal/serialize", json={
        "session_id": "guided-1", "base_revision": 0, "slug": "aria", "title": "Aria",
    })
    assert response.status_code == 200
    proposal = response.json()
    assert proposal["target"] == "personajes/aria.md"
    assert proposal["is_new_file"] is True
    assert proposal["guided_revision"] == 0
    assert not list((tmp_path / "vibrantes").rglob("*.md"))

    stale = client.post("/api/vibrantes/guided-character/proposal/serialize", json={
        "session_id": "guided-1", "base_revision": 1,
    })
    assert stale.status_code == 409

    other = sessions.create("guided-2", "vibrantes", "other-author")
    sessions._sessions[other.session_id] = other
    owned = client.post("/api/vibrantes/guided-character/proposal/serialize", json={
        "session_id": "guided-2", "base_revision": 0,
    })
    assert owned.status_code == 401


def test_all_frontend_calls_preserve_public_state_and_do_not_write_files(tmp_path, monkeypatch) -> None:
    async def provider(request, _token):
        if request.base_revision == 0:
            return {
                "protocol_version": request.protocol_version,
                "request_id": request.request_id,
                "session_id": request.session_id,
                "outcome": "delta",
                "delta": {"name": "Aria", "desire": "freedom"},
                "provenance": ["private-provider-run"],
            }
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "delta",
            "delta": {"fear": "freedom"},
            "provenance": ["private-provider-run"],
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=2)

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º", "author_input": "Create a character"})
    assert started.status_code == 200
    session = started.json()
    assert set(session) == {"protocol_version", "session_id", "world", "phase", "revision", "pending_question", "pending_kind", "level", "messages", "candidate", "proposal", "reference", "mode", "depth", "methodology", "flow", "detail_progress", "target_preview", "target_level", "path", "can_save_partial"}
    assert session["flow"] == {
        "flow_id": "guided-character",
        "entity_type": "personaje",
        "target_section": "personajes",
        "ui_copy_key": "character",
        "structure": "structured",
    }
    assert "provenance" not in session["candidate"]

    recovered = client.get(f"/api/vibrantes/guided-character/session/{session['session_id']}")
    assert recovered.status_code == 200
    assert recovered.json() == session

    turned = client.post("/api/vibrantes/guided-character/turn", json={"level": "1º",
        "session_id": session["session_id"], "base_revision": 1, "author_input": "They seek freedom",
    })
    assert turned.status_code == 200
    assert turned.json()["revision"] == 2

    accepted = client.post("/api/vibrantes/guided-character/proposal/accept", json={
        "session_id": session["session_id"], "base_revision": 2, "key": "desire",
    })
    assert accepted.status_code == 200
    assert accepted.json()["candidate"]["accepted_canon"]["desire"]["certainty"] == "accepted"

    rejected = client.post("/api/vibrantes/guided-character/proposal/reject", json={
        "session_id": session["session_id"], "base_revision": 3, "key": "fear",
    })
    assert rejected.status_code == 200
    assert "fear" not in rejected.json()["candidate"]["proposals"]

    api_server._GUIDED_INDEX_REQUESTS[session["session_id"]] = ("op-1", "ficha.md", "digest")
    class Reindex:
        def reconcile(self, **_kwargs):
            return type("Result", (), {"index_status": "pending", "retryable": True, "message": "Index pending"})()
    monkeypatch.setattr(api_server, "_GUIDED_REINDEX", Reindex())
    retried = client.post("/api/vibrantes/guided-character/index/retry", json={
        "session_id": session["session_id"], "base_revision": 4,
    })
    assert retried.status_code == 200
    assert retried.json()["index_status"] == "pending"
    # Cross-session memory is an intended assistant side effect; the world
    # directory itself must stay untouched.
    assert list((tmp_path / "vibrantes").rglob("*")) == []


def test_public_state_exposes_only_the_next_plan_detail(monkeypatch) -> None:
    store = GuidedSessionStore()
    snapshot = MethodologySnapshot(
        skill_id="guided-character-v1",
        skill_version="builtin",
        compiled_contract_digest="digest",
        flow_type="guided-character",
        profile=api_server.builtin_profile("guided-character").as_dict(),
    )
    store.create("s-plan", "vibrantes", "author-1", methodology_snapshot=snapshot)
    request = GuidedRequest(
        PROTOCOL_VERSION, "req-1", "s-plan", "vibrantes", 0, "author-1", "x",
    )
    response = GuidedResponse(
        PROTOCOL_VERSION, "req-1", "s-plan", 0, Outcome.DELTA,
        delta={
            "nombre": "Ganic",
            "motivacion": "controlar el tiempo",
            "mundo": "Vibrantes",
            "defectos": "obsesivo",
        },
    )
    state = store.commit(request, response)
    assert state is not None
    state = store.accept_proposal("s-plan", "author-1", state.revision, "nombre")
    assert state is not None
    state = store.accept_proposal("s-plan", "author-1", state.revision, "motivacion")
    assert state is not None

    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", store)
    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda _request: api_server.EditPrincipal("author-1"),
    )

    recovered = client.get("/api/vibrantes/guided-character/session/s-plan")
    assert recovered.status_code == 200
    body = recovered.json()
    assert body["detail_progress"] == {
        "index": 3, "total": 6, "slot": "conflict", "complete": False,
    }
    # `mundo` is off-plan; the visible card is the conflict slot.
    assert body["proposal"]["key"] == "defectos"


def test_guided_failures_are_stable_and_non_mutating(monkeypatch) -> None:
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    stale = client.post("/api/nec/guided-character/turn", json={"session_id": "missing", "base_revision": 0, "author_input": "x"})
    assert stale.status_code == 401
    assert stale.json()["code"] == "unauthorized"
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", None)
    unavailable = client.post("/api/nec/guided-character/session", json={"author_input": "Create a character"})
    assert unavailable.status_code == 503
    assert unavailable.json()["code"] == "capability_unavailable"
    assert unavailable.json()["retryable"] is True


class _SemanticRuns:
    """Minimal runs adapter shape consumed by SemanticIntentProvider."""

    def __init__(self, *payloads):
        self._payloads = list(payloads)
        self.starts = 0

    async def start(self, request):
        self.starts += 1
        return f"run-{self.starts}"

    async def events(self, run_id):
        if self._payloads:
            payload = self._payloads.pop(0)
        else:
            payload = None
        yield {"event": "run.completed", "run_id": run_id, "output": payload}


def _guided_semantic_allow(monkeypatch, count=1):
    """Wire the mandatory semantic gate with ``allow`` decisions (Hermes-first).

    PR3 makes guided start/continuation gate on a validated Hermes decision;
    these allow payloads let the guarded Demiurgos policy proceed after
    interpretation.
    """
    runs = _SemanticRuns(*[
        {"state": "allow", "response": "ok", "request_id": f"r-{index}",
         "session_id": "s-1", "guided": False}
        for index in range(1, count + 1)
    ])
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(runs))
    return runs


def test_start_accepts_the_field_by_field_path(monkeypatch, tmp_path) -> None:
    """S1: the author can pin the questionnaire path at session start."""
    async def provider(request, _token):
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "¿Cómo se llama?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=2)

    started = client.post("/api/vibrantes/guided-character/session", json={
        "author_input": "Create a character", "path": "fields",
    })
    assert started.status_code == 200
    session = started.json()
    assert session["path"] == "fields"
    # S2/S3: the level card is the pending question here, so no field card is
    # served yet — the two must never stack. The field card appears once a
    # field question is the recorded decision.
    assert session["pending_kind"] == "level"
    assert "field_progress" not in session

    rejected = client.post("/api/vibrantes/guided-character/session", json={
        "author_input": "Create a character", "path": "bogus",
    })
    assert rejected.status_code == 422


def test_guided_flow_gates_semantic_then_guarded(monkeypatch, tmp_path) -> None:
    """PR 3: guided session start interprets via Hermes FIRST, then runs the
    guarded guided path. One semantic run backs the session, then the guarded
    provider continues — no lexical shortcut precedes the gate."""
    guided_calls = []
    semantic_runs = _SemanticRuns(
        {"state": "allow", "response": "semantic answer", "request_id": "r", "session_id": "s", "guided": False}
    )

    async def provider(request, _token):
        guided_calls.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "What drives them?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    started = client.post("/api/vibrantes/guided-character/session", json={"level": "1º", "author_input": "Create a character"})
    assert started.status_code == 200
    assert started.json()["revision"] == 1
    assert len(guided_calls) == 1
    assert semantic_runs.starts == 1


def test_guided_canon_safety_holds_when_semantic_provider_is_wired(monkeypatch, tmp_path) -> None:
    """PR 2: semantic routing cannot bypass guided auth/revision/digest guards."""
    semantic_runs = _SemanticRuns(
        {"state": "proposal_ready", "response": "write", "request_id": "r", "session_id": "s", "guided": False}
    )
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", None)
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    missing = client.post("/api/vibrantes/guided-character/proposal/accept", json={
        "session_id": "missing", "base_revision": 0, "key": "desire",
    })
    assert missing.status_code == 409
    unavailable = client.post("/api/vibrantes/guided-character/session", json={"author_input": "Create a character"})
    assert unavailable.status_code == 503
    assert unavailable.json()["code"] == "capability_unavailable"
    assert semantic_runs.starts == 0
    # The guarded paths write nothing into the world tree and touch no state
    # beyond the bounded operations ring, which records exactly these failed
    # requests on purpose (Phase 1, S5/T1.3).
    assert list((tmp_path / "vibrantes").rglob("*")) == []
    state_files = {
        path.name
        for path in (tmp_path / "state-root").rglob("*")
        if path.is_file()
    }
    assert state_files <= {"operations-ring.jsonl"}


def test_semantic_single_run_continuation_uses_guarded_machinery_and_handoff(monkeypatch, tmp_path) -> None:
    """PR 2 continuation (task 2.3): one semantic run backs a diskless proposal.

    The same run that emits proposal_ready also supplies the candidate delta;
    the server creates the guarded session, serializes a server-owned diskless
    proposal, and the created session inherits guided_handoff (no second run).
    """
    semantic_runs = _SemanticRuns({
        "state": "proposal_ready",
        "response": "Propuesta lista.",
        "request_id": "r-1",
        "session_id": "s-1",
        "guided": True,
        "guided_explicitness": "imperative",
        "target": {"kind": "flow", "id": "guided-character"},
        "continuation": {"outcome": "delta", "delta": {"name": "Rhyz's Wife", "desire": "freedom"}},
    })
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PENDING_PROPOSALS", {})
    monkeypatch.setattr(api_server, "_named_reference_context", lambda _mundo, _prompt: ("", False, None))
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    created = client.post("/api/vibrantes/ai/ask", json={"prompt": "Define el perfil de un ser que lo protege"})
    assert created.status_code == 200
    envelope = created.json()
    assert envelope["state"] == "proposal_ready"
    assert envelope["target"] == "personajes/rhyz-s-wife.md"
    assert envelope["guided_session_id"].startswith("guided-")
    assert semantic_runs.starts == 1

    recovered = client.get(f"/api/vibrantes/guided-character/session/{envelope['guided_session_id']}")
    assert recovered.status_code == 200
    assert recovered.json()["session_id"] == envelope["guided_session_id"]

    handoff = client.post("/api/vibrantes/ai/ask/activity", json={
        "prompt": "x", "session_id": "chat-1",
        "guided_session_id": envelope["guided_session_id"],
        "guided_revision": envelope["guided_revision"],
    })
    assert handoff.status_code == 503
    assert handoff.json()["code"] == "guided_handoff"
    assert semantic_runs.starts == 1
    assert not (tmp_path / "vibrantes" / "personajes").exists()


def test_semantic_proposal_ready_with_incomplete_delta_asks_one_question(monkeypatch, tmp_path) -> None:
    """proposal_ready delta is not a trusted completeness claim.

    When the single-run delta lacks the minimum identity data (name + desire),
    the server does NOT emit a proposal/diff: it converts the delta into exactly
    one focused question and keeps the guided session in conversation.
    """
    semantic_runs = _SemanticRuns({
        "state": "proposal_ready",
        "response": "Propuesta lista.",
        "request_id": "r-1",
        "session_id": "s-1",
        "guided": True,
        "guided_explicitness": "imperative",
        "target": {"kind": "flow", "id": "guided-character"},
        "continuation": {"outcome": "delta", "delta": {"relation": "brother of Rhyz", "scene": "a storm at sea"}},
    })
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PENDING_PROPOSALS", {})
    monkeypatch.setattr(api_server, "_named_reference_context", lambda _mundo, _prompt: ("", False, None))
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    created = client.post("/api/vibrantes/ai/ask", json={"prompt": "Define el perfil de un ser que lo protege"})
    assert created.status_code == 200
    envelope = created.json()
    assert "state" not in envelope
    assert envelope["response"] and "?" in envelope["response"]
    assert envelope["guided_session_id"].startswith("guided-")
    assert envelope["guided_state"]["phase"] == "conversation"
    assert envelope["guided_state"]["proposal"] is None
    assert envelope["guided_state"]["candidate"]["proposals"] == {}
    assert "proposal" not in envelope and "target" not in envelope and "digest" not in envelope
    assert semantic_runs.starts == 1
    assert not (tmp_path / "vibrantes" / "personajes").exists()
    # The demoted delta is the author's data: preserved internally, never public.
    recovered = api_server._GUIDED_SESSIONS.recover(envelope["guided_session_id"], "author-1")
    assert recovered is not None
    assert recovered.candidate.observations["relation"] == "brother of Rhyz"
    assert recovered.candidate.observations["scene"] == "a storm at sea"


# ---------------------------------------------------------------------------
# PR2 consent lifecycle: token consume + accept/decline endpoints (REQ-GFC-05/07)
# ---------------------------------------------------------------------------


def _musing_continuation_payload(state: str = "require_confirmation") -> dict:
    """A musing single-run envelope: semantic decision + typed continuation."""
    return {
        "state": state,
        "response": "Hermes semantic answer.",
        "request_id": "r-consent",
        "session_id": "s-consent",
        "guided": True,
        "guided_explicitness": "musing",
        "target": {"kind": "flow", "id": "guided-character"},
        "continuation": (
            {"outcome": "question", "question": "¿Creo este personaje?"}
            if state == "require_confirmation"
            else {"outcome": "delta", "delta": {"name": "Rhyz's Wife", "desire": "freedom"}}
        ),
    }


def _consent_harness(monkeypatch, tmp_path, *payloads):
    """Wire a musing suggestion path with isolated memory, sessions, tokens."""
    (tmp_path / "vibrantes").mkdir(exist_ok=True)
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PENDING_PROPOSALS", {})
    monkeypatch.setattr(api_server, "_GUIDED_CONSENT_TOKENS", {})
    monkeypatch.setattr(api_server, "_named_reference_context", lambda _mundo, _prompt: ("", False, None))
    memory = api_server.ConversationMemoryStore(":memory:")
    monkeypatch.setattr(api_server, "_CONVERSATION_MEMORY", memory)
    runs = _SemanticRuns(*payloads)
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(runs))
    return memory, runs


def _issue_consent_suggestion(client: TestClient, session_id: str = "consent-1") -> str:
    """Drive one musing chat turn and return the issued consent token."""
    response = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "Quisiera que me propongas un compañero para ese mundo",
        "session_id": session_id,
    })
    assert response.status_code == 200, response.text
    envelope = response.json()
    assert envelope["consent"] == "required"
    assert "guided_session_id" not in envelope
    return envelope["consent_token"]


def test_consent_accept_opens_deferred_flow_with_single_hermes_run(monkeypatch, tmp_path) -> None:
    """REQ-GFC-05: accept consumes the token and opens the guided flow with NO
    second Hermes run and WITHOUT route_new_character_intent."""
    _memory, runs = _consent_harness(
        monkeypatch, tmp_path, _musing_continuation_payload("require_confirmation"),
    )
    token = _issue_consent_suggestion(client)
    assert runs.starts == 1

    routed: list[str] = []
    monkeypatch.setattr(
        api_server, "route_new_character_intent",
        lambda *args, **kwargs: routed.append("route") or None,
    )
    accepted = client.post(
        "/api/vibrantes/guided-character/consent/accept", json={"token": token},
    )
    assert accepted.status_code == 200, accepted.text
    envelope = accepted.json()
    assert envelope["state"] == "require_confirmation"
    assert envelope["guided_session_id"].startswith("guided-")
    assert envelope["guided_state"]["phase"] == "confirmation"
    assert "consent" not in envelope and "consent_token" not in envelope
    assert runs.starts == 1          # the accept click starts no Hermes run
    assert routed == []              # no lexical re-routing on accept


def test_consent_accept_replayed_token_fails_closed(monkeypatch, tmp_path) -> None:
    """REQ-GFC-07: a consumed token can never open a second session."""
    _consent_harness(monkeypatch, tmp_path, _musing_continuation_payload())
    token = _issue_consent_suggestion(client)
    sessions = api_server._GUIDED_SESSIONS
    first = client.post("/api/vibrantes/guided-character/consent/accept", json={"token": token})
    assert first.status_code == 200
    replay = client.post("/api/vibrantes/guided-character/consent/accept", json={"token": token})
    assert replay.status_code == 422
    assert len(sessions._sessions) == 1


def test_consent_accept_expired_token_fails_closed(monkeypatch, tmp_path) -> None:
    """REQ-GFC-07: an expired token opens nothing and is discarded."""
    _consent_harness(monkeypatch, tmp_path, _musing_continuation_payload())
    token = _issue_consent_suggestion(client)
    record = api_server._GUIDED_CONSENT_TOKENS[token]
    record["created_at"] = (
        datetime.now(timezone.utc) - api_server.CONSENT_TOKEN_TTL - timedelta(minutes=1)
    )
    sessions = api_server._GUIDED_SESSIONS
    response = client.post("/api/vibrantes/guided-character/consent/accept", json={"token": token})
    assert response.status_code == 422
    assert sessions._sessions == {}
    assert token not in api_server._GUIDED_CONSENT_TOKENS


def test_consent_accept_foreign_principal_fails_closed(monkeypatch, tmp_path) -> None:
    """REQ-GFC-07: a foreign token opens nothing and does not destroy the
    rightful owner's pending token."""
    _consent_harness(monkeypatch, tmp_path, _musing_continuation_payload())
    token = _issue_consent_suggestion(client)
    sessions = api_server._GUIDED_SESSIONS
    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda _request: api_server.EditPrincipal("intruder"),
    )
    response = client.post("/api/vibrantes/guided-character/consent/accept", json={"token": token})
    assert response.status_code == 422
    assert sessions._sessions == {}
    assert token in api_server._GUIDED_CONSENT_TOKENS


def test_consent_accept_malformed_token_fails_closed(monkeypatch, tmp_path) -> None:
    """REQ-GFC-07: a malformed token opens nothing."""
    _consent_harness(monkeypatch, tmp_path, _musing_continuation_payload())
    sessions = api_server._GUIDED_SESSIONS
    response = client.post(
        "/api/vibrantes/guided-character/consent/accept", json={"token": "not-a-token"},
    )
    assert response.status_code == 422
    assert sessions._sessions == {}


def test_consent_decline_discards_token_records_flag_and_blocks_accept(monkeypatch, tmp_path) -> None:
    """REQ-GFC-06/07: decline persists the flag, creates no session, and the
    discarded token can never be accepted afterwards."""
    memory, runs = _consent_harness(monkeypatch, tmp_path, _musing_continuation_payload())
    token = _issue_consent_suggestion(client)
    sessions = api_server._GUIDED_SESSIONS

    declined = client.post(
        "/api/vibrantes/guided-character/consent/decline", json={"token": token},
    )
    assert declined.status_code == 200
    assert declined.json() == {"consent": "declined"}
    assert memory.guided_consent_declined("consent-1", "vibrantes") is True
    assert sessions._sessions == {}

    accepted = client.post(
        "/api/vibrantes/guided-character/consent/accept", json={"token": token},
    )
    assert accepted.status_code == 422
    assert sessions._sessions == {}
    assert runs.starts == 1


def test_consent_decline_foreign_token_fails_closed_without_write(monkeypatch, tmp_path) -> None:
    """REQ-GFC-07: a foreign decline writes no durable decline flag."""
    memory, _runs = _consent_harness(monkeypatch, tmp_path, _musing_continuation_payload())
    token = _issue_consent_suggestion(client)
    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda _request: api_server.EditPrincipal("intruder"),
    )
    response = client.post(
        "/api/vibrantes/guided-character/consent/decline", json={"token": token},
    )
    assert response.status_code == 422
    assert memory.guided_consent_declined("consent-1", "vibrantes") is False


def test_guided_start_fails_closed_when_semantic_unavailable(monkeypatch, tmp_path) -> None:
    """PR3 (task 3.2): guided start gates on a validated Hermes decision.

    Unavailable Hermes fails closed with a blocked-safe envelope, zero session
    creation, zero writes, and NO lexical shortcut: route_new_character_intent
    never runs before the semantic gate.
    """
    lexical = []
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    sessions = GuidedSessionStore()
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", sessions)
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", object())
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", None)
    monkeypatch.setattr(api_server, "route_new_character_intent", lambda *a, **k: lexical.append("lexical") or None)

    response = client.post("/api/vibrantes/guided-character/session", json={
        "author_input": "Create a character",
    })

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "blocked"
    assert body["unavailable"] is True
    assert body["response"].startswith("El Asistente IA no pudo")
    assert lexical == []
    assert sessions._sessions == {}
    assert not list((tmp_path / "vibrantes").rglob("*.md"))


def test_guided_turn_fails_closed_when_semantic_unavailable(monkeypatch, tmp_path) -> None:
    """PR3 (task 3.2): guided continuation gates on a validated Hermes decision.

    Unavailable Hermes fails closed with zero session mutation, proposal, or
    write.
    """
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    sessions = GuidedSessionStore()
    state = sessions.create("guided-1", "vibrantes", "author-1")
    state.messages.append(TypedMessage(MessageType.ASSISTANT_RESPONSE, {"question": "What drives them?"}, 1))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", sessions)
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", None)

    response = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": "guided-1", "base_revision": 0, "author_input": "Freedom",
    })

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "blocked"
    assert body["unavailable"] is True
    assert body["response"].startswith("El Asistente IA no pudo")
    assert sessions.recover("guided-1", "author-1").revision == 0


def test_guided_start_semantic_decides_before_lexical_policy(monkeypatch, tmp_path) -> None:
    """PR3 (task 3.2): Hermes interprets guided creation BEFORE any lexical
    guided policy; route_new_character_intent derives policy only after a
    validated decision."""
    order = []
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_named_reference_context", lambda *_args: ("", False, None))

    async def provider(request, _token):
        order.append("guided_provider")
        return {
            "protocol_version": request.protocol_version, "request_id": request.request_id,
            "session_id": request.session_id, "outcome": "question", "question": "What drives them?",
        }

    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    runs = _guided_semantic_allow(monkeypatch, count=1)
    provider_semantic = api_server._SEMANTIC_PROVIDER
    original_decide = provider_semantic.decide

    async def recorded_decide(*args, **kwargs):
        order.append("semantic.decide")
        return await original_decide(*args, **kwargs)

    provider_semantic.decide = recorded_decide
    real_route = api_server.route_guided_intent

    def recorded_route(*args, **kwargs):
        order.append("route_guided_intent")
        return real_route(*args, **kwargs)

    monkeypatch.setattr(api_server, "route_guided_intent", recorded_route)

    response = client.post("/api/vibrantes/guided-character/session", json={"level": "1º",
        "author_input": "Create a character",
    })

    assert response.status_code == 200
    assert order == ["semantic.decide", "route_guided_intent", "guided_provider"]
    assert runs.starts == 1


def test_guided_turn_semantic_decides_before_confirmation_policy(monkeypatch, tmp_path) -> None:
    """PR3 (task 3.2): Hermes interprets a typed confirmation BEFORE the lexical
    confirmation policy runs on the guarded /guided-character/turn surface."""
    order = []
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    sessions = GuidedSessionStore()
    state = sessions.create("guided-1", "vibrantes", "author-1")
    confirming = sessions.begin_confirmation("guided-1", "author-1", "Crea un personaje", "¿Sí o no?")
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", sessions)
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", None)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    runs = _guided_semantic_allow(monkeypatch, count=1)
    provider_semantic = api_server._SEMANTIC_PROVIDER
    original_decide = provider_semantic.decide

    async def recorded_decide(*args, **kwargs):
        order.append("semantic.decide")
        return await original_decide(*args, **kwargs)

    provider_semantic.decide = recorded_decide

    def recorded_confirmation(*args, **kwargs):
        order.append("confirmation_decision")
        return None  # ambiguous -> re-prompt, guided provider stays off

    monkeypatch.setattr(api_server, "confirmation_decision", recorded_confirmation)

    response = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": "guided-1", "base_revision": confirming.revision, "author_input": "quizás",
    })

    assert response.status_code == 200
    assert order == ["semantic.decide", "confirmation_decision"]
    assert runs.starts == 1


def test_seeded_library_leaves_builtin_guided_runtime_untouched(monkeypatch, tmp_path) -> None:
    """S6: the seeded library never wires or alters the builtin guided runtime.

    A library with the bundled foundational seed installed must behave exactly
    like the pre-change builtin pin: ``_ACTIVE_METHODOLOGY_VERSION`` stays
    ``"builtin"`` and the guided snapshot for a world without an activation is
    the builtin contract (no compiled methodology is loaded dynamically).
    """
    seed_root = tmp_path / "seeds"
    shutil.copytree(SEED_ROOT, seed_root)
    library = MethodologyLibrary(tmp_path / "library.json")
    report = install_seeds(library, seed_root)
    assert report.installed == 4
    monkeypatch.setattr(api_server, "_METHODOLOGY_LIBRARY", library)

    assert api_server._BUILTIN_METHODOLOGY_VERSION == "builtin"
    assert api_server._ACTIVE_METHODOLOGY_VERSION == "builtin"
    snapshot = api_server._active_methodology_snapshot("nec")
    assert snapshot.skill_id == "guided-character-v1"
    assert snapshot.skill_version == "builtin"
    assert snapshot.compiled_contract_digest is None
    assert api_server._compiled_contract_markdown("nec") is None


class _SpecimenCapturingProvider:
    """Guided provider that records the convergence_specimen_markdown hint."""

    def __init__(self) -> None:
        self.received: list[str | None] = []

    async def invoke(self, request, token, *, compiled_contract_markdown=None,
                     convergence_specimen_markdown=None) -> dict:
        self.received.append(convergence_specimen_markdown)
        return {
            "protocol_version": "guided-character-v1",
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "What drives them?",
        }


class TestConvergenceSpecimenB5:
    """R10/R11/R13 (④b): the convergence specimen is resolved pre-invocation
    in ``_guided_continue`` and threaded beside the compiled contract — never
    on turn one, gated by the finished-exchange conjunct, exactly one block
    when the gate passes, and fail-open byte-identical for pre-PR④ records."""

    def _wired_library(self, tmp_path: Path) -> MethodologyLibrary:
        """Library with the REAL wired seed published and activated for
        ``vibrantes``; the seed is copied under the patched DATA root (WU-2),
        so the serving seam is hermetic instead of reading the real repo."""
        seed_root = tmp_path / "seeds"
        shutil.copytree(SEED_ROOT, seed_root)
        # The serving seam resolves ``<data root>/data/methodology/seeds``; the
        # harness patches PROJECT_ROOT to ``tmp_path``, so mirror the seed there.
        served = tmp_path / "data" / "methodology" / "seeds"
        served.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(SEED_ROOT, served, dirs_exist_ok=True)
        library = MethodologyLibrary(tmp_path / "library.json")
        report = install_seeds(library, seed_root)
        assert report.installed == 4
        library.activate("vibrantes", "narrative-character-creation", "1.5")
        return library

    def _harness(self, monkeypatch, tmp_path: Path, *, mode: str = "full",
                 library: MethodologyLibrary | None = None):
        (tmp_path / "vibrantes").mkdir()
        monkeypatch.setattr(api_server, "PROJECT_ROOT", tmp_path)
        monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
        provider = _SpecimenCapturingProvider()
        store = GuidedSessionStore()
        store.create(
            "guided-1", "vibrantes", "author-1", mode=mode,
            depth="fundamental" if mode == "fast" else "standard",
        )
        monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", store)
        monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
        monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities(
            "guided-character-v1", True, True, True, 90_000,
        ))
        if library is not None:
            monkeypatch.setattr(api_server, "_METHODOLOGY_LIBRARY", library)
        return provider, store

    @staticmethod
    def _finish_exchange(store: GuidedSessionStore) -> None:
        """Commit one provider DELTA: a finished exchange (PROPOSAL) and a
        minimum-complete candidate (identity + desire) in one step."""
        request = GuidedRequest(
            PROTOCOL_VERSION, "req-1", "guided-1", "vibrantes", 0, "author-1",
            "Create a character",
        )
        response = GuidedResponse(
            PROTOCOL_VERSION, "req-1", "guided-1", 0, Outcome.DELTA,
            delta={"name": "Pert", "desire": "freedom"},
        )
        assert store.commit(request, response) is not None

    def test_never_turn_one_resolves_no_specimen(self, monkeypatch, tmp_path) -> None:
        """Scenario "never turn one": turn one resolves NO specimen — the
        prompt stays byte-identical to pre-PR④ (the None hint path is locked
        byte-for-byte in the provider tests)."""
        provider, _ = self._harness(monkeypatch, tmp_path, library=self._wired_library(tmp_path))
        asyncio.run(api_server._guided_continue(
            "vibrantes", "guided-1", 0, "Create a character",
            api_server.EditPrincipal("author-1"),
        ))
        assert provider.received == [None]

    def test_fast_mode_guard_finished_exchange_conjunct_blocks(self, monkeypatch, tmp_path) -> None:
        """Scenario "fast-mode guard": fast mode short-circuits the gate, but
        the finished-exchange conjunct still blocks injection on turn one."""
        provider, _ = self._harness(
            monkeypatch, tmp_path, mode="fast", library=self._wired_library(tmp_path),
        )
        asyncio.run(api_server._guided_continue(
            "vibrantes", "guided-1", 0, "Create a character",
            api_server.EditPrincipal("author-1"),
        ))
        assert provider.received == [None]

    def test_gate_passed_injects_exactly_one_specimen_block(self, monkeypatch, tmp_path) -> None:
        """Scenario "gate-passed injects": a gate-passed turn appends exactly
        one specimen block (unknown nivel → 1º default first-pin exemplar)."""
        provider, store = self._harness(monkeypatch, tmp_path, library=self._wired_library(tmp_path))
        self._finish_exchange(store)
        asyncio.run(api_server._guided_continue(
            "vibrantes", "guided-1", 1, "Add a scar",
            api_server.EditPrincipal("author-1"),
        ))
        assert len(provider.received) == 1
        block = provider.received[0]
        assert block is not None
        assert block.count("[Convergence specimen — nivel ") == 1
        assert block.startswith("[Convergence specimen — nivel 1º]")
        assert "Nara Veless" in block

    def test_pre_pr4_fail_open_record_without_adjuntos_stays_byte_identical(
        self, monkeypatch, tmp_path,
    ) -> None:
        """Scenario "pre-PR④ fail-open": a published record WITHOUT adjuntos
        resolves no specimen even on a gate-passed turn — the prompt stays
        byte-identical to today."""
        library = self._wired_library(tmp_path)
        payload = json.loads((tmp_path / "library.json").read_text(encoding="utf-8"))
        record = next(iter(payload["published"].values()))
        record.pop("adjuntos", None)
        (tmp_path / "library.json").write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        stripped = MethodologyLibrary(tmp_path / "library.json")
        stripped.activate("vibrantes", "narrative-character-creation", "1.5")
        provider, store = self._harness(monkeypatch, tmp_path, library=stripped)
        self._finish_exchange(store)
        asyncio.run(api_server._guided_continue(
            "vibrantes", "guided-1", 1, "Add a scar",
            api_server.EditPrincipal("author-1"),
        ))
        assert provider.received == [None]


# ---------------------------------------------------------------------------
# WU-3.3 — guided-native: native body drives the continuation; consent stays
# 100% server-side; one-question-per-turn server enforcement (REQ-GN-1..4,
# REQ-GF-2, design §2 Q6/Q8 + §4 ``first_pending_question``).
# ---------------------------------------------------------------------------


class _HintCapturingProvider:
    """Guided provider recording the methodology/contract hint each turn."""

    def __init__(self) -> None:
        self.compiled: list[str | None] = []
        self.specimen: list[str | None] = []

    async def invoke(self, request, token, *, compiled_contract_markdown=None,
                     convergence_specimen_markdown=None) -> dict:
        self.compiled.append(compiled_contract_markdown)
        self.specimen.append(convergence_specimen_markdown)
        return {
            "protocol_version": "guided-character-v1",
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "What drives them?",
        }


def _wired_guided_library(tmp_path: Path) -> MethodologyLibrary:
    """REAL library with the guided seed published and activated for
    ``vibrantes``; the seed is mirrored under the patched DATA root (WU-2) so
    the serving seam stays hermetic instead of reading the real repo."""
    seed_root = tmp_path / "seeds"
    shutil.copytree(SEED_ROOT, seed_root)
    served = tmp_path / "data" / "methodology" / "seeds"
    served.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SEED_ROOT, served, dirs_exist_ok=True)
    library = MethodologyLibrary(tmp_path / "library.json")
    report = install_seeds(library, seed_root)
    assert report.installed == 4
    library.activate("vibrantes", "narrative-character-creation", "1.5")
    return library


def _make_guided_native_healthy(monkeypatch, tmp_path, library, world="vibrantes") -> None:
    """Flag ON + healthy native channel: dedicated profile carries ``skills``,
    the live folder exists with a current revision, the probe is open — so the
    guided turn is served by the ``native`` channel (health matrix row 1)."""
    (tmp_path / world).mkdir(exist_ok=True)
    monkeypatch.setattr(api_server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_methodology_library", lambda: library)
    hermes_home = tmp_path / "hermes-home"
    hermes_home.mkdir(exist_ok=True)
    (hermes_home / "config.yaml").write_text(
        "platform_toolsets:\n  api_server:\n    - file\n    - skills\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    monkeypatch.setattr(api_server, "_PROBE_PASSED", True)
    monkeypatch.setattr(api_server, "_active_world", lambda: world)
    library.set_native_channel(world, True)
    live = resolve_skills_dir(tmp_path)
    live.mkdir(parents=True, exist_ok=True)
    (live / ".gitkeep").write_bytes(b"")
    marker = b"rev-wu-3-3\n"
    (live / ".demiurgos-revision").write_bytes(marker)
    staging = revision_marker_path(tmp_path)
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_bytes(marker)
    api_server._NATIVE_HEALTH_MEMO.clear()


def _semantic_payload(state="allow", **overrides):
    payload = {
        "state": state,
        "response": "Hermes semantic answer.",
        "request_id": "request-1",
        "session_id": "chat-1",
        "guided": True,
    }
    payload.update(overrides)
    return payload


def _continuation_semantic_payload(state="proposal_ready", **overrides):
    """Single-run envelope: semantic decision + typed guided continuation."""
    payload = {
        "state": state,
        "response": "Hermes semantic answer.",
        "request_id": "request-1",
        "session_id": "chat-1",
        "guided": True,
        "guided_explicitness": "imperative",
        "target": {"kind": "flow", "id": "guided-character"},
        "continuation": {
            "outcome": "question" if state == "require_confirmation" else "delta",
            "question": "¿Creo este personaje?" if state == "require_confirmation" else None,
            "delta": None if state == "require_confirmation" else {"name": "Rhyz's Wife", "desire": "freedom"},
        },
    }
    payload.update(overrides)
    return payload


def test_guided_continuation_driven_by_native_skill_body_when_channel_native(
    monkeypatch, tmp_path,
) -> None:
    """REQ-GN-1 scenario 1 (3.3.2): with the flag ON the native ``SKILL.md``
    body (method + co-creation rules) drives the guided continuation; the
    legacy compiled contract and the convergence specimen never reach the
    provider (single channel, REQ-GN-4)."""
    library = _wired_guided_library(tmp_path)
    _make_guided_native_healthy(monkeypatch, tmp_path, library)
    assert api_server._active_channel_state() == "native"
    activation = library.active_for("vibrantes", api_server.GUIDED_CHARACTER_FLOW)
    published = library.get_published(activation.skill_id, activation.version)
    native_body = (published.source or "").rstrip() + "\n\n" + CO_CREATION_RULES_BLOCK
    legacy_contract = project_contract_markdown(published)

    provider = _HintCapturingProvider()
    store = GuidedSessionStore()
    store.create("guided-native-1", "vibrantes", "author-1")
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", store)
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities(
        "guided-character-v1", True, True, True, 90_000,
    ))

    asyncio.run(api_server._guided_continue(
        "vibrantes", "guided-native-1", 0, "Create a character",
        api_server.EditPrincipal("author-1"),
    ))

    # The native body — not the legacy contract — drives the continuation.
    assert provider.compiled == [native_body]
    assert provider.specimen == [None]
    assert CO_CREATION_RULES_BLOCK in provider.compiled[0]
    assert provider.compiled[0] != legacy_contract
    # The legacy projection is suppressed on the guided path (path d).
    assert api_server._compiled_contract_markdown(
        "vibrantes", api_server.DEFAULT_FLOW_TYPE,
    ) is None
    assert api_server._convergence_specimen_markdown(
        "vibrantes", api_server.DEFAULT_FLOW_TYPE,
        store.recover("guided-native-1", "author-1"),
    ) is None


def test_guided_path_single_channel_flag_on_and_byte_identical_flag_off(
    monkeypatch, tmp_path,
) -> None:
    """REQ-GN-4 / REQ-GF-1 (3.3.9): with the flag ON the guided path has
    exactly one channel — the native body, never the legacy compiled contract
    or the convergence specimen (cross-ref 3.2.14/3.2.15). With the flag OFF
    the baseline injection is byte-identical: the continuation receives
    exactly the legacy resolver's output, not the native body."""
    library = _wired_guided_library(tmp_path)
    activation = library.active_for("vibrantes", api_server.GUIDED_CHARACTER_FLOW)
    published = library.get_published(activation.skill_id, activation.version)
    native_body = (published.source or "").rstrip() + "\n\n" + CO_CREATION_RULES_BLOCK

    # Control: flag OFF — baseline injection byte-identical.
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_methodology_library", lambda: library)
    off_provider = _HintCapturingProvider()
    off_store = GuidedSessionStore()
    off_store.create("guided-off-1", "vibrantes", "author-1")
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", off_store)
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", off_provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities(
        "guided-character-v1", True, True, True, 90_000,
    ))
    assert api_server._active_channel_state() == "legacy"
    baseline = api_server._compiled_contract_markdown(
        "vibrantes", api_server.DEFAULT_FLOW_TYPE,
    )
    asyncio.run(api_server._guided_continue(
        "vibrantes", "guided-off-1", 0, "Create a character",
        api_server.EditPrincipal("author-1"),
    ))
    assert baseline == project_contract_markdown(published)
    assert off_provider.compiled == [baseline]
    assert off_provider.specimen == [None]
    assert CO_CREATION_RULES_BLOCK not in (baseline or "")

    # Flag ON — exactly one channel: the native body replaces the contract.
    _make_guided_native_healthy(monkeypatch, tmp_path, library)
    on_provider = _HintCapturingProvider()
    on_store = GuidedSessionStore()
    on_store.create("guided-on-1", "vibrantes", "author-1")
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", on_store)
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", on_provider)
    assert api_server._active_channel_state() == "native"
    asyncio.run(api_server._guided_continue(
        "vibrantes", "guided-on-1", 0, "Create a character",
        api_server.EditPrincipal("author-1"),
    ))
    assert on_provider.compiled == [native_body]
    assert on_provider.specimen == [None]
    assert on_provider.compiled[0] != baseline


def test_consent_stays_server_side_with_flag_on(monkeypatch, tmp_path) -> None:
    """REQ-GN-2 / REQ-GF-2 (3.3.8): with the native channel live the consent
    machinery is 100% server-side — musing yields ``consent: "required"`` plus
    a one-shot token and NO session; imperative auto-opens server-side; the
    server store owns the tokens and the sessions (``_GUIDED_SESSIONS``)."""
    library = _wired_guided_library(tmp_path)
    _make_guided_native_healthy(monkeypatch, tmp_path, library)
    assert api_server._active_channel_state() == "native"
    api_server._GUIDED_CONSENT_TOKENS.clear()
    memory = api_server.ConversationMemoryStore(":memory:")
    monkeypatch.setattr(api_server, "_CONVERSATION_MEMORY", memory)
    sessions = GuidedSessionStore()
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", sessions)
    monkeypatch.setattr(api_server, "_GUIDED_PENDING_PROPOSALS", {})
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_named_reference_context", lambda _m, _p: ("", False, None))

    # Musing ⇒ consent suggestion + one-shot token, zero session created.
    musing_runs = _SemanticRuns(
        _continuation_semantic_payload("require_confirmation", guided_explicitness="musing"),
    )
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(musing_runs))
    musing = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "quiero crear un personaje", "session_id": "consent-1",
    }).json()
    assert musing["state"] == "require_confirmation"
    assert musing["consent"] == "required"
    assert musing["consent_token"].startswith("ct-")
    assert musing["guided_explicitness"] == "musing"
    assert "guided_session_id" not in musing
    assert sessions._sessions == {}
    assert api_server._GUIDED_CONSENT_TOKENS  # one-shot token lives server-side

    # Imperative ⇒ the server auto-opens the session (no second Hermes run).
    imperative_runs = _SemanticRuns(
        _continuation_semantic_payload("require_confirmation", guided_explicitness="imperative"),
    )
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(imperative_runs))
    imperative = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "quiero crear un personaje", "session_id": "chat-2",
    }).json()
    assert imperative["guided_explicitness"] == "imperative"
    assert imperative["guided_session_id"].startswith("guided-")
    assert imperative["guided_state"]["path"] == ""
    assert imperative["guided_state"]["pending_kind"] == "path"
    assert "consent" not in imperative
    assert any(
        state.world == "vibrantes"
        for state in sessions._sessions.values()
    )
    assert musing_runs.starts == 1
    assert imperative_runs.starts == 1


def test_decline_records_durable_server_flag_with_flag_on(monkeypatch, tmp_path) -> None:
    """REQ-GF-2 (3.3.8): with the flag ON a suggestion left unaccepted is a
    durable server-side decline (TTL 24 h) — the session is never re-nagged and
    no session is ever opened."""
    library = _wired_guided_library(tmp_path)
    _make_guided_native_healthy(monkeypatch, tmp_path, library)
    api_server._GUIDED_CONSENT_TOKENS.clear()
    memory = api_server.ConversationMemoryStore(":memory:")
    monkeypatch.setattr(api_server, "_CONVERSATION_MEMORY", memory)
    sessions = GuidedSessionStore()
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", sessions)
    monkeypatch.setattr(api_server, "_GUIDED_PENDING_PROPOSALS", {})
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _request: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_named_reference_context", lambda _m, _p: ("", False, None))
    runs = _SemanticRuns(
        _continuation_semantic_payload("require_confirmation", guided_explicitness="musing"),
        _semantic_payload("allow"),
        _continuation_semantic_payload("require_confirmation", guided_explicitness="musing"),
    )
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(runs))

    first = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "quiero crear un personaje", "session_id": "consent-2",
    }).json()
    assert first["consent"] == "required"
    assert memory.guided_consent_declined("consent-2", "vibrantes") is False

    # Keeps chatting: the unaccepted suggestion is a durable server decline.
    second = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "gracias", "session_id": "consent-2",
    }).json()
    assert memory.guided_consent_declined("consent-2", "vibrantes") is True

    third = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "quiero crear un personaje", "session_id": "consent-2",
    }).json()
    assert third["state"] == "allow"
    assert "consent" not in third and "consent_token" not in third
    assert "guided_session_id" not in third and "guided_state" not in third
    assert sessions._sessions == {}
    assert runs.starts == 3


def _publish_guided_method(skill_id: str = "narrative-character-creation", version: str = "1.0.0") -> None:
    """Publish an eligible/ineligible method in the isolated library."""
    library = api_server._methodology_library()
    description = "Co-crea personajes narrativos nuevos."
    draft = library.create_draft(
        skill_id=skill_id,
        version=version,
        name=skill_id,
        source="## Construcción segura\n\nHaz preguntas de a una.\n",
        description=description,
    )
    library.approve_trigger(draft, description, "author-1")
    library.publish(draft)


def test_consent_accept_chooses_method_per_session(monkeypatch, tmp_path) -> None:
    """S6: the consent card method applies to THIS session, over the legacy default."""
    _consent_harness(
        monkeypatch, tmp_path,
        _musing_continuation_payload("require_confirmation"),
        _musing_continuation_payload("require_confirmation"),
    )
    _publish_guided_method()
    api_server._methodology_library().activate(
        "vibrantes", "narrative-character-creation", "1.0.0",
    )

    token = _issue_consent_suggestion(client)
    factory = client.post("/api/vibrantes/guided-character/consent/accept", json={
        "token": token, "method_skill_id": "factory",
    })
    assert factory.status_code == 200, factory.text
    assert factory.json()["guided_state"]["methodology"]["factory"] is True

    token = _issue_consent_suggestion(client, session_id="consent-2")
    explicit = client.post("/api/vibrantes/guided-character/consent/accept", json={
        "token": token,
        "method_skill_id": "narrative-character-creation",
        "method_version": "1.0.0",
    })
    assert explicit.status_code == 200, explicit.text
    methodology = explicit.json()["guided_state"]["methodology"]
    assert methodology["skill_id"] == "narrative-character-creation"
    assert methodology["skill_version"] == "1.0.0"
    assert methodology["factory"] is False


def test_consent_accept_rejects_ineligible_method(monkeypatch, tmp_path) -> None:
    """S4: Cronología/Sistemas never become the guided method, even by API."""
    _consent_harness(monkeypatch, tmp_path, _musing_continuation_payload("require_confirmation"))
    _publish_guided_method("narrative-system-creation")
    token = _issue_consent_suggestion(client)
    rejected = client.post("/api/vibrantes/guided-character/consent/accept", json={
        "token": token,
        "method_skill_id": "narrative-system-creation",
        "method_version": "1.0.0",
    })
    assert rejected.status_code == 422
    assert "does not create characters" in rejected.json()["message"]
    assert api_server._GUIDED_SESSIONS._sessions == {}


def test_english_skip_control_advances_the_field_cursor(monkeypatch, tmp_path) -> None:
    """S2/S3: the English 'Skip this field' control records the skip and moves on."""
    async def provider(request, _token):
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _r: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=2)

    started = client.post("/api/vibrantes/guided-character/session", json={
        "author_input": "Create a character", "path": "fields", "level": "1º",
    })
    assert started.status_code == 200, started.text
    session = started.json()
    assert session["field_progress"]["key"] == "nombre"

    skipped = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": session["session_id"],
        "base_revision": session["revision"],
        "author_input": "Skip this field",
    })
    assert skipped.status_code == 200, skipped.text
    progress = skipped.json()["field_progress"]
    assert progress["key"] == "apodo"
    assert progress["skipped"] == ["nombre"]
    assert progress["covered"] == []
    recovered = api_server._GUIDED_SESSIONS.recover(session["session_id"], "author-1")
    assert recovered is not None and recovered.skipped_fields == ["nombre"]


def test_consent_accept_pins_the_fields_path(monkeypatch, tmp_path) -> None:
    """S1: the consent card's path choice is accepted and pinned by the backend."""
    _consent_harness(monkeypatch, tmp_path, _musing_continuation_payload("require_confirmation"))
    token = _issue_consent_suggestion(client)
    accepted = client.post("/api/vibrantes/guided-character/consent/accept", json={
        "token": token, "path": "fields",
    })
    assert accepted.status_code == 200, accepted.text
    body = accepted.json()
    assert body["guided_state"]["path"] == "fields"
    assert body["guided_state"]["field_progress"]["key"] == "nombre"
    recovered = api_server._GUIDED_SESSIONS.recover(body["guided_session_id"], "author-1")
    assert recovered is not None and recovered.path == "fields"


def test_consent_accept_rejects_invalid_path_without_a_session(monkeypatch, tmp_path) -> None:
    """S1: an unsupported consent path opens nothing."""
    _consent_harness(monkeypatch, tmp_path, _musing_continuation_payload())
    token = _issue_consent_suggestion(client)
    rejected = client.post("/api/vibrantes/guided-character/consent/accept", json={
        "token": token, "path": "bogus",
    })
    assert rejected.json()["state"] == "blocked"
    assert api_server._GUIDED_SESSIONS._sessions == {}


def test_plain_creation_intent_opens_the_guided_path_question(monkeypatch, tmp_path) -> None:
    """S1: a clear 'create a new character' in plain chat opens the guided flow
    and its first turn is the creation-path question (2026-11-09 Hesia)."""
    calls = []

    async def provider(request, _token):
        calls.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "¿Quién es?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _r: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    semantic_runs = _SemanticRuns(
        {
            "state": "allow", "response": "ok", "request_id": "r-1",
            "session_id": "s-1", "guided": True,
            "guided_explicitness": "imperative",
            "target": {"kind": "flow", "id": "guided-character"},
        },
        {"state": "allow", "response": "ok", "request_id": "r-2", "session_id": "s-1", "guided": True},
        {"state": "allow", "response": "ok", "request_id": "r-3", "session_id": "s-1", "guided": True},
    )
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    first = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "quiero crear un personaje nuevo", "session_id": "chat-1",
    })
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["guided"] is True
    assert body["guided_state"]["path"] == ""
    assert "Antes de empezar" in body["response"]
    assert calls == []  # the path question is server-owned

    chosen = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "1", "session_id": "chat-1",
        "guided_session_id": body["guided_session_id"],
        "guided_revision": body["guided_revision"],
    })
    assert chosen.status_code == 200, chosen.text
    chosen_state = chosen.json()
    assert chosen_state["path"] == "explore"
    assert chosen_state["pending_kind"] == "level"
    assert calls == []  # the level question is server-owned too

    levelled = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "1", "session_id": "chat-1",
        "guided_session_id": chosen_state["session_id"],
        "guided_revision": chosen_state["revision"],
    })
    assert levelled.status_code == 200, levelled.text
    assert levelled.json()["guided_state"]["level"] == "1º"
    assert len(calls) == 1


def _policy_decision(
    *, guided: bool, explicitness: str = "musing", state: str = "clarify",
    target: "SemanticTarget | None" = None,
) -> "api_server.SemanticDecision":
    return api_server.SemanticDecision(
        state=state,
        response="ok",
        request_id="r-1",
        session_id="s-1",
        guided=guided,
        guided_explicitness=explicitness,
        target=target,
    )


_FLOW_TARGET = SemanticTarget(kind="flow", id="guided-character")
_UNKNOWN_TARGET = SemanticTarget(kind="flow", id="no-such-flow")
_SKILL_TARGET = SemanticTarget(kind="skill", id="guided-character-v1")


def _expected_transition(state, guided, explicitness, target) -> str:
    if state == "blocked":
        return "blocked"
    if not guided:
        return "answer"
    if target is None or target.kind != "flow" or target.id not in api_server.GUIDED_FLOW_IDS:
        # A command that names no flow the server can open asks one closed
        # question instead of guessing or staying silent.
        return "clarify" if explicitness == "imperative" else "answer"
    return "open" if explicitness == "imperative" else "offer"


def test_opening_transition_matches_the_truth_table_for_every_cell() -> None:
    """S4: the whole opening policy is one table over gate-emitted fields.

    Every combination of the five states, ``guided`` false/true, both
    explicitness values, and a target that is present, absent, or unknown has
    exactly one expected transition. No cell can read the utterance because the
    function never receives it.
    """
    states = ("allow", "clarify", "require_confirmation", "proposal_ready", "blocked")
    targets = (None, _FLOW_TARGET, _UNKNOWN_TARGET)
    for state in states:
        for guided in (False, True):
            for explicitness in ("musing", "imperative"):
                for target in targets:
                    decision = _policy_decision(
                        guided=guided, explicitness=explicitness,
                        state=state, target=target,
                    )
                    assert api_server._opening_transition(decision) == _expected_transition(
                        state, guided, explicitness, target,
                    ), (state, guided, explicitness, target)
    assert api_server._opening_transition(None) == "blocked"


def test_opening_target_resolution_never_opens_an_unknown_or_skill_target() -> None:
    """S5: only a declared flow id named by the decision can open."""
    unknown = _policy_decision(
        guided=True, explicitness="imperative", target=_UNKNOWN_TARGET,
    )
    assert api_server._opening_profile(unknown) is None
    assert api_server._opening_transition(unknown) == "clarify"

    skill = _policy_decision(
        guided=True, explicitness="imperative", target=_SKILL_TARGET,
    )
    assert api_server._opening_profile(skill) is None
    assert api_server._opening_transition(skill) == "clarify"

    declared = _policy_decision(
        guided=True, explicitness="imperative", target=_FLOW_TARGET,
    )
    profile = api_server._opening_profile(declared)
    assert profile is not None and profile.flow_id == "guided-character"
    assert api_server._opening_transition(declared) == "open"


def test_retired_lexical_net_never_opens_a_non_guided_decision(
    monkeypatch, tmp_path,
) -> None:
    """S4/S6/S10: a non-guided decision never opens, even for a message full of
    creation terms. The lexical net that used to widen ``allow`` turns is gone."""
    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda _request: api_server.EditPrincipal("author-1"),
    )
    sessions = GuidedSessionStore()
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", sessions)
    monkeypatch.setattr(api_server, "_named_reference_context", lambda _m, _p: ("", False, None))
    runs = _SemanticRuns(_semantic_payload("allow", guided=False))
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(runs))

    response = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "quiero crear un personaje nuevo", "session_id": "chat-1",
    })

    assert response.status_code == 200, response.text
    envelope = response.json()
    assert envelope["state"] == "allow"
    assert "guided_session_id" not in envelope and "guided_state" not in envelope
    assert sessions._sessions == {}


def test_consent_offer_preserves_the_gate_answer(monkeypatch, tmp_path) -> None:
    """S7: a consent offer returns the gate's real answer, never the canned copy."""
    answer = "Te recomiendo empezar por el deseo y el conflicto del personaje."
    _memory, _runs = _consent_harness(
        monkeypatch, tmp_path,
        _continuation_semantic_payload(
            "require_confirmation", guided_explicitness="musing", response=answer,
        ),
    )

    response = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "Quisiera que me propongas un compañero para ese mundo",
        "session_id": "consent-1",
    })

    assert response.status_code == 200, response.text
    envelope = response.json()
    assert envelope["consent"] == "required"
    assert envelope["consent_token"].startswith("ct-")
    assert envelope["response"] == answer
    assert envelope["response"] != api_server.GUIDED_CONSENT_SUGGESTION_TEXT
    assert "guided_session_id" not in envelope


def test_agent_imperative_opens_the_path_question_on_ai_ask(monkeypatch, tmp_path) -> None:
    """S2/S4: the shared policy reaches /ai/ask too — an imperative decision with
    an unambiguous entity term asks the creation path even without a creation
    verb."""
    calls = []

    async def provider(request, _token):
        calls.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "¿Quién es?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _r: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    semantic_runs = _SemanticRuns({
        "state": "clarify", "response": "ok", "request_id": "r-1",
        "session_id": "s-1", "guided": True, "guided_explicitness": "imperative",
        "target": {"kind": "flow", "id": "guided-character"},
    })
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    first = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "un personaje para mi historia", "session_id": "chat-1",
    })
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["guided"] is True
    assert body["guided_state"]["path"] == ""
    assert "Antes de empezar" in body["response"]
    assert calls == []


def test_clear_creation_command_opens_with_the_path_question_and_the_named_target(
    monkeypatch, tmp_path,
) -> None:
    """S4/S5/S11: an imperative continuation opens the named flow, and a
    require_confirmation command starts with the creation-path question.

    The 2026-11-11 rule is restored: the yes/no typed confirmation is redundant
    when the creation-path question itself is the first turn, so the session
    opens with ``path`` unset.
    """
    calls = []

    async def provider(request, _token):
        calls.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "question",
            "question": "¿Quién es?",
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _r: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    semantic_runs = _SemanticRuns(
        {
            "state": "require_confirmation",
            "response": "¿Creo este personaje?",
            "request_id": "r-1",
            "session_id": "s-1",
            "guided": True,
            "guided_explicitness": "imperative",
            "target": {"kind": "flow", "id": "guided-character"},
            "continuation": {"outcome": "question", "question": "¿Creo este personaje?"},
        },
        {"state": "allow", "response": "ok", "request_id": "r-2", "session_id": "s-1", "guided": True},
    )
    monkeypatch.setattr(api_server, "_SEMANTIC_PROVIDER", api_server.SemanticIntentProvider(semantic_runs))

    first = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "quiero crear un personaje nuevo", "session_id": "chat-1",
    })
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["guided"] is True
    assert body["guided_state"]["path"] == ""
    assert body["guided_state"]["phase"] == "conversation"
    assert body["guided_state"]["pending_kind"] == "path"
    assert "Antes de empezar" in body["response"]
    assert body["response"] != "¿Creo este personaje?"
    assert calls == []  # the creation-path question is server-owned

    path_answered = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "1", "session_id": "chat-1",
        "guided_session_id": body["guided_session_id"],
        "guided_revision": body["guided_revision"],
    })
    assert path_answered.status_code == 200, path_answered.text
    path_state = path_answered.json()["guided_state"]
    assert path_state["path"] == "explore"
    assert path_state["pending_kind"] == "level"
    assert calls == []

    levelled = client.post("/api/vibrantes/ai/ask", json={
        "prompt": "1", "session_id": "chat-1",
        "guided_session_id": path_state["session_id"],
        "guided_revision": path_state["revision"],
    })
    assert levelled.status_code == 200, levelled.text
    assert levelled.json()["guided_state"]["level"] == "1º"
    assert len(calls) == 1


def test_level_choice_reads_numbers_and_labels() -> None:
    """The level turn accepts both the cardinal and the descriptive answer."""
    assert api_server._level_choice("1") == "1º"
    assert api_server._level_choice("2º secundario") == "2º"
    assert api_server._level_choice("relleno") == "3º"
    assert api_server._level_choice("create a character") is None


def test_level_question_follows_the_path_and_precedes_the_provider(
    monkeypatch, tmp_path,
) -> None:
    """S2/S3: path -> level -> provider, for a server-owned intake."""
    calls = []

    async def provider(request, _token):
        calls.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "delta",
            "delta": {"name": "Aria"},
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setenv("DEMIURGOS_LANGUAGE", "es")
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _r: api_server.EditPrincipal("author-1"))
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", GuidedSessionStore())
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    monkeypatch.setattr(api_server, "_named_reference_context", lambda *_a: ("", False, None))
    _guided_semantic_allow(monkeypatch, count=3)

    started = client.post("/api/vibrantes/guided-character/session", json={
        "author_input": "quiero crear un personaje nuevo", "path": "",
    })
    assert started.status_code == 200, started.text
    session = started.json()
    assert session["pending_kind"] == "path"
    assert calls == []

    path_answer = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": session["session_id"],
        "base_revision": session["revision"],
        "author_input": "2",
    })
    assert path_answer.status_code == 200, path_answer.text
    level_turn = path_answer.json()
    assert level_turn["path"] == "fields"
    assert level_turn["pending_kind"] == "level"
    assert level_turn["level"] == ""
    assert "nivel narrativo" in level_turn["pending_question"].casefold()
    assert calls == []  # the level question is server-owned

    level_answer = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": level_turn["session_id"],
        "base_revision": level_turn["revision"],
        "author_input": "3",
    })
    assert level_answer.status_code == 200, level_answer.text
    final = level_answer.json()
    assert final["level"] == "3º"
    assert final["pending_kind"] == ""
    assert final["field_progress"]["nivel"] == "3º"
    assert len(calls) == 1
    assert calls[0].author_input == "quiero crear un personaje nuevo"


def test_finished_exchange_is_never_interrupted_by_the_level_question(
    monkeypatch, tmp_path,
) -> None:
    """S5: a legacy session already in flight keeps its provider conversation."""
    calls = []

    async def provider(request, _token):
        calls.append(request)
        return {
            "protocol_version": request.protocol_version,
            "request_id": request.request_id,
            "session_id": request.session_id,
            "outcome": "delta",
            "delta": {"name": "Aria"},
        }

    (tmp_path / "vibrantes").mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", tmp_path)
    monkeypatch.setattr(api_server, "_resolve_principal", lambda _r: api_server.EditPrincipal("author-1"))
    store = GuidedSessionStore()
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", store)
    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", provider)
    monkeypatch.setattr(api_server, "_GUIDED_CAPABILITIES", Capabilities("guided-character-v1", True, True, True, 90_000))
    _guided_semantic_allow(monkeypatch, count=1)
    store.create("legacy-1", "vibrantes", "author-1", path="explore")
    request = api_server._compose_guided_request(
        request_id="r-1", session_id="legacy-1", mundo="vibrantes",
        revision=0, principal_id="author-1", author_input="Create a character",
    )
    store.commit(request, api_server.GuidedResponse(
        api_server.PROTOCOL_VERSION, "r-1", "legacy-1", 0,
        api_server.Outcome.QUESTION, question="What drives them?",
    ))

    turned = client.post("/api/vibrantes/guided-character/turn", json={
        "session_id": "legacy-1", "base_revision": 1, "author_input": "Freedom",
    })

    assert turned.status_code == 200, turned.text
    assert turned.json()["pending_kind"] == ""
    assert len(calls) == 1


def test_opening_profile_resolves_every_declared_flow_with_a_published_method() -> None:
    """A declared flow opens only if its profile resolves; never a wrong sheet."""
    import api_server
    from semantic_intent import SemanticDecision, SemanticTarget

    def decision(flow_id: str) -> SemanticDecision:
        return SemanticDecision(
            state="allow",
            response="ok",
            request_id="r-1",
            guided=True,
            guided_explicitness="imperative",
            target=SemanticTarget("flow", flow_id),
        )

    library = api_server._methodology_library()
    for flow_id in sorted(api_server.GUIDED_FLOW_IDS):
        candidates = library.list_methods_for_flow(flow_id)
        profile = api_server._opening_profile(decision(flow_id))
        if candidates or flow_id == api_server.GUIDED_CHARACTER_FLOW:
            assert profile is not None, flow_id
            assert profile.flow_id == flow_id
        else:
            assert profile is None, flow_id

    assert api_server._opening_profile(decision("guided-nope")) is None


def test_target_question_names_only_the_flows_that_can_open() -> None:
    """The closed question lists real options, not declarations that cannot open."""
    copy = api_server._target_question_copy()
    assert copy.endswith("?")
    available = api_server._available_flow_ids()
    assert available, "at least the embedded character contract must resolve"
    assert set(available) <= set(api_server.GUIDED_FLOW_IDS)
    labels = {
        "guided-character": "personaje",
        "guided-system": "sistema",
        "guided-chronology": "cronología",
        "guided-entity": "entidad",
    }
    for flow_id in available:
        assert labels[flow_id] in copy, flow_id


def test_target_question_response_is_a_clarification() -> None:
    from semantic_intent import SemanticResult

    decision = _policy_decision(
        guided=True, explicitness="imperative", target=_UNKNOWN_TARGET,
    )
    result = SemanticResult(decision=decision, attempts=1, request_id="r-1")
    payload = api_server._target_question_response(result)

    assert payload["state"] == "clarify"
    assert payload["action"] == "ask_question"
    assert payload["response"] == api_server._target_question_copy()
    assert payload["guided"] is False


# --- Slice 3: non-coercive stop + partial save (S1-S2, S6) ---


def test_author_stop_clears_the_question_without_calling_the_provider(tmp_path, monkeypatch) -> None:
    from guided_session_store import GuidedSessionStore as DurableStore

    store = DurableStore(tmp_path / "sessions.sqlite3")
    store.create("s-stop", "nec", "author-1")
    seeded = GuidedRequest(PROTOCOL_VERSION, "r", "s-stop", "nec", 0, "author-1", "Aria")
    store.commit(
        seeded,
        GuidedResponse(
            PROTOCOL_VERSION, "r", "s-stop", 0, Outcome.QUESTION,
            question="¿Cuál es el deseo?", observations={"name": "Aria"},
        ),
    )
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", store)

    class _BoomProvider:
        async def probe(self):
            raise AssertionError("provider must not be called on a stop")

        async def invoke(self, *args, **kwargs):
            raise AssertionError("provider must not be called on a stop")

    monkeypatch.setattr(api_server, "_GUIDED_PROVIDER", _BoomProvider())
    state = store.recover("s-stop", "author-1")
    assert state is not None
    result = asyncio.run(api_server._guided_continue(
        "nec", "s-stop", state.revision, "basta",
        api_server.EditPrincipal("author-1"),
    ))
    assert result["pending_question"] is None
    assert result.get("stopped") is True
    assert result.get("can_save_partial") is True
    assert result["messages"][-1]["role"] == "assistant"


def test_partial_serialize_returns_a_draft(tmp_path, monkeypatch) -> None:
    from guided_session_store import GuidedSessionStore as DurableStore

    store = DurableStore(tmp_path / "sessions.sqlite3")
    store.create("s-partial", "nec", "author-1")
    seeded = GuidedRequest(PROTOCOL_VERSION, "r", "s-partial", "nec", 0, "author-1", "Aria")
    store.commit(
        seeded,
        GuidedResponse(
            PROTOCOL_VERSION, "r", "s-partial", 0, Outcome.QUESTION,
            question="¿Cuál es el deseo?", observations={"name": "Aria"},
        ),
    )
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", store)
    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda _request: api_server.EditPrincipal("author-1"),
    )
    state = store.recover("s-partial", "author-1")
    assert state is not None
    response = client.post("/api/nec/guided-character/proposal/serialize", json={
        "session_id": "s-partial",
        "base_revision": state.revision,
        "partial": True,
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["partial"] is True
    assert payload["status"] == "draft"
    assert "status: draft" in payload["proposed_content"]
    assert "## Notas y pendientes" in payload["proposed_content"]
    assert "- Pendiente: deseo" in payload["proposed_content"]
