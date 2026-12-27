# -*- coding: utf-8 -*-
"""Product-owned Hermes runtime provisioning (hermes-core-runtime T3/T4).

``scripts/provision-hermes.{sh,ps1}`` are the ONE provisioning owner invoked by
the app installers and the CLI stack. The contract:

- the runtime is the pinned public fork, fetched from the signed channel as a
  pruned, product-built archive (``hermes-runtime-<pin12>.tar.gz``), never as
  a git checkout; the download is verified against the channel SHA256SUMS
  before extraction (or an explicit hermetic SHA-256 seam), and the extracted
  tree's ``.demiurgos-pin`` marker and ``no_tools`` patch are checked;
- the tree, ``HERMES_HOME`` and the tool store live under the product root;
- a pre-existing Hermes/personal profile is reported and never modified;
- the patched setup runs in Demiurgos runtime mode with product paths and a
  scratch HOME, so the user's ``~/.local/bin`` and shell rc files are never
  written and the Hermes test environment is never built;
- the checkout's own launcher is the entry point; the pin is verified with
  expected-vs-found failures (S7); legacy git checkouts at the pin still pass;
- the uv download cache is removed after provisioning.

The helper probes are hermetic: a local tar.gz fixture stands in for the
channel archive and no network, home directory, or personal profile is touched.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
REPO_ROOT = _WIKI.parents[3]  # wiki/ -> demiurgos-suite/ -> tools/ -> src/ -> repo

PROVISION_SH = REPO_ROOT / "scripts" / "provision-hermes.sh"
PROVISION_PS1 = REPO_ROOT / "scripts" / "provision-hermes.ps1"
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_hermes_runtime.py"

PIN = "d046ff9905b8470c4a0cfd5e9da566986056b438"
CHANNEL_BASE = "https://raw.githubusercontent.com/maar1223/demiurgos-releases/main"

_BASH = pytest.mark.skipif(
    os.name == "nt" or shutil.which("bash") is None,
    reason="POSIX-bash probe: on Windows a bare `bash` is the WSL stub",
)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _run_probe(script: str, env: dict[str, str], *args: str):
    return subprocess.run(
        ["bash", "-c", script, "bash", str(PROVISION_SH), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


# ---------------------------------------------------------------------------
# Contract text (both platforms)
# ---------------------------------------------------------------------------


def test_provisioner_pins_the_public_fork_commit_and_pruned_archive():
    text = _text(PROVISION_SH)
    assert f'HERMES_PIN="${{DEMIURGOS_HERMES_PIN:-{PIN}}}"' in text
    assert CHANNEL_BASE in text
    assert 'hermes-runtime-${HERMES_PIN:0:12}.tar.gz' in text
    assert 'DEMIURGOS_HERMES_RUNTIME_URL' in text
    assert 'DEMIURGOS_SUMS_FILE' in text
    # No upstream-latest install at run time.
    assert "hermes-agent.nousresearch.com" not in text
    # No git clone/fetch requirement in the provisioner.
    assert "git fetch" not in text
    assert "git init" not in text


def test_provisioner_uses_product_owned_paths():
    text = _text(PROVISION_SH)
    assert 'INSTALL_ROOT="${DEMIURGOS_HOME:-$HOME/.demiurgos}"' in text
    assert 'HERMES_HOME="${DEMIURGOS_HERMES_HOME:-$INSTALL_ROOT/hermes}"' in text
    assert 'AGENT_ROOT="${DEMIURGOS_HERMES_AGENT_ROOT:-$INSTALL_ROOT/hermes-agent}"' in text
    assert 'RUNTIME_DIR="$HERMES_HOME/tools"' in text


def test_provisioner_never_writes_the_personal_profile():
    text = _text(PROVISION_SH)
    assert "$HOME/.hermes/config.yaml" not in text
    assert "$HOME/.hermes/profiles" not in text
    # Prior installs are reported, never modified.
    assert "left untouched" in text


def test_provisioner_runs_patched_setup_in_runtime_mode_with_scratch_home():
    text = _text(PROVISION_SH)
    assert 'HERMES_HOME="$HERMES_HOME"' in text
    assert 'HERMES_RUNTIME_DIR="$RUNTIME_DIR"' in text
    assert 'HERMES_AGENT_ROOT="$AGENT_ROOT"' in text
    assert 'bash "$setup" --demiurgos-runtime' in text
    # Scratch HOME keeps setup's user-level writes off the real profile.
    assert 'HOME="$scratch"' in text
    assert 'UV_CACHE_DIR="$scratch/uv-cache"' in text
    # The Hermes test environment is never requested.
    assert "--test-environment" not in text
    assert "clean_uv_cache" in text


def test_provisioner_has_the_hermetic_skip_seam():
    assert "DEMIURGOS_HERMES_SKIP" in _text(PROVISION_SH)
    assert "DEMIURGOS_HERMES_SKIP" in _text(PROVISION_PS1)


def test_windows_provisioner_mirrors_the_contract():
    text = _text(PROVISION_PS1)
    assert PIN in text
    assert CHANNEL_BASE in text
    assert "hermes-runtime-" in text
    assert "$pin.Substring(0, 12)" in text
    assert "DEMIURGOS_SUMS_FILE" in text
    assert ".hermes\\bin\\hermes.exe" in text
    assert "$env:HERMES_HOME = $hermesHome" in text
    assert "$env:HERMES_AGENT_ROOT = $agentRoot" in text
    assert "-DemiurgosRuntime" in text
    assert "Invoke-SeedDeclinedPackages" in text
    assert "Invoke-CleanUvCache" in text
    assert "--test-environment" not in text
    raw = PROVISION_PS1.read_bytes()
    raw.decode("ascii")  # PS 5.1 BOM-less UTF-8 contract


def test_release_artifact_carries_provisioners_builder_and_license():
    workflow = _text(REPO_ROOT / ".github" / "workflows" / "release.yml")
    for rel in (
        "scripts/provision-hermes.sh",
        "scripts/provision-hermes.ps1",
        "third-party/hermes/LICENSE",
    ):
        assert rel in workflow, f"{rel} must be shipped and verified in the channel"
    assert "scripts/build_hermes_runtime.py" in workflow
    assert BUILD_SCRIPT.is_file()
    assert (REPO_ROOT / "third-party" / "hermes" / "LICENSE").is_file()


# ---------------------------------------------------------------------------
# Hermetic runtime archive fixture
# ---------------------------------------------------------------------------


def _runtime_archive(
    tmp_path: Path,
    *,
    pin: str = PIN,
    marker_pin: str | None = None,
    no_tools: bool = True,
    setup_stub: bool = True,
) -> tuple[Path, str]:
    """Create a small stand-in for the pruned runtime archive and its sha256."""
    tree = tmp_path / "runtime-tree"
    (tree / "gateway" / "platforms").mkdir(parents=True)
    (tree / "gateway" / "platforms" / "api_server.py").write_text(
        "no_tools = True\n" if no_tools else "no patch here\n", encoding="utf-8"
    )
    (tree / "pm").mkdir(parents=True)
    (tree / "pm" / "lock.json").write_text("{}\n", encoding="utf-8")
    (tree / ".demiurgos-pin").write_text((marker_pin or pin) + "\n", encoding="utf-8")
    setup = tree / "setup-hermes.sh"
    if setup_stub:
        setup.write_text(
            "#!/usr/bin/env bash\n"
            "set -eu\n"
            '[ "${1:-}" = "--demiurgos-runtime" ] || exit 9\n'
            'mkdir -p "$HERMES_AGENT_ROOT/.hermes/bin" "$HERMES_HOME/cache/uv"\n'
            'printf \'#!/bin/sh\\nexit 0\\n\' > "$HERMES_AGENT_ROOT/.hermes/bin/hermes"\n'
            'chmod +x "$HERMES_AGENT_ROOT/.hermes/bin/hermes"\n'
            'printf \'cached\\n\' > "$HERMES_HOME/cache/uv/marker"\n',
            encoding="utf-8",
        )
    else:
        setup.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")

    archive = tmp_path / "runtime.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        for path in sorted(tree.rglob("*")):
            rel = path.relative_to(tree).as_posix()
            if path.is_dir():
                info = tarfile.TarInfo(rel)
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tf.addfile(info)
            else:
                data = path.read_bytes()
                info = tarfile.TarInfo(rel)
                info.size = len(data)
                info.mode = 0o755 if path == setup else 0o644
                tf.addfile(info, io.BytesIO(data))
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    return archive, sha


def _probe_env(
    tmp_path: Path,
    install: Path,
    archive: Path | None = None,
    sha: str | None = None,
    *,
    pin: str = PIN,
    sums: Path | None = None,
) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {
        "HOME": str(home),
        "DEMIURGOS_HOME": str(install),
        "DEMIURGOS_HERMES_PIN": pin,
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    if archive is not None:
        env["DEMIURGOS_HERMES_RUNTIME_URL"] = archive.resolve().as_uri()
    if sha is not None:
        env["DEMIURGOS_HERMES_RUNTIME_SHA256"] = sha
    if sums is not None:
        env["DEMIURGOS_SUMS_FILE"] = str(sums)
    return env


# ---------------------------------------------------------------------------
# Archive fetch, verification, extraction
# ---------------------------------------------------------------------------


@_BASH
def test_provision_runtime_tree_extracts_and_verifies_archive(tmp_path: Path):
    archive, sha = _runtime_archive(tmp_path)
    install = tmp_path / "install"
    env = _probe_env(tmp_path, install, archive, sha)
    result = _run_probe(
        'source "$1"; resolve_paths ""; provision_runtime_tree; '
        'printf "PIN=%s" "$(cat "$AGENT_ROOT/.demiurgos-pin")"',
        env,
    )
    assert result.returncode == 0, result.stderr
    agent = install / "hermes-agent"
    assert (agent / ".demiurgos-pin").read_text(encoding="utf-8").strip() == PIN
    assert (agent / "gateway" / "platforms" / "api_server.py").is_file()
    assert not (agent / ".git").exists()
    assert result.stdout == f"PIN={PIN}"
    # Staging is removed on success.
    assert not list(install.glob(".provision-hermes.*"))


@_BASH
def test_provision_runtime_tree_rejects_checksum_mismatch_and_keeps_old_tree(
    tmp_path: Path,
):
    archive, _sha = _runtime_archive(tmp_path)
    install = tmp_path / "install"
    old_agent = install / "hermes-agent"
    old_agent.mkdir(parents=True)
    (old_agent / "keep.txt").write_text("old\n", encoding="utf-8")
    env = _probe_env(tmp_path, install, archive, "0" * 64)
    result = _run_probe('source "$1"; resolve_paths ""; provision_runtime_tree', env)
    assert result.returncode != 0
    assert "checksum mismatch" in result.stderr
    assert (old_agent / "keep.txt").read_text(encoding="utf-8") == "old\n"


@_BASH
def test_provision_runtime_tree_rejects_marker_pin_mismatch(tmp_path: Path):
    archive, sha = _runtime_archive(tmp_path, marker_pin="f" * 40)
    install = tmp_path / "install"
    env = _probe_env(tmp_path, install, archive, sha)
    result = _run_probe('source "$1"; resolve_paths ""; provision_runtime_tree', env)
    assert result.returncode != 0
    assert "expected pin" in result.stderr
    assert not (install / "hermes-agent").exists()


@_BASH
def test_provision_runtime_tree_rejects_missing_no_tools_patch(tmp_path: Path):
    archive, sha = _runtime_archive(tmp_path, no_tools=False)
    install = tmp_path / "install"
    env = _probe_env(tmp_path, install, archive, sha)
    result = _run_probe('source "$1"; resolve_paths ""; provision_runtime_tree', env)
    assert result.returncode != 0
    assert "no_tools" in result.stderr
    assert not (install / "hermes-agent").exists()


@_BASH
def test_provision_runtime_tree_replaces_stale_tree_after_verification(tmp_path: Path):
    archive, sha = _runtime_archive(tmp_path)
    install = tmp_path / "install"
    old_agent = install / "hermes-agent"
    old_agent.mkdir(parents=True)
    (old_agent / "old.txt").write_text("old\n", encoding="utf-8")
    env = _probe_env(tmp_path, install, archive, sha)
    result = _run_probe('source "$1"; resolve_paths ""; provision_runtime_tree', env)
    assert result.returncode == 0, result.stderr
    assert not (install / "hermes-agent" / "old.txt").exists()
    assert (install / "hermes-agent" / ".demiurgos-pin").is_file()
    backups = list(install.glob("hermes-agent.previous-*"))
    assert len(backups) == 1
    assert (backups[0] / "old.txt").read_text(encoding="utf-8") == "old\n"


@pytest.mark.skipif(shutil.which("git") is None, reason="git fixture")
@_BASH
def test_provision_runtime_tree_migrates_a_legacy_git_tree(tmp_path: Path):
    install = tmp_path / "install"
    agent = install / "hermes-agent"
    agent.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(agent)], check=True)
    for key, value in (("user.email", "t@example.test"), ("user.name", "test")):
        subprocess.run(["git", "-C", str(agent), "config", key, value], check=True)
    (agent / "legacy.txt").write_text("legacy\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(agent), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(agent), "commit", "-qm", "pinned"], check=True)
    pin = subprocess.run(
        ["git", "-C", str(agent), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    archive, sha = _runtime_archive(tmp_path, pin=pin)
    env = _probe_env(tmp_path, install, archive, sha, pin=pin)
    result = _run_probe('source "$1"; resolve_paths ""; provision_runtime_tree', env)
    assert result.returncode == 0, result.stderr
    assert (agent / ".demiurgos-pin").read_text(encoding="utf-8").strip() == pin
    assert not (agent / ".git").exists()
    backups = list(install.glob("hermes-agent.previous-*"))
    assert len(backups) == 1
    assert (backups[0] / "legacy.txt").read_text(encoding="utf-8") == "legacy\n"


@_BASH
def test_expected_sha_reads_the_signed_manifest_and_fails_closed(tmp_path: Path):
    archive, sha = _runtime_archive(tmp_path)
    install = tmp_path / "install"
    env = _probe_env(tmp_path, install, archive, sha=None)
    missing = _run_probe(
        'source "$1"; resolve_paths ""; runtime_archive_expected_sha', env
    )
    assert missing.returncode != 0
    assert "no verified checksum manifest" in missing.stderr

    sums = tmp_path / "SHA256SUMS"
    sums.write_text(f"{sha}  hermes-runtime-{PIN[:12]}.tar.gz\n", encoding="utf-8")
    env = _probe_env(tmp_path, install, archive, sha=None, sums=sums)
    ok = _run_probe('source "$1"; resolve_paths ""; runtime_archive_expected_sha', env)
    assert ok.returncode == 0, ok.stderr
    assert ok.stdout.strip() == sha

    sums.write_text(f"{sha}  something-else.tar.gz\n", encoding="utf-8")
    absent = _run_probe('source "$1"; resolve_paths ""; runtime_archive_expected_sha', env)
    assert absent.returncode != 0
    assert "SHA256SUMS has no entry" in absent.stderr


# ---------------------------------------------------------------------------
# Runtime pin checks (marker + legacy git)
# ---------------------------------------------------------------------------


@_BASH
def test_check_runtime_reports_expected_vs_found(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    install = tmp_path / "install"
    agent = install / "hermes-agent"
    agent.mkdir(parents=True)
    (agent / ".demiurgos-pin").write_text("a" * 40 + "\n", encoding="utf-8")
    env = {
        "HOME": str(home),
        "DEMIURGOS_HOME": str(install),
        "DEMIURGOS_HERMES_PIN": PIN,
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    result = _run_probe('source "$1"; resolve_paths ""; check_runtime', env)
    assert result.returncode == 1
    assert PIN in result.stderr
    assert "expected pin" in result.stderr
    assert "found" in result.stderr
    assert "re-run the installer" in result.stderr


@_BASH
def test_check_runtime_reports_missing_runtime_and_launcher(tmp_path: Path):
    install = tmp_path / "install"
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "DEMIURGOS_HERMES_PIN": PIN,
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    missing = _run_probe('source "$1"; resolve_paths ""; check_runtime', env)
    assert missing.returncode == 1
    assert "found nothing" in missing.stderr

    agent = install / "hermes-agent"
    agent.mkdir(parents=True)
    (agent / ".demiurgos-pin").write_text(PIN + "\n", encoding="utf-8")
    no_launcher = _run_probe('source "$1"; resolve_paths ""; check_runtime', env)
    assert no_launcher.returncode == 1
    assert "expected the runtime launcher" in no_launcher.stderr


@_BASH
def test_check_runtime_accepts_a_valid_marker_and_launcher(tmp_path: Path):
    install = tmp_path / "install"
    agent = install / "hermes-agent"
    launcher = agent / ".hermes" / "bin" / "hermes"
    launcher.parent.mkdir(parents=True)
    (agent / ".demiurgos-pin").write_text(PIN + "\n", encoding="utf-8")
    launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    launcher.chmod(0o755)
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "DEMIURGOS_HERMES_PIN": PIN,
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    result = _run_probe('source "$1"; resolve_paths ""; check_runtime', env)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git fixture")
@_BASH
def test_check_runtime_accepts_a_legacy_git_checkout_at_pin(tmp_path: Path):
    install = tmp_path / "install"
    agent = install / "hermes-agent"
    agent.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(agent)], check=True)
    for key, value in (("user.email", "t@example.test"), ("user.name", "test")):
        subprocess.run(["git", "-C", str(agent), "config", key, value], check=True)
    (agent / "x").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(agent), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(agent), "commit", "-qm", "pinned"], check=True)
    pin = subprocess.run(
        ["git", "-C", str(agent), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    launcher = agent / ".hermes" / "bin" / "hermes"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    launcher.chmod(0o755)
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "DEMIURGOS_HERMES_PIN": pin,
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    result = _run_probe('source "$1"; resolve_paths ""; check_runtime', env)
    assert result.returncode == 0, result.stderr


@_BASH
def test_is_provisioned_requires_pin_and_launcher(tmp_path: Path):
    install = tmp_path / "install"
    agent = install / "hermes-agent"
    agent.mkdir(parents=True)
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "DEMIURGOS_HERMES_PIN": PIN,
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    probe = 'source "$1"; resolve_paths ""; is_provisioned && echo YES || echo NO'
    result = _run_probe(probe, env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "NO"

    (agent / ".demiurgos-pin").write_text(PIN + "\n", encoding="utf-8")
    result = _run_probe(probe, env)
    assert result.stdout.strip() == "NO"

    launcher = agent / ".hermes" / "bin" / "hermes"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    launcher.chmod(0o755)
    result = _run_probe(probe, env)
    assert result.stdout.strip() == "YES"

    (agent / ".demiurgos-pin").write_text("b" * 40 + "\n", encoding="utf-8")
    result = _run_probe(probe, env)
    assert result.stdout.strip() == "NO"


@_BASH
def test_provision_end_to_end_runs_runtime_mode_setup_and_cleans_cache(tmp_path: Path):
    archive, sha = _runtime_archive(tmp_path)
    install = tmp_path / "install"
    env = _probe_env(tmp_path, install, archive, sha)
    result = _run_probe(
        'source "$1"; resolve_paths ""; provision; printf "READY"', env
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.endswith("READY")
    agent = install / "hermes-agent"
    assert (agent / ".hermes" / "bin" / "hermes").is_file()
    profile = install / "hermes"
    assert (profile / "config.yaml").read_text(encoding="utf-8") == "model: {}\n"
    assert "API_SERVER_ENABLED=true" in (profile / ".env").read_text(encoding="utf-8")
    # The uv cache created by the setup stub was removed after provisioning.
    assert not (profile / "cache" / "uv").exists()
    # The decline record is written for the runtime tree path.
    key = hashlib.sha256(str(agent.resolve()).encode("utf-8")).hexdigest()[:16]
    declines = profile / "installs" / key / "declined-packages.json"
    assert json.loads(declines.read_text(encoding="utf-8"))["declined"] == [
        "chromium",
        "cua-driver",
    ]
    assert not list(install.glob(".provision-hermes.*"))


# ---------------------------------------------------------------------------
# Dedicated-profile seed (fresh-install assistant setup)
# ---------------------------------------------------------------------------


def test_provisioners_seed_the_dedicated_profile():
    sh_text = _text(PROVISION_SH)
    assert "seed_profile" in sh_text
    assert "model: {}" in sh_text
    assert "API_SERVER_ENABLED=true" in sh_text
    ps_text = _text(PROVISION_PS1)
    assert "Invoke-SeedProfile" in ps_text
    assert "model: {}" in ps_text
    assert "API_SERVER_ENABLED=true" in ps_text
    PROVISION_PS1.read_bytes().decode("ascii")


@_BASH
def test_seed_profile_creates_minimal_config_and_env(tmp_path: Path):
    install = tmp_path / "install"
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    result = _run_probe(
        'source "$1"; resolve_paths ""; seed_profile; printf "%s" "$HERMES_HOME"',
        env,
    )
    assert result.returncode == 0, result.stderr
    hermes = install / "hermes"
    assert result.stdout == str(hermes)
    assert (hermes / "config.yaml").read_text(encoding="utf-8") == "model: {}\n"
    assert "API_SERVER_ENABLED=true" in (hermes / ".env").read_text(encoding="utf-8")


@_BASH
def test_seed_profile_never_overwrites_existing_files(tmp_path: Path):
    install = tmp_path / "install"
    hermes = install / "hermes"
    hermes.mkdir(parents=True)
    (hermes / "config.yaml").write_text("model:\n  default: keep-me\n", encoding="utf-8")
    (hermes / ".env").write_text("KEEP=1\nAPI_SERVER_ENABLED=false\n", encoding="utf-8")
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    result = _run_probe(
        'source "$1"; resolve_paths ""; seed_profile; seed_profile; '
        'printf "%s|%s" "$(cksum "$HERMES_HOME/config.yaml")" "$(cksum "$HERMES_HOME/.env")"',
        env,
    )
    assert result.returncode == 0, result.stderr
    assert (hermes / "config.yaml").read_text(encoding="utf-8") == "model:\n  default: keep-me\n"
    assert (hermes / ".env").read_text(encoding="utf-8") == "KEEP=1\nAPI_SERVER_ENABLED=false\n"


@_BASH
def test_provision_seeds_the_profile_on_the_already_provisioned_fast_path(tmp_path: Path):
    install = tmp_path / "install"
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    result = _run_probe(
        'source "$1"; resolve_paths ""; is_provisioned() { return 0; }; '
        'provision >/dev/null 2>&1; printf "OK"',
        env,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "OK"
    assert (install / "hermes" / "config.yaml").is_file()
    assert "API_SERVER_ENABLED=true" in (install / "hermes" / ".env").read_text(encoding="utf-8")


@_BASH
def test_seed_profile_preserves_an_env_file_without_a_trailing_newline(tmp_path: Path):
    """An editor may save the last line without a newline; appending must not
    concatenate the new key onto it (S6: existing lines are preserved)."""
    install = tmp_path / "install"
    hermes = install / "hermes"
    hermes.mkdir(parents=True)
    (hermes / ".env").write_bytes(b"X=1")
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    result = _run_probe('source "$1"; resolve_paths ""; seed_profile', env)

    assert result.returncode == 0, result.stderr
    lines = (hermes / ".env").read_text(encoding="utf-8").splitlines()
    assert "X=1" in lines
    assert "API_SERVER_ENABLED=true" in lines


# ---------------------------------------------------------------------------
# Research-only assistant: decline browser automation and desktop control
# ---------------------------------------------------------------------------


def _install_key(agent_root: Path) -> str:
    canonical = str(agent_root.resolve())
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


@_BASH
def test_seed_declined_packages_writes_the_pm_record(tmp_path: Path):
    """The product profile declines chromium and cua-driver through PM's own
    per-installation record, so a bare `pm install`/update never re-adds them."""
    install = tmp_path / "install"
    agent = install / "hermes-agent"
    agent.mkdir(parents=True)
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }

    result = _run_probe('source "$1"; resolve_paths ""; seed_declined_packages', env)

    assert result.returncode == 0, result.stderr
    record = (
        install / "hermes" / "installs" / _install_key(agent) / "declined-packages.json"
    )
    assert json.loads(record.read_text(encoding="utf-8")) == {
        "schema": 1,
        "declined": ["chromium", "cua-driver"],
    }


@_BASH
def test_seed_declined_packages_respects_an_existing_record(tmp_path: Path):
    """A user who explicitly re-enabled a package keeps that choice: an existing
    record is never overwritten."""
    install = tmp_path / "install"
    agent = install / "hermes-agent"
    agent.mkdir(parents=True)
    record = (
        install / "hermes" / "installs" / _install_key(agent) / "declined-packages.json"
    )
    record.parent.mkdir(parents=True)
    record.write_text('{"schema": 1, "declined": []}\n', encoding="utf-8")
    env = {
        "HOME": str(tmp_path / "home"),
        "DEMIURGOS_HOME": str(install),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }

    result = _run_probe('source "$1"; resolve_paths ""; seed_declined_packages', env)

    assert result.returncode == 0, result.stderr
    assert json.loads(record.read_text(encoding="utf-8"))["declined"] == []


def test_core_installers_pass_the_verified_manifest_to_the_provisioner():
    sh = _text(REPO_ROOT / "scripts" / "install-demiurgos.sh")
    assert 'DEMIURGOS_URL_BASE="$URL_BASE" DEMIURGOS_SUMS_FILE="$SUMS_FILE"' in sh
    ps = _text(REPO_ROOT / "scripts" / "install-demiurgos.ps1")
    assert "$env:DEMIURGOS_URL_BASE = $urlBase" in ps
    assert "$env:DEMIURGOS_SUMS_FILE = $script:sumsFile" in ps


def test_windows_core_installer_cleans_staging_work_dirs_on_success():
    text = _text(REPO_ROOT / "scripts" / "install-demiurgos.ps1")
    main = text[text.index("# --- main"):]
    assert main.count("Remove-WorkDirs") >= 3
    assert "Remove-Item -LiteralPath $stagingRoot" in text


def test_start_scripts_accept_the_pruned_runtime_marker():
    ps_gateway = _text(REPO_ROOT / "start-gateway.ps1")
    ps_launcher = _text(REPO_ROOT / "start-demiurgos.ps1")
    sh_launcher = _text(REPO_ROOT / "scripts" / "start-demiurgos.sh")
    assert 'Join-Path $productAgentRoot ".demiurgos-pin"' in ps_gateway
    assert 'Join-Path $productAgentRoot ".demiurgos-pin"' in ps_launcher
    assert '"$PRODUCT_HERMES_AGENT_ROOT/.demiurgos-pin"' in sh_launcher


def test_installers_disable_browser_and_computer_use_toolsets():
    """Every installer that wires the dedicated profile also disables the
    toolsets whose binaries the product no longer provisions, and applies the
    platform allowlist so the assistant keeps only its product tools."""
    for rel in ("scripts/install-demiurgos.sh", "scripts/install-demiurgos.ps1", "install.sh"):
        text = _text(REPO_ROOT / rel)
        assert "merge_disabled_toolsets" in text, rel
        assert "merge_platform_tool_allowlist" in text, rel


# ---------------------------------------------------------------------------
# T3.3: install/boot failures name expected-vs-found and a remedy
# ---------------------------------------------------------------------------


def test_provisioner_failures_name_expected_found_and_remedy():
    sh = _text(PROVISION_SH)
    assert "fix the pin and the channel archive" in sh
    assert "expected the Demiurgos no_tools patch" in sh
    assert "expected sha256sum or shasum" in sh
    assert "SHA256SUMS has no entry" in sh
    assert "unsupported runtime archive URL scheme" in sh
    ps = _text(PROVISION_PS1)
    assert "fix the pin and the channel archive" in ps
    assert "expected the Demiurgos no_tools patch" in ps
    assert "SHA256SUMS has no entry" in ps


def test_installer_and_boot_gates_name_expected_found_and_remedy():
    sh = _text(REPO_ROOT / "scripts" / "install-demiurgos.sh")
    assert "expected x86_64 or aarch64" in sh
    assert "expected an atomic rename inside" in sh
    assert "expected a JSON data-root record" in sh
    ps = _text(REPO_ROOT / "scripts" / "install-demiurgos.ps1")
    assert "expected a junction created by this installer" in ps
    assert "expected a JSON data-root record" in ps
    launcher = _text(REPO_ROOT / "scripts" / "start-demiurgos.sh")
    assert "re-run the Demiurgos installer to repair it" in launcher
