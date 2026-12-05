# -*- coding: utf-8 -*-
"""Direct provider client for single-shot assistant calls (Phase 4, T4.1).

Hermes stays the engine for the conversational path (``/v1/runs``: tool loop,
session transcript, streaming). Single-shot ``text -> text`` and
``text -> JSON`` calls do not need any of that; they only need one
OpenAI-compatible chat-completions request. Sending them to the gateway adds a
hop, a profile-dependent model resolution and the ``tool_choice: none`` fork
dependency those paths never needed.

This module is the seam for that traffic:

- configuration comes from the active Hermes profile through
  ``assistant_settings`` (normalized ``assistant_settings`` block first, legacy
  ``model`` block second), so nothing is hardcoded;
- endpoint defaults and validation come from
  ``assistant_provider_adapters`` (the same rules the settings wizard already
  enforces, including refusing a userinfo/query-bearing URL);
- headers come from ``sync_lore.providers.llm.chat_headers`` so the mandatory
  ``x-opencode-session`` header cannot be forgotten on OpenCode Go.

Failures raise :class:`ProviderCallError` carrying a **closed-vocabulary
category** and, when applicable, the HTTP status. The provider's raw body is
logged for diagnosis but is never part of the exception: user-facing copy is
the caller's job, exactly like the gateway path.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

import httpx

from assistant_provider_adapters import (
    _LOCAL_PROVIDERS,
    _PROVIDERS,
    _endpoint,
    default_base_url,
)

logger = logging.getLogger(__name__)

#: One one-shot call should never outlive a normal assistant turn. Callers
#: with a tighter budget (the importer) pass their own value.
DEFAULT_TIMEOUT_SECONDS = 120.0
#: Same bound/backoff shape as ``sync_lore.providers.llm.LlmProvider``: only
#: transport failures are retried; a provider refusal is not.
MAX_ATTEMPTS = 3
_RETRY_BACKOFF_BASE_SECONDS = 1.0
#: Statuses that say "the transport did not deliver", not "the model said no".
_RETRYABLE_STATUS = frozenset((429,))
_STATUS_CATEGORIES = {
    401: "auth",
    403: "auth",
    402: "quota",
    404: "rejected",
    429: "quota",
}
#: Stable per-process affinity id for the fallback header builder. OpenCode Go
#: requires the header; it is an affinity hint, not a security boundary.
_OPENCODE_SESSION_ID = f"demiurgos-direct-{uuid.uuid4().hex}"


@dataclass(frozen=True)
class DirectProviderConfig:
    """Everything one direct call needs; the key never appears in repr."""

    provider: str
    base_url: str
    model: str
    api_key: str = field(default="", repr=False)
    timeout: float = DEFAULT_TIMEOUT_SECONDS


class ProviderCallError(RuntimeError):
    """A direct call failed; ``category`` is the closed diagnostic vocabulary.

    ``str(error)`` names the category only. Raw provider text, request bodies
    and credentials never reach it (they are logged, bounded, for diagnosis).
    """

    def __init__(self, category: str, *, status_code: int | None = None) -> None:
        self.category = category
        self.status_code = status_code
        super().__init__(f"direct provider call failed: {category}")


@dataclass(frozen=True)
class _EndpointView:
    """Minimal view ``chat_headers`` needs (it only reads ``endpoint``)."""

    endpoint: str


def _read_env_value(env_path: Path, name: str) -> str:
    """Value of ``name`` from the profile ``.env``; empty when absent."""
    if not name:
        return ""
    if env_path.is_file():
        try:
            lines = env_path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            lines = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith(f"{name}="):
                return stripped.split("=", 1)[1].strip().strip('"').strip("'")
    # The server process may already export the value (e.g. a systemd unit).
    return os.environ.get(name, "").strip()


def _reference_name(value: Any) -> str:
    """Env-var name declared by a ``${NAME}`` config reference, else ""."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if len(text) < 4 or not text.startswith("${") or not text.endswith("}"):
        return ""
    name = text[2:-1].strip()
    if not name or not all(char.isalnum() or char == "_" for char in name):
        return ""
    return name


def _resolve_api_key(
    provider: str,
    model_block: Mapping[str, Any],
    normalized: Mapping[str, Any],
    env_path: Path,
) -> str | None:
    """Resolve the key for ``provider``; ``None`` means "cannot call directly".

    Known product providers map to their documented env name. Anything else
    (a legacy Hermes ``custom`` profile) is resolved through the ``${VAR}``
    reference the config already declares, never by guessing a vendor name.
    Local runtimes need no secret.
    """
    if provider in _LOCAL_PROVIDERS:
        return ""
    try:
        from assistant_settings import _PROVIDER_KEY_ENV, _provider_key_env
    except Exception:  # noqa: BLE001 — settings module is the only source
        return None
    candidates: list[str] = []
    if provider in _PROVIDER_KEY_ENV:
        candidates.append(_provider_key_env(provider))
    for value in (model_block.get("api_key"), normalized.get("api_key")):
        name = _reference_name(value)
        if name:
            candidates.append(name)
    for name in candidates:
        key = _read_env_value(env_path, name)
        if key:
            return key
    return None


