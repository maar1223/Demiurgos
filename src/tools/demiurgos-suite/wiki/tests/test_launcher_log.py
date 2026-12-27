# -*- coding: utf-8 -*-
"""Launcher diagnostics log: a Terminal=false boot must stay explainable."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

_BASH_PROBE = pytest.mark.skipif(
    os.name == "nt" or shutil.which("bash") is None,
    reason="POSIX-bash launcher probe: on Windows a bare `bash` is the WSL stub",
)

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
REPO_ROOT = _WIKI.parents[3]
LAUNCHER = REPO_ROOT / "scripts" / "start-demiurgos.sh"
#: Source WITHOUT running main(): $0 must differ from BASH_SOURCE[0].
_PREFIX = 'set -euo pipefail; source "$1"; shift; '


def _run(body: str, log: Path, tmp_path: Path) -> subprocess.CompletedProcess:
    script = _PREFIX + f'LAUNCHER_LOG="{log}"; ' + body
    return subprocess.run(
        ["bash", "-c", script, "_", str(LAUNCHER)],
        capture_output=True,
        text=True,
        timeout=30,
        env={"HOME": str(tmp_path), "TMPDIR": str(tmp_path), "PATH": "/usr/bin:/bin"},
    )


@_BASH_PROBE
def test_launcher_syntax_is_clean() -> None:
    done = subprocess.run(["bash", "-n", str(LAUNCHER)], capture_output=True)
    assert done.returncode == 0


@_BASH_PROBE
def test_log_event_never_aborts_a_boot(tmp_path) -> None:
    log = tmp_path / "absent" / "launcher.log"
    done = _run('log_event "probe"; echo "rc=$?"', log, tmp_path)
    assert done.returncode == 0
    assert "rc=0" in done.stdout


def test_no_log_event_argument_carries_a_secret() -> None:
    text = LAUNCHER.read_text(encoding="utf-8")
    calls = [line for line in text.splitlines() if "log_event" in line]
    forbidden = ("KEY", "TOKEN", "SECRET", "PASSWORD")
    assert not [line for line in calls if any(word in line for word in forbidden)]


@_BASH_PROBE
def test_port_conflict_is_written_to_the_launcher_log(tmp_path) -> None:
    """A boot aborted by a squatted port must leave the reason in the log."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        port = sock.getsockname()[1]
        log = tmp_path / "logs" / "launcher.log"
        log.parent.mkdir()
        done = _run(f"API_PORT={port}; start_component api || true", log, tmp_path)
    assert done.returncode == 0
    assert "port" in log.read_text(encoding="utf-8").lower()


@_BASH_PROBE
def test_readiness_fails_fast_when_the_api_process_died(tmp_path) -> None:
    """A dead process must not burn the whole cold-start budget."""
    log = tmp_path / "logs" / "launcher.log"
    log.parent.mkdir()
    pid_file = tmp_path / "api.pid"
    pid_file.write_text("424242\n")
    body = (
        'http_health_ok(){ return 1; }; '
        f'pid_file(){{ echo "{pid_file}"; }}; '
        'owned_pid(){ return 1; }; '
        'wait_for_health 8000 api && echo ready || echo failed'
    )
    done = _run(body, log, tmp_path)

    assert "failed" in done.stdout
    assert "exited before" in log.read_text(encoding="utf-8")


@_BASH_PROBE
def test_readiness_waits_while_the_tracked_pid_is_alive(tmp_path) -> None:
    """A just-spawned child is still pre-exec for a few ms, so its command line
    does not match the uvicorn shape yet: a live pid must not be declared dead."""
    log = tmp_path / "logs" / "launcher.log"
    log.parent.mkdir()
    pid_file = tmp_path / "api.pid"
    pid_file.write_text(f"{os.getpid()}\n")
    body = (
        'http_health_ok(){ return 1; }; '
        f'pid_file(){{ echo "{pid_file}"; }}; '
        'owned_pid(){ return 1; }; '
        'HEALTH_POLLS=2; HEALTH_POLL_INTERVAL=0.05; '
        'wait_for_health 8000 api && echo ready || echo failed'
    )
    done = _run(body, log, tmp_path)

    assert "failed" in done.stdout
    text = log.read_text(encoding="utf-8") if log.exists() else ""
    assert "exited before" not in text


@_BASH_PROBE
def test_readiness_succeeds_when_the_api_answers(tmp_path) -> None:
    log = tmp_path / "launcher.log"
    body = 'http_health_ok(){ return 0; }; wait_for_health 8000 api && echo ready'
    done = _run(body, log, tmp_path)

    assert "ready" in done.stdout
