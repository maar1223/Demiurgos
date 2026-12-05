# -*- coding: utf-8 -*-
"""Guided turn record (Phase 1, T1.4, S5).

The streaming ``/ai/ask/activity`` path journals one bounded turn record per
turn; the guided continuation path used to close a failed guided session with
no record at all. These tests pin the guided record: metadata only, a closed
vocabulary, and never a break of the turn itself.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from fastapi.responses import JSONResponse

_WIKI = Path(__file__).resolve().parents[1]
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

import api_server  # noqa: E402
from guided_character_protocol import GuidedSessionStore  # noqa: E402

MUNDO = "test_mundo"
SESSION_ID = "guided-session-1"


def _store_session(monkeypatch: pytest.MonkeyPatch, *, reference_context: str = "") -> None:
    store = GuidedSessionStore()
    store.create(
        SESSION_ID,
        MUNDO,
        "author-1",
        reference_context=reference_context,
        reference_name="Rhyz" if reference_context else None,
    )
    monkeypatch.setattr(api_server, "_GUIDED_SESSIONS", store)
    monkeypatch.setattr(
        api_server,
        "_resolve_principal",
        lambda _request: api_server.EditPrincipal("author-1"),
    )
    monkeypatch.setattr(api_server, "_assistant_model_name", lambda: "test-model")


def _body() -> "api_server.AskRequest":
    return api_server.AskRequest(
        prompt="Busca la libertad",
        session_id="chat-1",
        guided_session_id=SESSION_ID,
        guided_revision=0,
    )


def _capture(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    recorded: list[dict] = []
    monkeypatch.setattr(api_server, "record_assistant_turn", recorded.append)
    return recorded


def _success_result(provider_run_id: str | None = None) -> dict:
    result: dict = {
        "session_id": SESSION_ID,
        "revision": 1,
        "phase": "conversation",
        "messages": [{"role": "assistant", "content": "What comes next?"}],
    }
    if provider_run_id is not None:
        result["provider_run_id"] = provider_run_id
    return result


def test_guided_turn_records_completed_turn_with_provider_run(monkeypatch: pytest.MonkeyPatch) -> None:
    _store_session(monkeypatch, reference_context="verified canon")
    recorded = _capture(monkeypatch)

    async def _continue(*_args, **_kwargs):
        return _success_result("hermes-run-7")

    monkeypatch.setattr(api_server, "_guided_continue", _continue)

    result = asyncio.run(api_server._internal_guided_turn(MUNDO, _body(), None))

    # PRESERVE: the guided response envelope is untouched.
    assert result["guided_session_id"] == SESSION_ID
    assert result["guided_revision"] == 1
    assert result["response"] == "What comes next?"
    assert len(recorded) == 1
    turn = recorded[0]
    assert turn["status"] == "completed"
    assert turn["evidence_status"] == "complete"
    assert turn["run_id"] == "hermes-run-7"
    assert turn["model"] == "test-model"
    assert turn["tools"] == []
    assert turn["close_reason"] is None
    assert turn["error_code"] is None
    assert turn["request_id"].startswith("guided-")
    assert turn["world_hash"]
    assert isinstance(turn["stage_timings"]["run_ms"], int)


def test_guided_failure_records_closed_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    _store_session(monkeypatch)
    recorded = _capture(monkeypatch)

    async def _continue(*_args, **_kwargs):
        return JSONResponse(status_code=409, content={"detail": "raw provider failure"})

    monkeypatch.setattr(api_server, "_guided_continue", _continue)

    result = asyncio.run(api_server._internal_guided_turn(MUNDO, _body(), None))

    assert isinstance(result, JSONResponse)
    assert len(recorded) == 1
    turn = recorded[0]
    assert turn["status"] == "failed"
    assert turn["evidence_status"] == "none"
    assert turn["close_reason"] == "stream_error"
    assert turn["error_code"] == "assistant.stream_error"
    # No raw provider/error text is ever carried into the record.
    assert "raw provider failure" not in str(turn)


def test_guided_failure_with_reference_keeps_complete_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    _store_session(monkeypatch, reference_context="verified canon")
    recorded = _capture(monkeypatch)

    async def _continue(*_args, **_kwargs):
        return JSONResponse(status_code=503, content={"detail": "unavailable"})

    monkeypatch.setattr(api_server, "_guided_continue", _continue)

    asyncio.run(api_server._internal_guided_turn(MUNDO, _body(), None))

    turn = recorded[0]
    assert turn["status"] == "failed"
    assert turn["evidence_status"] == "complete"


def test_record_failure_never_breaks_the_guided_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    _store_session(monkeypatch)

    def _boom(_turn):
        raise RuntimeError("storage down")

    monkeypatch.setattr(api_server, "record_assistant_turn", _boom)

    async def _continue(*_args, **_kwargs):
        return _success_result()

    monkeypatch.setattr(api_server, "_guided_continue", _continue)

    result = asyncio.run(api_server._internal_guided_turn(MUNDO, _body(), None))

    assert result["guided_session_id"] == SESSION_ID
    assert result["guided_revision"] == 1
