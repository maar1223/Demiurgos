# -*- coding: utf-8 -*-
"""Product Hermes runtime archive builder (``scripts/build_hermes_runtime.py``).

The runtime archive is built from the pinned fork tree with the pruned layout
and the small product patches (optional node/npm, ffmpeg gpl-shared + stage
prune, setup-hermes Demiurgos runtime mode) and carries the ``.demiurgos-pin``
marker. These tests run the real builder against a compact fork-shaped fixture
(no network) and inspect the resulting archive bytes.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tarfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
REPO_ROOT = _WIKI.parents[3]

BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_hermes_runtime.py"
PIN = "a" * 40
ARCHIVE_NAME = f"hermes-runtime-{PIN[:12]}.tar.gz"

_PACKAGES_PY = '''"""pm package definitions (fixture)."""
import shutil


class Nodejs(_BionicDebArm, BinaryPackage, DebPackage):
    """nodejs.org tarballs for glibc/mac/win, unofficial-builds for musl;
    the Termux main-repo nodejs .deb for bionic (same major line, termux-built)."""

    name = "node"
    binary_rel = {"win32": "node.exe", "posix": "bin/node"}


class Npm(BinaryPackage):
    name = "npm"
    deps = ("node",)


class Ffmpeg(_BionicDebArm, BinaryPackage, DebPackage):
    """fixture ffmpeg"""

    name = "ffmpeg"
    optional = False

    def main_rel(self, target: str) -> str:
        return "bin/ffmpeg"
'''

_SETUP_SH = '''#!/usr/bin/env bash
set -e

runtime_only=false
test_environment="--test-environment"
for option in "$@"; do
    case "$option" in
        --runtime-only) runtime_only=true ;;
        --test-environment|--test-environment=*) test_environment="$option" ;;
        *) printf 'Unknown setup option: %s\\n' "$option" >&2; exit 2 ;;
    esac
done

"$uv" python install --no-bin --no-registry "$py_request"
boot_py="$("$uv" python find --managed-python "$py_request")"
pm_args=("$test_environment")
[ "$runtime_only" = true ] && pm_args+=(--trust-recorded)
if ! "$boot_py" -m pm.cli install "${pm_args[@]}"; then
    echo -e "${RED}✗${NC} pm install failed — see output above."
    exit 1
fi
echo -e "${GREEN}✓${NC} Tools + dependencies installed (hash-verified via pm + uv.lock)"

if [ "$runtime_only" = true ]; then
    exit 0
fi

echo "later profile steps"
'''

_SETUP_PS1 = '''param([switch]$RuntimeOnly, [string]$TestExtras = '')
$ErrorActionPreference = 'Stop'
Push-Location $repo
try {
    & $uv python install --no-bin --no-registry $pyRequest
    if ($LASTEXITCODE -ne 0) { throw 'bootstrap Python installation failed' }
    & $bootPy.Trim() -m pm.cli install $(if ($RuntimeOnly) { '--trust-recorded' }) "--test-environment=$TestExtras"
    if ($LASTEXITCODE -ne 0) { throw 'pm install failed - see output above.' }
} finally {
    Pop-Location
}
Write-Host 'Tools + dependencies installed (hash-verified via pm + uv.lock)' -ForegroundColor Green

if ($RuntimeOnly) { exit 0 }

Write-Host 'later profile steps'
'''


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _fixture_source(tmp_path: Path) -> Path:
    source = tmp_path / "fork"
    _write(source / "gateway" / "platforms" / "api_server.py", "no_tools = True\n")
    _write(source / "setup-hermes.sh", _SETUP_SH)
    _write(source / "setup-hermes.ps1", _SETUP_PS1)
    _write(source / "pm" / "packages.py", _PACKAGES_PY)
    lock = {
        "packages": {
            "ffmpeg": {
                "version": "9.0.1",
                "artifacts": {
                    "win32-x64": {"url": "https://example.test/static-win64.zip", "sha256": "1" * 64},
                    "win32-arm64": {"url": "https://example.test/static-winarm64.zip", "sha256": "2" * 64},
                    "linux-x64": {"url": "https://example.test/static-linux64.tar.xz", "sha256": "3" * 64},
                    "linux-arm64": {"url": "https://example.test/static-linuxarm64.tar.xz", "sha256": "4" * 64},
                    "darwin-arm64": {"url": "https://example.test/mac.zip", "sha256": "5" * 64},
                },
            }
        }
    }
    _write(source / "pm" / "lock.json", json.dumps(lock, indent=2) + "\n")
    _write(source / "tools" / "transcription_tools.py", "# keep\n")
    for keep in ("tui_gateway", "locales", "plugins", "agent", "gateway", "hermes_cli", "tools"):
        _write(source / keep / "keep.txt", "keep\n")
    for dropped in (
        "tests",
        "tests-js",
        "apps",
        "website",
        "optional-skills",
        "optional-mcps",
        "ui-tui",
        "web",
        "contributors",
        "evals",
        "docs",
        "docker",
        "nix",
        ".github",
        ".git",
    ):
        _write(source / dropped / "drop.txt", "drop\n")
    _write(source / "Dockerfile", "FROM scratch\n")
    _write(source / "LICENSE", "MIT\n")
    return source


def _run_builder(source: Path, output: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(BUILD_SCRIPT),
            "--source-dir",
            str(source),
            "--pin",
            PIN,
            "--output",
            str(output),
            *extra,
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )


def _extract(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tf:
        tf.extractall(dest)


def test_builder_name_is_derived_from_the_pin():
    result = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--pin", PIN, "--name"],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ARCHIVE_NAME


def test_builder_prunes_patches_and_is_deterministic(tmp_path: Path):
    source = _fixture_source(tmp_path)
    out1 = tmp_path / "one.tar.gz"
    out2 = tmp_path / "two.tar.gz"
    first = _run_builder(source, out1)
    assert first.returncode == 0, first.stderr
    second = _run_builder(source, out2)
    assert second.returncode == 0, second.stderr
    assert hashlib.sha256(out1.read_bytes()).hexdigest() == hashlib.sha256(
        out2.read_bytes()
    ).hexdigest()
    assert ARCHIVE_NAME in first.stdout

    dest = tmp_path / "out"
    _extract(out1, dest)
    assert (dest / ".demiurgos-pin").read_text(encoding="utf-8").strip() == PIN
    for dropped in ("tests", "apps", "website", "optional-skills", "ui-tui", "web", ".git"):
        assert not (dest / dropped).exists(), dropped
    for kept in ("gateway", "pm", "tools", "tui_gateway", "locales", "plugins", "LICENSE"):
        assert (dest / kept).exists(), kept
    assert not (dest / "Dockerfile").exists()

    packages = (dest / "pm" / "packages.py").read_text(encoding="utf-8")
    assert packages.count("optional = True") == 2
    assert "ffplay" in packages
    assert "def stage(self, store: Store, staged: Path, version: str, target: str) -> None:" in packages

    lock = json.loads((dest / "pm" / "lock.json").read_text(encoding="utf-8"))
    artifacts = lock["packages"]["ffmpeg"]["artifacts"]
    for target in ("win32-x64", "win32-arm64", "linux-x64", "linux-arm64"):
        assert "gpl-shared" in artifacts[target]["url"], target
        assert artifacts[target]["sha256"] != ""
    assert artifacts["darwin-arm64"]["url"].endswith("/mac.zip")

    setup_sh = (dest / "setup-hermes.sh").read_text(encoding="utf-8")
    assert "--demiurgos-runtime" in setup_sh
    assert "pm.cli install --tools-only" in setup_sh
    assert "--extra web --extra mcp --extra telegram --extra edge-tts" in setup_sh
    assert '"$demiurgos_runtime" = true' in setup_sh
    setup_ps1 = (dest / "setup-hermes.ps1").read_text(encoding="utf-8")
    assert "[switch]$DemiurgosRuntime" in setup_ps1
    assert "pm.cli install --tools-only" in setup_ps1
    assert "--extra web --extra mcp --extra telegram --extra edge-tts" in setup_ps1
    assert "if ($RuntimeOnly -or $DemiurgosRuntime) { exit 0 }" in setup_ps1


def test_builder_rejects_missing_no_tools_patch(tmp_path: Path):
    source = _fixture_source(tmp_path)
    _write(source / "gateway" / "platforms" / "api_server.py", "no patch\n")
    result = _run_builder(source, tmp_path / "bad.tar.gz")
    assert result.returncode != 0
    assert "no_tools" in (result.stderr + result.stdout)


def test_builder_rejects_an_unexpected_fork_shape(tmp_path: Path):
    source = _fixture_source(tmp_path)
    packages = source / "pm" / "packages.py"
    packages.write_text(
        packages.read_text(encoding="utf-8").replace(
            'class Npm(BinaryPackage):\n    name = "npm"\n', "class Npm(BinaryPackage):\n"
        ),
        encoding="utf-8",
    )
    result = _run_builder(source, tmp_path / "bad.tar.gz")
    assert result.returncode != 0
    assert "expected exactly one anchor" in (result.stderr + result.stdout)
