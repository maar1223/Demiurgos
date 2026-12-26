#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the product-owned Hermes runtime source archive.

The Demiurgos fork is pinned by commit (``HERMES_PIN`` in the provisioners).
This script turns that pinned source into the pruned, product-patched archive
the installers download and verify against the signed channel ``SHA256SUMS``:

- prune development-only trees (tests, desktop/web apps, website, optional
  skills, UI/TUI, docs, CI, container/nix files, git metadata);
- apply the small product patches that keep the runtime lean while preserving
  the assistant behavior:
  * ``pm: Nodejs``/``Npm`` become optional packages, so the default tool
    closure no longer downloads Node.js/npm (only Hermes desktop/TUI, WhatsApp
    pairing, LSP and npx-based MCP servers use them; the Demiurgos graph MCP
    server is Python);
  * ``pm: Ffmpeg`` uses the BtbN ``gpl-shared`` builds for Windows/Linux and
    prunes the player (ffplay), docs, headers, linker import libraries and
    non-runtime files at stage time (ffmpeg + ffprobe are what STT/TTS/voice
    and media duration need; shared libraries stay beside the binaries);
  * ``setup-hermes.{sh,ps1}`` gain a Demiurgos runtime mode that installs the
    tools plus only the runtime extras (``web``, ``mcp``, ``telegram``,
    ``edge-tts``), skipping the multi-hundred-MB test environment and the
    developer profile/shell/skill steps;
- write the ``.demiurgos-pin`` marker the provisioners and boot checks verify;
- write a deterministic tar.gz (sorted entries, fixed mtime/uid/gid/mode).

Usage:
    scripts/build_hermes_runtime.py --output PATH [--source-dir DIR] [--pin SHA]

Without ``--source-dir`` the pinned fork archive is downloaded from GitHub
(codeload), so release CI can build it directly from the pin. Tests and local
runs can pass a checkout of the fork at the pin via ``--source-dir``.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FORK_URL = "https://github.com/maar1223/hermes-agent-demiurgos"
DEFAULT_PIN = "d046ff9905b8470c4a0cfd5e9da566986056b438"

ARCHIVE_PREFIX = "hermes-runtime-"
PIN_MARKER = ".demiurgos-pin"

PRUNED_DIRS = (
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
)
PRUNED_FILES = (
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.windows.yml",
    ".dockerignore",
)

# BtbN FFmpeg-Builds 9.0.1 archive shared across the supported BtbN targets.
FFMPEG_RELEASE_TAG = "autobuild-2026-08-31-13-27"
FFMPEG_SHARED_ASSETS = {
    "win32-x64": (
        "ffmpeg-n9.0.1-11-ge47273f4d9-win64-gpl-shared-9.0.zip",
        "00d78694632f17a1de325c639d0acf04a6b3ab8f20ce0a2e5bedd2d5e21e3adb",
    ),
    "win32-arm64": (
        "ffmpeg-n9.0.1-11-ge47273f4d9-winarm64-gpl-shared-9.0.zip",
        "4419887ac2c5585d909d532944843756f67e430d4f3822e9062bff1455498abc",
    ),
    "linux-x64": (
        "ffmpeg-n9.0.1-11-ge47273f4d9-linux64-gpl-shared-9.0.tar.xz",
        "30801e00d25f823c6da339378ea63c38e5265f237741909e1d6164b6b5bd3d33",
    ),
    "linux-arm64": (
        "ffmpeg-n9.0.1-11-ge47273f4d9-linuxarm64-gpl-shared-9.0.tar.xz",
        "d4689b273822c77b985d441618aa433da4b9bda370484c63b7ac963686dc7da6",
    ),
}

RUNTIME_EXTRAS = ("web", "mcp", "telegram", "edge-tts")


def archive_name(pin: str) -> str:
    return f"{ARCHIVE_PREFIX}{pin[:12]}.tar.gz"


