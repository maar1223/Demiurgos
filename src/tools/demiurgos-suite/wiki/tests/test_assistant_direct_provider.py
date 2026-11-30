# -*- coding: utf-8 -*-
"""Direct provider client for one-shot calls (Phase 4, T4.1).

Hermes stays the engine for ``/v1/runs``; single-shot text->text and
text->JSON calls can reach the configured provider directly, which removes
the gateway (and the ``tool_choice: none`` fork dependency) from those paths.

The client is configuration-driven: provider, endpoint, model and key come
from the active Hermes profile through ``assistant_settings``, and the
endpoint defaults come from ``assistant_provider_adapters``. No live network:
every test injects an ``httpx.MockTransport``.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import httpx
import pytest

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
_TOOLS = _HERE.parents[2]
for _p in (str(_WIKI), str(_TOOLS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from assistant_direct_provider import (  # noqa: E402
    DirectProviderClient,
    ProviderCallError,
    read_direct_provider_config,
)


# ---------------------------------------------------------------------------
# Profile fixtures
# ---------------------------------------------------------------------------


def _write_profile(tmp_path: Path, config: str, env: str = "") -> Path:
    (tmp_path / "config.yaml").write_text(config, encoding="utf-8")
    if env:
        (tmp_path / ".env").write_text(env, encoding="utf-8")
    return tmp_path / "config.yaml"


_OPENCODE_CONFIG = """\
assistant_settings:
  revision: 3
  provider: opencode-go
  base_url: https://opencode.ai/zen/go/v1
  model_id: deepseek-flash
  model_label: DeepSeek-V4.1-Flash
  capability: multimodal
  pricing: null
model:
  provider: opencode-go
  default: deepseek-flash
"""

_LEGACY_CUSTOM_CONFIG = """\
model:
  provider: custom
  base_url: https://relay.example.com/v1
  default: deepseek-v4-flash
  api_key: ${ASSISTANT_PROVIDER_API_KEY}
"""


# ---------------------------------------------------------------------------
# Configuration resolution
# ---------------------------------------------------------------------------


def test_reads_the_normalized_assistant_settings_block(tmp_path):
    config_path = _write_profile(
        tmp_path, _OPENCODE_CONFIG, "OPENCODE_GO_API_KEY=sk-test-123\n"
    )

    config = read_direct_provider_config(config_path)

    assert config is not None
    assert config.provider == "opencode-go"
    assert config.base_url == "https://opencode.ai/zen/go/v1"
    assert config.model == "deepseek-flash"
    assert config.api_key == "sk-test-123"


def test_legacy_custom_provider_uses_its_base_url_and_key_reference(tmp_path):
    config_path = _write_profile(
        tmp_path, _LEGACY_CUSTOM_CONFIG, "ASSISTANT_PROVIDER_API_KEY=sk-custom\n"
    )

    config = read_direct_provider_config(config_path)

    assert config is not None
    assert config.provider == "custom"
    assert config.base_url == "https://relay.example.com/v1"
    assert config.model == "deepseek-v4-flash"
    assert config.api_key == "sk-custom"


def test_incomplete_config_returns_none(tmp_path):
    config_path = _write_profile(tmp_path, "model:\n  provider: opencode-go\n")

    assert read_direct_provider_config(config_path) is None


def test_remote_provider_without_a_key_returns_none(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    config = """\
assistant_settings:
  provider: openai
  base_url: https://api.openai.com/v1
  model_id: gpt-5.6-luna
"""
    config_path = _write_profile(tmp_path, config)

    assert read_direct_provider_config(config_path) is None


def test_local_provider_needs_no_key(tmp_path):
    config = """\
assistant_settings:
  provider: ollama
  base_url: http://127.0.0.1:11434
  model_id: qwen3.6-plus
