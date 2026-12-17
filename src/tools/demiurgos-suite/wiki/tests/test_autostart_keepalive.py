"""Keep-alive contract: the stack comes back without the user.

Reported 2026-12-10: a suspend leaves the API dead. The UI half (honest
overlay) is pinned in the frontend suite; this file pins the recovery half,
which is platform-specific plumbing for the same rule: an idempotent `start`
runs on a short timer, headless, with no root/admin and no resident process.
"""

from __future__ import annotations

import re
from pathlib import Path

_HERE = Path(__file__).resolve().parent
REPO_ROOT = _HERE.parents[4]
PS_INSTALLER = REPO_ROOT / "scripts" / "install-demiurgos.ps1"
SH_INSTALLER = REPO_ROOT / "scripts" / "install-demiurgos.sh"
PS_LAUNCHER = REPO_ROOT / "start-demiurgos.ps1"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_windows_registers_a_headless_timer_task():
    text = _text(PS_INSTALLER)
    assert "function Install-AutoStartTask" in text
    block = text[text.index("function Install-AutoStartTask"):]
    block = block[: block.index("\n}\n")]
    assert "schtasks.exe /create" in block
    assert "/sc minute" in block and "/mo 5" in block
    # It must never pop a window: the launcher flag carries that.
    assert "start -NoBrowser" in block
    assert "Demiurgos-AutoStart" in block


def test_windows_calls_the_task_on_fresh_install_and_on_repair():
    text = _text(PS_INSTALLER)
    assert len(re.findall(r"^\s*Install-AutoStartTask$", text, re.MULTILINE)) == 2


def test_windows_launcher_has_the_headless_flag():
    text = _text(PS_LAUNCHER)
    assert "[switch]$NoBrowser" in text
    assert '$env:DEMIURGOS_NO_BROWSER = "1"' in text
    # The switch feeds the guard that already exists.
    assert "DEMIURGOS_NO_BROWSER" in text[text.index("function Open-Browser"):]


def test_posix_installs_a_user_timer():
    text = _text(SH_INSTALLER)
    assert "install_autostart_timer()" in text
    block = text[text.index("install_autostart_timer()"):]
    block = block[: block.index("\n}\n")]
    assert "demiurgos-keepalive.service" in block
    assert "demiurgos-keepalive.timer" in block
    assert "OnUnitActiveSec=5min" in block
    assert "DEMIURGOS_NO_BROWSER=1" in block
    assert "systemctl --user enable --now demiurgos-keepalive.timer" in block
    # No root, ever: the unit lives in the user's own systemd tree.
    assert "/etc/systemd/system" not in block
    assert "sudo" not in block


def test_posix_unit_carries_the_install_environment():
    """The unit must start the stack with the install's own env.

    systemd --user does not inherit the installer shell's environment, so a
    timer-fired `start` without DEMIURGOS_HOME / DEMIURGOS_DATA_ROOT / ports
    resolves the defaults instead of the install's paths (the post-publish
    smoke booted the API on the default port and /health never answered).
    """
    text = _text(SH_INSTALLER)
    block = text[text.index("install_autostart_timer()"):]
    block = block[: block.index("\n}\n")]
    assert 'unit_env_line DEMIURGOS_HOME "$INSTALL_ROOT"' in block
    assert 'unit_env_line DEMIURGOS_DATA_ROOT' in block
    assert 'unit_env_line DEMIURGOS_API_PORT' in block
    assert 'unit_env_line DEMIURGOS_GATEWAY_PORT' in block
    assert 'unit_env_line DEMIURGOS_HERMES_HOME' in block


def test_posix_calls_the_timer_on_fresh_install_and_on_repair():
    text = _text(SH_INSTALLER)
    assert len(re.findall(r"^\s*install_autostart_timer$", text, re.MULTILINE)) == 2