def _validate_pin(pin: str) -> str:
    if len(pin) != 40 or any(c not in "0123456789abcdefABCDEF" for c in pin):
        raise SystemExit(f"invalid pin {pin!r}: expected 40 hexadecimal characters")
    return pin.lower()


def _safe_extract_tar(tar_path: Path, dest: Path) -> None:
    with tarfile.open(tar_path, "r:*") as tf:
        members = tf.getmembers()
        if not members:
            raise SystemExit(f"empty archive: {tar_path}")
        top = members[0].name.split("/", 1)[0]
        for member in members:
            name = member.name
            if name.startswith("/") or ".." in Path(name).parts:
                raise SystemExit(f"unsafe path in archive: {name}")
            parts = name.split("/", 1)
            if parts[0] != top:
                raise SystemExit(f"unexpected archive top directory: {name}")
            if len(parts) == 1:
                continue
            member.name = parts[1]
            tf.extract(member, dest)


def _download_source(fork_url: str, pin: str, dest: Path, tmp: Path) -> None:
    url = f"{fork_url.rstrip('/')}/archive/{pin}.tar.gz"
    archive = tmp / "source.tar.gz"
    print(f"downloading {url}", file=sys.stderr)
    req = urllib.request.Request(url, headers={"User-Agent": "demiurgos-runtime-builder"})
    with urllib.request.urlopen(req, timeout=300) as response, archive.open("wb") as out:
        shutil.copyfileobj(response, out)
    dest.mkdir(parents=True, exist_ok=True)
    _safe_extract_tar(archive, dest)


def _copy_source(source_dir: Path, dest: Path) -> None:
    def ignore(directory: str, names: list[str]) -> set[str]:
        if Path(directory) == source_dir:
            return {n for n in names if n in PRUNED_DIRS or n in PRUNED_FILES}
        return set()

    shutil.copytree(source_dir, dest, symlinks=True, ignore=ignore)


