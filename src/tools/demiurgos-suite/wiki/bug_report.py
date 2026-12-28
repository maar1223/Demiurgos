# -*- coding: utf-8 -*-
"""Bug-report REST router — ``/api/bugreport`` (S1b assemble + S1c submit + S3b fallback).

This module ships four endpoints:

* ``GET /api/bugreport/assemble`` — build the default, sanitized report bundle:
  the app version, a fixed set of allow-listed platform facts, content-scanned
  logs (default-on), the optional-contact slot flag, and the allow-list itself.
* ``POST /api/bugreport/submit`` — re-validate the raw payload against the same
  allow-list, enforce the size caps and the per-principal rate limit, then
  deliver the bundle through a separately-deployable relay. Accepts JSON, or
  ``multipart/form-data`` carrying the bundle in a ``report`` part plus up to
  two screenshots as ``attachments`` file parts (delivered as documents). The submit is
  STATELESS: nothing about the report, a copy or a derived record is persisted.
* ``POST /api/bugreport/link/start|ticket|revoke`` and ``GET /api/bugreport/link``
  — the Telegram linking surface. These proxy the relay's ``/link/*`` routes
  without any shared secret (S19): the ticket and the ``install_token`` are the
  credentials, so a released install needs no configuration and the browser
  never sees the token that signs later reports (S7, S15).
* ``POST /api/bugreport/fallback`` — the STRICT fallback: render the reviewed
  bundle as a copy-paste GitHub issue body, privacy-scrub it with
  :func:`content_scan.scrub_all` (BOTH the shared secret rules and the
  report-specific PII rules), and return ``{body, issue_url, findings}``.
  ``issue_url`` defaults to :data:`DEFAULT_ISSUE_URL` (the
  ``maar1223/Demiurgos`` issue form), overridable at wiring time via
  ``DEMIURGOS_BUGREPORT_ISSUE_URL``.

Default-DENY posture
--------------------
The bundle carries ONLY fields on :data:`ALLOWED_FIELDS`; platform facts are
restricted to :data:`ALLOWED_PLATFORM_KEYS`. World data (the world-data root),
``.env`` and the local account username are excluded **by construction**: the
assemble handler opens nothing but ``install_root/logs`` — there is no post-hoc
filtering to bypass. Logs are scanned with
:func:`content_scan.redact_secrets` before they can be previewed, so a matching
secret line is replaced by ``[redacted: <rule>]`` and the raw value never
reaches the bundle.

Submit re-validation is a **raw-dict** check (``set(body) <= ALLOWED_FIELDS``):
a Pydantic model with default config would silently DROP unknown keys and let a
disallowed-field payload through, so the endpoint reads the raw JSON body and
rejects any key outside the allow-list with ``bugreport.not_allowlisted``.
The fallback endpoint re-validates the same way.

Content policy (S6)
-------------------
A bundle is **metadata by default**. The assistant gateway records the prompt
and answer tails in its log line as ``preview=``; :func:`assemble` replaces that
payload with ``[content omitted]`` and keeps the record's metadata (``len=``,
session, timing, outcome). Content travels only when the reporter opts in with
the ``x-bugreport-content: 1`` header, and then the shipped window starts with
the visible :data:`_CONTENT_MARKER` line. The policy is enforced server-side on
``/submit`` and ``/fallback`` too — the panel is not the enforcement point, so a
hand-made request cannot smuggle a payload past it. Opting into content never
disables redaction: secrets keep their own path (``assemble`` replaces a
matching line whole, and the public fallback body is scrubbed afterwards).

Privacy notes on the fallback body
----------------------------------
:func:`content_scan.scrub_all` applies BOTH rule sets to the rendered body:
the report-specific PII rules (local paths, usernames, hostnames, private
network addresses, e-mails, extra secret shapes) and the SHARED secret rules
(``bot-token``, ``openai-key``, ``google-api-key``, ``author-path`` — the same
set ``scripts/secret_scan.sh`` declares). A credential typed into the
free-text ``description`` therefore never survives into the copy-paste body.
Logs reaching the fallback were already redacted at assemble time against the
same shared set, so the body cannot re-expose what logs never carried. The one
deliberate exception is the explicitly-provided contact: it is the follow-up
datum the user chose to make public (owner decision 5) and survives the scrub.
"""

from __future__ import annotations

import json
import platform as _platform
import re
import time
import unicodedata
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Mapping, Tuple

from fastapi import APIRouter, HTTPException, Request

import bugreport_identity
import content_scan
import diagnostics
from error_codes import problem
from local_state import LocalState

#: The only fields a report bundle may ever carry (default-DENY).
ALLOWED_FIELDS = frozenset(
    {"app_version", "platform", "description", "contact", "logs", "context"}
)

#: Where in the app a report came from. App-generated, bounded, secret-scanned.
CONTEXT_KEYS = frozenset({"route", "view", "ui_area", "world_id"})

#: The only platform/environment facts that may be assembled.
ALLOWED_PLATFORM_KEYS = frozenset(
    {"os", "os_version", "arch", "python_version"}
)

#: Fallback destination: the public main repo's GitHub issue form.
DEFAULT_ISSUE_URL = (
    "https://github.com/maar1223/Demiurgos/issues/new?template=bug_report.yml"
)

#: S18: a released install must know where reports and Telegram linking go even
#: when its data-root ``.env`` predates the seed (bootstrap-once installs keep
#: their old .env forever). The environment remains the override; the public
#: relay is the built-in default so a released build never fails closed just
#: because the machine has no relay lines yet.
DEFAULT_RELAY_URL = "https://demiurgos-bugreport-relay.demiurgos.workers.dev"
DEFAULT_BOT_USERNAME = "ReportesDemiurgosBot"


