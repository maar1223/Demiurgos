"""System-control REST router — ``/api/system`` endpoints.

Exposes UI-driven platform restart/shutdown over FastAPI: ``POST
/api/system/restart`` and ``POST /api/system/shutdown``. Both dispatch the
Demiurgos launcher script DETACHED (``subprocess.Popen`` with
``start_new_session=True``) and answer 200 immediately — shutdown kills this
very uvicorn process, so the response MUST flush before the launcher's
``stop`` lands; a blocking ``subprocess.run`` would race the self-kill.

The launcher's stderr is redirected to a FILE, never ``subprocess.PIPE``. A
pipe's read end is owned by this process, and ``restart`` deliberately stops
the stack — including this API — before starting it again. With a pipe, the
launcher's first stderr write after that point raises EPIPE and SIGPIPE kills
it mid-sequence: the API is already stopped and never comes back, so the
platform is left half down. A file cannot EPIPE, and it doubles as the
launcher's diagnostic log.

Auth mirrors the sibling routers (``create_ideas_bank_router``): every route
requires a trusted local principal resolved at call time via
``require_principal``; None maps to 401. The production wiring passes
``api_server._resolve_principal``, which fails closed unless
``DEMIURGOS_AUTH_MODE=local-dev`` AND the request is loopback AND carries a
server-issued session cookie — so outside local-dev auth every route here
fails closed with 401 (S-2.1). The factory itself never trusts an
unauthenticated request regardless of which resolver is injected.

Session logout ordering (S-2.5/S-3.4) is deliberately the CLIENT's job: the
UI logs the local session out BEFORE calling this endpoint. The server never
clears the session itself, because the launcher may kill this process before
any post-dispatch cleanup could flush — the ordering must be decided before
the request leaves the browser.
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class UninstallRequest(BaseModel):
    """Body for POST /api/system/uninstall. Data is kept unless opted out."""

    delete_data: bool = False

#: How long to give an instantly-failing launcher (bad path, permission
#: denied, missing Hermes) before reporting its exit code. A pragma for this
#: single-user local tool: brief enough to never feel blocking, long enough
#: to catch immediate failures. Only *immediate* exits are reported; a
#: launcher that fails later is out of reach of this request.
_PEEK_WINDOW_SECONDS = 0.5

#: stderr excerpt cap for the 500 early-failure report.
_STDERR_EXCERPT_LIMIT = 2048

#: Default launcher stderr log (see the module docstring for why it is a file
#: and not a pipe). Kept beside the launcher's own ``/tmp/demiurgos-*.log``
#: family so every stack log is found in one place.
_LAUNCHER_LOG = Path(tempfile.gettempdir()) / "demiurgos-launcher.log"

_AUTH_REQUIRED_DETAIL = "Autenticación requerida"

#: A second assistant-restart request inside this window is coalesced into the
#: first one. A real stop+start takes ~15 s, so the window must cover it: two
#: overlapping launcher processes could otherwise race the pid file and leave an
#: untracked second supervisor.
_ASSISTANT_RESTART_COALESCE_SECONDS = 20.0

logger = logging.getLogger(__name__)


def _stderr_excerpt(log_path: Path | None, exit_code: int) -> str:
    """Read up to 2KB of the launcher's stderr log for an immediate failure.

    Only called after ``proc.poll()`` returned a non-None exit code, so the
    launcher has already exited and the log holds whatever it managed to write.

    ``log_path`` is ``None`` when this run could not open its log. Reading the
    path anyway would report a PREVIOUS run's stderr as this run's failure, so
    an unavailable log reports no output instead of someone else's output.
    """
    excerpt = ""
    if log_path is not None:
        try:
            raw = log_path.read_bytes()
            excerpt = raw[-_STDERR_EXCERPT_LIMIT:].decode("utf-8", errors="replace").strip()
        except OSError:  # pragma: no cover - defensive; the log may be absent
            excerpt = ""
    if excerpt:
        return f"script exited with code {exit_code}: {excerpt}"
    return f"script exited with code {exit_code} (no stderr output)"


def launcher_command(
    path: Path, action: str, launcher_args: list[str] | None = None
) -> list[str]:
    """Build the detached launcher argv for the current OS.

    Windows launchers are ``.ps1`` scripts, which ``CreateProcess`` cannot run
    directly (WinError 193); they go through ``powershell.exe -File`` with the
    positional action. ``launcher_args``, when given, replace the positional
    action (uninstall uses named flags).
    """
    if os.name == "nt" and path.suffix.lower() == ".ps1":
        command = [
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(path),
        ]
    else:
        command = [str(path)]
    if launcher_args is not None:
        command.extend(launcher_args)
    else:
        command.append(action)
    return command


def create_system_control_router(
    require_principal: Callable[[Request], Any],
    launcher_path: Path | Callable[[], Path],
    launcher_log: Path | None = None,
    launcher_available: bool | None = None,
    assistant_status: Callable[[], Mapping[str, Any]] | None = None,
    on_assistant_restart: Callable[[], None] | None = None,
    coalesce_seconds: float = _ASSISTANT_RESTART_COALESCE_SECONDS,
    clock: Callable[[], float] | None = None,
    uninstall_argv: Callable[[bool], list[str]] | None = None,
    launcher_env: Callable[[], Mapping[str, str] | None] | None = None,
) -> APIRouter:
    """Build the /api/system router.

    ``require_principal`` must return a trusted principal for the request or
    None; None maps to 401 (fail closed). The production resolver is
    ``_resolve_principal``, which itself requires local-dev auth mode +
    loopback peer + session cookie; the factory never trusts an
    unauthenticated request regardless of what resolver is injected.

    ``launcher_path`` is the Demiurgos launcher script, or a zero-argument
    callable resolved at DISPATCH time (the installed layout resolves
    ``<install_root>/current/scripts/...`` so an update that flips ``current``
    while this process runs is honored). Only the hardcoded actions ``restart``
    (POST /restart) and ``stop`` (POST /shutdown) are ever dispatched — no user
    input reaches the shell.

    ``launcher_log`` is where the detached launcher's stderr is captured. It
    MUST NOT be a pipe (see the module docstring); the default is
    ``_LAUNCHER_LOG``.

    ``launcher_available`` is the boot-time existence verdict for
    ``launcher_path`` (S2-7). When it is False, dispatch is refused with a
    clear error instead of spawning a stale path; ``None`` keeps the legacy
    behavior (spawn, and let a spawn failure surface).

    ``assistant_status``, when injected, backs ``GET /api/system/assistant``
    with the recovery read model (closed cause vocabulary, no raw text).
    ``on_assistant_restart`` runs after a SUCCESSFUL assistant-restart dispatch
    so the host can re-run its bounded acceptance convergence; a coalesced or
    failed dispatch never runs it. ``clock`` makes the coalescing window
    deterministic in tests.
    """
    router = APIRouter(prefix="/api/system", tags=["system-control"])
    log_path = Path(launcher_log) if launcher_log is not None else _LAUNCHER_LOG
    now = clock or time.monotonic
    restart_lock = threading.Lock()
    last_assistant_restart: float | None = None

    def _guard(request: Request) -> None:
        if require_principal(request) is None:
            raise HTTPException(status_code=401, detail=_AUTH_REQUIRED_DETAIL)

    def _dispatch(
        api_action: str,
        launcher_arg: str,
        launcher_args: list[str] | None = None,
        extra_content: Mapping[str, Any] | None = None,
    ) -> JSONResponse:
        path = launcher_path() if callable(launcher_path) else launcher_path
        if launcher_available is False:
            return JSONResponse(status_code=503, content={
                "action": api_action,
                "accepted": False,
                "error": f"launcher not available at {path}",
            })
        # Detached dispatch: the launcher outlives this request. The server
        # answers BEFORE the launcher stops/restarts the stack (shutdown kills
        # this very process), so subprocess.run is never an option here.
        #
        # stderr is a FILE, never a PIPE: the launcher keeps writing after this
        # process is gone, and a pipe whose reader died would kill it with
        # SIGPIPE mid-sequence (see the module docstring).
        try:
            stderr_target = open(log_path, "wb")
        except OSError:
            # Losing the early-failure excerpt must never block the operation.
            stderr_target = None

        # Fixed launcher argv chosen by the host (never user input).
        command = launcher_command(path, launcher_arg, launcher_args)
        popen_kwargs: dict[str, Any] = {
            "start_new_session": True,
            "stdout": subprocess.DEVNULL,
            "stderr": stderr_target if stderr_target is not None else subprocess.DEVNULL,
        }
        # The host may hand the launcher a corrected environment (e.g. dropping
        # the stale DEMIURGOS_DATA_ROOT echo after the app recorded a new
        # content folder); absent a value the child inherits ours unchanged.
        if launcher_env is not None:
            child_env = launcher_env()
            if child_env is not None:
                popen_kwargs["env"] = dict(child_env)
        try:
            proc = subprocess.Popen(command, **popen_kwargs)
        except OSError as exc:
            # The spawn itself failed (bad path, permission denied): surface it
            # instead of returning a misleading "accepted".
            return JSONResponse(status_code=500, content={
                "action": api_action,
                "accepted": False,
                "error": f"failed to spawn launcher: {exc}",
            })
        finally:
            # The child holds its own descriptor: closing ours keeps this
            # process free of a leaked fd and never affects the launcher.
            if stderr_target is not None:
                stderr_target.close()

        # Non-blocking early-failure peek: give an instantly-failing launcher
        # (bad path, permission, missing Hermes) a brief window to exit, then
        # report its stderr/exit code. This is a bounded 0.5s wait — it never
        # waits for the operation to complete (start/restart runs for the
        # whole stack lifetime).
        time.sleep(_PEEK_WINDOW_SECONDS)
        exit_code = proc.poll()
        if exit_code is not None and exit_code != 0:
            return JSONResponse(status_code=500, content={
                "action": api_action,
                "accepted": False,
                "error": _stderr_excerpt(
                    log_path if stderr_target is not None else None, exit_code
                ),
            })
        content: dict[str, Any] = {
            "action": api_action,
            "accepted": True,
        }
        if extra_content:
            content.update(extra_content)
        return JSONResponse(status_code=200, content=content)

    @router.post("/restart")
    def restart(request: Request) -> JSONResponse:
        """Restart the platform (launcher ``restart``) — S-2.2.

        The client MUST log the local session out before calling this endpoint
        (S-2.5/S-3.4); the server intentionally does not clear the session.
        """
        _guard(request)
        return _dispatch(api_action="restart", launcher_arg="restart")

    @router.get("/assistant")
    def assistant_recovery(request: Request) -> JSONResponse:
        """Read the assistant recovery view (S11); fail closed when unwired."""
        _guard(request)
        if assistant_status is None:
            return JSONResponse(status_code=503, content={
                "detail": "assistant recovery status unavailable",
            })
        return JSONResponse(status_code=200, content=dict(assistant_status()))

    @router.post("/assistant/restart")
    def assistant_restart(request: Request) -> JSONResponse:
        """Restart ONLY the assistant runtime (launcher ``restart-assistant``).

        Authenticated and idempotent: a request inside the coalescing window is
        reported as accepted without a second dispatch. The platform restart is
        never used here, so the API and the user's in-flight work survive.
        """
        nonlocal last_assistant_restart
        _guard(request)
        dispatched_at = now()
        with restart_lock:
            if (
                last_assistant_restart is not None
                and dispatched_at - last_assistant_restart < coalesce_seconds
            ):
                return JSONResponse(status_code=200, content={
                    "action": "assistant-restart",
                    "accepted": True,
                    "coalesced": True,
                })
            last_assistant_restart = dispatched_at
        response = _dispatch(api_action="assistant-restart", launcher_arg="restart-assistant")
        if response.status_code != 200:
            # A failed dispatch must not suppress the next real attempt, and the
            # launcher's stderr excerpt must never cross this boundary (S11c):
            # report one fixed, localized safe string instead.
            with restart_lock:
                last_assistant_restart = None
            return JSONResponse(status_code=response.status_code, content={
                "action": "assistant-restart",
                "accepted": False,
                "error": "launcher dispatch failed",
            })
        if on_assistant_restart is not None:
            try:
                on_assistant_restart()
            except Exception:  # noqa: BLE001 — recovery must never 500 the request
                logger.warning("assistant acceptance convergence could not be scheduled", exc_info=True)
        return response

    @router.post("/shutdown")
    def shutdown(request: Request) -> JSONResponse:
        """Shut the platform down (launcher ``stop``) — S-2.3.

        Returns 200 BEFORE the launcher kills this uvicorn process. The client
        MUST log the local session out before calling this endpoint
        (S-2.5/S-3.4); the server intentionally does not clear the session.
        """
        _guard(request)
        return _dispatch(api_action="shutdown", launcher_arg="stop")

    @router.post("/uninstall")
    def uninstall(request: Request, body: UninstallRequest | None = None) -> JSONResponse:
        """Uninstall Demiurgos from this computer.

        Data (worlds, ideas, .env) is kept unless ``delete_data`` is true.
        Dispatches the launcher's uninstall action detached: the staged
        uninstaller stops this very process, so the response must flush before
        the stack goes away (same contract as restart/shutdown).
        """
        _guard(request)
        delete_data = bool(body.delete_data) if body is not None else False
        if uninstall_argv is None:
            return JSONResponse(status_code=503, content={
                "action": "uninstall",
                "accepted": False,
                "error": "uninstaller not configured",
            })
        return _dispatch(
            api_action="uninstall",
            launcher_arg="uninstall",
            launcher_args=uninstall_argv(delete_data),
            extra_content={"delete_data": delete_data},
        )

    return router


__all__ = ["create_system_control_router"]