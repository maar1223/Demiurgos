# -*- coding: utf-8 -*-
"""Dispatch-time launcher resolution (S1/S2 of system-restart-uses-running-root).

After an update flips ``<install_root>/current``, an in-app restart must run
the newly installed launcher, not the one this process loaded at boot.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_WIKI = Path(__file__).resolve().parents[1]
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

import api_server  # noqa: E402

_LAUNCHER = "start-demiurgos.ps1" if os.name == "nt" else "start-demiurgos.sh"


def _make_dir_link(link: Path, target: Path) -> None:
    """Point *link* at *target*, without the Windows symlink privilege gate.

    Creating a symlink on Windows needs Developer Mode or elevation; a junction
    does not, so the test keeps its meaning on every host.
    """
    try:
        link.symlink_to(target)
    except OSError:
        if os.name != "nt":
            raise
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            check=True,
            capture_output=True,
        )


def test_install_root_from_app_version_dir(tmp_path, monkeypatch):
    root = tmp_path / "install"
    code = root / "app" / "0.4.2"
    code.mkdir(parents=True)
    monkeypatch.setattr(api_server, "_CODE_ROOT", code)
    monkeypatch.delenv("DEMIURGOS_ROOT", raising=False)

    assert api_server._install_root() == root


def test_install_root_from_demiurgos_root_env(tmp_path, monkeypatch):
    root = tmp_path / "install"
    current = root / "current"
    current.mkdir(parents=True)
    monkeypatch.setattr(api_server, "_CODE_ROOT", tmp_path / "elsewhere")
    monkeypatch.setenv("DEMIURGOS_ROOT", str(current))

    assert api_server._install_root() == root


def test_system_launcher_uses_current_after_an_update(tmp_path, monkeypatch):
    root = tmp_path / "install"
    code = root / "app" / "0.4.2"
    code.mkdir(parents=True)
    _make_dir_link(root / "current", code)
    monkeypatch.setattr(api_server, "_CODE_ROOT", code)
    monkeypatch.delenv("DEMIURGOS_ROOT", raising=False)

    assert api_server._system_launcher_path() == (
        root / "current" / "scripts" / _LAUNCHER
    )


def test_system_launcher_dev_checkout_resolves_the_launcher_that_exists(
    tmp_path, monkeypatch
):
    """A dev checkout ships the Windows launcher at the repo root.

    ``scripts/`` only carries the POSIX one, so pinning the resolver to
    ``scripts/`` reported "System launcher missing" on Windows and the in-app
    restart failed closed (2026-12-09 defect).
    """
    code = tmp_path / "demiurgos"
    (code / "scripts").mkdir(parents=True)
    (code / _LAUNCHER).write_text("", encoding="utf-8")
    monkeypatch.setattr(api_server, "_CODE_ROOT", code)
    monkeypatch.delenv("DEMIURGOS_ROOT", raising=False)

    assert api_server._system_launcher_path() == code / _LAUNCHER


def test_system_launcher_dev_checkout_prefers_the_scripts_copy(tmp_path, monkeypatch):
    """When both exist the packaged ``scripts/`` copy still wins."""
    code = tmp_path / "demiurgos"
    (code / "scripts").mkdir(parents=True)
    (code / "scripts" / _LAUNCHER).write_text("", encoding="utf-8")
    (code / _LAUNCHER).write_text("", encoding="utf-8")
    monkeypatch.setattr(api_server, "_CODE_ROOT", code)
    monkeypatch.delenv("DEMIURGOS_ROOT", raising=False)

    assert api_server._system_launcher_path() == code / "scripts" / _LAUNCHER

def test_system_launcher_installed_layout_keeps_the_scripts_copy(tmp_path, monkeypatch):
    """The installed layout never falls back to a root launcher.

    The payload puts the launcher under ``current/scripts/``; a missing file
    there is a broken install and must keep naming the canonical path, so the
    boot warning still points at what to fix (2026-12-09 review).
    """
    root = tmp_path / "install"
    current = root / "current"
    current.mkdir(parents=True)
    (current / _LAUNCHER).write_text("", encoding="utf-8")
    monkeypatch.setattr(api_server, "_CODE_ROOT", tmp_path / "elsewhere")
    monkeypatch.setenv("DEMIURGOS_ROOT", str(current))

    assert api_server._system_launcher_path() == current / "scripts" / _LAUNCHER