def read_direct_provider_config(
    settings_path: Path | None = None,
) -> DirectProviderConfig | None:
    """Read the active profile into a direct-call config, or ``None``.

    ``None`` is the fail-open answer: an incomplete profile, an endpoint the
    settings layer refuses, a ``custom`` profile with no key reference, or a
    missing remote key. Callers then keep using the gateway, so Phase 4 can
    migrate call sites without a configuration cliff.

    ``settings_path`` exists for tests and for callers that already resolved
    the profile; the sibling ``.env`` supplies the secret.
    """
    try:
        from assistant_settings import _read_config, _resolve_profile_paths

        if settings_path is None:
            paths = _resolve_profile_paths()
            settings_path, env_path = paths.config, paths.env
        else:
            settings_path = Path(settings_path)
            env_path = settings_path.parent / ".env"
        _, model_block, data = _read_config(settings_path)
    except Exception as exc:  # noqa: BLE001 — fail-open: never block a caller
        logger.info("Direct provider config unavailable: %s", exc)
        return None

    normalized = data.get("assistant_settings")
    normalized = normalized if isinstance(normalized, Mapping) else {}
    provider = str(normalized.get("provider") or model_block.get("provider") or "").strip()
    raw_base = str(normalized.get("base_url") or model_block.get("base_url") or "").strip()
    model_id = str(normalized.get("model_id") or model_block.get("default") or "").strip()
    if not provider or not model_id:
        return None

    # Unknown ids (the legacy Hermes ``custom``) are still OpenAI-compatible
    # endpoints: validate the configured URL with the ``compatible`` rules.
    # The resolution stays inside the fail-open contract: a provider with no
    # default and no base_url is "cannot call directly", never a raise. The
    # only expected raise is a malformed URL (``urlsplit`` rejects a broken
    # bracket pair); it is a real configuration defect, so it is logged at
    # WARNING with the traceback instead of hiding next to the intended skips.
    try:
        endpoint_provider = provider if provider in _PROVIDERS else "compatible"
        base_url = _endpoint(endpoint_provider, raw_base or default_base_url(provider))
    except ValueError as exc:
        logger.warning(
            "Direct provider endpoint resolution failed: %s", exc, exc_info=True
        )
        return None
    if base_url is None:
        logger.info("Direct provider endpoint refused for provider %s", provider)
        return None

    api_key = _resolve_api_key(provider, model_block, normalized, env_path)
    if api_key is None:
        logger.info("Direct provider key missing for provider %s", provider)
        return None

    return DirectProviderConfig(
        provider=provider,
        base_url=base_url,
        model=model_id,
        api_key=api_key,
    )


def _opencode_host(base_url: str) -> bool:
    host = (httpx.URL(base_url or "").host or "").lower()
    return host == "opencode.ai" or host.endswith(".opencode.ai")


def _headers(config: DirectProviderConfig, session_id: str | None) -> dict[str, str]:
    """Chat-completion headers, reusing the shared OpenCode rule."""
    try:
        from sync_lore.providers.llm import chat_headers

        return chat_headers(
            _EndpointView(config.base_url), config.api_key, session_id=session_id
        )
    except Exception as exc:  # noqa: BLE001 — install with no sync_lore extra
        logger.warning("Shared chat headers unavailable, using the local rule: %s", exc)
    headers = {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
    }
    if _opencode_host(config.base_url):
        # One process-wide affinity id is enough: the relay reuses the prompt
        # cache per session; it is not a security boundary.
        headers["x-opencode-session"] = session_id or _OPENCODE_SESSION_ID
    return headers


def _category_for_status(status: int) -> str:
    if status in _STATUS_CATEGORIES:
        return _STATUS_CATEGORIES[status]
    return "rejected"


def _extract_content(body: Any) -> str | None:
    """Mirror the gateway's extraction; ``None`` when there is no content."""
    if not isinstance(body, Mapping):
        return None
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, Mapping):
        return None
    message = first.get("message")
    if not isinstance(message, Mapping):
        return None
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        return None
    return content


