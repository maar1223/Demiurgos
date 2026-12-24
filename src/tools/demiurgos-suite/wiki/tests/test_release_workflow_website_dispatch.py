# -*- coding: utf-8 -*-
"""The release workflow notifies the public website after publishing.

The website listens for a repository_dispatch of type
``release-published`` and refreshes the release snapshot immediately. The
notification runs in the ``pointer`` job only after the channel pointer is
verified; a dispatch failure is a warning (the website still polls every
10 minutes) and never invalidates an already published release.
"""

from __future__ import annotations

from pathlib import Path

import yaml

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
REPO_ROOT = _WIKI.parents[3]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"


def _load() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _pointer_steps(workflow: dict) -> list[dict]:
    return workflow["jobs"]["pointer"]["steps"]


def test_pointer_dispatches_release_published_to_website():
    workflow = _load()
    steps = _pointer_steps(workflow)
    names = [step.get("name", "") for step in steps]
    dispatch_index = next(
        (i for i, name in enumerate(names) if "Notify the public website" in name),
        None,
    )
    assert dispatch_index is not None, "missing website dispatch step"
    assert any("Assert the pointer gating" in name for name in names[:dispatch_index]), (
        "website dispatch must run after the pointer gating assertion"
    )
    step = steps[dispatch_index]
    run = step["run"]
    assert "event_type\":\"release-published" in run
    assert "repos/${site_repo}/dispatches" in run
    assert 'site_repo="maar12""23/demiurgos-web"' in run
    assert "WEBSITE_DISPATCH_TOKEN" in step.get("env", {})
    assert "GH_TOKEN" in run  # falls back to PUBLISH_TOKEN from the job env
    assert "[ \"$code\" = \"204\" ]" in run
    assert "WARNING: website dispatch failed" in run
    # A failed notification must not fail the published release job.
    assert "exit 0" in run
