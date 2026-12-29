# -*- coding: utf-8 -*-
"""Official Linux installer (.run) release contract and hermetic install.

The .run built from linux-installer/ is the official Linux installer: the
release workflow provisions a prebuilt tree at a placeholder root, the builder
assembles stub + payload + footer, and the publish job uploads the versioned
asset as a release asset (the channel repo rejects files over 100 MB). Docs
point Linux users at that asset.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
REPO_ROOT = _WIKI.parents[3]

LINUX_INSTALLER_DIR = REPO_ROOT / "linux-installer"
BUILDER = REPO_ROOT / "scripts" / "build-linux-installer.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"
STUB = LINUX_INSTALLER_DIR / "installer-stub.sh"
OFFLINE = LINUX_INSTALLER_DIR / "install-offline.sh"

_BASH = shutil.which("bash")
_TAR = shutil.which("tar")
_IS_LINUX = sys.platform.startswith("linux")
_MACHINE = os.uname().machine if hasattr(os, "uname") else ""
_CELL = {"x86_64": "linux-x86_64", "amd64": "linux-x86_64",
         "aarch64": "linux-aarch64", "arm64": "linux-aarch64"}.get(_MACHINE)


def test_installer_sources_live_at_the_production_path():
    for path in (STUB, OFFLINE, BUILDER):
        assert path.is_file(), f"missing production installer source: {path}"
    for path in (STUB, OFFLINE, BUILDER):
        assert path.stat().st_mode & stat.S_IXUSR, f"not executable: {path}"


def test_builder_script_assembles_the_expected_payload_and_format():
    text = BUILDER.read_text(encoding="utf-8")
    assert "DMGSFX01" in text
    assert "template-meta.json" in text
    assert "install-offline.sh" in text
    assert "hermes/installs" in text
    assert "__pycache__" in text and "*.pyc" in text
    assert "python|python3|python3.*" in text
    # The payload must be staged on the matching architecture.
    assert "linux-x86_64" in text and "linux-aarch64" in text
    assert "template_key" in text and "template_root" in text


def test_stub_is_valid_posix_shell():
    if _BASH is None:
        pytest.skip("bash is not available")
    done = subprocess.run([_BASH, "-n", str(STUB)], capture_output=True)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    done = subprocess.run([_BASH, "-n", str(OFFLINE)], capture_output=True)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")


def test_offline_installer_mirrors_the_windows_relocation_contract():
    text = OFFLINE.read_text(encoding="utf-8")
    for needle in (
        "template-meta.json",
        "__editable__*finder.py",
        "direct_url.json",
        "pyvenv.cfg",
        ".project-root",
        "facts.json",
        "ensure_install_launchers",
        "DEMIURGOS_SEED_ONLY=1",
        "DEMIURGOS_HERMES_SKIP=1",
        "install-demiurgos.sh",
    ):
        assert needle in text, needle


def test_release_workflow_builds_and_publishes_the_linux_run_installer():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    jobs = data["jobs"]
    assert "linux-installer-run" in jobs
    job = jobs["linux-installer-run"]
    assert job["needs"] == ["package", "hermes-runtime"]
    step_text = yaml.safe_dump(job)
    assert "build-linux-installer.sh" in step_text
    assert "linux-installer" in step_text
    assert "linux-x86_64" in step_text and "linux-aarch64" in step_text
    cells = [entry["cell"] for entry in job["strategy"]["matrix"]["include"]]
    assert cells == ["linux-x86_64", "linux-aarch64"]

    publish = jobs["publish"]
    assert "linux-installer-run" in publish["needs"]
    publish_text = yaml.safe_dump(publish)
    assert "installer-linux" in publish_text
    # Versioned asset name per cell (the version is in the file name) + its
    # checksum and the stable per-cell alias for compatibility.
    assert "Demiurgos-Instalador-${core}-${cell}.run" in publish_text
    assert "${linux_alias}" in publish_text
    assert ".sha256" in publish_text


def test_publish_signs_each_run_and_uploads_its_minisig():
    """Each .run is minisign-signed and its .minisig ships as a release asset."""
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = data["jobs"]["publish"]["steps"]
    text = "\n".join(f"{step.get('name', '')}\n{step.get('run', '')}" for step in steps)
    assert 'sign_file "installer-linux/Demiurgos-Instalador-${core}-${cell}.run"' in text
    assert 'linux_sig="installer-linux/Demiurgos-Instalador-${core}-${cell}.run.minisig"' in text
    assert 'test -f "$linux_sig"' in text
    assert 'cp "$linux_sig" "installer-linux/${linux_alias}.minisig"' in text
    assert '"../${linux_sig}"' in text
    assert '"../installer-linux/${linux_alias}.minisig"' in text


def test_docs_offer_the_linux_run_installer():
    for name in ("README.md", "README.en.md", "docs/install/ONE_SCREEN_GUIDE.md"):
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        assert "-linux-x86_64.run" in text, name


def test_release_and_ci_pause_macos_packaging():
    release = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    cells = [entry["cell"] for entry in release["jobs"]["package"]["strategy"]["matrix"]["include"]]
    assert cells == ["linux-x86_64", "linux-aarch64", "windows-amd64"]
    # No matrix anywhere in CI asks for a macOS runner while support is paused.
    ci = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    ci_text = yaml.safe_dump(ci["jobs"])
    assert "macos-15" not in ci_text
    assert "macos-latest" not in ci_text


def test_docs_mark_macos_as_unsupported_for_now():
    readme_es = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    readme_en = (REPO_ROOT / "README.en.md").read_text(encoding="utf-8")
    guide = (REPO_ROOT / "docs" / "install" / "ONE_SCREEN_GUIDE.md").read_text(encoding="utf-8")
    matrix = (REPO_ROOT / "docs" / "install" / "SUPPORT_MATRIX.md").read_text(encoding="utf-8")
    assert "macOS (por ahora sin soporte)" in readme_es
    assert "macOS (unsupported for now)" in readme_en
    assert "macOS no está soportado por ahora" in guide
    assert "macOS" in matrix and "pausado" in matrix
    for text in (readme_es, readme_en, guide):
        assert "brew install git minisign" not in text
        assert "macOS 13 o superior, Apple Silicon" not in text
        assert "macOS 13 or newer, Apple Silicon" not in text


# ---------------------------------------------------------------------------
# Hermetic end-to-end: build a .run from a synthetic template and install it.
# ---------------------------------------------------------------------------


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _symlink(target: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, path)


def _build_template(root: Path) -> tuple[str, Path]:
    """Minimal template root with the exact layout the builder expects."""
    root.mkdir(parents=True, exist_ok=True)
    resolved = root.resolve()
    version = "9.9.9"
    app = resolved / "app" / version

    # Core installer stub: records env and args so the test can assert the
    # idempotent path was invoked twice (seed-only, then full fast path).
    _write(
        app / "scripts" / "install-demiurgos.sh",
        """#!/usr/bin/env bash