def resolve_relay_settings(
    environ: "Mapping[str, str] | None" = None,
) -> tuple[str, str]:
    """Return ``(relay_url, bot_username)`` with the released defaults.

    An explicit non-empty environment value wins (private/self-hosted relay or
    fork). Absent/blank falls back to the public relay constants, so existing
    installs whose ``.env`` never received the S18 seed still resolve.
    """
    import os

    env = os.environ if environ is None else environ
    relay_url = (
        (env.get("DEMIURGOS_BUGREPORT_RELAY_URL") or "").strip()
        or DEFAULT_RELAY_URL
    )
    bot_username = (
        (env.get("DEMIURGOS_BUGREPORT_BOT_USERNAME") or "").strip()
        or DEFAULT_BOT_USERNAME
    )
    return relay_url, bot_username

_AUTH_REQUIRED_DETAIL = "Autenticación requerida"

#: Logs are dropped (``included=false``) once the redacted text exceeds this cap.
_LOGS_MAX_BYTES = 65536

#: Per-file ceiling for the diagnostic window: no single log file (live or
#: rotated) contributes more than this many bytes, so the newest window always
#: spans several sources instead of being filled by the first one.
_LOG_SOURCE_MAX_BYTES = 16384

#: One redaction placeholder as ``content_scan`` writes it. ``redacted_lines``
#: counts these in the SHIPPED text, so a placeholder that the byte budget
#: trimmed away is never reported as if it had travelled.
_REDACTED_PLACEHOLDER = re.compile(r"\[redacted: [^\]]*\]")

#: First line of a log window whose content the reporter opted into. It travels
#: inside ``logs`` (no relay field is added), so the recipient can see at a
#: glance that the payload was deliberate, and it counts against the same byte
#: budget as everything else.
_CONTENT_MARKER = "== content snippets included at the reporter's request =="


def _tail_window(text: str, limit: int) -> str:
    """The newest ``limit`` bytes of ``text``, aligned to a line start.

    Cutting mid-line would ship a half record that reads like corruption, so a
    trimmed window drops its partial first line. A single unterminated line
    longer than the budget is returned as-is: it is the newest information the
    log has.
    """
    if limit <= 0:
        return ""
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text
    tail = encoded[len(encoded) - limit :]
    newline = tail.find(b"\n")
    if newline != -1:
        tail = tail[newline + 1 :]
    return tail.decode("utf-8", errors="replace")


def _read_tail(path: Path, limit: int) -> str:
    """Read at most the newest ``limit`` bytes of a log file (never raises)."""
    try:
        if path.is_symlink() or not path.is_file():
            return ""
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            start = size - limit if size > limit else 0
            handle.seek(start)
            data = handle.read(size - start)
    except OSError:
        return ""
    if start > 0:
        newline = data.find(b"\n")
        if newline != -1:
            data = data[newline + 1 :]
    return data.decode("utf-8", errors="replace")


def _archives_of(logs_dir: Path, live_name: str) -> List[Path]:
    """``<live>.N`` rotation archives in numeric order (``.1`` is the newest)."""
    found: List[Tuple[int, Path]] = []
    for candidate in logs_dir.glob(f"{live_name}.*"):
        suffix = candidate.name[len(live_name) + 1 :]
        if not suffix.isdigit():
            continue
        if candidate.is_symlink() or not candidate.is_file():
            continue
        found.append((int(suffix), candidate))
    return [path for _index, path in sorted(found)]

