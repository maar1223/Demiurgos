# -*- coding: utf-8 -*-
"""Unit tests for the one-shot parity checker (T4.3).

The runner is a dev tool (not part of the payload). These tests exercise the
control-based structural comparison and the CLI, with no network and no live
gateway: a field that already varies between two gateway runs is excluded, and
the verdict is emitted over the stable fields only.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
RUNNER = REPO_ROOT / "scripts" / "check_oneshot_parity.py"


def _load_runner():
    spec = importlib.util.spec_from_file_location("check_oneshot_parity", RUNNER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_oneshot_parity"] = module
    spec.loader.exec_module(module)
    return module


RUNNER_MODULE = _load_runner()


def _enrichment_raw(types: list[str], relationships: list[dict] | None = None) -> str:
    candidates = RUNNER_MODULE._candidates()
    return json.dumps({
        "classifications": [
            {
                "candidate_id": candidates[index].candidate_id,
                "type": kind,
                "confidence": 0.9,
                "evidence": "quote",
            }
            for index, kind in enumerate(types)
        ],
        "relationships": relationships or [],
    })


def _memory_raw(entries: list[dict]) -> str:
    return json.dumps({"memories": entries})


def _memory_entry(kind: str = "canon", topic: str = "Fundación de Vael", scope: str = "global") -> dict:
    return {
        "kind": kind,
        "topic": topic,
        "statement": "Vael fue fundada en 1187 AE.",
        "scope": scope,
    }


# ---------------------------------------------------------------------------
# Enrichment
# ---------------------------------------------------------------------------


def test_enrichment_stable_fields_match_passes():
    raw = _enrichment_raw(["lugar", "organizacion"])

    report = RUNNER_MODULE.compare_enrichment(raw, raw, raw)

    assert report["parity"] is True
    assert report["mismatches"] == []
    assert report["metric"]["classifications"] == [2, 2]


def test_enrichment_stable_field_mismatch_fails():
    control = _enrichment_raw(["lugar", "organizacion"])
    direct = _enrichment_raw(["lugar", "concepto"])

    report = RUNNER_MODULE.compare_enrichment(control, control, direct)

    assert report["parity"] is False
    assert "classifications" in report["mismatches"]


def test_enrichment_variable_field_is_excluded_from_the_verdict():
    # Two gateway runs disagree on relationships (the model varies them), so
    # the field is variable; classifications are stable and the direct path
    # matches them.
    control_a = _enrichment_raw(["lugar", "organizacion"])
    control_b = _enrichment_raw(["lugar", "organizacion"], relationships=[
        {"source_candidate_id": RUNNER_MODULE._candidates()[0].candidate_id,
         "target_name": "Casa Ordan", "relationship_type": "ubicado_en",
         "confidence": 0.8, "evidence": "x"},
    ])
    direct = _enrichment_raw(["lugar", "organizacion"], relationships=[
        {"source_candidate_id": RUNNER_MODULE._candidates()[0].candidate_id,
         "target_name": "Casa Ordan", "relationship_type": "ubicado_en",
         "confidence": 0.8, "evidence": "x"},
        {"source_candidate_id": RUNNER_MODULE._candidates()[1].candidate_id,
         "target_name": "Vael", "relationship_type": "ubicado_en",
         "confidence": 0.7, "evidence": "y"},
    ])

    report = RUNNER_MODULE.compare_enrichment(control_a, control_b, direct)

    assert "relationships" in report["variable_fields"]
    assert report["parity"] is True


def test_enrichment_stable_count_mismatch_fails():
    control = _enrichment_raw(["lugar", "organizacion"])
    direct = _enrichment_raw(["lugar"])

    report = RUNNER_MODULE.compare_enrichment(control, control, direct)

    assert report["parity"] is False
    assert report["metric"]["classifications"] == [2, 1]


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------


def test_memory_stable_fields_match_passes():
    raw = _memory_raw([_memory_entry(), _memory_entry(kind="preference", topic="Tono", scope="project")])

    report = RUNNER_MODULE.compare_memory(raw, raw, raw)

    assert report["parity"] is True
    assert report["metric"]["count"] == [2, 2]


def test_memory_topic_variance_is_excluded():
    # Topics are free-form: two gateway runs drift, so they cannot decide.
    control_a = _memory_raw([_memory_entry(topic="Fundación de Vael")])
    control_b = _memory_raw([_memory_entry(topic="Fecha de fundación de Vael")])
    direct = _memory_raw([_memory_entry(topic="Fundación de la ciudad")])

    report = RUNNER_MODULE.compare_memory(control_a, control_b, direct)

    assert "topics" in report["variable_fields"]
    assert report["parity"] is True


def test_memory_stable_mismatch_fails():
    control = _memory_raw([_memory_entry()])
    direct = _memory_raw([_memory_entry(kind="preference")])

    report = RUNNER_MODULE.compare_memory(control, control, direct)

    assert report["parity"] is False
    assert "kinds" in report["mismatches"]


def test_memory_count_mismatch_fails():
    control = _memory_raw([_memory_entry()])
    direct = _memory_raw([])

    report = RUNNER_MODULE.compare_memory(control, control, direct)

    assert report["parity"] is False
    assert report["metric"]["count"] == [1, 0]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_reports_pass_and_zero_exit(monkeypatch, capsys):
    monkeypatch.setattr(
        RUNNER_MODULE,
        "run_site_many",
        lambda site, count: [
            {"site": site, "parity": True, "metric": {"ok": [1, 1]}}
            for _ in range(count)
        ],
    )

    exit_code = RUNNER_MODULE.main(["--json"])

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert payload["ok"] is True
    assert len(payload["reports"]) == 2


def test_cli_reports_failure_and_nonzero_exit(monkeypatch, capsys):
    monkeypatch.setattr(
        RUNNER_MODULE,
        "run_site_many",
        lambda site, count: [
            {"site": site, "parity": site != "memory"} for _ in range(count)
        ],
    )

    exit_code = RUNNER_MODULE.main(["--site", "all"])

    out = capsys.readouterr().out
    assert exit_code == 1
    assert "FAIL" in out
    assert "overall: FAIL" in out


def test_candidate_marker_survives_the_variable_fields(monkeypatch, capsys):
    """R2-001: the [candidate] marker must not be clobbered by variable=. """
    monkeypatch.setattr(
        RUNNER_MODULE,
        "run_site_many",
        lambda site, count: [
            {
                "site": site,
                "migrated": False,
                "parity": True,
                "variable_fields": ["topics"],
                "mismatches": [],
            }
        ],
    )

    RUNNER_MODULE.main(["--site", "memory"])

    out = capsys.readouterr().out
    assert "[candidate]" in out
    assert "variable=topics" in out


def test_candidate_marker_survives_the_mismatches(monkeypatch, capsys):
    """R3-002: the marker must also survive a non-empty mismatches= suffix."""
    monkeypatch.setattr(
        RUNNER_MODULE,
        "run_site_many",
        lambda site, count: [
            {
                "site": site,
                "migrated": False,
                "parity": False,
                "variable_fields": [],
                "mismatches": ["kinds"],
            }
        ],
    )

    RUNNER_MODULE.main(["--site", "memory"])

    out = capsys.readouterr().out
    assert "[candidate]" in out
    assert "mismatches=kinds" in out