set -euo pipefail
log="${TEST_CORE_LOG:?TEST_CORE_LOG is required}"
printf 'CALL seed=%s home=%s version=%s url=%s skip=%s browser=%s args=%s\\n' \\
  "${DEMIURGOS_SEED_ONLY:-}" "${DEMIURGOS_HOME:-}" "${DEMIURGOS_VERSION:-}" \\
  "${DEMIURGOS_URL_BASE:-}" "${DEMIURGOS_HERMES_SKIP:-}" "${DEMIURGOS_NO_BROWSER:-}" \\
  "$*" >> "$log"
""",
    )
    (app / "scripts" / "install-demiurgos.sh").chmod(0o755)

    _write(
        app / ".venv" / "pyvenv.cfg",
        f"home = {resolved}/python/cpython-3.12/bin\nversion_info = 3.12.8\n",
    )
    _write(app / ".venv" / "bin" / "activate", f'export VIRTUAL_ENV="{app}/.venv"\n')
    _write(
        app / ".venv" / "bin" / "uvicorn",
        f"#!{app}/.venv/bin/python\nimport sys\n",
    )
    _symlink(str(resolved / "python" / "cpython-3.12" / "bin" / "python3"),
             app / ".venv" / "bin" / "python")
    _symlink("python", app / ".venv" / "bin" / "python3")
    py3 = resolved / "python" / "cpython-3.12" / "bin" / "python3"
    _write(py3, "#!/bin/sh\nexit 0\n")
    py3.chmod(0o755)

    agent = resolved / "hermes-agent"
    _write(agent / "hermes_cli" / "__init__.py", "")
    _write(
        agent / "hermes_cli" / "_launchers.py",
        """from pathlib import Path