def _strip_markdown_fence(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


class DirectProviderClient:
    """One-shot chat-completions client with bounded retries.

    ``transport`` and ``sleep`` are injection seams for tests; production
    callers use the defaults. The client never raises provider text: see
    :class:`ProviderCallError`.
    """

    def __init__(
        self,
        config: DirectProviderConfig,
        *,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
        sleep: Callable[[float], Any] | None = None,
        clock: Callable[[], float] | None = None,
        max_attempts: int = MAX_ATTEMPTS,
    ) -> None:
        self._config = config
        self._transport = transport
        self._sleep = sleep or asyncio.sleep
        self._clock = clock or time.monotonic
        self._max_attempts = max(1, int(max_attempts))

    @property
    def config(self) -> DirectProviderConfig:
        return self._config

    async def _wait_for_retry(self, attempt: int, deadline: float) -> bool:
        """Sleep the bounded backoff only while the TOTAL budget still allows it.

        The budget belongs to the whole call, not to each attempt: three
        attempts at a 120 s budget must still finish near 120 s, never near
        363 s, before the caller's gateway fallback runs.
        """
        remaining = deadline - self._clock()
        if remaining <= 0:
            return False
        delay = min(_RETRY_BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)), remaining)
        result = self._sleep(delay)
        if inspect.isawaitable(result):
            await result
        return True

    async def complete(
        self,
        prompt: str,
        *,
        json_mode: bool = False,
        session_id: str | None = None,
        reasoning_effort: str | None = None,
        timeout: float | None = None,
    ) -> str:
        """Run one prompt and return the provider's text answer."""
        payload: dict[str, Any] = {
            "model": self._config.model,
            "messages": [{"role": "user", "content": prompt}],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        url = f"{self._config.base_url.rstrip('/')}/chat/completions"
        headers = _headers(self._config, session_id)
        budget = timeout if timeout is not None else self._config.timeout
        deadline = self._clock() + budget

        async with httpx.AsyncClient(transport=self._transport) as client:
            for attempt in range(1, self._max_attempts + 1):
                remaining = deadline - self._clock()
                if remaining <= 0:
                    logger.error("Direct provider budget exhausted: %s", self._config.provider)
                    raise ProviderCallError("timeout") from None
                try:
                    response = await client.post(
                        url, json=payload, headers=headers,
                        timeout=httpx.Timeout(remaining, connect=min(10.0, remaining)),
                    )
                except (httpx.TimeoutException, TimeoutError):
                    if attempt < self._max_attempts and await self._wait_for_retry(attempt, deadline):
                        continue
                    logger.error("Direct provider timeout: %s", self._config.provider)
                    raise ProviderCallError("timeout") from None
                except httpx.HTTPError as exc:
                    # Every transport failure (connect, read, write, protocol,
                    # proxy) maps to one category. Letting an httpx error escape
                    # would leak the request — and its Authorization header —
                    # through the exception's ``request`` attribute.
                    if attempt < self._max_attempts and await self._wait_for_retry(attempt, deadline):
                        continue
                    logger.error(
                        "Direct provider unreachable (%s): %s",
                        self._config.provider,
                        type(exc).__name__,
                    )
                    raise ProviderCallError("unreachable") from None

                if response.status_code >= 400:
                    # Body stays in the log, bounded: diagnosis needs it, the
                    # user copy and the exception must not.
                    logger.error(
                        "Direct provider HTTP %d (%s): %s",
                        response.status_code,
                        self._config.provider,
                        response.text[:300],
                    )
                    category = _category_for_status(response.status_code)
                    if (
                        response.status_code in _RETRYABLE_STATUS
                        and attempt < self._max_attempts
                        and await self._wait_for_retry(attempt, deadline)
                    ):
                        continue
                    raise ProviderCallError(
                        category, status_code=response.status_code
                    )

                try:
                    body = response.json()
                except ValueError:
                    logger.error(
                        "Direct provider returned a non-JSON envelope (%s)",
                        self._config.provider,
                    )
                    raise ProviderCallError("invalid-output") from None
                content = _extract_content(body)
                if content is None:
                    logger.error(
                        "Direct provider returned no content (%s)",
                        self._config.provider,
                    )
                    raise ProviderCallError("invalid-output")
                return content

        # The loop always returns or raises; this is unreachable and kept so a
        # future refactor cannot fall through silently.
        raise ProviderCallError("unreachable")

    async def complete_json(self, prompt: str, **kwargs: Any) -> Mapping[str, Any]:
        """One text->JSON call: JSON response format, parsed object back."""
        text = await self.complete(prompt, json_mode=True, **kwargs)
        try:
            parsed = json.loads(_strip_markdown_fence(text))
        except (TypeError, ValueError):
            logger.error(
                "Direct provider returned JSON-mode text that did not parse (%s)",
                self._config.provider,
            )
            raise ProviderCallError("invalid-output") from None
        if not isinstance(parsed, Mapping):
            raise ProviderCallError("invalid-output")
        return parsed

    def complete_sync(self, prompt: str, **kwargs: Any) -> str:
        """Synchronous mirror for the importer bridge (worker thread)."""
        return asyncio.run(self.complete(prompt, **kwargs))

    def complete_json_sync(self, prompt: str, **kwargs: Any) -> Mapping[str, Any]:
        return asyncio.run(self.complete_json(prompt, **kwargs))
