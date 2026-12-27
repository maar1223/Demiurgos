# -*- coding: utf-8 -*-
"""The release package must place the Windows launcher at the contract path.

AUD-03: the release assembled the payload with ``start-demiurgos.ps1`` at the
stage root, while the backend, the boot rollback, the installer's closing hint
and ``INSTALL_LAYOUT.md`` all use ``<current>\\scripts\\start-demiurgos.ps1``.
The installer contract fixtures already modelled the *correct* layout, so every
test stayed green while a real Windows install would fail closed.

This guard reads the packaging workflow and enforces the single invariant that
makes the layout unambiguous: every root-form ``start-demiurgos.ps1`` mention
is a copy *source*, and both cells copy it to the contract path.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parents[4]
_RELEASE = _REPO_ROOT / ".github" / "workflows" / "release.yml"
_LAYOUT = _REPO_ROOT / "docs" / "architecture" / "INSTALL_LAYOUT.md"
_LAUNCHER = _REPO_ROOT / "start-demiurgos.ps1"
_DIAGNOSTICS = _REPO_ROOT / "scripts" / "collect-diagnostics.sh"
_GUIDE = _REPO_ROOT / "docs" / "install" / "ONE_SCREEN_GUIDE.md"

# A root-form mention: not preceded by a path separator (POSIX or Windows) or a
# dotted prefix, so `scripts/start-demiurgos.ps1` and
# `scripts\start-demiurgos.ps1` do not match.
_ROOT_FORM = re.compile(r"(?<![\w/.\-\\])start-demiurgos\.ps1")

# The only places a root-form mention is legitimate: the two copy sources.
_COPY_PREFIXES = (
    "cp ",
    "-LiteralPath '",
)


class TestReleasePayloadLayout:
    def test_every_action_pin_is_a_full_commit_sha(self) -> None:
        # A truncated or mistyped pin only fails at job setup time ("Unable to
        # resolve action"), after the release workflow has already started.
        uses = re.findall(r"uses:\s*(\S+)@([0-9a-f]+)", _RELEASE.read_text(encoding="utf-8"))
        assert uses
        bad = [(action, sha) for action, sha in uses if len(sha) != 40]
        assert not bad, bad

    def test_the_launcher_source_exists_in_the_repo(self) -> None:
        assert _LAUNCHER.is_file()

    def test_both_cells_copy_the_launcher_to_the_contract_path(self) -> None:
        text = _RELEASE.read_text(encoding="utf-8")

        # POSIX packaging block.
        assert 'cp start-demiurgos.ps1 "$stage/scripts/start-demiurgos.ps1"' in text
        # Windows packaging block.
        assert (
            "$launcherDest = Join-Path $stage 'scripts/start-demiurgos.ps1'" in text
        )

    def test_no_root_form_mention_outside_a_copy_source(self) -> None:
        text = _RELEASE.read_text(encoding="utf-8")

        for match in _ROOT_FORM.finditer(text):
            prefix = text[max(0, match.start() - 32) : match.start()]
            assert prefix.endswith(_COPY_PREFIXES), (
                "root-form start-demiurgos.ps1 outside a copy source "
                f"(it would ship at <current>/, not <current>/scripts/): {prefix!r}"
            )


class TestDiagnosticsInPayload:
    """AUD-05: the one-screen guide's "if something fails" command must exist in
    a clean install. The script is shipped as an explicit extra and declared in
    both payload audit allow-lists (POSIX + Windows packaging cells)."""

    def test_the_diagnostics_script_exists_and_is_executable(self) -> None:
        assert _DIAGNOSTICS.is_file()
        # The POSIX executable bit is the contract; Windows checkouts (and
        # anyone running the guide from Git Bash there) do not preserve it.
        if os.name != "nt":
            assert _DIAGNOSTICS.stat().st_mode & 0o111

    def test_both_packaging_cells_ship_it_and_allow_it(self) -> None:
        text = _RELEASE.read_text(encoding="utf-8")
        # One copy in each explicit-extras list and one entry in each
        # audit allow-list: four mentions total.
        assert text.count("scripts/collect-diagnostics.sh") >= 4

    def test_the_guide_command_matches_the_shipped_path(self) -> None:
        guide = _GUIDE.read_text(encoding="utf-8")
        assert "current/scripts/collect-diagnostics.sh" in guide

    def test_the_frozen_layout_document_agrees(self) -> None:
        layout = _LAYOUT.read_text(encoding="utf-8")

        assert r"<current>\scripts\start-demiurgos.ps1" in layout
