# -*- coding: utf-8 -*-
"""Official Windows installer (.exe) release contract.

The .exe built from windows-installer/ is the official Windows installer:
the release workflow provisions a prebuilt tree at the placeholder root,
scripts/build-windows-installer.ps1 assembles it, and the publish job
uploads the versioned and stable-named .exe as release assets (the channel
repo rejects files over 100 MB). Docs point Windows users at that asset.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
REPO_ROOT = _WIKI.parents[3]

WINDOWS_INSTALLER_DIR = REPO_ROOT / "windows-installer"
BUILDER = REPO_ROOT / "scripts" / "build-windows-installer.ps1"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"


def test_installer_sources_live_at_the_production_path():
    for name in ("DemiurgosSetup.cs", "install-offline.ps1", "app.manifest"):
        path = WINDOWS_INSTALLER_DIR / name
        assert path.is_file(), f"missing production installer source: {path}"
    icon = (
        REPO_ROOT
        / "docs"
        / "Logos-Demiurgos"
        / "dorado"
        / "03_ico_dorado"
        / "demiurgos.ico"
    )
    assert icon.is_file()


def test_builder_script_assembles_the_expected_payload_and_format():
    text = BUILDER.read_text(encoding="utf-8")
    assert "DMGSFX01" in text
    assert "template-meta.json" in text
    assert "install-offline.ps1" in text
    assert "hermes\\installs" in text
    assert "*.exe" in text and "python.exe" in text and "pythonw.exe" in text
    # The stub must be compiled with the manifest and the real icon.
    assert "/win32manifest:" in text and "/win32icon:" in text


def test_builder_stamps_the_executable_version_resource():
    text = BUILDER.read_text(encoding="utf-8")
    # Windows Properties must show the Demiurgos version and product instead of
    # the empty 0.0.0.0 defaults from an unstamped stub.
    for attribute in (
        "AssemblyFileVersion",
        "AssemblyInformationalVersion",
        "AssemblyProduct",
        "AssemblyTitle",
    ):
        assert f"[assembly: {attribute}(" in text
    # The version resource is compiled from the incoming -Version value.
    assert "$Version" in text and "AssemblyVersion" in text
    # The stub is compiled with the generated assembly info...
    assert "DemiurgosSetup.cs" in text and "$assemblyInfo" in text
    # ...and its OriginalFilename is the product installer name, not stub.exe.
    assert "Join-Path $stageRoot 'Demiurgos-Instalador.exe'" in text


def test_builder_stamps_prerelease_versions_with_their_numeric_core():
    """Beta tags (0.27.0-beta.1) must build the .exe.

    Windows' numeric version resource rejects a prerelease suffix; the builder
    stamps the numeric core into AssemblyVersion/AssemblyFileVersion and keeps
    the full tag version in AssemblyInformationalVersion (ProductVersion).
    """
    import re

    text = BUILDER.read_text(encoding="utf-8")
    pattern = r"^(\d+(?:\.\d+){0,3})(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?$"
    assert pattern in text
    assert "$versionMatch.Groups[1].Value" in text
    assert "if (-not $versionMatch.Success)" in text
    assert "[assembly: AssemblyInformationalVersion(\"$Version\")]" in text
    regex = re.compile(pattern)
    match = regex.match("0.27.0-beta.1")
    assert match is not None and match.group(1) == "0.27.0"
    match = regex.match("0.27.0")
    assert match is not None and match.group(1) == "0.27.0"
    assert regex.match("0.27.0-") is None
    assert regex.match("not-a-version") is None


def test_offline_installer_persists_the_public_channel_never_the_test_one():
    """The offline .exe must not inherit the build template's hermetic channel.

    The release build provisions C:\\DemiurgosTemplate from a file:// test
    channel; if that channel.json reached a user's install, every update check
    would fail with "No se pudo consultar el canal" (Linux already replaced it
    with the official public channel).
    """
    text = (WINDOWS_INSTALLER_DIR / "install-offline.ps1").read_text(encoding="utf-8")
    assert "https://raw.githubusercontent.com/maar1223/demiurgos-releases/main" in text
    assert "$officialChannel" in text
    assert "Join-Path $resolvedRoot 'channel.json'" in text
    assert "url_base" in text
    # Never copy a payload channel.json: it is a build artifact of the test channel.
    assert "Join-Path $payload 'channel.json'" not in text
    assert "Copy-Item -LiteralPath $channelSrc" not in text


def test_builder_does_not_ship_the_template_channel_json():
    text = BUILDER.read_text(encoding="utf-8")
    assert "Join-Path $resolvedRoot 'channel.json'" not in text
    assert "$payload 'channel.json'" not in text


def test_installer_rerun_repairs_channel_config_on_both_cores():
    """Same-version re-runs refresh channel.json from the invoked URL_BASE."""
    posix = (REPO_ROOT / "scripts" / "install-demiurgos.sh").read_text(encoding="utf-8")
    windows = (REPO_ROOT / "scripts" / "install-demiurgos.ps1").read_text(encoding="utf-8")
    assert 'write_channel_config\n    mkdir -p "$STAGING_ROOT"' in posix
    assert "Write-ChannelConfig\n        Invoke-HermesProvision" in windows


def test_windows_verifier_provisions_pinned_minisign_for_in_app_updates():
    """Offline .exe installs never require minisign, but the in-app updater
    runs the core installer which verifies the signed manifest. The verifier
    finds a bundled/tools minisign or downloads the pinned official build."""
    text = (REPO_ROOT / "scripts" / "lib" / "verify_checksum.ps1").read_text(
        encoding="utf-8"
    )
    assert "minisign-0.12-win64.zip" in text
    assert "37b600344e20c19314b2e82813db2bfdcc408b77b876f7727889dbd46d539479" in text
    assert "tools\\minisign\\minisign.exe" in text
    assert "Find-Minisign" in text and "Install-Minisign" in text
    assert "Get-Command minisign" in text


def test_posix_verifier_provisions_pinned_minisign_for_in_app_updates():
    """Linux .run parity: the POSIX verifier finds a tools/minisign copy or
    downloads the pinned official Linux build (x86_64 or aarch64)."""
    text = (REPO_ROOT / "scripts" / "lib" / "verify_checksum.sh").read_text(
        encoding="utf-8"
    )
    assert "minisign-0.12-linux.tar.gz" in text
    assert "9a599b48ba6eb7b1e80f12f36b94ceca7c00b7a5173c95c3efc88d9822957e73" in text
    assert "tools/minisign/minisign" in text
    assert "_find_minisign" in text and "_install_minisign" in text
    assert "aarch64" in text


def test_update_apply_captures_installer_stdout_into_the_log():
    text = (REPO_ROOT / "src" / "tools" / "demiurgos-suite" / "wiki" / "updater.py").read_text(
        encoding="utf-8"
    )
    assert "stdout=(\n                    stderr_target" in text


def test_builder_normalizes_tar_dot_slash_entries():
    setup = (WINDOWS_INSTALLER_DIR / "DemiurgosSetup.cs").read_text(encoding="utf-8")
    assert 'relative.StartsWith(".\\\\")' in setup


def test_release_workflow_builds_and_publishes_the_official_exe():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    jobs = data["jobs"]
    assert "hermes-runtime" in jobs
    exe_job = jobs["windows-installer-exe"]
    assert exe_job["needs"] == ["package", "hermes-runtime"]
    step_text = yaml.safe_dump(exe_job)
    assert "build-windows-installer.ps1" in step_text
    assert "DemiurgosTemplate" in step_text
    assert "windows-installer" in step_text

    publish = jobs["publish"]
    assert "windows-installer-exe" in publish["needs"]
    publish_text = yaml.safe_dump(publish)
    assert "Demiurgos-Instalador" in publish_text
    assert "installer_exe" in publish_text
    assert "Demiurgos-Instalador.exe.sha256" in publish_text


def test_publish_signs_the_exe_and_uploads_its_minisig():
    """The .exe is minisign-signed (Author key) and its .minisig ships as a
    release asset for both the versioned name and the stable alias."""
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = data["jobs"]["publish"]["steps"]
    text = "\n".join(f"{step.get('name', '')}\n{step.get('run', '')}" for step in steps)
    assert "Sign the installers with minisign" in text
    assert 'exe="installer/Demiurgos-Instalador-${core}.exe"' in text
    assert 'sign_file "$exe"' in text
    # fail-closed: a signature that does not verify aborts the publish.
    assert "installer signature self-check failed" in text
    # the .minisig ships for the versioned asset and the stable alias.
    assert 'installer_sig="installer/Demiurgos-Instalador-${core}.exe.minisig"' in text
    assert 'test -f "$installer_sig"' in text
    assert '"../${installer_sig}"' in text
    assert "Demiurgos-Instalador.exe.minisig" in text


def test_release_workflow_rejects_an_unstamped_installer_exe():
    # The version resource is an invariant of the published installer: a build
    # that loses it must fail the release job instead of shipping 0.0.0.0.
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    step_text = yaml.safe_dump(data["jobs"]["windows-installer-exe"])
    assert "VersionInfo" in step_text
    assert "ProductVersion" in step_text
    assert "ProductName" in step_text


def test_docs_point_windows_users_to_the_versioned_release_exe():
    for name in ("README.md", "README.en.md", "docs/install/ONE_SCREEN_GUIDE.md"):
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        # The default download carries the version in the file name so two
        # downloaded versions stay distinguishable at a glance; the stable alias
        # is compatibility only and is no longer the documented default.
        assert "Demiurgos-Instalador-<versi" in text, name
        assert "releases/latest/download/Demiurgos-Instalador.exe" not in text, name
        assert "install.ps1 | iex" not in text, name


def test_readme_publishes_the_signing_key_and_honest_bootstrap_note():
    """S2/S3: the pubkey is a second channel in the README, and the channel
    one-liner is documented as verify-before-trust, not an already-verified path."""
    pubkey = "RWQ3C9oZP5+p/ClFZOUCjPwsoPVsQyEblu82WCi0A9nEN5caSMR0K0iE"
    es = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    en = (REPO_ROOT / "README.en.md").read_text(encoding="utf-8")
    for text in (es, en):
        assert pubkey in text
        assert "minisign -Vm" in text
    # The channel one-liner is no longer presented as an already-verified path.
    assert "confías en HTTPS" in es
    assert "trust HTTPS" in en


def test_signing_pubkey_is_identical_across_all_trust_anchors():
    """Every published trust anchor carries the same public key, so a key
    rotation that updates one carrier but not the others fails this gate."""
    pubkey = "RWQ3C9oZP5+p/ClFZOUCjPwsoPVsQyEblu82WCi0A9nEN5caSMR0K0iE"
    anchors = (
        "install.sh",
        "install.ps1",
        "scripts/lib/verify_checksum.sh",
        "scripts/lib/verify_checksum.ps1",
        "README.md",
        "README.en.md",
    )
    for name in anchors:
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        assert pubkey in text, f"trust anchor {name} does not carry the signing public key"


def test_installer_signing_roundtrip_fail_closed_and_alias_rename(tmp_path):
    """The .minisig contract the publish job relies on: sign -> verify -> a
    tampered binary fails closed -> a byte-identical stable-alias copy still
    verifies (the workflow copies the versioned binary and its .minisig)."""
    if shutil.which("minisign") is None:
        pytest.skip("minisign is not installed")
    exe = tmp_path / "Demiurgos-Instalador-9.9.9.exe"
    exe.write_bytes(b"fake installer payload\n" * 256)
    key = tmp_path / "t.key"
    pub = tmp_path / "t.pub"
    subprocess.run(
        ["minisign", "-G", "-W", "-s", str(key), "-p", str(pub)],
        check=True, capture_output=True, timeout=30,
    )
    pubkey = pub.read_text(encoding="utf-8").strip().splitlines()[-1]
    subprocess.run(
        ["minisign", "-Sm", str(exe), "-s", str(key)],
        check=True, capture_output=True, timeout=30,
    )
    assert (tmp_path / "Demiurgos-Instalador-9.9.9.exe.minisig").is_file()
    ok = subprocess.run(
        ["minisign", "-Vm", str(exe), "-P", pubkey], capture_output=True, timeout=30,
    )
    assert ok.returncode == 0, ok.stderr
    # stable-alias copy: byte-identical file + .minisig under a new name
    alias = tmp_path / "Demiurgos-Instalador.exe"
    shutil.copy(exe, alias)
    shutil.copy(
        tmp_path / "Demiurgos-Instalador-9.9.9.exe.minisig",
        tmp_path / "Demiurgos-Instalador.exe.minisig",
    )
    ok_alias = subprocess.run(
        ["minisign", "-Vm", str(alias), "-P", pubkey], capture_output=True, timeout=30,
    )
    assert ok_alias.returncode == 0, ok_alias.stderr
    # tamper -> fail closed
    alias.write_bytes(alias.read_bytes() + b"TAMPERED")
    bad = subprocess.run(
        ["minisign", "-Vm", str(alias), "-P", pubkey], capture_output=True, timeout=30,
    )
    assert bad.returncode != 0


def test_publish_verifies_the_signing_key_matches_the_trust_anchors():
    """R4-2: the publish job refuses to sign when the secret public key does not
    match the published anchors (install.sh embed + README second channel)."""
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = data["jobs"]["publish"]["steps"]
    text = "\n".join(f"{s.get('name', '')}\n{s.get('run', '')}" for s in steps)
    assert "Verify the signing key matches the published trust anchors" in text
    assert "DEFAULT_MINISIGN_PUBKEY" in text
    assert "does not match a published trust anchor" in text