"""
    config_path = _write_profile(tmp_path, config)

    resolved = read_direct_provider_config(config_path)

    assert resolved is not None
    assert resolved.provider == "ollama"
    assert resolved.api_key == ""


# ---------------------------------------------------------------------------
# Calls
# ---------------------------------------------------------------------------


def _client(handler, config, *, sleeps: list[float] | None = None) -> DirectProviderClient:
    return DirectProviderClient(
        config,
        transport=httpx.MockTransport(handler),
        sleep=(sleeps.append if sleeps is not None else None),
        max_attempts=3,
    )


def _config(**overrides):
    from assistant_direct_provider import DirectProviderConfig

    values = {
        "provider": "opencode-go",
        "base_url": "https://provider.example/v1",
        "model": "deepseek-flash",
        "api_key": "sk-test",
        "timeout": 5.0,
    }
    values.update(overrides)
    return DirectProviderConfig(**values)


def test_text_call_posts_the_configured_model_and_returns_content():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "respuesta"}}],
        })

    client = _client(handler, _config())
    import asyncio

    result = asyncio.run(client.complete("hola"))

    assert result == "respuesta"
    assert len(seen) == 1
    request = seen[0]
    assert str(request.url) == "https://provider.example/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-test"
    payload = __import__("json").loads(request.content)
    assert payload["model"] == "deepseek-flash"
    assert payload["messages"] == [{"role": "user", "content": "hola"}]
    assert "response_format" not in payload
    assert "tool_choice" not in payload
    # Non-OpenCode hosts must not receive the OpenCode-only session header.
    assert "x-opencode-session" not in request.headers


def test_opencode_host_sends_the_required_session_header():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}],
        })

    client = _client(handler, _config(base_url="https://opencode.ai/zen/go/v1"))
    import asyncio

    assert asyncio.run(client.complete("hola")) == "ok"
    assert seen[0].headers.get("x-opencode-session")


def test_json_call_sends_json_response_format_and_parses_the_object():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"state": "allow"}'}}],
        })

    client = _client(handler, _config())
    import asyncio

    result = asyncio.run(client.complete_json("clasifica"))

    assert result == {"state": "allow"}
    payload = __import__("json").loads(seen[0].content)
    assert payload["response_format"] == {"type": "json_object"}


def test_json_call_strips_a_markdown_fence_before_parsing():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '```json\n{"a": 1}\n```'}}],
        })

    client = _client(handler, _config())
    import asyncio

    assert asyncio.run(client.complete_json("x")) == {"a": 1}


def test_malformed_json_output_raises_invalid_output():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "no es json"}}],
        })

    client = _client(handler, _config())
    import asyncio

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(client.complete_json("x"))

    assert excinfo.value.category == "invalid-output"


def test_connect_errors_are_retried_with_backoff():
    attempts: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) < 3:
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "recuperado"}}],
        })

    client = _client(handler, _config(), sleeps=sleeps)
    import asyncio

    assert asyncio.run(client.complete("x")) == "recuperado"
    assert len(attempts) == 3
    assert sleeps == [1.0, 2.0]


def test_exhausted_retries_raise_unreachable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    client = _client(handler, _config())
    import asyncio

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(client.complete("x"))

    assert excinfo.value.category == "unreachable"


def test_authentication_rejection_stops_after_one_attempt():
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(401, text="invalid key")

    client = _client(handler, _config())
    import asyncio

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(client.complete("x"))

    assert excinfo.value.category == "auth"
    assert len(attempts) == 1


def test_provider_error_never_leaks_the_raw_body():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="SECRET-RAW-PROVIDER-DETAIL")

    client = _client(handler, _config())
    import asyncio

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(client.complete("x"))

    error = excinfo.value
    assert error.category == "rejected"
    assert "SECRET-RAW-PROVIDER-DETAIL" not in str(error)
    assert "SECRET-RAW-PROVIDER-DETAIL" not in repr(error)


def test_reasoning_effort_is_forwarded_only_when_requested():
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(__import__("json").loads(request.content))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}],
        })

    client = _client(handler, _config())
    import asyncio

    asyncio.run(client.complete("a"))
    asyncio.run(client.complete("b", reasoning_effort="none"))

    assert "reasoning_effort" not in payloads[0]
    assert payloads[1]["reasoning_effort"] == "none"


def test_sync_call_uses_the_same_contract_from_a_worker_thread():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"ok": true}'}}],
        })

    client = _client(handler, _config())

    assert client.complete_json_sync("x") == {"ok": True}
    payload = __import__("json").loads(seen[0].content)
    assert payload["response_format"] == {"type": "json_object"}


# ---------------------------------------------------------------------------
# Advisories closed from the independent verification
# ---------------------------------------------------------------------------


def test_read_errors_are_categorized_not_leaked():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError("connection reset", request=request)

    client = _client(handler, _config())
    import asyncio

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(client.complete("x"))

    assert excinfo.value.category == "unreachable"
    assert not isinstance(excinfo.value, httpx.HTTPError)


def test_rate_limit_is_retried_with_backoff():
    calls: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, text="slow down")
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "recuperado"}}],
        })

    client = _client(handler, _config(), sleeps=sleeps)
    import asyncio

    assert asyncio.run(client.complete("x")) == "recuperado"
    assert len(calls) == 3
    assert sleeps == [1.0, 2.0]


def test_trailing_slash_in_the_base_url_does_not_double_up():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}],
        })

    client = _client(handler, _config(base_url="https://provider.example/v1/"))
    import asyncio

    asyncio.run(client.complete("x"))
    assert str(seen[0].url) == "https://provider.example/v1/chat/completions"


def test_fallback_header_builder_still_marks_opencode_hosts(monkeypatch):
    import assistant_direct_provider as direct_provider

    monkeypatch.setitem(sys.modules, "sync_lore.providers.llm", None)

    opencode = direct_provider._headers(
        _config(base_url="https://opencode.ai/zen/go/v1"), None
    )
    plain = direct_provider._headers(_config(), None)

    assert opencode.get("x-opencode-session")
    assert "x-opencode-session" not in plain
    assert plain["Authorization"] == "Bearer sk-test"


def test_error_text_never_carries_the_api_key():
    key = "sk-verifier-probe-key-0123456789"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=f"echo {key}")

    client = _client(handler, _config(api_key=key))
    import asyncio

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(client.complete("x"))

    assert key not in str(excinfo.value) + repr(excinfo.value)



def test_total_budget_bounds_every_retry_attempt():
    """R3-001: the caller's budget is TOTAL, not per attempt."""
    now = [0.0]
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        raise httpx.ReadTimeout("stall", request=request)

    client = DirectProviderClient(
        _config(timeout=2.0),
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
        clock=lambda: now[0],
        max_attempts=5,
    )
    import asyncio

    with pytest.raises(ProviderCallError) as excinfo:
        asyncio.run(client.complete("x"))

    assert excinfo.value.category == "timeout"
    assert len(attempts) == 2  # attempt 3 never starts: the 2 s budget is gone
    assert now[0] == 2.0