def _utf16_units(text: str) -> int:
    """Length in UTF-16 code units — the unit the relay (JavaScript) enforces.

    ``len()`` counts code points, so 200 emoji pass here and fail there. A cap
    that disagrees with the other side of the contract is a cap that rejects
    valid reports at the last hop.

    A lone surrogate (hand-crafted JSON, never a real route) cannot be encoded;
    it is reported as over the cap so the caller refuses it like any other
    unusable value instead of raising a 500.
    """
    try:
        return len(text.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        return _CONTEXT_VALUE_MAX_CHARS + 1


#: Stable ordering for the assembled platform facts.
_PLATFORM_FACT_ORDER: Tuple[str, ...] = ("os", "os_version", "arch", "python_version")

# --- Submit caps (report-submission) --------------------------------------
#: Screenshot attachments (S5): at most two, 5 MB each, images only, and they
#: travel as multipart file parts — never inside the 98 KB JSON bundle.
_ATTACHMENTS_MAX = 2
_ATTACHMENT_MAX_BYTES = 5 * 1024 * 1024
_ATTACHMENT_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
_ATTACHMENT_NAME_MAX = 64

#: Per-field character caps and the total serialized-byte cap.
_DESCRIPTION_MAX_CHARS = 4000
_CONTACT_MAX_CHARS = 200
_LOGS_MAX_CHARS = 65536
_CONTEXT_VALUE_MAX_CHARS = 200
_PAYLOAD_MAX_BYTES = 98304

#: Per-principal rate limit: at most ``_RATE_LIMIT_MAX`` submits per window.
_RATE_LIMIT_MAX = 5
_RATE_LIMIT_WINDOW_SECONDS = 600.0

#: Vendor-neutral relay contract version that carries ``context`` and the
#: server-assembled ``diagnostics`` document.
_RELAY_SCHEMA = 3

#: The version a relay that predates diagnostics still speaks, so a 4xx
#: contract rejection on schema 3 downgrades to the last context-carrying
#: shape instead of dropping the report.
_LEGACY_RELAY_SCHEMA = 2

#: The contextless legacy shape: a client without context speaks this so a
#: relay that predates schema 2 keeps delivering. A dropped report is worse
#: than a report without context.
_CONTEXTLESS_RELAY_SCHEMA = 1

#: Relay statuses that mean "this payload is invalid for this contract
#: version": the only ones worth one downgraded retry. 401/403 (auth), 404
#: (route), 409 (conflict) and 429 (rate limit) are not contract rejections —
#: retrying 429 would spend the caller's budget and hammer a relay that said
#: "slow down".
_RELAY_CONTRACT_REJECTIONS = frozenset({400, 413, 415, 422})

#: Production relay timeout (seconds).
_RELAY_TIMEOUT_SECONDS = 10.0


def _platform_facts() -> Dict[str, str]:
    """The allow-listed platform facts, restricted to :data:`ALLOWED_PLATFORM_KEYS`."""
    raw = {
        "os": _platform.system(),
        "os_version": _platform.release(),
        "arch": _platform.machine(),
        "python_version": _platform.python_version(),
    }
    return {
        key: str(raw.get(key, "") or "")
        for key in _PLATFORM_FACT_ORDER
        if key in ALLOWED_PLATFORM_KEYS
    }


def _sniff_image(data: bytes) -> str | None:
    """The real image type from the magic bytes, or ``None``.

    A declared content type is a client claim: a renamed HTML file would pass it
    and reach the group as a document. The bytes decide, and a mismatch is
    corrected rather than trusted.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _safe_attachment_name(raw: str | None, index: int, mime: str) -> str:
    """A filename safe to hand downstream: no paths, no control characters."""
    base = (raw or "").replace("\\", "/").split("/")[-1]
    # Control characters AND the invisible ones that reorder text on screen: a
    # filename must render exactly as it reads.
    cleaned = "".join(
        ch for ch in base if unicodedata.category(ch) not in ("Cc", "Cf")
    ).strip()
    if cleaned:
        return cleaned[:_ATTACHMENT_NAME_MAX]
    extension = "jpg" if mime == "image/jpeg" else mime.split("/")[-1] or "png"
    return "screenshot-%d.%s" % (index + 1, extension)


def _attachment_parts(
    uploads: List[Any],
) -> List[Tuple[str, bytes, str]]:
    """Validate the uploaded screenshots; return ``(name, bytes, mime)`` parts."""
    if len(uploads) > _ATTACHMENTS_MAX:
        raise problem("bugreport.too_large", field="attachments")
    parts: List[Tuple[str, bytes, str]] = []
    for index, upload in enumerate(uploads):
        data = upload.file.read() if hasattr(upload, "file") else b""
        if not data:
            raise problem("bugreport.invalid_attachment")
        if len(data) > _ATTACHMENT_MAX_BYTES:
            raise problem("bugreport.too_large", field="attachments")
        mime = _sniff_image(data)
        if mime is None or mime not in _ATTACHMENT_TYPES:
            raise problem("bugreport.invalid_attachment")
        name = _safe_attachment_name(getattr(upload, "filename", None), index, mime)
        parts.append((name, data, mime))
    return parts


def _default_relay_post(
    url: str,
    payload: Dict[str, Any],
    headers: Dict[str, str] | None = None,
    attachments: List[Tuple[str, bytes, str]] | None = None,
) -> Tuple[int, Dict[str, Any]]:
    """Production relay invocation: ``POST`` the bundle to ``url`` via httpx.

    Returns ``(status_code, json_body)``; a body that is not a JSON object is
    reported as ``{}``. The provider credential/owner inbox live ONLY in the
    relay, never here. ``headers`` carries the shared relay key on the linking
    routes and the ``install_token`` that signs a report — both stay server-side.
    """
    import httpx  # local import keeps the module import surface light

    if attachments:
        resp = httpx.post(
            url,
            data={"report": json.dumps(payload, ensure_ascii=False)},
            files=[("attachments", part) for part in attachments],
            headers=headers or {},
            timeout=_RELAY_TIMEOUT_SECONDS,
        )
    else:
        resp = httpx.post(
            url, json=payload, headers=headers or {}, timeout=_RELAY_TIMEOUT_SECONDS
        )
    try:
        data = resp.json()
    except ValueError:
        data = {}
    return resp.status_code, data if isinstance(data, dict) else {}


def create_bug_report_router(
    require_principal: Callable[[Request], Any],
    *,
    app_version: Callable[[], str],
    install_root: Path | None,
    relay_url: str | None = None,
    issue_url: str = DEFAULT_ISSUE_URL,
    relay_post: Callable[[str, dict, dict, list], Tuple[int, dict]] | None = None,
    relay_key: str | None = None,
    bot_username: str | None = None,
    local_state: Callable[[], LocalState] | None = None,
    vault_active: Callable[[], bool] | None = None,
    log_source: Callable[[], List[Tuple[str, str]]] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> APIRouter:
    """Build the ``/api/bugreport`` router (Slice S1b: assemble only).

    ``require_principal`` must return a trusted principal for the request or
    ``None``; ``None`` maps to 401 (fail closed). ``app_version`` returns the
    running version (injected callable, mirroring ``updater``). ``install_root``
    is the install root when running the installed layout, else ``None`` (dev
    checkout) — it locates the ONLY log source (``install_root/logs``).

    ``log_source`` is injectable for tests; the default reads every ``*.log``
    under ``install_root/logs`` and returns ``[(name, text), ...]``.

    ``relay_url`` is the operational kill-switch for submit: unset or empty
    means delivery is unavailable and the endpoint fails closed with
    ``bugreport.relay_unavailable``. ``relay_post`` injects the relay invocation
    (tests); the production default is an ``httpx`` ``POST`` to ``relay_url``.
    ``clock`` injects the time source for the rate limit (tests). ``issue_url``
    is the fallback destination; production wiring reads
    ``DEMIURGOS_BUGREPORT_ISSUE_URL`` from the environment, defaulting to
    :data:`DEFAULT_ISSUE_URL`.
    """
    router = APIRouter(prefix="/api/bugreport", tags=["bug-report"])

    # In-memory per-principal rate-limit buckets, lazily pruned via ``clock``.
    # Ephemeral operational state, never persisted — a restart resets it, which
    # is acceptable for the Alpha bound (relay applies a durable limit too).
    _rate: Dict[str, Deque[float]] = {}

    def _guard(request: Request) -> Any:
        principal = require_principal(request)
        if principal is None:
            raise HTTPException(status_code=401, detail=_AUTH_REQUIRED_DETAIL)
        return principal

    def _check_rate_limit(principal_id: str) -> None:
        """Record one attempt for ``principal_id``; reject beyond the window cap.

        Entries older than :data:`_RATE_LIMIT_WINDOW_SECONDS` are dropped on the
        next access (lazy pruning). At most :data:`_RATE_LIMIT_MAX` attempts per
        window per principal.
        """
        now = clock()
        bucket = _rate.get(principal_id)
        if bucket is None:
            bucket = deque()
            _rate[principal_id] = bucket
        while bucket and (now - bucket[0]) > _RATE_LIMIT_WINDOW_SECONDS:
            bucket.popleft()
        if len(bucket) >= _RATE_LIMIT_MAX:
            raise problem("bugreport.rate_limited")
        bucket.append(now)

    def _apply_content_policy(
        logs: str | None, *, content_included: bool
    ) -> str | None:
        """Enforce the S6 content policy on whatever ``logs`` arrived.

        The ``preview=`` payloads survive only when the reporter opted in;
        otherwise they become ``[content omitted]`` while the record stays
        diagnosable. This runs on submit AND fallback because the panel is not a
        trust boundary: an older install or a hand-made request can post any
        string here.

        Secrets keep their own path and are NOT re-scrubbed here, so this policy
        composes instead of overriding: ``assemble`` already replaces a matching
        log line whole (:func:`content_scan.redact_secrets`) and the public
        fallback body goes through the structure-preserving
        :func:`content_scan.scrub_all` afterwards.
        """
        if logs is None:
            return None
        if content_included:
            return logs
        scrubbed, _count = content_scan.redact_content_previews(logs)
        return scrubbed

    def _validate_and_cap(
        body: Any, *, content_included: bool = False
    ) -> Dict[str, Any]:
        """Raw-dict re-validation against the allow-list, then the size caps.

        Returns the normalized bundle. ``body`` must be a JSON object whose keys
        are a subset of :data:`ALLOWED_FIELDS` and whose ``platform`` (when
        present) is a JSON object with keys within
        :data:`ALLOWED_PLATFORM_KEYS`; anything else maps to
        ``bugreport.not_allowlisted``. Per-field and total caps map to
        ``bugreport.too_large``. The caps are measured on the payload as sent;
        the content policy is applied afterwards, so scrubbing can never turn an
        oversized payload into an accepted one.
        """
        if not isinstance(body, dict):
            raise problem("bugreport.not_allowlisted")
        if not set(body).issubset(ALLOWED_FIELDS):
            raise problem("bugreport.not_allowlisted")
        platform = body.get("platform", {})
        if platform is None:
            platform = {}
        if not isinstance(platform, dict) or not set(platform).issubset(
            ALLOWED_PLATFORM_KEYS
        ):
            raise problem("bugreport.not_allowlisted")

        context_raw = body.get("context", {})
        if context_raw is None:
            context_raw = {}
        if not isinstance(context_raw, dict) or not set(context_raw).issubset(CONTEXT_KEYS):
            raise problem("bugreport.not_allowlisted")
        context: Dict[str, str] = {}
        for key, value in context_raw.items():
            if not isinstance(value, str):
                raise problem("bugreport.not_allowlisted")
            if _utf16_units(value) > _CONTEXT_VALUE_MAX_CHARS:
                raise problem("bugreport.too_large", field="context")
            # App-generated, but a pasted credential must still not survive.
            redacted, _hits = content_scan.redact_secrets(value)
            if redacted.strip():
                context[key] = redacted

        description = body.get("description", "") or ""
        contact = body.get("contact")
        logs = body.get("logs")
        if not isinstance(description, str) or (
            contact is not None and not isinstance(contact, str)
        ) or (logs is not None and not isinstance(logs, str)):
            raise problem("bugreport.not_allowlisted")
        if len(description) > _DESCRIPTION_MAX_CHARS:
            raise problem("bugreport.too_large", field="description")
        if contact is not None and len(contact) > _CONTACT_MAX_CHARS:
            raise problem("bugreport.too_large", field="contact")
        if logs is not None and len(logs) > _LOGS_MAX_CHARS:
            raise problem("bugreport.too_large", field="logs")
        try:
            serialized = json.dumps(body, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError):
            raise problem("bugreport.not_allowlisted")
        if len(serialized) > _PAYLOAD_MAX_BYTES:
            raise problem("bugreport.too_large", field="total")
        return {
            "app_version": str(body.get("app_version", "") or ""),
            "platform": {key: str(value) for key, value in platform.items()},
            "description": description,
            "contact": contact or None,
            "logs": _apply_content_policy(
                logs or None, content_included=content_included
            ),
            "context": context,
        }

    def _local() -> LocalState:
        if local_state is None:
            raise problem("bugreport.storage_unavailable")
        return local_state()

    def _current_install_token() -> str | None:
        if local_state is None:
            return None
        try:
            return bugreport_identity.read_install_token(local_state())
        except Exception:  # noqa: BLE001 - an unreadable slot signs nothing
            return None

    def _store_install_token(token: str) -> None:
        try:
            bugreport_identity.store_install_token(_local(), token)
        except Exception:  # noqa: BLE001 - never a 500 with a credential in it
            raise problem("bugreport.storage_unavailable")

    def _clear_install_token() -> None:
        try:
            bugreport_identity.clear_install_token(_local())
        except Exception:  # noqa: BLE001
            raise problem("bugreport.storage_unavailable")

    def _stable_account_key() -> str:
        try:
            vault_on = bool(vault_active()) if vault_active is not None else False
            return bugreport_identity.account_key(_local(), vault_on)
        except Exception:  # noqa: BLE001
            raise problem("bugreport.storage_unavailable")

    def _relay_sender() -> Callable[[str, dict, dict], Tuple[int, dict]]:
        return relay_post if relay_post is not None else _default_relay_post

    def _link_call(
        path: str,
        payload: Dict[str, Any],
        headers: Dict[str, str] | None = None,
    ) -> Tuple[int, Dict[str, Any]]:
        """Call one relay identity route.

        No shared key: a released install cannot carry one (S19). The routes that
        need proof receive the ``install_token`` this install already holds, and
        the rest are bounded per IP on the relay side.
        """
        if not relay_url:
            raise problem("bugreport.relay_unavailable")
        try:
            status, data = _relay_sender()(
                relay_url.rstrip("/") + path, payload, dict(headers or {}), []
            )
        except Exception:  # noqa: BLE001 - network/config failure fails closed
            raise problem("bugreport.relay_unavailable")
        return int(status), data if isinstance(data, dict) else {}

    def _install_id() -> str | None:
        """The stable anonymous pseudonym id, minted once (S20)."""
        if local_state is None:
            return None
        try:
            return bugreport_identity.pseudonym_id(local_state())
        except Exception:  # noqa: BLE001 - no pseudonym is better than a 500
            return None

    def _wants_pseudonym(request: Request) -> bool:
        value = (request.headers.get("x-bugreport-pseudonym") or "").strip()
        return value == "1"

    def _wants_content(request: Request) -> bool:
        """Whether the reporter opted into the content-bearing payloads (S6).

        Out of band on purpose: a header keeps the relay contract untouched (it
        validates an exact key set, and adding a boolean field would need a
        schema bump on a service this repository does not deploy).
        """
        value = (request.headers.get("x-bugreport-content") or "").strip()
        return value == "1"

    def _raise_link_failure(status: int, data: Dict[str, Any]) -> None:
        """Map a relay identity failure onto a stable backend code."""
        if status == 429:
            raise problem("bugreport.rate_limited")
        if status == 409:
            # The account is already bound to another Telegram account and this
            # install could not prove it owns it.
            raise problem("bugreport.link_already_linked")
        if status in (401, 403):
            raise problem("bugreport.relay_unavailable")
        raise problem("bugreport.delivery_failed")

    def _deliver(
        bundle: Dict[str, Any],
        attachments: List[Tuple[str, bytes, str]] | None = None,
        pseudonym: bool = False,
    ) -> Dict[str, Any]:
        """Forward the validated bundle to the relay; fail closed on any failure.

        Contract ladder (the relay is deployed separately, so an older relay
        must not lose a report):

        1. First attempt: ``schema: 3`` with the server-built ``diagnostics``
           document, and ``context`` only when the bundle carries it.
        2. A **contract-rejection 4xx** (400, 413, 415, 422) means the relay
           does not know this shape: retry ONCE with the pre-diagnostics shape — ``schema: 2`` plus ``context`` when present,
           otherwise ``schema: 1`` with no ``context``. ``diagnostics`` is
           absent from both retry shapes. The retry shares the request, so it
           never consumes a second rate-limit token.
        3. A 5xx, a timeout, a transport error or a 2xx whose body is not
           ``{"ok": true}`` is NOT retried: a second delivery could duplicate a
           report. Those keep the existing failure mapping.

        A success maps to ``{ok: True, delivery_id, diagnostics}`` where the
        additive ``diagnostics`` field is ``"included"`` for the first attempt
        and ``"dropped"`` for the downgraded retry. An
        unreachable/misconfigured relay maps to ``bugreport.relay_unavailable``;
        a relay-reported failure maps to ``bugreport.delivery_failed``. No
        credential or traceback is ever included in a response.
        """
        if not relay_url:
            raise problem("bugreport.relay_unavailable")
        base = {
            "app_version": bundle["app_version"],
            "platform": bundle["platform"],
            "description": bundle["description"],
            "contact": bundle["contact"],
            "logs": bundle["logs"],
        }
        payload: Dict[str, Any] = {"schema": _RELAY_SCHEMA, **base}
        if bundle["context"]:
            payload["context"] = bundle["context"]
        payload["diagnostics"] = _diagnostics_document()

        headers: Dict[str, str] = {}
        token = _current_install_token()
        if token:
            headers["x-install-token"] = token
        if pseudonym:
            install = _install_id()
            if install is not None:
                headers["x-install-id"] = install

        sender = _relay_sender()

        def _attempt(candidate: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
            try:
                status, data = sender(
                    relay_url, candidate, headers, attachments or []
                )
            except Exception:  # noqa: BLE001 - network/config failure fails closed
                raise problem("bugreport.relay_unavailable")
            return int(status), data if isinstance(data, dict) else {}

        status, data = _attempt(payload)
        if status in _RELAY_CONTRACT_REJECTIONS:
            # Older relay: downgrade once to the shape it understood before
            # diagnostics existed. A dropped report is worse than no
            # diagnostics, but a duplicate report is worse than either.
            retry: Dict[str, Any] = {
                "schema": (
                    _LEGACY_RELAY_SCHEMA
                    if bundle["context"]
                    else _CONTEXTLESS_RELAY_SCHEMA
                ),
                **base,
            }
            if bundle["context"]:
                retry["context"] = bundle["context"]
            status, data = _attempt(retry)
            if 200 <= status < 300 and data.get("ok") is True:
                return {
                    "ok": True,
                    "delivery_id": str(data.get("delivery_id") or ""),
                    "diagnostics": "dropped",
                }
            raise problem("bugreport.delivery_failed")
        if 200 <= status < 300 and data.get("ok") is True:
            return {
                "ok": True,
                "delivery_id": str(data.get("delivery_id") or ""),
                "diagnostics": "included",
            }
        raise problem("bugreport.delivery_failed")

    def _render_fallback_body(bundle: Dict[str, Any]) -> str:
        """Render the reviewed bundle as a copy-paste GitHub issue body.

        Neutral-Spanish section labels mirror the profile panel copy
        (``profile.bugreport.*`` in ``frontend/src/i18n/messages.ts``). The
        explicitly-provided contact is deliberately NOT part of this prefix:
        it is appended verbatim by the fallback handler after the privacy scrub
        (the contact is the follow-up datum the user chose to make public).
        """
        platform = bundle["platform"]
        context = bundle.get("context") or {}
        where = (
            ["## Dónde", *[f"- **{key}:** {value}" for key, value in context.items()], ""]
            if context
            else []
        )
        lines = [
            "## Descripción",
            bundle["description"] or "_(sin descripción)_",
            "",
            *where,
            "## Información del sistema",
            "- **Versión de la aplicación:** %s" % bundle["app_version"],
            "- **Sistema operativo:** %s" % platform.get("os", ""),
            "- **Versión del sistema:** %s" % platform.get("os_version", ""),
            "- **Arquitectura:** %s" % platform.get("arch", ""),
            "- **Versión de Python:** %s" % platform.get("python_version", ""),
            "",
            "## Registros",
            bundle["logs"] or "_(sin registros)_",
        ]
        return "\n".join(lines)

    def _default_log_source() -> List[Tuple[str, str]]:
        """Read the launcher logs under ``install_root/logs`` — the ONLY source.

        Newest first and bounded: each live ``*.log`` contributes at most
        :data:`_LOG_SOURCE_MAX_BYTES` of its newest bytes, immediately followed
        by its rotated ``<log>.N`` archives in numeric order (``.1`` is the
        newest archive). Never touches the world-data root, ``.env`` or any
        user identity file. A missing install root or log directory yields no
        logs.
        """
        if install_root is None:
            return []
        logs_dir = Path(install_root) / "logs"
        if not logs_dir.is_dir():
            return []
        pairs: List[Tuple[str, str]] = []
        for live in sorted(logs_dir.glob("*.log")):
            text = _read_tail(live, _LOG_SOURCE_MAX_BYTES)
            if text:
                pairs.append((live.name, text))
            for archive in _archives_of(logs_dir, live.name):
                archived = _read_tail(archive, _LOG_SOURCE_MAX_BYTES)
                if archived:
                    pairs.append((archive.name, archived))
        return pairs

    def _assemble_logs(content_included: bool) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Assemble the newest diagnostic window inside a fixed byte budget.

        Sources are walked newest first, each capped at
        :data:`_LOG_SOURCE_MAX_BYTES`, and the joined payload never exceeds
        :data:`_LOGS_MAX_BYTES`: an install that has logged for weeks still
        carries a readable window instead of losing every log at once. Each
        line is scanned; a matching line is replaced by ``[redacted: <rule>]``
        (the raw value never survives).

        Content policy (S6): the ``preview=`` payloads of the assistant records
        are replaced by ``[content omitted]`` unless ``content_included``. When
        they are included, the window starts with :data:`_CONTENT_MARKER` and
        that label is charged to the same byte budget, so it can never push the
        payload over the cap. Returns ``(logs, content_policy)``; an unavailable
        source or an empty log set reports ``included`` ``False`` with a
        non-secret ``reason`` — never a silent empty payload.
        """
        empty_logs = {
            "included": False,
            "content": "",
            "redacted_lines": 0,
            "reason": "",
        }
        empty_policy = {"included": False, "scrubbed_lines": 0}
        source = log_source if log_source is not None else _default_log_source
        try:
            pairs = source()
        except Exception:  # noqa: BLE001 - a bad source drops logs, never 500s
            return {**empty_logs, "reason": "log source unavailable"}, dict(empty_policy)
        if not pairs:
            return {**empty_logs, "reason": "no logs available"}, dict(empty_policy)

        def _build(budget: int, include_content: bool) -> str:
            """Fill ``budget`` bytes newest-first; returns the shipped content."""
            chunks: List[str] = []
            for _name, text in pairs:
                window = _tail_window(text or "", _LOG_SOURCE_MAX_BYTES)
                if not window:
                    continue
                redacted_text, _hits = content_scan.redact_secrets(window)
                if not include_content:
                    redacted_text, _scrubbed = content_scan.redact_content_previews(
                        redacted_text
                    )
                candidate = "\n".join(chunks + [redacted_text])
                if len(candidate.encode("utf-8")) <= budget:
                    chunks.append(redacted_text)
                    continue
                # This source overflows the remaining room: keep its newest bytes
                # and stop, so the payload is a suffix of the newest history.
                room = budget - len("\n".join(chunks).encode("utf-8"))
                if chunks:
                    room -= 1  # the newline that joins the two chunks
                piece = _tail_window(redacted_text, room)
                if piece:
                    chunks.append(piece)
                break
            return "\n".join(chunks)

        content = _build(_LOGS_MAX_BYTES, content_included)
        if not content:
            return {**empty_logs, "reason": "no logs available"}, dict(empty_policy)
        # The label is decided on what ACTUALLY shipped, never on what the
        # sources contained: a payload trimmed away by the byte budget must not
        # make the window claim content it does not carry. And content must
        # never ship WITHOUT its label, so if paying for the label would trim
        # the last payload away, the window ships metadata-only instead.
        included = False
        if content_included and content_scan.count_content_previews(content):
            marker = _CONTENT_MARKER + "\n"
            trimmed = _tail_window(content, _LOGS_MAX_BYTES - len(marker.encode("utf-8")))
            if content_scan.count_content_previews(trimmed):
                content = marker + trimmed
                included = True
            else:
                content = _build(_LOGS_MAX_BYTES, False)
        return {
            "included": True,
            "content": content,
            "redacted_lines": len(_REDACTED_PLACEHOLDER.findall(content)),
            "reason": "",
        }, {
            "included": included,
            # Counted on the SHIPPED text, so a placeholder the budget trimmed
            # away is never reported as if it had travelled (same rule as
            # ``redacted_lines``).
            "scrubbed_lines": content.count(content_scan.CONTENT_PREVIEW_PLACEHOLDER),
        }

    def _diagnostics_document() -> Dict[str, Any]:
        """The server-built diagnostics document; never raises, never 500s.

        The submit payload is assembled HERE, never taken from the client: a
        client-supplied ``diagnostics`` field stays outside
        :data:`ALLOWED_FIELDS` and is rejected. On any failure the endpoint
        still answers with a safe, non-secret shape.
        """
        try:
            return diagnostics.build_diagnostics()
        except Exception:  # noqa: BLE001 - diagnostics never break a report
            return {
                "schema": diagnostics.SCHEMA,
                "unavailable": True,
                "reason": "diagnostics unavailable",
            }

    @router.get("/assemble")
    def assemble(request: Request) -> Dict[str, Any]:
        """Assemble the default, allow-listed, content-scanned report bundle.

        Returns exactly :data:`ALLOWED_FIELDS`-bounded content plus the
        server-built ``diagnostics`` document and the ``content_policy``
        summary. World data, ``.env`` and the account username are absent by
        construction; author content travels only on an explicit opt-in.
        """
        _guard(request)
        logs, policy = _assemble_logs(_wants_content(request))
        return {
            "app_version": app_version(),
            "platform": _platform_facts(),
            "logs": logs,
            "content_policy": policy,
            "diagnostics": _diagnostics_document(),
            "allow_list": sorted(ALLOWED_FIELDS),
            "contact_slot": True,
        }

    @router.post("/submit")
    async def submit(request: Request) -> Dict[str, Any]:
        """Re-validate, rate-limit and relay-deliver a report bundle.

        Stateless: no report, copy or derived record is persisted. Order:
        principal gate (401) -> per-principal rate limit (429) -> raw allow-list
        re-validation and caps (400/413) -> relay delivery (502 on failure).
        """
        principal = _guard(request)
        principal_id = str(getattr(principal, "id", None) or id(principal))
        _check_rate_limit(principal_id)
        content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        attachments: List[Tuple[str, bytes, str]] = []
        if content_type == "multipart/form-data":
            # The JSON bundle travels in the `report` part; binaries never enter
            # the bundle, so the 98 KB contract and the preview gate both hold.
            try:
                form = await request.form()
            except Exception:  # noqa: BLE001
                raise problem("bugreport.not_allowlisted")
            report_raw = form.get("report")
            if not isinstance(report_raw, str):
                raise problem("bugreport.not_allowlisted")
            try:
                body = json.loads(report_raw)
            except Exception:  # noqa: BLE001
                raise problem("bugreport.not_allowlisted")
            uploads = [value for key, value in form.multi_items() if key == "attachments"]
            attachments = _attachment_parts(uploads)
        else:
            try:
                body = await request.json()
            except Exception:  # noqa: BLE001 - unparsable body is not allow-listed
                raise problem("bugreport.not_allowlisted")
        bundle = _validate_and_cap(body, content_included=_wants_content(request))
        return _deliver(
            bundle,
            attachments,
            pseudonym=_wants_pseudonym(request),
        )

    def _link_body_status() -> None:
        raise problem("bugreport.not_allowlisted")

    @router.post("/link/start")
    async def link_start(request: Request) -> Dict[str, Any]:
        """Mint (or reuse) the linking ticket for this install's stable key.

        The browser never talks to the relay and never sees the account key: the
        key is resolved server-side. The two permission flags are forwarded only
        when the client states them as booleans, so an omitted flag stays
        unstated instead of being coerced into ``true``.
        """
        _guard(request)
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - an empty body is a valid request
            body = {}
        if body is None:
            body = {}
        if not isinstance(body, dict):
            raise problem("bugreport.not_allowlisted")
        flags: Dict[str, bool] = {}
        for flag in ("report_identity", "notify_releases"):
            value = body.get(flag)
            if isinstance(value, bool):
                flags[flag] = value
            elif value is not None:
                raise problem("bugreport.not_allowlisted")

        account = _stable_account_key()
        status, data = _link_call("/link/start", {"account_key": account, **flags})
        if not (200 <= status < 300) or data.get("ok") is not True:
            _raise_link_failure(status, data)
        ticket = data.get("ticket")
        if not isinstance(ticket, str) or not ticket:
            raise problem("bugreport.delivery_failed")
        telegram_url = (
            "https://t.me/%s?start=%s" % (bot_username, ticket)
            if bot_username
            else None
        )
        return {
            "ticket": ticket,
            "expires_at": data.get("expires_at"),
            "reused": data.get("reused") is True,
            "telegram_url": telegram_url,
        }

    @router.post("/link/ticket")
    async def link_status(request: Request) -> Dict[str, Any]:
        """Poll the ticket; on completion, keep the token server-side.

        The ``install_token`` the relay hands over exactly once is persisted and
        NEVER returned to the browser: it signs later reports and nothing else
        needs it (S15).

        The backend path is ``/link/ticket``, not ``/link/status``: the wiki's
        ``POST /api/{mundo}/{section}/status`` route matches
        ``/api/bugreport/link/status`` and answered 400 "Sección inválida" before
        this handler could run. The relay keeps its own ``/link/status``.
        """
        _guard(request)
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            _link_body_status()
        if not isinstance(body, dict):
            _link_body_status()
        ticket = body.get("ticket")
        if not isinstance(ticket, str) or not ticket:
            _link_body_status()

        status, data = _link_call("/link/status", {"ticket": ticket})
        if not (200 <= status < 300) or data.get("ok") is not True:
            _raise_link_failure(status, data)

        state = data.get("state")
        if state == "pending":
            return {"state": "pending", "expires_at": data.get("expires_at")}
        if state == "expired":
            return {"state": "expired"}
        if state != "linked":
            raise problem("bugreport.delivery_failed")

        token = data.get("install_token")
        if isinstance(token, str) and token:
            _store_install_token(token)
        elif _current_install_token() is None:
            # The relay hands the token exactly once. If it is gone — a failed
            # store, a wiped state file, another poll that won the race — the
            # link cannot sign reports, so "connected" would be a lie.
            raise problem("bugreport.link_incomplete")
        identity = data.get("identity")
        identity = identity if isinstance(identity, dict) else {}
        permissions = identity.get("permissions")
        permissions = permissions if isinstance(permissions, dict) else {}
        return {
            "state": "linked",
            "username": identity.get("username"),
            "display_name": identity.get("display_name"),
            "permissions": {
                "report_identity": permissions.get("report_identity") is True,
                "notify_releases": permissions.get("notify_releases") is True,
            },
        }

    @router.get("/link")
    def link_state(request: Request) -> Dict[str, Any]:
        """Whether this install is still linked, read from the relay (S10).

        The panel used to forget the link on reload and offer "Connect" again.
        The identity store is the relay's, so a local flag would be a second,
        lying copy: this reads the real one. A ``linked`` answer carries what the
        connected state renders — handle and the two permissions — and never the
        signing token or the numeric Telegram id.
        """
        _guard(request)
        token = _current_install_token()
        # Without the token the relay issued at the handover there is nothing to
        # ask: the install is not linked. No account key travels (S19).
        if token is None:
            telegram_url = "https://t.me/%s" % bot_username if bot_username else None
            return {"state": "unlinked", "telegram_url": telegram_url}
        status, data = _link_call("/link/state", {}, {"x-install-token": token})
        if not (200 <= status < 300) or data.get("ok") is not True:
            _raise_link_failure(status, data)

        telegram_url = "https://t.me/%s" % bot_username if bot_username else None
        if data.get("state") != "linked":
            return {"state": "unlinked", "telegram_url": telegram_url}

        identity = data.get("identity")
        identity = identity if isinstance(identity, dict) else {}
        permissions = identity.get("permissions")
        permissions = permissions if isinstance(permissions, dict) else {}
        return {
            "state": "linked",
            "username": identity.get("username"),
            "display_name": identity.get("display_name"),
            "permissions": {
                "report_identity": permissions.get("report_identity") is True,
                "notify_releases": permissions.get("notify_releases") is True,
            },
            "telegram_url": telegram_url,
        }

    @router.get("/releases")
    def releases(request: Request) -> Dict[str, Any]:
        """Released versions and the report ids each one fixed (S12).

        The list is public and anonymous — no reporter, no contact — so the app can
        match the ids it kept locally and show "this was fixed" without a Telegram
        link. A relay failure is reported as unavailable instead of pretending
        there is nothing to show.
        """
        _guard(request)
        status, data = _link_call("/releases", {})
        if not (200 <= status < 300) or data.get("ok") is not True:
            raise problem("bugreport.relay_unavailable")
        records = data.get("releases")
        return {"releases": records if isinstance(records, list) else []}

    @router.post("/link/revoke")
    async def link_revoke(request: Request) -> Dict[str, Any]:
        """Unlink this install: the relay drops the binding and blocks the token."""
        _guard(request)
        token = _current_install_token()
        # Nothing stored, nothing to revoke; the call stays idempotent and does
        # not touch the relay.
        if token is None:
            return {"revoked": False}
        status, data = _link_call("/link/revoke", {}, {"x-install-token": token})
        if not (200 <= status < 300) or data.get("ok") is not True:
            _raise_link_failure(status, data)
        _clear_install_token()
        return {"revoked": data.get("revoked") is True}

    @router.post("/fallback")
    async def fallback(request: Request) -> Dict[str, Any]:
        """Return the STRICT fallback: a copy-paste issue body and the form link.

        The endpoint takes the same reviewed-bundle shape as submit
        (``require_principal`` gate + raw allow-list re-validation, so the body
        is always built from a bundle the user reviewed). The body is rendered
        from the bundle and privacy-scrubbed with
        :func:`content_scan.scrub_all` — the report-specific PII rules
        (paths/usernames/hostnames/private IPs/e-mails/extra secrets become
        placeholders) AND the shared secret rules (bot-token/openai-key/
        google-api-key/author-path), structure preserved — then returned
        together with ``issue_url`` — :data:`DEFAULT_ISSUE_URL` unless
        overridden at wiring time — and the ``findings`` count. The
        explicitly-provided contact survives the scrub as the deliberate
        follow-up datum. Nothing is delivered and nothing is persisted.
        """
        _guard(request)
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - unparsable body is not allow-listed
            raise problem("bugreport.not_allowlisted")
        bundle = _validate_and_cap(body, content_included=_wants_content(request))
        scrubbed, findings = content_scan.scrub_all(_render_fallback_body(bundle))
        contact = bundle["contact"]
        if contact:
            scrubbed = "%s\n\n## Contacto\n%s" % (scrubbed, contact)
        else:
            scrubbed = "%s\n\n## Contacto\n_(no proporcionado)_" % scrubbed
        return {"body": scrubbed, "issue_url": issue_url, "findings": findings}

    return router


__all__ = [
    "ALLOWED_FIELDS",
    "ALLOWED_PLATFORM_KEYS",
    "DEFAULT_BOT_USERNAME",
    "DEFAULT_ISSUE_URL",
    "DEFAULT_RELAY_URL",
    "create_bug_report_router",
    "resolve_relay_settings",
]
