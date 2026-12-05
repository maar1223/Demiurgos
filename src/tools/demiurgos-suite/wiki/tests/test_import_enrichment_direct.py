# -*- coding: utf-8 -*-
"""Phase 4 T4.2 — import enrichment prefers the configured provider.

Hermes keeps the conversational runs path; one-shot enrichment (text->JSON)
goes straight to the provider, and the gateway stays as the fallback until
T4.4 reduces it to ``/v1/runs`` only. These tests pin the routing, not the
provider: every seam is injected.
"""

from __future__ import annotations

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
from assistant_direct_provider import (  # noqa: E402
    DirectProviderConfig,
    ProviderCallError,
)


@pytest.fixture()
def direct_enabled(monkeypatch):
    """Opt this test into the direct path (conftest disables it by default)."""
    monkeypatch.setattr(api_server, "DIRECT_ONESHOT_ENABLED", True, raising=False)
    monkeypatch.setattr(api_server, "DIRECT_ONESHOT_SEAM", None, raising=False)
    return api_server


def _gateway_stub(monkeypatch, result: str = "GATEWAY"):
    calls: list[str] = []

    def fake_run(prompt, session_id="", client=None):
        calls.append(prompt)
        return result

    monkeypatch.setattr(api_server, "_run_hermes_sync", fake_run, raising=False)
    return calls


def test_direct_seam_answers_without_the_gateway(direct_enabled, monkeypatch):
    gateway_calls = _gateway_stub(monkeypatch)
    direct_enabled.DIRECT_ONESHOT_SEAM = lambda prompt: f"DIRECT:{prompt}"

    assert api_server._sync_hermes_enricher("p", "s") == "DIRECT:p"
    assert gateway_calls == []


def test_direct_failure_falls_back_to_the_gateway(direct_enabled, monkeypatch):
    gateway_calls = _gateway_stub(monkeypatch, result="GATEWAY-OK")

    def failing(prompt):
        raise ProviderCallError("unreachable")

    direct_enabled.DIRECT_ONESHOT_SEAM = failing

    assert api_server._sync_hermes_enricher("p", "s") == "GATEWAY-OK"
    assert gateway_calls == ["p"]


def test_missing_config_falls_back_to_the_gateway(direct_enabled, monkeypatch):
    import assistant_direct_provider

    gateway_calls = _gateway_stub(monkeypatch, result="GATEWAY-OK")
    monkeypatch.setattr(
        assistant_direct_provider, "read_direct_provider_config", lambda _=None: None
    )

    assert api_server._sync_hermes_enricher("p", "s") == "GATEWAY-OK"
    assert gateway_calls == ["p"]


def test_disabled_direct_path_never_resolves_the_provider(monkeypatch):
    monkeypatch.setattr(api_server, "DIRECT_ONESHOT_ENABLED", False, raising=False)
    called: list[str] = []
    monkeypatch.setattr(
        api_server, "DIRECT_ONESHOT_SEAM", lambda prompt: called.append(prompt) or "X",
        raising=False,
    )
    gateway_calls = _gateway_stub(monkeypatch, result="GATEWAY-OK")

    assert api_server._sync_hermes_enricher("p", "s") == "GATEWAY-OK"
    assert called == []
    assert gateway_calls == ["p"]


def test_real_direct_client_gets_json_mode_and_the_import_budget(
    direct_enabled, monkeypatch
):
    import assistant_direct_provider
    from import_enrichment import DEFAULT_TIMEOUT_SECONDS

    seen: dict = {}

    class FakeClient:
        def __init__(self, config):
            seen["config"] = config

        def complete_sync(self, prompt, **kwargs):
            seen["prompt"] = prompt
            seen["kwargs"] = kwargs
            return '{"classifications": [], "relationships": []}'

    config = DirectProviderConfig(
        provider="opencode-go",
        base_url="https://provider.example/v1",
        model="deepseek-v4.1-flash",
        api_key="sk-test",
    )
    monkeypatch.setattr(
        assistant_direct_provider, "read_direct_provider_config", lambda _=None: config
    )
    monkeypatch.setattr(
        assistant_direct_provider, "DirectProviderClient", FakeClient
    )
    gateway_calls = _gateway_stub(monkeypatch)

    raw = api_server._sync_hermes_enricher("prompt-body", "session-1")

    assert raw == '{"classifications": [], "relationships": []}'
    assert gateway_calls == []
    assert seen["prompt"] == "prompt-body"
    assert seen["kwargs"]["json_mode"] is True
    assert seen["kwargs"]["timeout"] == DEFAULT_TIMEOUT_SECONDS


def test_unexpected_direct_error_still_falls_back(direct_enabled, monkeypatch):
    gateway_calls = _gateway_stub(monkeypatch, result="GATEWAY-OK")

    def exploding(prompt):
        raise RuntimeError("boom")

    direct_enabled.DIRECT_ONESHOT_SEAM = exploding

    assert api_server._sync_hermes_enricher("p", "s") == "GATEWAY-OK"
    assert gateway_calls == ["p"]
