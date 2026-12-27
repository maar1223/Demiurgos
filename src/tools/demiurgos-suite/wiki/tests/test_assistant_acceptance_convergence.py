# -*- coding: utf-8 -*-
"""Startup convergence of a stale assistant acceptance (S5).

Regression: a revision saved while the runtime could not complete a run stayed
``saved-not-active`` forever, so after a restart the panel reported a working
assistant as inactive. Convergence is UP ONLY: it runs once at startup, only
when the recorded evidence for the CURRENT revision is not accepted, and it
never downgrades an accepted revision nor re-probes a healthy one.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
_SUITE = _WIKI.parent
for _path in (str(_WIKI), str(_SUITE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import api_server  # noqa: E402
from state_root_support import state_file  # noqa: E402
import assistant_settings  # noqa: E402

_REVISION = 7


class _Gateway:
    def __init__(self, running: bool) -> None:
        self._running = running
        self.calls = 0

    def is_running(self) -> bool:
        self.calls += 1
        return self._running


def _prepare(tmp_path: Path, monkeypatch, evidence, *, revision=_REVISION):
    monkeypatch.setattr(api_server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(api_server, "_LOCAL_STATE", None)
    monkeypatch.setattr(
        assistant_settings, "current_config_revision", lambda: revision
    )
    state_path = state_file("local-state.json")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema_version": 1, "revision": 3}
    if evidence is not None:
        payload["assistant_acceptance"] = evidence
    state_path.write_text(json.dumps(payload), encoding="utf-8")


def _state(tmp_path: Path) -> dict:
    return json.loads(state_file("local-state.json").read_text(encoding="utf-8"))


def _evidence(runtime: str = "saved-not-active", revision: int = _REVISION) -> dict:
    return {
        "text": "passed",
        "vision": "passed",
        "runtime": runtime,
        "revision": revision,
    }


def _wire(monkeypatch, *, running=True, probe=True):
    gateway = _Gateway(running)
    probes: list[bool] = []

    def _probe(*_args, **_kwargs) -> bool:
        probes.append(True)
        return probe

    monkeypatch.setattr(api_server, "_assistant_gateway_probe", lambda: gateway)
    monkeypatch.setattr(api_server, "_assistant_runtime_run_probe", _probe)
    return gateway, probes


def _wire_probe_with_args(monkeypatch, *, running=True, probe=True):
    gateway = _Gateway(running)
    calls: list[tuple[tuple, dict]] = []

    def _probe(*args, **kwargs):
        calls.append((args, kwargs))
        return probe

    monkeypatch.setattr(api_server, "_assistant_gateway_probe", lambda: gateway)
    monkeypatch.setattr(api_server, "_assistant_runtime_run_probe", _probe)
    return gateway, calls


def _reset_convergence_throttle(monkeypatch) -> None:
    monkeypatch.setattr(api_server, "_ASSISTANT_CONVERGENCE_NEXT_REQUEST_AT", 0.0)


def test_a_stale_non_accepted_acceptance_converges_to_active(
    tmp_path: Path, monkeypatch
):
    _prepare(tmp_path, monkeypatch, _evidence())
    gateway, probes = _wire(monkeypatch, running=True, probe=True)

    assert api_server._converge_assistant_acceptance() is True

    evidence = _state(tmp_path)["assistant_acceptance"]
    assert evidence == {
        "text": "passed",
        "vision": "passed",
        "runtime": "accepted",
        "revision": _REVISION,
    }
    assert gateway.calls == 1
    assert probes == [True]


def test_a_failed_convergence_probe_leaves_the_evidence_untouched(
    tmp_path: Path, monkeypatch
):
    _prepare(tmp_path, monkeypatch, _evidence())
    before = _state(tmp_path)
    _wire(monkeypatch, running=True, probe=False)

    assert api_server._converge_assistant_acceptance() is False
    assert _state(tmp_path) == before


def test_an_already_accepted_revision_is_never_reprobed(tmp_path: Path, monkeypatch):
    _prepare(tmp_path, monkeypatch, _evidence("accepted"))
    _gateway, probes = _wire(monkeypatch, running=True, probe=True)

    assert api_server._converge_assistant_acceptance() is False
    assert probes == []


def test_evidence_for_another_revision_never_converges(tmp_path: Path, monkeypatch):
    _prepare(tmp_path, monkeypatch, _evidence(revision=_REVISION - 1))
    _gateway, probes = _wire(monkeypatch, running=True, probe=True)

    assert api_server._converge_assistant_acceptance() is False
    assert probes == []


def test_no_recorded_acceptance_never_converges(tmp_path: Path, monkeypatch):
    _prepare(tmp_path, monkeypatch, None)
    _gateway, probes = _wire(monkeypatch, running=True, probe=True)

    assert api_server._converge_assistant_acceptance() is False
    assert probes == []


def test_a_down_gateway_never_runs_the_probe(tmp_path: Path, monkeypatch):
    _prepare(tmp_path, monkeypatch, _evidence())
    _gateway, probes = _wire(monkeypatch, running=False, probe=True)

    assert api_server._converge_assistant_acceptance(wait_seconds=0) is False
    assert probes == []


def test_convergence_waits_for_the_gateway_to_come_up(tmp_path: Path, monkeypatch):
    """The launcher starts the API and the gateway together; the gateway's state
    file lands ~15 s later. The bounded wait must cover that window (regression:
    the 23:02 restart checked once, too early, and silently never converged)."""
    _prepare(tmp_path, monkeypatch, _evidence())

    class _LateGateway:
        def __init__(self) -> None:
            self.calls = 0

        def is_running(self) -> bool:
            self.calls += 1
            return self.calls >= 3

    class _FakeClock:
        def __init__(self) -> None:
            self.now = 0.0
            self.sleeps: list[float] = []

        def monotonic(self) -> float:
            return self.now

        def sleep(self, seconds: float) -> None:
            self.sleeps.append(seconds)
            self.now += seconds

    gateway = _LateGateway()
    probes: list[bool] = []
    clock = _FakeClock()
    monkeypatch.setattr(api_server, "_assistant_gateway_probe", lambda: gateway)
    monkeypatch.setattr(
        api_server,
        "_assistant_runtime_run_probe",
        lambda *_args, **_kwargs: probes.append(True) or True,
    )

    assert api_server._converge_assistant_acceptance(
        wait_seconds=90,
        poll_seconds=3,
        clock=clock.monotonic,
        sleep=clock.sleep,
    ) is True
    assert gateway.calls == 3
    assert probes == [True]
    assert _state(tmp_path)["assistant_acceptance"]["runtime"] == "accepted"


def test_missing_probe_evidence_for_the_current_revision_is_not_accepted(
    tmp_path: Path, monkeypatch
):
    """Only a saved three-proof acceptance can converge: text/vision must hold."""
    _prepare(
        tmp_path,
        monkeypatch,
        {"text": "failed", "vision": "passed", "runtime": "saved-not-active",
         "revision": _REVISION},
    )
    _gateway, probes = _wire(monkeypatch, running=True, probe=True)

    assert api_server._converge_assistant_acceptance() is False
    assert probes == []


def test_pending_status_read_schedules_a_convergence_probe(
    tmp_path: Path, monkeypatch
):
    """The panel polls /api/profile/assistant every 10 s while pending; a read
    that sees a live gateway with an unproven acceptance must request the
    background convergence so a cold-start assistant heals without a restart."""
    _prepare(tmp_path, monkeypatch, _evidence())
    _wire(monkeypatch, running=True, probe=True)
    scheduled: list[int] = []
    monkeypatch.setattr(
        api_server, "_schedule_assistant_convergence",
        lambda: scheduled.append(1),
    )
    _reset_convergence_throttle(monkeypatch)

    assert api_server._resolve_assistant_runtime_state(_REVISION) == "pending-reload"
    assert scheduled == [1]
    # The 10 s poll must not spawn a probe run on every read.
    assert api_server._resolve_assistant_runtime_state(_REVISION) == "pending-reload"
    assert scheduled == [1]


def test_pending_read_without_a_live_gateway_never_schedules(
    tmp_path: Path, monkeypatch
):
    _prepare(tmp_path, monkeypatch, _evidence())
    _wire(monkeypatch, running=False, probe=True)
    scheduled: list[int] = []
    monkeypatch.setattr(
        api_server, "_schedule_assistant_convergence",
        lambda: scheduled.append(1),
    )
    _reset_convergence_throttle(monkeypatch)

    assert api_server._resolve_assistant_runtime_state(_REVISION) == "saved-not-active"
    assert scheduled == []


def test_active_read_never_schedules(tmp_path: Path, monkeypatch):
    _prepare(tmp_path, monkeypatch, _evidence("accepted"))
    _wire(monkeypatch, running=True, probe=True)
    scheduled: list[int] = []
    monkeypatch.setattr(
        api_server, "_schedule_assistant_convergence",
        lambda: scheduled.append(1),
    )
    _reset_convergence_throttle(monkeypatch)

    assert api_server._resolve_assistant_runtime_state(_REVISION) == "active"
    assert scheduled == []


def test_convergence_probe_waits_for_a_cold_provider_turn(
    tmp_path: Path, monkeypatch
):
    """A cold Hermes turn took 57 s on the Windows VM; the save-time 20 s probe
    times out, so the background convergence must allow a longer bounded wait."""
    _prepare(tmp_path, monkeypatch, _evidence())
    _gateway, calls = _wire_probe_with_args(monkeypatch, running=True, probe=True)

    assert api_server._converge_assistant_acceptance() is True
    assert len(calls) == 1
    args, kwargs = calls[0]
    timeout = kwargs.get("timeout_seconds", args[0] if args else None)
    assert timeout is not None and timeout >= 60.0
