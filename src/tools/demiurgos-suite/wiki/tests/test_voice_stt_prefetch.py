# -*- coding: utf-8 -*-
"""Voice STT prefetch: lazy faster-whisper extra + model warm at app boot."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from voice_stt_prefetch import (
    EXTRA_NAME,
    extra_installed,
    hermes_launcher,
    hermes_venv_python,
    read_status,
    run_prefetch,
    runtime_extras,
    stt_local_model,
    write_status,
)


def _profile(tmp_path: Path, *, enabled: bool = True, model: str = "base") -> tuple[Path, Path]:
    hermes_home = tmp_path / "hermes"
    installs = hermes_home / "installs" / "key"
    env_dir = installs / "environments" / "env1" / "venv"
    python = env_dir / ("Scripts/python.exe" if __import__("os").name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    facts = {
        "packages": {
            "venv": {
                "environment": str(env_dir),
                "extras": ["all", "telegram", "edge-tts"],
            }
        }
    }
    installs.mkdir(parents=True, exist_ok=True)
    (installs / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
    config = hermes_home / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "stt": {
                    "enabled": enabled,
                    "local": {"model": model, "device": "cpu", "compute_type": "int8"},
                }
            }
        ),
        encoding="utf-8",
    )
    install_root = tmp_path / "root"
    launcher = hermes_launcher(install_root)
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    return config, hermes_home


def _add_extra(hermes_home: Path) -> None:
    facts_path = next(hermes_home.glob("installs/*/facts.json"))
    data = json.loads(facts_path.read_text(encoding="utf-8"))
    data["packages"]["venv"]["extras"].append(EXTRA_NAME)
    facts_path.write_text(json.dumps(data), encoding="utf-8")


def test_helpers_read_config_and_facts(tmp_path: Path) -> None:
    config, hermes_home = _profile(tmp_path, model="small")
    assert stt_local_model(config) == "small"
    assert "stt-whisper" not in runtime_extras(hermes_home)
    assert extra_installed(hermes_home) is False
    assert hermes_venv_python(hermes_home) is not None


def test_disabled_when_stt_disabled(tmp_path: Path) -> None:
    config, hermes_home = _profile(tmp_path, enabled=False)
    calls: list = []
    assert (
        run_prefetch(
            profile_config=config,
            hermes_home=hermes_home,
            install_root=tmp_path / "root",
            state_dir=tmp_path / "state",
            run=lambda *a: calls.append(a) or (0, ""),
        )
        == "disabled"
    )
    assert calls == []
    assert read_status(tmp_path / "state")["state"] == "disabled"


def test_disabled_without_telegram(tmp_path: Path) -> None:
    config, hermes_home = _profile(tmp_path)
    calls: list = []
    assert (
        run_prefetch(
            profile_config=config,
            hermes_home=hermes_home,
            install_root=tmp_path / "root",
            state_dir=tmp_path / "state",
            telegram_configured=False,
            run=lambda *a: calls.append(a) or (0, ""),
        )
        == "disabled"
    )
    assert calls == []


def test_installs_restarts_warms_and_marks_ready(tmp_path: Path) -> None:
    config, hermes_home = _profile(tmp_path)
    calls: list[tuple] = []
    restarts: list[bool] = []

    def runner(argv, env, timeout):
        calls.append((list(argv), dict(env)))
        if "pm" in argv:
            _add_extra(hermes_home)
        return 0, "ok"

    outcome = run_prefetch(
        profile_config=config,
        hermes_home=hermes_home,
        install_root=tmp_path / "root",
        state_dir=tmp_path / "state",
        restart_assistant=lambda: restarts.append(True),
        run=runner,
    )

    assert outcome == "ready"
    assert [("pm" in argv) for argv, _ in calls] == [True, False]
    install_argv, install_env = calls[0]
    assert install_argv[-4:] == ["pm", "install", "--extra", "stt-whisper"]
    assert install_env["HERMES_HOME"] == str(hermes_home)
    assert restarts == [True]
    warm_argv, warm_env = calls[1]
    assert warm_argv[0].endswith(("python", "python.exe"))
    assert warm_env["PYTHONPATH"].endswith("hermes-agent")
    status = read_status(tmp_path / "state")
    assert status["state"] == "ready"
    assert status["model"] == "base"
    assert status["model_ready"] is True


def test_installed_extra_skips_install_and_restart_but_warms(tmp_path: Path) -> None:
    config, hermes_home = _profile(tmp_path)
    _add_extra(hermes_home)
    calls: list = []
    restarts: list[bool] = []
    assert (
        run_prefetch(
            profile_config=config,
            hermes_home=hermes_home,
            install_root=tmp_path / "root",
            state_dir=tmp_path / "state",
            restart_assistant=lambda: restarts.append(True),
            run=lambda argv, env, timeout: calls.append(list(argv)) or (0, "ok"),
        )
        == "ready"
    )
    assert len(calls) == 1 and "pm" not in calls[0]
    assert restarts == []
    assert read_status(tmp_path / "state")["state"] == "ready"


def test_ready_marker_makes_boot_a_noop(tmp_path: Path) -> None:
    config, hermes_home = _profile(tmp_path)
    _add_extra(hermes_home)
    state = tmp_path / "state"
    write_status(
        state,
        {"state": "ready", "stage": "done", "model": "base", "model_ready": True},
    )
    calls: list = []
    assert (
        run_prefetch(
            profile_config=config,
            hermes_home=hermes_home,
            install_root=tmp_path / "root",
            state_dir=state,
            run=lambda argv, env, timeout: calls.append(argv) or (0, "ok"),
        )
        == "ready"
    )
    assert calls == []


def test_install_failure_is_recorded_without_restart(tmp_path: Path) -> None:
    config, hermes_home = _profile(tmp_path)
    restarts: list[bool] = []
    assert (
        run_prefetch(
            profile_config=config,
            hermes_home=hermes_home,
            install_root=tmp_path / "root",
            state_dir=tmp_path / "state",
            restart_assistant=lambda: restarts.append(True),
            run=lambda argv, env, timeout: (1, "network down"),
        )
        == "failed"
    )
    status = read_status(tmp_path / "state")
    assert status["state"] == "failed" and status["stage"] == "install"
    assert "network down" in status["error"]
    assert restarts == []


def test_model_failure_is_recorded(tmp_path: Path) -> None:
    config, hermes_home = _profile(tmp_path)
    _add_extra(hermes_home)
    assert (
        run_prefetch(
            profile_config=config,
            hermes_home=hermes_home,
            install_root=tmp_path / "root",
            state_dir=tmp_path / "state",
            run=lambda argv, env, timeout: (2, "download failed"),
        )
        == "failed"
    )
    status = read_status(tmp_path / "state")
    assert status["state"] == "failed" and status["stage"] == "model"
    assert status["model_ready"] is False