def _prune(tree: Path) -> None:
    for name in PRUNED_DIRS:
        target = tree / name
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()
    for name in PRUNED_FILES:
        target = tree / name
        if target.exists() or target.is_symlink():
            target.unlink()
    leftovers = [p.name for p in tree.iterdir() if p.name in PRUNED_DIRS or p.name in PRUNED_FILES]
    if leftovers:
        raise SystemExit(f"prune incomplete: {leftovers}")


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def _write(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _replace_once(path: Path, old: str, new: str, label: str) -> None:
    text = _read(path)
    newline = "\r\n" if "\r\n" in text else "\n"
    old_c = old.replace("\n", newline)
    new_c = new.replace("\n", newline)
    count = text.count(old_c)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one anchor in {path}, found {count}")
    _write(path, text.replace(old_c, new_c, 1))


def _patch_pm_packages(tree: Path) -> None:
    path = tree / "pm" / "packages.py"
    _replace_once(
        path,
        'class Nodejs(_BionicDebArm, BinaryPackage, DebPackage):\n'
        '    """nodejs.org tarballs for glibc/mac/win, unofficial-builds for musl;\n'
        '    the Termux main-repo nodejs .deb for bionic (same major line, termux-built)."""\n'
        '\n'
        '    name = "node"\n',
        'class Nodejs(_BionicDebArm, BinaryPackage, DebPackage):\n'
        '    """nodejs.org tarballs for glibc/mac/win, unofficial-builds for musl;\n'
        '    the Termux main-repo nodejs .deb for bionic (same major line, termux-built)."""\n'
        '\n'
        '    # Demiurgos: optional package (the assistant API server/Telegram path\n'
        '    # does not need Node.js; desktop/TUI, WhatsApp pairing and npx MCP\n'
        '    # servers install it explicitly on demand).\n'
        '    optional = True\n'
        '    name = "node"\n',
        "pm Nodejs optional",
    )
    _replace_once(
        path,
        'class Npm(BinaryPackage):\n'
        '    name = "npm"\n',
        'class Npm(BinaryPackage):\n'
        '    # Demiurgos: optional package alongside node (see Nodejs).\n'
        '    optional = True\n'
        '    name = "npm"\n',
        "pm Npm optional",
    )
    _replace_once(
        path,
        '    def main_rel(self, target: str) -> str:\n'
        '        return "bin/ffmpeg"\n',
        '    def stage(self, store: Store, staged: Path, version: str, target: str) -> None:\n'
        '        super().stage(store, staged, version, target)\n'
        '        # Demiurgos: ship only the runtime payload. ffmpeg + ffprobe cover\n'
        '        # STT/TTS/voice and media duration; ffplay is a CLI player the\n'
        '        # product never invokes, and docs/headers/dev libs are not runtime.\n'
        '        bin_dir = staged / "bin"\n'
        '        if bin_dir.is_dir():\n'
        '            for player in bin_dir.glob("ffplay*"):\n'
        '                if player.is_dir():\n'
        '                    shutil.rmtree(player, ignore_errors=True)\n'
        '                else:\n'
        '                    player.unlink(missing_ok=True)\n'
        '        for doomed in ("doc", "man", "include", "presets"):\n'
        '            shutil.rmtree(staged / doomed, ignore_errors=True)\n'
        '        if target.startswith("win32"):\n'
        '            shutil.rmtree(staged / "lib", ignore_errors=True)\n'
        '        else:\n'
        '            lib_dir = staged / "lib"\n'
        '            if lib_dir.is_dir():\n'
        '                shutil.rmtree(lib_dir / "pkgconfig", ignore_errors=True)\n'
        '                for extra in (*lib_dir.glob("*.a"), *lib_dir.glob("*.la")):\n'
        '                    extra.unlink(missing_ok=True)\n'
        '\n'
        '    def main_rel(self, target: str) -> str:\n'
        '        return "bin/ffmpeg"\n',
        "pm Ffmpeg stage prune",
    )


def _patch_pm_lock(tree: Path) -> None:
    path = tree / "pm" / "lock.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    ffmpeg = data.get("packages", {}).get("ffmpeg")
    if not isinstance(ffmpeg, dict) or not isinstance(ffmpeg.get("artifacts"), dict):
        raise SystemExit("pm/lock.json: missing packages.ffmpeg.artifacts")
    artifacts = ffmpeg["artifacts"]
    for target, (asset, sha256) in FFMPEG_SHARED_ASSETS.items():
        if target not in artifacts:
            raise SystemExit(f"pm/lock.json: missing ffmpeg artifact for {target}")
        artifacts[target] = {
            "sha256": sha256,
            "url": (
                "https://github.com/BtbN/FFmpeg-Builds/releases/download/"
                f"{FFMPEG_RELEASE_TAG}/{asset}"
            ),
        }
    path.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def _patch_setup_sh(tree: Path) -> None:
    path = tree / "setup-hermes.sh"
    _replace_once(
        path,
        'runtime_only=false\n'
        'test_environment="--test-environment"\n'
        'for option in "$@"; do\n'
        '    case "$option" in\n'
        '        --runtime-only) runtime_only=true ;;\n'
        '        --test-environment|--test-environment=*) test_environment="$option" ;;\n'
        '        *) printf \'Unknown setup option: %s\\n\' "$option" >&2; exit 2 ;;\n'
        '    esac\n'
        'done\n',
        'runtime_only=false\n'
        'demiurgos_runtime=false\n'
        'test_environment="--test-environment"\n'
        'for option in "$@"; do\n'
        '    case "$option" in\n'
        '        --runtime-only) runtime_only=true ;;\n'
        '        --demiurgos-runtime) demiurgos_runtime=true ;;\n'
        '        --test-environment|--test-environment=*) test_environment="$option" ;;\n'
        '        *) printf \'Unknown setup option: %s\\n\' "$option" >&2; exit 2 ;;\n'
        '    esac\n'
        'done\n',
        "setup-hermes.sh option parse",
    )
    extras_args = " ".join(f"--extra {extra}" for extra in RUNTIME_EXTRAS)
    _replace_once(
        path,
        'pm_args=("$test_environment")\n'
        '[ "$runtime_only" = true ] && pm_args+=(--trust-recorded)\n'
        'if ! "$boot_py" -m pm.cli install "${pm_args[@]}"; then\n'
        '    echo -e "${RED}✗${NC} pm install failed — see output above."\n'
        '    exit 1\n'
        'fi\n'
        'echo -e "${GREEN}✓${NC} Tools + dependencies installed (hash-verified via pm + uv.lock)"\n'
        '\n'
        'if [ "$runtime_only" = true ]; then\n'
        '    exit 0\n'
        'fi\n',
        'if [ "$demiurgos_runtime" = true ]; then\n'
        '    if ! "$boot_py" -m pm.cli install --tools-only; then\n'
        '        echo -e "${RED}✗${NC} pm tools install failed — see output above."\n'
        '        exit 1\n'
        '    fi\n'
        f'    if ! "$boot_py" -m pm.cli install {extras_args}; then\n'
        '        echo -e "${RED}✗${NC} pm dependency install failed — see output above."\n'
        '        exit 1\n'
        '    fi\n'
        '    echo -e "${GREEN}✓${NC} Demiurgos runtime installed (minimal extras, no test environment)"\n'
        '    exit 0\n'
        'fi\n'
        'pm_args=("$test_environment")\n'
        '[ "$runtime_only" = true ] && pm_args+=(--trust-recorded)\n'
        'if ! "$boot_py" -m pm.cli install "${pm_args[@]}"; then\n'
        '    echo -e "${RED}✗${NC} pm install failed — see output above."\n'
        '    exit 1\n'
        'fi\n'
        'echo -e "${GREEN}✓${NC} Tools + dependencies installed (hash-verified via pm + uv.lock)"\n'
        '\n'
        'if [ "$runtime_only" = true ]; then\n'
        '    exit 0\n'
        'fi\n',
        "setup-hermes.sh runtime mode",
    )


def _patch_setup_ps1(tree: Path) -> None:
    path = tree / "setup-hermes.ps1"
    _replace_once(
        path,
        "param([switch]$RuntimeOnly, [string]$TestExtras = '')\n",
        "param([switch]$RuntimeOnly, [switch]$DemiurgosRuntime, [string]$TestExtras = '')\n",
        "setup-hermes.ps1 param",
    )
    extras_args = " ".join(f"--extra {extra}" for extra in RUNTIME_EXTRAS)
    _replace_once(
        path,
        "    & $bootPy.Trim() -m pm.cli install $(if ($RuntimeOnly) { '--trust-recorded' }) \"--test-environment=$TestExtras\"\n"
        "    if ($LASTEXITCODE -ne 0) { throw 'pm install failed - see output above.' }\n",
        "    if ($DemiurgosRuntime) {\n"
        "        & $bootPy.Trim() -m pm.cli install --tools-only\n"
        "        if ($LASTEXITCODE -ne 0) { throw 'pm tools install failed - see output above.' }\n"
        f"        & $bootPy.Trim() -m pm.cli install {extras_args}\n"
        "        if ($LASTEXITCODE -ne 0) { throw 'pm dependency install failed - see output above.' }\n"
        "    } else {\n"
        "        & $bootPy.Trim() -m pm.cli install $(if ($RuntimeOnly) { '--trust-recorded' }) \"--test-environment=$TestExtras\"\n"
        "        if ($LASTEXITCODE -ne 0) { throw 'pm install failed - see output above.' }\n"
        "    }\n",
        "setup-hermes.ps1 runtime mode",
    )
    _replace_once(
        path,
        "if ($RuntimeOnly) { exit 0 }\n",
        "if ($RuntimeOnly -or $DemiurgosRuntime) { exit 0 }\n",
        "setup-hermes.ps1 early exit",
    )


def _verify_required_tree(tree: Path, pin: str) -> None:
    required = (
        "gateway/platforms/api_server.py",
        "setup-hermes.sh",
        "setup-hermes.ps1",
        "pm/lock.json",
        "pm/packages.py",
        "tools/transcription_tools.py",
        "tui_gateway",
        "locales",
        "plugins",
    )
    missing = [rel for rel in required if not (tree / rel).exists()]
    if missing:
        raise SystemExit(f"runtime tree missing required paths: {missing}")
    api_server = tree / "gateway" / "platforms" / "api_server.py"
    if "no_tools" not in api_server.read_text(encoding="utf-8"):
        raise SystemExit("runtime tree lost the Demiurgos no_tools patch")
    (tree / PIN_MARKER).write_text(pin + "\n", encoding="utf-8")


def _build_archive(tree: Path, output: Path) -> str:
    output.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()

    def _add_file(tf: tarfile.TarFile, path: Path, arcname: str) -> None:
        info = tarfile.TarInfo(arcname)
        data = path.read_bytes()
        info.size = len(data)
        info.mtime = 0
        info.uid = 0
        info.gid = 0
        info.uname = ""
        info.gname = ""
        info.mode = 0o755 if (path.stat().st_mode & stat.S_IXUSR) else 0o644
        tf.addfile(info, io.BytesIO(data))

    with output.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
            entries = sorted(tree.rglob("*"), key=lambda p: p.relative_to(tree).as_posix())
            for path in entries:
                rel = path.relative_to(tree).as_posix()
                if path.is_symlink():
                    info = tarfile.TarInfo(rel)
                    info.type = tarfile.SYMTYPE
                    info.linkname = os.readlink(path)
                    info.mtime = 0
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    info.mode = 0o777
                    tf.addfile(info)
                elif path.is_dir():
                    info = tarfile.TarInfo(rel)
                    info.type = tarfile.DIRTYPE
                    info.mtime = 0
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    info.mode = 0o755
                    tf.addfile(info)
                elif path.is_file():
                    _add_file(tf, path, rel)
    digest.update(output.read_bytes())
    return digest.hexdigest()


def build(
    output: Path,
    *,
    pin: str = DEFAULT_PIN,
    fork_url: str = DEFAULT_FORK_URL,
    source_dir: Path | None = None,
) -> str:
    pin = _validate_pin(pin)
    with tempfile.TemporaryDirectory(prefix="demiurgos-hermes-build-") as tmp_name:
        tmp = Path(tmp_name)
        tree = tmp / "tree"
        if source_dir is not None:
            source_dir = Path(source_dir).resolve()
            if not source_dir.is_dir():
                raise SystemExit(f"--source-dir is not a directory: {source_dir}")
            _copy_source(source_dir, tree)
        else:
            _download_source(fork_url, pin, tree, tmp)
        _prune(tree)
        _patch_pm_packages(tree)
        _patch_pm_lock(tree)
        _patch_setup_sh(tree)
        _patch_setup_ps1(tree)
        _verify_required_tree(tree, pin)
        sha256 = _build_archive(tree, output)
    return sha256


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, help="archive path to write (.tar.gz)")
    parser.add_argument("--source-dir", type=Path, help="fork checkout at the pin (skips download)")
    parser.add_argument("--pin", default=DEFAULT_PIN, help="pinned fork commit (40 hex)")
    parser.add_argument("--fork-url", default=DEFAULT_FORK_URL, help="fork repository URL")
    parser.add_argument("--name", action="store_true", help="print the canonical archive filename and exit")
    args = parser.parse_args(argv)
    if args.name:
        if not args.output:
            print(archive_name(_validate_pin(args.pin)))
            return 0
    if not args.output:
        parser.error("--output is required")
    sha256 = build(args.output, pin=args.pin, fork_url=args.fork_url, source_dir=args.source_dir)
    print(f"archive={args.output} sha256={sha256} pin={args.pin} name={archive_name(_validate_pin(args.pin))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