def test_unknown_provider_without_base_url_fails_open(tmp_path):
    """R3-003: endpoint resolution is inside the fail-open contract."""
    config_path = _write_profile(
        tmp_path,
        "model:\n  provider: custom\n  default: deepseek-v4-flash\n",
        "ASSISTANT_PROVIDER_API_KEY=sk-custom\n",
    )

    assert read_direct_provider_config(config_path) is None


def test_malformed_endpoint_fails_open_and_logs_a_warning(tmp_path, caplog):
    """R3-001: a genuine resolution defect must not look like an intended skip.

    ``_endpoint`` returns ``None`` for the documented refusals; an unexpected
    URL parse failure (here an unterminated IPv6 host) is a real defect and has
    to reach the operator at WARNING with the traceback, while still keeping
    the fail-open contract (``None``, never a raise).
    """
    config_path = _write_profile(
        tmp_path,
        'model:\n  provider: compatible\n  base_url: "http://[::1"\n'
        "  default: deepseek-v4-flash\n",
        "ASSISTANT_PROVIDER_API_KEY=sk-custom\n",
    )

    with caplog.at_level(logging.INFO, logger="assistant_direct_provider"):
        assert read_direct_provider_config(config_path) is None

    defects = [
        record
        for record in caplog.records
        if record.levelno >= logging.WARNING and record.exc_info
    ]
    assert any(record.name == "assistant_direct_provider" for record in defects), (
        caplog.text
    )


def test_sync_bridge_runs_from_a_pool_worker_thread():
    """R3-002: the production bridge runs complete_sync on a threadpool worker."""
    import concurrent.futures

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}],
        })

    client = _client(handler, _config())

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(client.complete_sync, "x").result(timeout=10)

    assert result == "ok"
    assert len(seen) == 1