def ensure_install_launchers(root, bindir):
    bindir = Path(bindir)
    bindir.mkdir(parents=True, exist_ok=True)
    launcher = bindir / "hermes"
    launcher.write_text("#!/bin/sh\\necho minted " + str(root) + "\\n", encoding="utf-8")
    launcher.chmod(0o755)
    return ["hermes", "hermes-acp"]
""",
    )
    _write(agent / ".hermes" / "bin" / "hermes", "old placeholder launcher\n")
    _write(agent / "uv.lock", "version = 1\n")
    _write(agent / "pyproject.toml", "[project]\nname = 'hermes-agent'\n")
    _write(agent / "pm" / "lock.json", "{}\n")

    tools = resolved / "hermes" / "tools"
    tools_py = tools / "python-9.9.9" / "bin" / "python3"
    _write(tools_py, f"#!/bin/sh\nexec {sys.executable} \"$@\"\n")
    tools_py.chmod(0o755)

    template_key = hashlib.sha256(str(agent).encode("utf-8")).hexdigest()[:16]
    inst = resolved / "hermes" / "installs" / template_key
    _write(
        inst / "facts.json",
        f'{{"environment": "{inst}/environments/env1/venv"}}\n',
    )
    _write(inst / "inputs" / ".project-root", f"{agent}\n")
    _write(inst / "declined-packages.json", '{"schema": 1, "declined": []}\n')
    _write(
        inst / "environments" / "env1" / "venv" / "pyvenv.cfg",
        f"home = {tools}/python-9.9.9/bin\n",
    )
    _write(inst / "environments" / "env1" / "workspace" / ".keep", "")
    site = inst / "environments" / "env1" / "venv" / "lib" / "python3.14" / "site-packages"
    _write(
        site / "__editable___hermes_finder.py",
        f"MAPPING = {{'x': '{inst}/environments/env1/workspace/x'}}\n",
    )
    _write(
        site / "hermes_agent-0.0.0.dist-info" / "direct_url.json",
        f'{{"url": "file://{inst}/environments/env1/workspace"}}\n',
    )
    _symlink(str(tools / "python-9.9.9" / "bin" / "python3"),
             inst / "environments" / "env1" / "venv" / "bin" / "python")
    _write(
        inst / "pm-runtime" / "generations" / "gen1" / "pyvenv.cfg",
        f"home = {tools}/python-9.9.9/bin\n",
    )

    _write(resolved / "hermes" / "config.yaml", f"extra: \"{agent}\"\nmodel: {{}}\n")
    _write(resolved / "channel.json", '{"schema_version": 1, "url_base": "file:///fixture"}\n')
    return version, resolved


def _assert_rewritten(path: Path, old: str, new: str) -> str:
    text = path.read_text(encoding="utf-8")
    assert old not in text, f"{path} still embeds the placeholder root"
    assert new in text, f"{path} was not relocated to the real root"
    return text


@pytest.mark.skipif(
    not (_IS_LINUX and _BASH and _TAR and _CELL),
    reason="POSIX Linux host with bash, tar and a supported architecture required",
)
def test_run_installer_builds_installs_and_relocates_hermetically(tmp_path: Path) -> None:
    template = tmp_path / "template"
    version, resolved_template = _build_template(template)
    old_key = hashlib.sha256(
        str(resolved_template / "hermes-agent").encode("utf-8")
    ).hexdigest()[:16]
    output = tmp_path / f"Demiurgos-Instalador-{version}-{_CELL}.run"

    build = subprocess.run(
        [
            _BASH,
            str(BUILDER),
            "--install-root",
            str(resolved_template),
            "--version",
            version,
            "--cell",
            _CELL,
            "--output",
            str(output),
            "--work-dir",
            str(tmp_path / "work"),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert build.returncode == 0, build.stdout + build.stderr
    assert "OUTPUT=" in build.stdout
    assert output.is_file() and output.stat().st_mode & stat.S_IXUSR
    assert output.read_bytes()[-8:] == b"DMGSFX01"

    target = tmp_path / "target"
    home = tmp_path / "home"
    home.mkdir()
    core_log = tmp_path / "core.log"
    env = {
        **os.environ,
        "HOME": str(home),
        "DEMIURGOS_HOME": str(target),
        "TEST_CORE_LOG": str(core_log),
        "DEMIURGOS_NO_BROWSER": "1",
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_DATA_HOME": str(tmp_path / "data"),
    }
    run = subprocess.run(
        [_BASH, str(output), "--data-root", str(tmp_path / "worlds")],
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
    )
    assert run.returncode == 0, run.stdout + run.stderr

    new_root = target.resolve()
    new_key = hashlib.sha256(
        str(new_root / "hermes-agent").encode("utf-8")
    ).hexdigest()[:16]
    assert new_key != old_key

    assert (new_root / "app" / version).is_dir()
    assert (new_root / "current").is_symlink()
    assert os.readlink(new_root / "current") == f"app/{version}"
    assert (new_root / "hermes-agent" / ".hermes" / "bin" / "hermes").is_file()
    assert str(new_root) in (
        new_root / "hermes-agent" / ".hermes" / "bin" / "hermes"
    ).read_text(encoding="utf-8")
    channel_text = (new_root / "channel.json").read_text(encoding="utf-8")
    assert "https://raw.githubusercontent.com/maar1223/demiurgos-releases/main" in channel_text
    assert "file:///fixture" not in channel_text

    active = new_root / "hermes" / "installs" / new_key
    assert active.is_dir()
    assert not (new_root / "hermes" / "installs" / old_key).exists()
    _assert_rewritten(active / "facts.json", str(resolved_template), str(new_root))
    assert (active / "inputs" / ".project-root").read_text(encoding="utf-8").strip() == str(
        new_root / "hermes-agent"
    )
    _assert_rewritten(
        active / "environments" / "env1" / "venv" / "pyvenv.cfg",
        str(resolved_template),
        str(new_root),
    )
    _assert_rewritten(
        active
        / "environments"
        / "env1"
        / "venv"
        / "lib"
        / "python3.14"
        / "site-packages"
        / "__editable___hermes_finder.py",
        str(resolved_template),
        str(new_root),
    )
    _assert_rewritten(
        active
        / "environments"
        / "env1"
        / "venv"
        / "lib"
        / "python3.14"
        / "site-packages"
        / "hermes_agent-0.0.0.dist-info"
        / "direct_url.json",
        str(resolved_template),
        str(new_root),
    )
    _assert_rewritten(
        active / "pm-runtime" / "generations" / "gen1" / "pyvenv.cfg",
        str(resolved_template),
        str(new_root),
    )
    _assert_rewritten(new_root / "hermes" / "config.yaml", str(resolved_template), str(new_root))

    # Symlinks into the placeholder were repointed; relative ones stay relative.
    venv = new_root / "current" / ".venv"
    assert os.readlink(venv / "bin" / "python") == str(
        new_root / "python" / "cpython-3.12" / "bin" / "python3"
    )
    assert os.readlink(venv / "bin" / "python3") == "python"
    assert str(new_root) in (venv / "bin" / "activate").read_text(encoding="utf-8")
    assert not (venv / "bin" / "uvicorn").exists(), "builder must drop console wrappers"
    assert os.readlink(active / "environments" / "env1" / "venv" / "bin" / "python") == str(
        new_root / "hermes" / "tools" / "python-9.9.9" / "bin" / "python3"
    )

    env_text = (new_root / "hermes" / ".env").read_text(encoding="utf-8")
    assert "API_SERVER_ENABLED=true" in env_text

    # Core installer idempotent path ran twice: seed-only, then the fast path.
    calls = core_log.read_text(encoding="utf-8").splitlines()
    assert len(calls) == 2, calls
    assert calls[0].startswith("CALL seed=1 ")
    assert calls[1].startswith("CALL seed= ")
    for line in calls:
        assert f"home={new_root}" in line
        assert f"version={version}" in line
        assert "skip=1" in line
        assert "browser=1" in line
        assert f"--data-root {tmp_path / 'worlds'}" in line

    # No staging leftovers inside the target.
    leftovers = [p.name for p in new_root.iterdir() if p.name.startswith((".installer-", ".offline-"))]
    assert leftovers == []


@pytest.mark.skipif(
    not (_IS_LINUX and _BASH and _CELL),
    reason="POSIX Linux host with bash required",
)
def test_stub_rejects_a_corrupt_installer(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.run"
    corrupt.write_bytes(b"#!/usr/bin/env bash\necho nope\n" + b"\x00" * 64 + b"XXXXXXXX")
    corrupt.chmod(0o755)
    done = subprocess.run(
        [_BASH, str(corrupt)],
        env={**os.environ, "HOME": str(tmp_path), "DEMIURGOS_HOME": str(tmp_path / "t")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode != 0
    assert "corrupt" in done.stderr.lower()
