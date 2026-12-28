# -*- coding: utf-8 -*-
"""Background prefetch of the local voice STT runtime (faster-whisper + model).

The Demiurgos Hermes runtime is provisioned from a pinned pruned archive that
deliberately leaves ``stt-whisper`` out (the ~417 MiB extra) so the installer
stays lean. Hermes' own lazy-install hook is unreachable when provider
auto-detection finds no local backend, so a Telegram voice note fails with
"No STT provider available" on machines installed from the offline installer.

This module repairs that without growing the installer: at API boot, when the
dedicated Hermes profile has STT enabled and Telegram configured, one daemon
thread ensures the extra is present (Hermes' own ``pm install``), asks for one
assistant restart so the gateway boots with the new dependency generation,
and warms the configured local Whisper model. The status file is read by the
gateway plugin to answer a voice note honestly while the download is in
progress. Failures are logged and retried on the next boot; text chat is never
blocked.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

logger = logging.getLogger("demiurgos-voice-prefetch")

STATUS_FILENAME = "voice-stt-provision.json"
EXTRA_NAME = "stt-whisper"

Runner = Callable[[Sequence[str], Mapping[str, str], int], tuple[int, str]]

_WARM_SCRIPT = (
    "from tools.transcription_tools import _load_stt_config\n"
    "from tools.transcription_local import _load_local_whisper_model\n"
    "cfg = _load_stt_config().get('local') or {}\n"
    "model = cfg.get('model') or 'base'\n"
    "_load_local_whisper_model(model, device=cfg.get('device', 'auto'), "
    "compute_type=cfg.get('compute_type', 'auto'))\n"
    "print('model-ready:' + str(model))\n"
)


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def status_path(state_dir: Path | str) -> Path:
    return Path(state_dir) / STATUS_FILENAME


def write_status(state_dir: Path | str, payload: Mapping[str, Any]) -> None:
    """Best-effort atomic status write; never raises."""
    path = status_path(state_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        record = {**payload, "updated_at": _iso_now()}
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        logger.debug("could not write voice STT status", exc_info=True)


def read_status(state_dir: Path | str) -> dict[str, Any]:
    """Read the provisioning status; an absent/corrupt file reads as ``{}``."""
    try:
        loaded = json.loads(status_path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml

        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 — a broken/missing config disables prefetch
        return {}
    return loaded if isinstance(loaded, dict) else {}


def stt_local_model(profile_config: Path) -> str | None:
    """Configured local Whisper model, or ``None`` when STT is disabled/absent."""
    if not profile_config.is_file():
        return None
    data = _load_yaml(profile_config)
    stt = data.get("stt")
    if not isinstance(stt, dict):
        return None
    if stt.get("enabled") is False:
        return None
    local = stt.get("local")
    if isinstance(local, dict) and local.get("model"):
        return str(local["model"])
    return "base"


def runtime_extras(hermes_home: Path) -> set[str]:
    """Extras recorded in any provisioned Hermes install facts file."""
    extras: set[str] = set()
    try:
        facts_files = sorted(hermes_home.glob("installs/*/facts.json"))
    except OSError:
        return extras
    for facts_path in facts_files:
        try:
            data = json.loads(facts_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        packages = data.get("packages") if isinstance(data, dict) else None
        venv = packages.get("venv") if isinstance(packages, dict) else None
        recorded = venv.get("extras") if isinstance(venv, dict) else None
        if isinstance(recorded, list):
            extras.update(str(item) for item in recorded)
    return extras


def extra_installed(hermes_home: Path) -> bool:
    extras = runtime_extras(hermes_home)
    return EXTRA_NAME in extras or "voice" in extras


def hermes_launcher(install_root: Path) -> Path:
    name = "hermes.exe" if os.name == "nt" else "hermes"
    return install_root / "hermes-agent" / ".hermes" / "bin" / name


def hermes_venv_python(hermes_home: Path) -> Path | None:
    """Active Hermes dependency venv python, when provisioned."""
    for facts_path in sorted(hermes_home.glob("installs/*/facts.json")):
        try:
            data = json.loads(facts_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        packages = data.get("packages") if isinstance(data, dict) else None
        venv = packages.get("venv") if isinstance(packages, dict) else None
        environment = venv.get("environment") if isinstance(venv, dict) else None
        if not isinstance(environment, str) or not environment:
            continue
        env_dir = Path(environment)
        candidate = (
            env_dir / "Scripts" / "python.exe"
            if os.name == "nt"
            else env_dir / "bin" / "python"
        )
        if candidate.is_file():
            return candidate
    return None


def _default_run(
    argv: Sequence[str], env: Mapping[str, str], timeout: int
) -> tuple[int, str]:
    try:
        done = subprocess.run(
            list(argv),
            env=dict(env),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    except OSError as exc:
        return 127, str(exc)
    output = ((done.stdout or "") + "\n" + (done.stderr or "")).strip()
    return int(done.returncode), output[-800:]


def run_prefetch(
    *,
    profile_config: Path,
    hermes_home: Path,
    install_root: Path,
    state_dir: Path,
    restart_assistant: Callable[[], None] | None = None,
    telegram_configured: bool = True,
    run: Runner | None = None,
    environ: Mapping[str, str] | None = None,
    timeout_seconds: int = 3600,
) -> str:
    """Ensure the local STT extra and model are ready; return the outcome.

    Outcomes: ``ready``, ``installed`` (recorded when installation succeeded
    but model warm is skipped/failed later still reports ``failed``), ``failed``
    or ``disabled``. Never raises.
    """
    runner = run or _default_run
    base_env = dict(os.environ if environ is None else environ)
    model = stt_local_model(profile_config)
    if model is None or not telegram_configured:
        write_status(state_dir, {"state": "disabled", "stage": "eligibility"})
        return "disabled"
    launcher = hermes_launcher(install_root)
    if not launcher.is_file():
        write_status(
            state_dir,
            {"state": "disabled", "stage": "eligibility", "error": "launcher missing"},
        )
        return "disabled"

    prior = read_status(state_dir)
    installed = extra_installed(hermes_home)
    if (
        installed
        and prior.get("state") == "ready"
        and prior.get("model") == model
        and prior.get("model_ready") is True
    ):
        return "ready"

    env = {
        **base_env,
        "HERMES_HOME": str(hermes_home),
        "DEMIURGOS_ROOT": str(install_root / "current"),
        "DEMIURGOS_NO_BROWSER": "1",
    }

    if not installed:
        write_status(state_dir, {"state": "installing", "stage": "extra"})
        rc, output = runner(
            [str(launcher), "pm", "install", "--extra", EXTRA_NAME],
            env,
            timeout_seconds,
        )
        if rc != 0:
            write_status(
                state_dir,
                {
                    "state": "failed",
                    "stage": "install",
                    "error": output[-400:],
                },
            )
            logger.warning("voice STT prefetch: pm install failed (rc=%s): %s", rc, output[-400:])
            return "failed"
        write_status(state_dir, {"state": "restarting", "stage": "restart"})
        if restart_assistant is not None:
            try:
                restart_assistant()
            except Exception as exc:  # noqa: BLE001 — warm still proceeds; plugin handles notice
                logger.warning("voice STT prefetch: assistant restart dispatch failed: %s", exc)
        installed = extra_installed(hermes_home)

    venv_python = hermes_venv_python(hermes_home)
    if venv_python is None:
        write_status(
            state_dir,
            {"state": "failed", "stage": "model", "error": "Hermes venv python not found"},
        )
        logger.warning("voice STT prefetch: Hermes venv python not found after install")
        return "failed"

    write_status(
        state_dir,
        {"state": "warming_model", "stage": "model", "model": model, "model_ready": False},
    )
    warm_env = {
        **env,
        "PYTHONPATH": str(install_root / "hermes-agent"),
        "PYTHONIOENCODING": "utf-8",
    }
    rc, output = runner(
        [str(venv_python), "-c", _WARM_SCRIPT],
        warm_env,
        timeout_seconds,
    )
    if rc != 0:
        write_status(
            state_dir,
            {
                "state": "failed",
                "stage": "model",
                "model": model,
                "model_ready": False,
                "error": output[-400:],
            },
        )
        logger.warning("voice STT prefetch: model warm failed (rc=%s): %s", rc, output[-400:])
        return "failed"

    write_status(
        state_dir,
        {
            "state": "ready",
            "stage": "done",
            "model": model,
            "model_ready": True,
            "extra_installed": installed,
        },
    )
    return "ready"


_started_lock = threading.Lock()
_started = False


def start_prefetch_thread(
    *,
    profile_config: Path,
    hermes_home: Path,
    install_root: Path | None,
    state_dir: Path,
    restart_assistant: Callable[[], None] | None = None,
    telegram_configured: bool = True,
) -> threading.Thread | None:
    """Start one daemon prefetch thread per process; never blocks boot."""
    global _started
    if install_root is None:
        return None
    with _started_lock:
        if _started:
            return None
        _started = True

    def _work() -> None:
        try:
            run_prefetch(
                profile_config=profile_config,
                hermes_home=hermes_home,
                install_root=install_root,
                state_dir=state_dir,
                restart_assistant=restart_assistant,
                telegram_configured=telegram_configured,
            )
        except Exception:  # noqa: BLE001 — background prefetch never crashes the API
            logger.warning("voice STT prefetch failed", exc_info=True)

    thread = threading.Thread(target=_work, name="voice-stt-prefetch", daemon=True)
    thread.start()
    return thread


def _reset_for_tests() -> None:
    global _started
    with _started_lock:
        _started = False
