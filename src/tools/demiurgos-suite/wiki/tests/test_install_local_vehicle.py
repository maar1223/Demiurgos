# -*- coding: utf-8 -*-
"""The local install vehicle stays a plan-first, fail-closed dev tool.

`scripts/install-local.sh` builds this checkout and installs it as a real
app/<version>, bypassing the release channel. These tests pin the parts that
must never drift: the SemVer build-metadata label (so the updater never nags),
the dry run writing nothing, and the fail-fast guards.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
REPO_ROOT = _WIKI.parents[3]
SCRIPT = REPO_ROOT / "scripts" / "install-local.sh"

VERSION_RE = re.compile(
    r"(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?\+local\.\d{8}\.\d{6}\.[0-9a-f]+(?:\.dirty)?)"
)

#: POSIX-bash dev tool: on Windows a bare ``bash`` resolves to the WSL stub,
#: so the runtime dry-run cases are covered on Linux/macOS only (same rule as
#: the launcher sourcing probes in test_launcher_portable.py). The text-only
#: retention assertion still runs everywhere.
_POSIX_BASH = pytest.mark.skipif(
    os.name == "nt",
    reason="POSIX-bash script: on Windows a bare `bash` is the WSL stub",
)


def _fake_install_root(tmp_path: Path) -> Path:
    install_root = tmp_path / "install"
    (install_root / "app").mkdir(parents=True)
    uv = install_root / "bin" / "uv"
    uv.parent.mkdir()
    uv.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    uv.chmod(0o755)
    (tmp_path / "home").mkdir()
    return install_root


def _run(
    install_root: Path,
    tmp_path: Path,
    *args: str,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "DEMIURGOS_HOME": str(install_root),
        "HOME": str(tmp_path / "home"),
        # The checkout may be owned by another account in CI/containers; the
        # child git only needs this repository declared safe, without mutating
        # the real user's global config.
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "safe.directory",
        "GIT_CONFIG_VALUE_0": str(REPO_ROOT),
    }
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
    )


@_POSIX_BASH
def test_dry_run_prints_the_plan_and_writes_nothing(tmp_path: Path) -> None:
    install_root = _fake_install_root(tmp_path)

    result = _run(install_root, tmp_path, "--dry-run")

    assert result.returncode == 0, result.stderr
    match = VERSION_RE.search(result.stdout)
    assert match, result.stdout
    version = match.group(1)
    assert str(install_root) in result.stdout
    assert str(install_root / "app" / version) in result.stdout
    # Nothing was written: no staging dir and no app version appeared.
    assert not (install_root / ".staging").exists()
    assert list((install_root / "app").iterdir()) == []


@_POSIX_BASH
def test_tagless_checkout_falls_back_to_zero_base(tmp_path: Path) -> None:
    """Shallow CI clones have no tags: `git describe` exits 128 while `set -e`
    is active. The vehicle must fall back to the honest 0.0.0 base instead of
    aborting silently with status 128."""
    install_root = _fake_install_root(tmp_path)
    real_git = shutil.which("git")
    assert real_git
    stub_dir = tmp_path / "git-stub"
    stub_dir.mkdir()
    stub = stub_dir / "git"
    stub.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *"tag --contains"*) exit 0 ;;\n'
        '  *"describe --tags"*) exit 128 ;;\n'
        "esac\n"
        f'exec "{Path(real_git).as_posix()}" "$@"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)

    result = _run(
        install_root,
        tmp_path,
        "--dry-run",
        env_extra={
            "PATH": f"{stub_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        },
    )

    assert result.returncode == 0, result.stderr
    assert VERSION_RE.search(result.stdout)
    assert "0.0.0+local." in result.stdout


@_POSIX_BASH
def test_merged_branch_uses_the_tag_that_contains_head(tmp_path: Path) -> None:
    """A branch tip already merged into a release must report the release
    that contains it (v0.19.0), not the older tag it was cut from (v0.17.0)."""
    install_root = _fake_install_root(tmp_path)
    real_git = shutil.which("git")
    assert real_git
    stub_dir = tmp_path / "git-stub"
    stub_dir.mkdir()
    stub = stub_dir / "git"
    stub.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *"tag --contains HEAD"*) printf "v0.19.0\\n"; exit 0 ;;\n'
        '  *"describe --tags --abbrev=0"*) printf "v0.17.0\\n"; exit 0 ;;\n'
        "esac\n"
        f'exec "{Path(real_git).as_posix()}" "$@"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)

    result = _run(
        install_root,
        tmp_path,
        "--dry-run",
        env_extra={
            "PATH": f"{stub_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        },
    )

    assert result.returncode == 0, result.stderr
    assert "0.19.0+local." in result.stdout
    assert "0.17.0+local." not in result.stdout


@_POSIX_BASH
def test_unmerged_branch_falls_back_to_reachable_tag(tmp_path: Path) -> None:
    """With no tag containing HEAD (work not merged yet), keep the previous
    rule: the latest tag reachable from HEAD."""
    install_root = _fake_install_root(tmp_path)
    real_git = shutil.which("git")
    assert real_git
    stub_dir = tmp_path / "git-stub"
    stub_dir.mkdir()
    stub = stub_dir / "git"
    stub.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *"tag --contains HEAD"*) exit 0 ;;\n'
        '  *"describe --tags --abbrev=0"*) printf "v0.17.0\\n"; exit 0 ;;\n'
        "esac\n"
        f'exec "{Path(real_git).as_posix()}" "$@"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)

    result = _run(
        install_root,
        tmp_path,
        "--dry-run",
        env_extra={
            "PATH": f"{stub_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        },
    )

    assert result.returncode == 0, result.stderr
    assert "0.17.0+local." in result.stdout


@_POSIX_BASH
def test_unknown_argument_fails_with_usage(tmp_path: Path) -> None:
    install_root = _fake_install_root(tmp_path)

    result = _run(install_root, tmp_path, "--nope")

    assert result.returncode == 2
    assert "unknown argument" in result.stderr


@_POSIX_BASH
def test_missing_install_layout_fails_closed(tmp_path: Path) -> None:
    install_root = tmp_path / "install"
    install_root.mkdir()
    (tmp_path / "home").mkdir()

    result = _run(install_root, tmp_path, "--dry-run")

    assert result.returncode == 1
    assert "install Demiurgos normally once" in result.stderr


@_POSIX_BASH
def test_version_override_must_stay_semver_build_metadata(tmp_path: Path) -> None:
    install_root = _fake_install_root(tmp_path)

    result = _run(install_root, tmp_path, "--dry-run", "--version", "9.9.9")

    assert result.returncode == 1
    assert "not <X.Y.Z[-pre]>+local.<YYYYMMDD>.<HHMMSS>.<sha>" in result.stderr


@_POSIX_BASH
def test_dry_run_reports_the_prune_plan_and_removes_nothing(tmp_path: Path) -> None:
    install_root = _fake_install_root(tmp_path)
    app = install_root / "app"
    names = [
        "0.9.0+local.20260101.010101.aaaaaaa",
        "0.9.0+local.20260102.010101.bbbbbbb",
        "0.9.0+local.20260103.010101.ccccccc",
        "0.9.0+local.20260104.010101.ddddddd",
    ]
    for index, name in enumerate(names):
        directory = app / name
        directory.mkdir()
        os.utime(directory, (1000 + index, 1000 + index))  # oldest first

    result = _run(install_root, tmp_path, "--dry-run", "--keep", "2")

    assert result.returncode == 0, result.stderr
    assert result.stdout.count("would remove") == 2
    assert "20260101.010101.aaaaaaa" in result.stdout
    assert "20260102.010101.bbbbbbb" in result.stdout
    # A dry run removes nothing.
    for name in names:
        assert (app / name).is_dir()


def test_default_local_build_retention_keeps_two() -> None:
    """The local vehicle follows the installer's current + previous policy."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert "KEEP=2" in text
    assert "default 2" in text


@_POSIX_BASH
def test_default_local_build_retention_prunes_to_two(tmp_path: Path) -> None:
    """Without --keep, the vehicle keeps current + previous (default 2)."""
    install_root = _fake_install_root(tmp_path)
    app = install_root / "app"
    names = [
        "0.9.0+local.20260101.010101.aaaaaaa",
        "0.9.0+local.20260102.010101.bbbbbbb",
        "0.9.0+local.20260103.010101.ccccccc",
        "0.9.0+local.20260104.010101.ddddddd",
    ]
    for index, name in enumerate(names):
        directory = app / name
        directory.mkdir()
        os.utime(directory, (1000 + index, 1000 + index))

    result = _run(install_root, tmp_path, "--dry-run")

    assert result.returncode == 0, result.stderr
    assert result.stdout.count("would remove") == 2
    assert names[0] in result.stdout
    assert names[1] in result.stdout
