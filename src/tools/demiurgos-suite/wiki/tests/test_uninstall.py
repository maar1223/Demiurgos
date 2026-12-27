# -*- coding: utf-8 -*-
"""Uninstaller tests: POSIX script footprint + /api/system/uninstall route.

Every behavioral test is hermetic: HOME, XDG_CONFIG_HOME, XDG_DATA_HOME,
XDG_RUNTIME_DIR and TMPDIR point into tmp_path, and a stub `systemctl` first
on PATH records invocations so the real user manager is never touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
for _p in (str(_WIKI),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import system_control  # noqa: E402
from system_control import create_system_control_router  # noqa: E402

REPO_ROOT = _WIKI.parents[3]
UNINSTALLER = REPO_ROOT / "scripts" / "uninstall-demiurgos.sh"
LAUNCHER = REPO_ROOT / "scripts" / "start-demiurgos.sh"
WRAPPER = REPO_ROOT / "scripts" / "demiurgos"

_POSIX_BASH = pytest.mark.skipif(
    os.name == "nt" or shutil.which("bash") is None,
    reason="POSIX-bash probe",
)


def _env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    config = tmp_path / "config"
    data = tmp_path / "data"
    runtime = tmp_path / "run"
    tmp = tmp_path / "tmp"
    stub_bin = tmp_path / "stubbin"
    for directory in (home, config, data, runtime, tmp, stub_bin, home / "Desktop"):
        directory.mkdir(parents=True, exist_ok=True)
    systemctl = stub_bin / "systemctl"
    systemctl.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$*" >> "{tmp_path / "systemctl.log"}"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    systemctl.chmod(0o755)
    user_dirs = config / "user-dirs.dirs"
    user_dirs.write_text(
        f'XDG_DESKTOP_DIR="$HOME/Desktop"\nXDG_DOCUMENTS_DIR="$HOME/Documents"\n',
        encoding="utf-8",
    )
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(config),
        "XDG_DATA_HOME": str(data),
        "XDG_RUNTIME_DIR": str(runtime),
        "TMPDIR": str(tmp),
        "PATH": f"{stub_bin}:/usr/bin:/bin",
    }


def _fixture(tmp_path: Path) -> dict:
    env = _env(tmp_path)
    home = Path(env["HOME"])
    config_root = Path(env["XDG_CONFIG_HOME"])
    data_root_dir = Path(env["XDG_DATA_HOME"])
    runtime_root = Path(env["XDG_RUNTIME_DIR"])

    install_root = home / ".demiurgos"
    version_dir = install_root / "app" / "1.0.0"
    (version_dir / "scripts").mkdir(parents=True)
    stop_log = tmp_path / "stop.log"
    launcher = version_dir / "scripts" / "start-demiurgos.sh"
    launcher.write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$*" >> "{stop_log}"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    (version_dir / ".venv" / "bin").mkdir(parents=True)
    py = version_dir / ".venv" / "bin" / "python"
    py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    py.chmod(0o755)
    (version_dir / "scripts" / "uninstall-demiurgos.sh").write_text(
        UNINSTALLER.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (install_root / "current").symlink_to("app/1.0.0")
    (install_root / "logs").mkdir()
    (install_root / "logs" / "launcher.log").write_text("log\n", encoding="utf-8")
    (install_root / "channel.json").write_text("{}\n", encoding="utf-8")
    (install_root / "bin").mkdir()
    (install_root / "python").mkdir()

    data_root = home / "Documents" / "Demiurgos"
    world = data_root / "mundos" / "vibrantes" / "ficha.md"
    world.parent.mkdir(parents=True)
    world.write_text("contenido\n", encoding="utf-8")
    (data_root / ".env").write_text("DEMIURGOS_AUTH_MODE=local-dev\n", encoding="utf-8")

    config_dir = config_root / "demiurgos"
    config_dir.mkdir(parents=True)
    pointer = config_dir / "data-root.json"
    pointer.write_text(
        json.dumps({"schema_version": 1, "data_root": str(data_root)}),
        encoding="utf-8",
    )
    (config_dir / "other-state.json").write_text("{}\n", encoding="utf-8")

    state_root = data_root_dir / "demiurgos"
    (state_root / "data").mkdir(parents=True)
    (state_root / "data" / "local-state.json").write_text("{}", encoding="utf-8")

    runtime_dir = runtime_root / "demiurgos-launcher"
    runtime_dir.mkdir(parents=True)
    (runtime_dir / "api.pid").write_text("999999\n", encoding="utf-8")

    apps_dir = data_root_dir / "applications"
    apps_dir.mkdir(parents=True)
    (apps_dir / "Demiurgos.desktop").write_text("[Desktop Entry]\n", encoding="utf-8")
    (home / "Desktop" / "Demiurgos.desktop").write_text("[Desktop Entry]\n", encoding="utf-8")

    unit_dir = config_root / "systemd" / "user"
    unit_dir.mkdir(parents=True)
    (unit_dir / "demiurgos-keepalive.timer").write_text("[Timer]\n", encoding="utf-8")
    (unit_dir / "demiurgos-keepalive.service").write_text("[Service]\n", encoding="utf-8")

    wrapper = home / ".local" / "bin" / "demiurgos"
    wrapper.parent.mkdir(parents=True)
    wrapper.write_text("#!/usr/bin/env bash\n# start-demiurgos wrapper\n", encoding="utf-8")

    return {
        "env": env,
        "tmp_path": tmp_path,
        "install_root": install_root,
        "version_dir": version_dir,
        "data_root": data_root,
        "world": world,
        "config_dir": config_dir,
        "pointer": pointer,
        "state_root": state_root,
        "runtime_dir": runtime_dir,
        "apps_dir": apps_dir,
        "unit_dir": unit_dir,
        "wrapper": wrapper,
        "stop_log": stop_log,
        "home": home,
        "config_root": config_root,
        "data_root_dir": data_root_dir,
        "runtime_root": runtime_root,
    }


def _run_script(fx: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(UNINSTALLER), "--install-root", str(fx["install_root"]), *args],
        capture_output=True,
        text=True,
        timeout=60,
        env=fx["env"],
    )


@_POSIX_BASH
def test_default_uninstall_removes_footprint_and_keeps_data(tmp_path: Path) -> None:
    fx = _fixture(tmp_path)
    result = _run_script(fx, "--yes")
    assert result.returncode == 0, result.stdout + result.stderr

    assert not fx["install_root"].exists()
    assert not fx["state_root"].exists()
    assert not fx["runtime_dir"].exists()
    assert not (fx["apps_dir"] / "Demiurgos.desktop").exists()
    assert not (fx["home"] / "Desktop" / "Demiurgos.desktop").exists()
    assert not fx["wrapper"].exists()
    if sys.platform.startswith("linux"):
        # The keep-alive timer is a Linux/systemd artifact; macOS never
        # writes it and the uninstaller leaves systemd alone off Linux.
        assert not (fx["unit_dir"] / "demiurgos-keepalive.timer").exists()
        assert not (fx["unit_dir"] / "demiurgos-keepalive.service").exists()
        assert "disable --now demiurgos-keepalive.timer" in (
            tmp_path / "systemctl.log"
        ).read_text(encoding="utf-8")
    assert "stop" in fx["stop_log"].read_text(encoding="utf-8")

    # Author content and the data-root pointer survive; the rest of config goes.
    assert fx["world"].is_file()
    assert (fx["data_root"] / ".env").is_file()
    assert fx["pointer"].is_file()
    assert json.loads(fx["pointer"].read_text(encoding="utf-8"))["data_root"] == str(
        fx["data_root"]
    )
    assert not (fx["config_dir"] / "other-state.json").exists()


@_POSIX_BASH
def test_delete_data_removes_content_and_pointer(tmp_path: Path) -> None:
    fx = _fixture(tmp_path)
    result = _run_script(fx, "--yes", "--delete-data")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not fx["data_root"].exists()
    assert not fx["config_dir"].exists()
    assert not fx["install_root"].exists()


@_POSIX_BASH
def test_uninstall_is_idempotent(tmp_path: Path) -> None:
    fx = _fixture(tmp_path)
    first = _run_script(fx, "--yes")
    assert first.returncode == 0
    second = _run_script(fx, "--yes")
    assert second.returncode == 0


@_POSIX_BASH
def test_refuses_unsafe_roots(tmp_path: Path) -> None:
    fx = _fixture(tmp_path)
    home = fx["home"]
    (home / "keep.txt").write_text("keep", encoding="utf-8")
    for target in (str(home), "/", str(home.parent)):
        result = subprocess.run(
            ["bash", str(UNINSTALLER), "--install-root", target, "--yes"],
            capture_output=True,
            text=True,
            timeout=30,
            env=fx["env"],
        )
        assert result.returncode != 0, target
    assert (home / "keep.txt").is_file()


@_POSIX_BASH
def test_refuses_dev_checkout_and_non_install_dir(tmp_path: Path) -> None:
    fx = _fixture(tmp_path)
    repo = fx["home"] / "dev-repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "file.txt").write_text("x", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(UNINSTALLER), "--install-root", str(repo), "--yes"],
        capture_output=True,
        text=True,
        timeout=30,
        env=fx["env"],
    )
    assert result.returncode != 0
    assert (repo / "file.txt").is_file()

    other = fx["home"] / "random-dir"
    other.mkdir()
    (other / "notes.txt").write_text("x", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(UNINSTALLER), "--install-root", str(other), "--yes"],
        capture_output=True,
        text=True,
        timeout=30,
        env=fx["env"],
    )
    assert result.returncode != 0
    assert (other / "notes.txt").is_file()


@_POSIX_BASH
def test_launcher_uninstall_action_stages_and_runs(tmp_path: Path) -> None:
    fx = _fixture(tmp_path)
    shutil.copy2(LAUNCHER, fx["version_dir"] / "scripts" / "start-demiurgos.sh")
    (fx["version_dir"] / "scripts" / "start-demiurgos.sh").chmod(0o755)
    # The launcher's uninstall path refuses a non-tty shell without --yes.
    refused = subprocess.run(
        [
            "bash",
            str(fx["install_root"] / "current" / "scripts" / "start-demiurgos.sh"),
            "uninstall",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        env=fx["env"],
        stdin=subprocess.DEVNULL,
    )
    assert refused.returncode != 0
    assert fx["install_root"].exists()

    result = subprocess.run(
        [
            "bash",
            str(fx["install_root"] / "current" / "scripts" / "start-demiurgos.sh"),
            "uninstall",
            "--yes",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        env=fx["env"],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not fx["install_root"].exists()
    assert fx["world"].is_file()


@_POSIX_BASH
def test_stable_wrapper_forwards_extra_arguments(tmp_path: Path) -> None:
    fx = _fixture(tmp_path)
    marker = tmp_path / "args.log"
    launcher = fx["version_dir"] / "scripts" / "start-demiurgos.sh"
    launcher.write_text(
        "#!/usr/bin/env bash\n" f'printf "%s\\n" "$*" >> "{marker}"\n' "exit 0\n",
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    wrapper = fx["install_root"] / "bin" / "demiurgos"
    shutil.copy2(WRAPPER, wrapper)
    wrapper.chmod(0o755)
    result = subprocess.run(
        [str(wrapper), "uninstall", "--yes", "--delete-data"],
        capture_output=True,
        text=True,
        timeout=30,
        env=fx["env"],
    )
    assert result.returncode == 0, result.stderr
    assert marker.read_text(encoding="utf-8").strip() == "uninstall --yes --delete-data"


# ---------------------------------------------------------------------------
# /api/system/uninstall — factory router contract
# ---------------------------------------------------------------------------


class _FakePrincipal:
    def __init__(self, pid: str = "tester"):
        self.id = pid


class _FakeProc:
    def __init__(self, poll_result: int | None = None):
        self._poll_result = poll_result

    def poll(self) -> int | None:
        return self._poll_result


def _make_app(
    launcher_path: Path,
    require_principal=lambda request: _FakePrincipal(),
    uninstall_argv=None,
) -> FastAPI:
    if uninstall_argv is None:
        uninstall_argv = lambda delete: ["uninstall", "--yes", "--detach"] + (
            ["--delete-data"] if delete else []
        )
    app = FastAPI()
    app.include_router(
        create_system_control_router(
            require_principal=require_principal,
            launcher_path=launcher_path,
            launcher_log=launcher_path.parent / "demiurgos-launcher.log",
            uninstall_argv=uninstall_argv,
        )
    )
    return app


def test_uninstall_requires_principal(tmp_path: Path) -> None:
    app = _make_app(
        tmp_path / "start-demiurgos.sh",
        require_principal=lambda request: None,
    )
    resp = TestClient(app).post("/api/system/uninstall", json={})
    assert resp.status_code == 401


def test_uninstall_dispatches_fixed_launcher_args(tmp_path: Path, monkeypatch) -> None:
    calls: list[dict] = []

    def fake_popen(argv, **kwargs):
        calls.append({"argv": argv, "kwargs": kwargs})
        return _FakeProc(poll_result=0)

    monkeypatch.setattr(system_control.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(system_control.time, "sleep", lambda _seconds: None)
    launcher = tmp_path / "start-demiurgos.sh"
    app = _make_app(launcher)

    resp = TestClient(app).post("/api/system/uninstall", json={})
    assert resp.status_code == 200
    assert resp.json() == {
        "action": "uninstall",
        "accepted": True,
        "delete_data": False,
    }
    assert calls[0]["argv"] == [str(launcher), "uninstall", "--yes", "--detach"]
    assert calls[0]["kwargs"]["start_new_session"] is True

    resp = TestClient(app).post("/api/system/uninstall", json={"delete_data": True})
    assert resp.status_code == 200
    assert resp.json()["delete_data"] is True
    assert calls[1]["argv"] == [
        str(launcher),
        "uninstall",
        "--yes",
        "--detach",
        "--delete-data",
    ]


def test_uninstall_unconfigured_returns_503(tmp_path: Path) -> None:
    app = FastAPI()
    app.include_router(
        create_system_control_router(
            require_principal=lambda request: _FakePrincipal(),
            launcher_path=tmp_path / "start-demiurgos.sh",
            launcher_log=tmp_path / "launcher.log",
        )
    )
    resp = TestClient(app).post("/api/system/uninstall", json={})
    assert resp.status_code == 503
    assert resp.json()["accepted"] is False


def test_uninstall_spawn_failure_returns_500(tmp_path: Path, monkeypatch) -> None:
    def fake_popen(argv, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", str(argv[0]))

    monkeypatch.setattr(system_control.subprocess, "Popen", fake_popen)
    app = _make_app(tmp_path / "start-demiurgos.sh")
    resp = TestClient(app).post("/api/system/uninstall", json={})
    assert resp.status_code == 500
    assert resp.json()["accepted"] is False


@_POSIX_BASH
def test_uninstall_removes_legacy_entries_and_mac_app(tmp_path: Path) -> None:
    fx = _fixture(tmp_path)
    home = fx["home"]
    (fx["apps_dir"] / "demiurgos.desktop").write_text(
        "[Desktop Entry]\nExec=~/.demiurgos/current/scripts/start-demiurgos.sh\n",
        encoding="utf-8",
    )
    (home / "Desktop" / "demiurgos.desktop").write_text(
        "[Desktop Entry]\nExec=~/.demiurgos/current/scripts/start-demiurgos.sh\n",
        encoding="utf-8",
    )
    app_bundle = home / "Applications" / "Demiurgos.app" / "Contents"
    app_bundle.mkdir(parents=True)
    (app_bundle / "Info.plist").write_text("<plist/>", encoding="utf-8")
    (home / "Desktop" / "Demiurgos.app").symlink_to(home / "Applications" / "Demiurgos.app")
    sentinel = tmp_path / "outside-sentinel.txt"
    sentinel.write_text("keep", encoding="utf-8")

    # Report as macOS so the Darwin removal branch runs on this host.
    fake_uname = tmp_path / "stubbin" / "uname"
    fake_uname.write_text("#!/bin/sh\necho Darwin\n", encoding="utf-8")
    fake_uname.chmod(0o755)

    result = _run_script(fx, "--yes")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (fx["apps_dir"] / "demiurgos.desktop").exists()
    assert not (home / "Desktop" / "demiurgos.desktop").exists()
    assert not (home / "Applications" / "Demiurgos.app").exists()
    assert not (home / "Desktop" / "Demiurgos.app").is_symlink()
    assert fx["world"].is_file()
    assert sentinel.is_file()


@_POSIX_BASH
def test_uninstall_refuses_home_as_data_root(tmp_path: Path) -> None:
    fx = _fixture(tmp_path)
    (fx["home"] / "personal.txt").write_text("keep", encoding="utf-8")
    env = dict(fx["env"], DEMIURGOS_DATA_ROOT=str(fx["home"]))
    result = subprocess.run(
        ["bash", str(UNINSTALLER), "--install-root", str(fx["install_root"]), "--yes", "--delete-data"],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    assert result.returncode != 0
    assert (fx["home"] / "personal.txt").is_file()


def test_uninstall_rejects_invalid_delete_data(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(
        system_control.subprocess,
        "Popen",
        lambda argv, **kwargs: calls.append(argv) or _FakeProc(poll_result=0),
    )
    monkeypatch.setattr(system_control.time, "sleep", lambda _seconds: None)
    app = _make_app(tmp_path / "start-demiurgos.sh")
    resp = TestClient(app).post("/api/system/uninstall", json={"delete_data": "maybe"})
    assert resp.status_code == 422
    assert calls == []
