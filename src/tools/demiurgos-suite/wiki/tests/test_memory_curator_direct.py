# -*- coding: utf-8 -*-
"""Phase 4 T4.2 — memory extraction prefers the configured provider.

Structural parity was measured live before choosing this site: same candidate
count, kinds, scopes and topics as the gateway path, with comparable statement
lengths. These tests pin the routing and keep the suite hermetic.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
_TOOLS = _HERE.parents[2]
for _p in (str(_WIKI), str(_TOOLS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import api_server  # noqa: E402
import assistant_direct_provider  # noqa: E402
from assistant_direct_provider import (  # noqa: E402
    DirectProviderConfig,
    ProviderCallError,
)


@pytest.fixture()
def direct_enabled(monkeypatch):
    monkeypatch.setattr(api_server, "DIRECT_ONESHOT_ENABLED", True, raising=False)
    monkeypatch.setattr(api_server, "DIRECT_ONESHOT_SEAM", None, raising=False)
    return api_server


def _config() -> DirectProviderConfig:
    return DirectProviderConfig(
        provider="opencode-go",
        base_url="https://provider.example/v1",
        model="deepseek-v4.1-flash",
        api_key="sk-test",
        timeout=60.0,
    )


def _gateway_stub(monkeypatch, result: str = "GATEWAY-MEM"):
    calls: list[dict] = []

    async def fake_run(prompt, session_id="", reasoning_effort=None):
        calls.append({"prompt": prompt, "reasoning_effort": reasoning_effort})
        return result

    monkeypatch.setattr(api_server, "_run_hermes", fake_run, raising=False)
    return calls


def test_direct_seam_answers_without_the_gateway(direct_enabled, monkeypatch):
    gateway_calls = _gateway_stub(monkeypatch)
    monkeypatch.setattr(
        api_server, "DIRECT_ONESHOT_SEAM", lambda prompt: "DIRECT-MEM", raising=False
    )

    assert asyncio.run(api_server._complete_memory("p")) == "DIRECT-MEM"
    assert gateway_calls == []


def test_missing_config_falls_back_to_the_gateway(direct_enabled, monkeypatch):
    gateway_calls = _gateway_stub(monkeypatch)
    monkeypatch.setattr(
        assistant_direct_provider, "read_direct_provider_config", lambda _=None: None
    )

    assert asyncio.run(api_server._complete_memory("p")) == "GATEWAY-MEM"
    assert gateway_calls == [{"prompt": "p", "reasoning_effort": "none"}]


def test_direct_failure_falls_back_to_the_gateway(direct_enabled, monkeypatch):
    gateway_calls = _gateway_stub(monkeypatch)

    class FailingClient:
        def __init__(self, config):
            pass

        async def complete(self, prompt, **kwargs):
            raise ProviderCallError("timeout")

    monkeypatch.setattr(
        assistant_direct_provider, "read_direct_provider_config", lambda _=None: _config()
    )
    monkeypatch.setattr(assistant_direct_provider, "DirectProviderClient", FailingClient)

    assert asyncio.run(api_server._complete_memory("p")) == "GATEWAY-MEM"
    assert len(gateway_calls) == 1


def test_disabled_path_never_resolves_the_provider(monkeypatch):
    monkeypatch.setattr(api_server, "DIRECT_ONESHOT_ENABLED", False, raising=False)
    called: list[str] = []
    monkeypatch.setattr(
        api_server, "DIRECT_ONESHOT_SEAM", lambda prompt: called.append(prompt) or "X",
        raising=False,
    )
    gateway_calls = _gateway_stub(monkeypatch)

    assert asyncio.run(api_server._complete_memory("p")) == "GATEWAY-MEM"
    assert called == []
    assert len(gateway_calls) == 1


def test_client_gets_reasoning_effort_none_and_no_json_mode(direct_enabled, monkeypatch):
    seen: dict = {}

    class FakeClient:
        def __init__(self, config):
            seen["config"] = config

        async def complete(self, prompt, **kwargs):
            seen["prompt"] = prompt
            seen["kwargs"] = kwargs
            return '[{"kind": "fact"}]'

    monkeypatch.setattr(
        assistant_direct_provider, "read_direct_provider_config", lambda _=None: _config()
    )
    monkeypatch.setattr(assistant_direct_provider, "DirectProviderClient", FakeClient)

    assert asyncio.run(api_server._complete_memory("prompt-body")) == '[{"kind": "fact"}]'
    assert seen["prompt"] == "prompt-body"
    assert seen["kwargs"]["reasoning_effort"] == "none"
    # The gateway path sends no response_format, so the direct path must not
    # either: the curator's own parser tolerates fences.
    assert "json_mode" not in seen["kwargs"]


def test_memory_curator_uses_the_direct_first_completer(direct_enabled, monkeypatch):
    monkeypatch.setattr(api_server, "_MEMORY_CURATOR", None, raising=False)

    curator = api_server._memory_curator()

    assert curator._complete is api_server._complete_memory
