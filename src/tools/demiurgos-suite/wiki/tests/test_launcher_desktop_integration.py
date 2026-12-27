# -*- coding: utf-8 -*-
"""Desktop integration contract: menu entry and Desktop icon, both automatic.

One contract since 2026-12-10 (owner decision):

- the **applications-menu** entry is standard installer behavior. The
  installer writes it on Linux from the shipped template, read as DATA — the
  installer never executes payload files (``test_installer_never_executes_
  payload_files``), so it may not call ``start-demiurgos.sh install``.
- the visible **Desktop icon** is written too, by the installer and by
  ``start-demiurgos.sh install``, so a fresh device is enterable without a
  second command. ``--desktop`` is still accepted and is a no-op. A copied-down
  ``.desktop`` shows up as an "Untrusted application launcher" on
  GNOME/Nautilus until it is marked ``metadata::trusted``, so the icon writer
  sets that flag when ``gio`` is available.

Both locations follow the freedesktop contract: a localized desktop keeps its
folder in ``user-dirs.dirs`` (``~/Escritorio``, ``~/Documenti``, ...), so the
literal ``~/Desktop`` would miss the folder the user actually sees — the same
bug ``documents_dir`` already avoids for author content.

Every behavioural test is hermetic: HOME, XDG_CONFIG_HOME and XDG_DATA_HOME
point into ``tmp_path``, so no real menu entry, desktop icon or user config is
read or written.
"""

from __future__ import annotations

import os
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
REPO_ROOT = _WIKI.parents[3]  # wiki/ -> demiurgos-suite/ -> tools/ -> src/ -> repo

PORTABLE_LAUNCHER = REPO_ROOT / "scripts" / "start-demiurgos.sh"
INSTALLER = REPO_ROOT / "scripts" / "install-demiurgos.sh"
RELEASE_WF = REPO_ROOT / ".github" / "workflows" / "release.yml"
DESKTOP_TEMPLATE = REPO_ROOT / "desktop" / "Demiurgos.desktop"
ICON = (
    REPO_ROOT
    / "docs"
    / "Logos-Demiurgos"
    / "dorado"
    / "01_svg_dorado"
    / "letra-D-6tonos.svg"
)

MENU_NAME = "Demiurgos.desktop"

_POSIX_BASH = pytest.mark.skipif(
    os.name == "nt" or shutil.which("bash") is None,
    reason="POSIX-bash probe: on Windows a bare `bash` is the WSL stub",
)

# freedesktop (.desktop) integration is Linux-only: macOS ships a .app bundle
# and a Finder symlink instead (covered by the macOS-specific tests below).
_LINUX_BASH = pytest.mark.skipif(
    os.name == "nt" or sys.platform == "darwin" or shutil.which("bash") is None,
    reason="freedesktop desktop-entry probe (Linux)",
)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_shipped_desktop_entry_never_opens_a_terminal():
    """The user-facing launcher opens the browser; a terminal window is noise."""
    text = DESKTOP_TEMPLATE.read_text(encoding="utf-8")
    assert "Terminal=false" in text
    assert "Terminal=true" not in text


def _env(tmp_path: Path) -> dict[str, str]:
    """Hermetic HOME + XDG roots: every write lands under tmp_path."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    config = tmp_path / "config"
    config.mkdir(exist_ok=True)
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(config),
        "XDG_DATA_HOME": str(data),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }


def _write_user_dirs(tmp_path: Path, *lines: str) -> None:
    config = tmp_path / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "user-dirs.dirs").write_text(
        "".join(f"{line}\n" for line in lines), encoding="utf-8"
    )


def _probe(tmp_path: Path, script: str) -> subprocess.CompletedProcess[str]:
    """Source the real launcher and run `script` inside it (no side effects)."""
    return subprocess.run(
        ["bash", "-c", script, "bash", str(PORTABLE_LAUNCHER)],
        env=_env(tmp_path),
        capture_output=True,
        text=True,
        timeout=30,
        cwd=str(tmp_path),
    )


def _run_cli(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Execute the real launcher (main runs, unlike the sourcing probe)."""
    return subprocess.run(
        ["bash", str(PORTABLE_LAUNCHER), *args],
        env=_env(tmp_path),
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
    )


# ---------------------------------------------------------------------------
# freedesktop resolution for the Desktop folder
# ---------------------------------------------------------------------------


@_POSIX_BASH
def test_desktop_dir_follows_the_localized_xdg_folder(tmp_path):
    """A Spanish desktop names it ~/Escritorio; never a second, English one."""
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Escritorio"')
    result = _probe(tmp_path, 'source "$1" __probe__; desktop_dir')
    assert result.returncode == 0, result.stderr
    assert result.stdout.rstrip("\n") == str(tmp_path / "home" / "Escritorio")


@_POSIX_BASH
def test_desktop_dir_falls_back_to_english_when_xdg_is_silent(tmp_path):
    _write_user_dirs(tmp_path, 'XDG_DOCUMENTS_DIR="$HOME/Documentos"')
    result = _probe(tmp_path, 'source "$1" __probe__; desktop_dir')
    assert result.returncode == 0, result.stderr
    assert result.stdout.rstrip("\n") == str(tmp_path / "home" / "Desktop")


@_POSIX_BASH
def test_each_xdg_user_dir_reads_its_own_key(tmp_path):
    """Guard against wiring the shared resolver to the wrong key."""
    _write_user_dirs(
        tmp_path,
        'XDG_DOCUMENTS_DIR="$HOME/Documentos"',
        'XDG_DESKTOP_DIR="$HOME/Escritorio"',
    )
    result = _probe(
        tmp_path,
        'source "$1" __probe__; printf "%s|%s" "$(documents_dir)" "$(desktop_dir)"',
    )
    assert result.returncode == 0, result.stderr
    documents, desktop = result.stdout.split("|")
    assert documents == str(tmp_path / "home" / "Documentos")
    assert desktop == str(tmp_path / "home" / "Escritorio")


# ---------------------------------------------------------------------------
# `install` writes BOTH entries; `--desktop` is accepted and is a no-op
# ---------------------------------------------------------------------------


@_LINUX_BASH
def test_install_writes_both_entries(tmp_path):
    """A fresh device is enterable from the menu and from the Desktop."""
    (tmp_path / "home" / "Escritorio").mkdir(parents=True, exist_ok=True)
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Escritorio"')

    result = _run_cli(tmp_path, "install")
    assert result.returncode == 0, result.stderr

    menu = tmp_path / "data" / "applications" / MENU_NAME
    icon = tmp_path / "home" / "Escritorio" / MENU_NAME
    assert menu.is_file(), result.stdout + result.stderr
    assert stat.S_IMODE(menu.stat().st_mode) == 0o644
    assert icon.is_file(), result.stdout + result.stderr
    assert stat.S_IMODE(icon.stat().st_mode) == 0o755
    # The placeholder is substituted so the entry survives moves and upgrades.
    entry = menu.read_text(encoding="utf-8")
    assert "@PROJECT_ROOT@" not in entry
    exec_line = next(ln for ln in entry.splitlines() if ln.startswith("Exec="))
    # The dev checkout points at the stable wrapper, never at a versioned path.
    assert exec_line.endswith("/scripts/demiurgos start")
    assert "current/scripts" not in exec_line


@_LINUX_BASH
def test_install_removes_the_legacy_lowercase_desktop_entry(tmp_path):
    """2026-12-23: a pre-2026-12-10 install left a second lowercase icon."""
    desktop = tmp_path / "home" / "Escritorio"
    desktop.mkdir(parents=True, exist_ok=True)
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Escritorio"')
    legacy = desktop / "demiurgos.desktop"
    legacy.write_text(
        "[Desktop Entry]\nName=Demiurgos\n"
        "Exec=/home/x/.demiurgos/current/scripts/start-demiurgos-linux.sh start\n",
        encoding="utf-8",
    )
    unrelated = desktop / "otro.desktop"
    unrelated.write_text("[Desktop Entry]\nName=Otro\n", encoding="utf-8")

    result = _run_cli(tmp_path, "install")
    assert result.returncode == 0, result.stderr

    assert not legacy.exists()
    assert unrelated.is_file()
    assert (desktop / MENU_NAME).is_file()


def test_legacy_cleanup_runs_before_writing_the_new_entries():
    """On a case-insensitive FS the redirect would reuse the legacy lowercase
    file; the cleanup must run BEFORE the new entry is written or it deletes
    the fresh entry (independent verifier blocker, 2026-12-23)."""
    launcher = _text(PORTABLE_LAUNCHER)
    assert launcher.index('remove_legacy_desktop_entry "$menu_dir"') < launcher.index(
        '> "$menu_dir/Demiurgos.desktop"'
    )
    assert launcher.index('remove_legacy_desktop_entry "$icon_dir"') < launcher.index(
        '> "$icon_dir/Demiurgos.desktop"'
    )
    installer = _text(INSTALLER)
    assert installer.index('remove_legacy_desktop_entry "$menu_dir"') < installer.index(
        '> "$menu_dir/Demiurgos.desktop"'
    )
    assert installer.index('remove_legacy_desktop_entry "$desktop_dir"') < installer.index(
        '> "$target"'
    )


@_POSIX_BASH
def test_install_keeps_an_unrelated_lowercase_file(tmp_path):
    """Never delete a file that is not the legacy Demiurgos product entry."""
    desktop = tmp_path / "home" / "Escritorio"
    desktop.mkdir(parents=True, exist_ok=True)
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Escritorio"')
    unrelated = desktop / "demiurgos.desktop"
    unrelated.write_text("[Desktop Entry]\nName=Other\nExec=/bin/true\n", encoding="utf-8")

    result = _run_cli(tmp_path, "install")
    assert result.returncode == 0, result.stderr
    assert unrelated.is_file()
    assert (desktop / MENU_NAME).is_file()


@_LINUX_BASH
def test_installer_removes_the_legacy_lowercase_desktop_icon(tmp_path):
    root = tmp_path / "install"
    (root / "current" / "desktop").mkdir(parents=True)
    (root / "current" / "desktop" / MENU_NAME).write_text(
        "[Desktop Entry]\nExec=@LAUNCHER_ENTRY@ start\nIcon=@PROJECT_ROOT@/icon.svg\n",
        encoding="utf-8",
    )
    scripts = root / "current" / "scripts"
    scripts.mkdir(parents=True)
    wrapper = scripts / "demiurgos"
    wrapper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    wrapper.chmod(0o755)
    desktop = tmp_path / "home" / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    legacy = desktop / "demiurgos.desktop"
    legacy.write_text(
        "[Desktop Entry]\nName=Demiurgos\n"
        "Exec=/home/x/.demiurgos/current/scripts/start-demiurgos.sh start\n",
        encoding="utf-8",
    )

    harness = (
        'set -u\nwarn() { printf "WARN: %s\\n" "$*" >&2; }\n'
        + _installer_icon_harness()
    )
    env = _env(tmp_path)
    env["INSTALL_ROOT"] = str(root)
    env["OS"] = "Linux"
    result = subprocess.run(
        ["bash", "-c", harness],
        env=env, capture_output=True, text=True, timeout=30, cwd=str(tmp_path),
    )

    assert result.returncode == 0, result.stderr
    assert (desktop / MENU_NAME).is_file()
    assert not legacy.exists()


@_LINUX_BASH
def test_install_desktop_writes_the_icon_into_the_localized_folder(tmp_path):
    desktop = tmp_path / "home" / "Escritorio"
    desktop.mkdir(parents=True, exist_ok=True)
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Escritorio"')

    result = _run_cli(tmp_path, "install", "--desktop")
    assert result.returncode == 0, result.stderr

    menu = tmp_path / "data" / "applications" / MENU_NAME
    icon = desktop / MENU_NAME
    assert menu.is_file()
    assert icon.is_file(), result.stdout + result.stderr
    assert stat.S_IMODE(icon.stat().st_mode) == 0o755
    assert icon.read_text(encoding="utf-8") == menu.read_text(encoding="utf-8")
    # Never the literal ~/Desktop alongside the localized folder.
    assert not (tmp_path / "home" / "Desktop").exists()


@_LINUX_BASH
def test_install_desktop_skips_the_icon_without_failing_when_folder_is_missing(tmp_path):
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/NoExiste"')

    result = _run_cli(tmp_path, "install", "--desktop")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "data" / "applications" / MENU_NAME).is_file()
    assert "NoExiste" in result.stderr


@_LINUX_BASH
def test_install_desktop_skips_the_icon_when_the_folder_is_read_only(tmp_path):
    """An unwritable Desktop must not fail `install`: the menu entry is enough."""
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    desktop = tmp_path / "home" / "Escritorio"
    desktop.mkdir(parents=True, exist_ok=True)
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Escritorio"')
    desktop.chmod(0o555)
    try:
        result = _run_cli(tmp_path, "install", "--desktop")
    finally:
        desktop.chmod(0o755)

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "data" / "applications" / MENU_NAME).is_file()
    assert not (desktop / MENU_NAME).exists()
    assert "skipped the desktop icon" in result.stderr


@_POSIX_BASH
def test_usage_no_longer_requires_the_desktop_flag(tmp_path):
    """The flag is gone from usage; passing it stays accepted (no-op)."""
    result = _run_cli(tmp_path, "__not_an_action__")
    assert result.returncode == 2
    assert "install" in result.stderr
    assert "--desktop" not in result.stderr

    desktop = tmp_path / "home" / "Escritorio"
    desktop.mkdir(parents=True, exist_ok=True)
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Escritorio"')
    legacy = _run_cli(tmp_path, "install", "--desktop")
    assert legacy.returncode == 0, legacy.stderr


@_POSIX_BASH
def test_desktop_dir_falls_back_when_user_dirs_is_unreadable(tmp_path):
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Escritorio"')
    user_dirs = tmp_path / "config" / "user-dirs.dirs"
    user_dirs.chmod(0)
    try:
        unreadable = not os.access(user_dirs, os.R_OK)
        result = _probe(tmp_path, 'source "$1" __probe__; desktop_dir')
    finally:
        user_dirs.chmod(0o644)
    if unreadable:  # root ignores mode bits; assert only where the read failed
        assert result.returncode == 0, result.stderr
        assert result.stdout.rstrip("\n") == str(tmp_path / "home" / "Desktop")


@_LINUX_BASH
def test_install_falls_back_to_local_share_without_xdg_data_home(tmp_path):
    env = _env(tmp_path)
    env.pop("XDG_DATA_HOME")
    result = subprocess.run(
        ["bash", str(PORTABLE_LAUNCHER), "install"],
        env=env, capture_output=True, text=True, timeout=60, cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "home" / ".local" / "share" / "applications" / MENU_NAME).is_file()


@_LINUX_BASH
def test_install_is_idempotent(tmp_path):
    desktop = tmp_path / "home" / "Escritorio"
    desktop.mkdir(parents=True, exist_ok=True)
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Escritorio"')

    def snapshot():
        menu = tmp_path / "data" / "applications" / MENU_NAME
        icon = desktop / MENU_NAME
        return (
            menu.read_bytes(),
            icon.read_bytes(),
            stat.S_IMODE(menu.stat().st_mode),
            stat.S_IMODE(icon.stat().st_mode),
        )

    _run_cli(tmp_path, "install", "--desktop")
    first = snapshot()
    _run_cli(tmp_path, "install", "--desktop")
    assert snapshot() == first


# ---------------------------------------------------------------------------
# The installer writes the menu entry as DATA (never executes payload files)
# ---------------------------------------------------------------------------


def test_installer_writes_the_menu_entry_from_the_shipped_template():
    text = _text(INSTALLER)
    assert "desktop/Demiurgos.desktop" in text
    # The substitution contract is the template's placeholder, byte-identical
    # to the launcher's.
    assert "@PROJECT_ROOT@" in text
    assert "Demiurgos.desktop" in text


def test_installer_menu_entry_is_platform_guarded():
    text = _text(INSTALLER)
    block = text[text.index("install_desktop_entry()") :]
    block = block[: block.index("\n}\n")]
    assert "Darwin)" in block and "install_macos_app_bundle" in block
    assert "Linux) ;;" in block
    assert "*) return 0 ;;" in block
    assert block.index("Linux) ;;") < block.index("Demiurgos.desktop")


def test_installer_never_runs_the_launcher_to_install_the_entry():
    """Documented threat-matrix decision: the installer never executes
    extracted payload files, so it may not delegate to `start-demiurgos.sh
    install` either — it writes the entry itself."""
    text = _text(INSTALLER)
    assert "start-demiurgos.sh\" install" not in text
    assert "current/scripts/start-demiurgos.sh\" install" not in text


def test_installer_repairs_the_entry_on_a_same_version_rerun():
    """The idempotent early exit must still refresh the menu entry: re-running
    the installer is the user's natural repair action."""
    text = _text(INSTALLER)
    start = text.index("# Idempotent re-run")
    end = text.index("\nfi\n", start) + len("\nfi\n")
    early_exit = text[start:end]
    assert "nothing to do" in early_exit
    assert "install_desktop_entry" in early_exit


def test_installer_keeps_its_hard_constraints():
    """The new block must not introduce the forbidden substrings."""
    text = _text(INSTALLER)
    assert "git" not in text
    assert "npm" not in text
    assert "sudo" not in text


def test_installer_failure_to_write_the_entry_is_not_fatal():
    """A read-only or missing applications dir must not abort an install."""
    text = _text(INSTALLER)
    block = text[text.index("install_desktop_entry()") :]
    body = block[: block.index("\n}\n")]
    assert "||" in body or "warn " in body


def _installer_entry_harness() -> str:
    """The real installer functions, extracted so no full install is needed."""
    text = _text(INSTALLER)

    def grab(name: str) -> str:
        start = text.index(f"{name}() {{")
        end = text.index("\n}\n", start) + len("\n}\n")
        return text[start:end]

    return (
        'DESKTOP_TEMPLATE_REL="desktop/Demiurgos.desktop"\n'
        + grab("applications_dir")
        + "\n"
        + grab("install_entrypoint")
        + "\n"
        + grab("macos_app_bundle_dir")
        + "\n"
        + grab("install_macos_app_bundle")
        + "\n"
        + grab("remove_legacy_desktop_entry")
        + "\n"
        + grab("install_desktop_entry")
        + "\ninstall_desktop_entry\n"
    )


def _run_installer_entry(
    tmp_path: Path,
    os_name: str,
    *,
    with_template: bool = True,
    with_wrapper: bool = True,
) -> subprocess.CompletedProcess[str]:
    root = tmp_path / "install"
    if with_template:
        (root / "current" / "desktop").mkdir(parents=True, exist_ok=True)
        (root / "current" / "desktop" / MENU_NAME).write_text(
            "[Desktop Entry]\n"
            "Exec=@LAUNCHER_ENTRY@ start\n"
            "Icon=@PROJECT_ROOT@/icon.svg\n",
            encoding="utf-8",
        )
    if with_wrapper:
        scripts = root / "current" / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        wrapper = scripts / "demiurgos"
        wrapper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        wrapper.chmod(0o755)
    harness = 'set -u\nwarn() { printf "WARN: %s\\n" "$*" >&2; }\n' + _installer_entry_harness()
    env = _env(tmp_path)
    env["INSTALL_ROOT"] = str(root)
    env["OS"] = os_name
    return subprocess.run(
        ["bash", "-c", harness],
        env=env, capture_output=True, text=True, timeout=30, cwd=str(tmp_path),
    )


@_POSIX_BASH
def test_installer_entry_writes_the_menu_on_linux(tmp_path):
    result = _run_installer_entry(tmp_path, "Linux")
    assert result.returncode == 0, result.stderr
    menu = tmp_path / "data" / "applications" / MENU_NAME
    assert menu.is_file()
    assert stat.S_IMODE(menu.stat().st_mode) == 0o644
    entry = menu.read_text(encoding="utf-8")
    assert "@PROJECT_ROOT@" not in entry
    assert "@LAUNCHER_ENTRY@" not in entry
    installed = tmp_path / "install" / "bin" / "demiurgos"
    assert installed.is_file()
    assert stat.S_IMODE(installed.stat().st_mode) == 0o755
    assert f"Exec={installed} start" in entry


@_POSIX_BASH
def test_installer_entry_falls_back_when_the_payload_lacks_the_wrapper(tmp_path):
    """An older payload still gets a working entry, never a broken Exec."""
    result = _run_installer_entry(tmp_path, "Linux", with_wrapper=False)
    assert result.returncode == 0, result.stderr
    entry = (tmp_path / "data" / "applications" / MENU_NAME).read_text(encoding="utf-8")
    assert f"Exec={tmp_path / 'install'}/current/scripts/start-demiurgos.sh start" in entry


@_POSIX_BASH
def test_installer_entry_is_a_noop_off_linux_and_macos(tmp_path):
    result = _run_installer_entry(tmp_path, "FreeBSD")
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "data" / "applications" / MENU_NAME).exists()
    assert not (tmp_path / "home" / "Applications" / "Demiurgos.app").exists()


@_POSIX_BASH
def test_installer_entry_creates_the_macos_app_bundle(tmp_path):
    result = _run_installer_entry(tmp_path, "Darwin")
    assert result.returncode == 0, result.stderr
    bundle = tmp_path / "home" / "Applications" / "Demiurgos.app"
    exe = bundle / "Contents" / "MacOS" / "Demiurgos"
    plist = bundle / "Contents" / "Info.plist"
    assert exe.is_file(), result.stdout + result.stderr
    assert stat.S_IMODE(exe.stat().st_mode) == 0o755
    assert plist.is_file()
    installed = tmp_path / "install" / "bin" / "demiurgos"
    text = exe.read_text(encoding="utf-8")
    plist_text = plist.read_text(encoding="utf-8")
    assert str(installed) in text
    assert text.rstrip().endswith(" start")
    assert "<key>CFBundleExecutable</key><string>Demiurgos</string>" in plist_text
    assert "<key>CFBundleInfoDictionaryVersion</key><string>6.0</string>" in plist_text
    assert not (tmp_path / "data" / "applications" / MENU_NAME).exists()


@_POSIX_BASH
def test_installer_entry_skips_without_the_shipped_template(tmp_path):
    result = _run_installer_entry(tmp_path, "Linux", with_template=False)
    assert result.returncode == 0, result.stderr
    assert "skipped" in result.stderr
    assert not (tmp_path / "data" / "applications" / MENU_NAME).exists()


# ---------------------------------------------------------------------------
# Release packaging: the template and its icon must actually ship
# ---------------------------------------------------------------------------


def test_release_payload_ships_the_desktop_template_and_icon():
    text = _text(RELEASE_WF)
    assert "desktop/Demiurgos.desktop" in text
    assert "docs/Logos-Demiurgos/dorado/01_svg_dorado/letra-D-6tonos.svg" in text


def test_release_allow_list_declares_the_desktop_artifacts():
    """payload_audit.sh is default-DENY: an unlisted stage file fails the build.

    Both assembly jobs (POSIX shell and Windows PowerShell) copy the extras and
    both declare them in their own allow-list, so each artifact is named four
    times; fewer means one parity path lost it.
    """
    text = _text(RELEASE_WF)
    assert text.count("desktop/Demiurgos.desktop") >= 4
    assert text.count("letra-D-6tonos.svg") >= 4


def test_icon_referenced_by_the_template_exists_and_ships():
    entry = _text(DESKTOP_TEMPLATE)
    assert f"Icon=@PROJECT_ROOT@/docs/Logos-Demiurgos/dorado/01_svg_dorado/letra-D-6tonos.svg" in entry
    assert ICON.is_file()


def _installer_icon_harness() -> str:
    """The icon writer plus its dependencies, extracted from the installer."""
    text = _text(INSTALLER)

    def grab(name: str) -> str:
        start = text.index(f"{name}() {{")
        end = text.index("\n}\n", start) + len("\n}\n")
        return text[start:end]

    return (
        'DESKTOP_TEMPLATE_REL="desktop/Demiurgos.desktop"\n'
        + grab("applications_dir")
        + "\n"
        + grab("install_entrypoint")
        + "\n"
        + grab("desktop_icon_dir")
        + "\n"
        + grab("macos_app_bundle_dir")
        + "\n"
        + grab("install_macos_app_bundle")
        + "\n"
        + grab("install_macos_desktop_link")
        + "\n"
        + grab("remove_legacy_desktop_entry")
        + "\n"
        + grab("install_desktop_icon")
        + "\ninstall_desktop_icon\n"
    )


@_POSIX_BASH
def test_installer_writes_the_desktop_icon_on_linux(tmp_path):
    """Owner rule, 2026-12-10: the installer writes the visible Desktop icon."""
    root = tmp_path / "install"
    (root / "current" / "desktop").mkdir(parents=True)
    (root / "current" / "desktop" / MENU_NAME).write_text(
        "[Desktop Entry]\nExec=@LAUNCHER_ENTRY@ start\nIcon=@PROJECT_ROOT@/icon.svg\n",
        encoding="utf-8",
    )
    scripts = root / "current" / "scripts"
    scripts.mkdir(parents=True)
    wrapper = scripts / "demiurgos"
    wrapper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    wrapper.chmod(0o755)
    (tmp_path / "home" / "Desktop").mkdir(parents=True, exist_ok=True)

    harness = (
        'set -u\nwarn() { printf "WARN: %s\\n" "$*" >&2; }\n'
        + _installer_icon_harness()
    )
    env = _env(tmp_path)
    env["INSTALL_ROOT"] = str(root)
    env["OS"] = "Linux"
    result = subprocess.run(
        ["bash", "-c", harness],
        env=env, capture_output=True, text=True, timeout=30, cwd=str(tmp_path),
    )

    assert result.returncode == 0, result.stderr
    icon = tmp_path / "home" / "Desktop" / MENU_NAME
    assert icon.is_file(), result.stdout + result.stderr
    assert stat.S_IMODE(icon.stat().st_mode) == 0o755
    entry = icon.read_text(encoding="utf-8")
    assert "@PROJECT_ROOT@" not in entry
    assert "@LAUNCHER_ENTRY@" not in entry


@_POSIX_BASH
def test_installer_icon_is_a_noop_off_linux_and_macos(tmp_path):
    (tmp_path / "home" / "Desktop").mkdir(parents=True, exist_ok=True)
    harness = (
        'set -u\nwarn() { printf "WARN: %s\\n" "$*" >&2; }\n'
        + _installer_icon_harness()
    )
    env = _env(tmp_path)
    env["INSTALL_ROOT"] = str(tmp_path / "install")
    env["OS"] = "FreeBSD"
    result = subprocess.run(
        ["bash", "-c", harness],
        env=env, capture_output=True, text=True, timeout=30, cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "home" / "Desktop" / MENU_NAME).exists()
    assert not (tmp_path / "home" / "Applications" / "Demiurgos.app").exists()


@_POSIX_BASH
def test_installer_icon_creates_the_macos_desktop_shortcut(tmp_path):
    root = tmp_path / "install"
    (root / "current" / "desktop").mkdir(parents=True)
    scripts = root / "current" / "scripts"
    scripts.mkdir(parents=True)
    wrapper = scripts / "demiurgos"
    wrapper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    wrapper.chmod(0o755)
    (tmp_path / "home" / "Desktop").mkdir(parents=True)
    harness = (
        'set -u\nwarn() { printf "WARN: %s\\n" "$*" >&2; }\n'
        + _installer_icon_harness()
    )
    env = _env(tmp_path)
    env["INSTALL_ROOT"] = str(root)
    env["OS"] = "Darwin"
    result = subprocess.run(
        ["bash", "-c", harness],
        env=env, capture_output=True, text=True, timeout=30, cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    bundle = tmp_path / "home" / "Applications" / "Demiurgos.app"
    link = tmp_path / "home" / "Desktop" / "Demiurgos.app"
    assert (bundle / "Contents" / "MacOS" / "Demiurgos").is_file()
    assert link.is_symlink()
    assert link.resolve() == bundle.resolve()
    assert not (tmp_path / "home" / "Desktop" / MENU_NAME).exists()


@_POSIX_BASH
def test_launcher_install_creates_the_macos_bundle_and_desktop_link(tmp_path):
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    uname = fakebin / "uname"
    uname.write_text("#!/bin/sh\necho Darwin\n", encoding="utf-8")
    uname.chmod(0o755)
    env = _env(tmp_path)
    env["PATH"] = f"{fakebin}:{env['PATH']}"
    result = subprocess.run(
        ["bash", str(PORTABLE_LAUNCHER), "install"],
        env=env, capture_output=True, text=True, timeout=30, cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    bundle = home / "Applications" / "Demiurgos.app"
    exe = bundle / "Contents" / "MacOS" / "Demiurgos"
    plist = bundle / "Contents" / "Info.plist"
    assert exe.is_file(), result.stdout + result.stderr
    assert stat.S_IMODE(exe.stat().st_mode) == 0o755
    text = exe.read_text(encoding="utf-8")
    assert "/scripts/demiurgos" in text
    assert text.rstrip().endswith(" start")
    assert "<key>CFBundleExecutable</key><string>Demiurgos</string>" in plist.read_text(
        encoding="utf-8"
    )
    link = home / "Desktop" / "Demiurgos.app"
    assert link.is_symlink()
    assert link.resolve() == bundle.resolve()
    assert not (home / "Desktop" / MENU_NAME).exists()


@_POSIX_BASH
@pytest.mark.parametrize(
    "dir_name",
    ["with space", "dollar$x", 'quote"x', "backtick`id`", "single'x"],
)
def test_macos_bundle_executable_escapes_the_entry_path(tmp_path, dir_name):
    """The entry path comes from DEMIURGOS_HOME or a checkout path and can
    contain shell metacharacters; the bundle's exec line must not expand them.
    """
    env = _env(tmp_path)
    home = Path(env["HOME"])
    entry_dir = tmp_path / dir_name
    entry_dir.mkdir()
    entry = entry_dir / "demiurgos"
    entry.write_text("#!/bin/bash\nprintf '%s\\n' \"$@\"\n", encoding="utf-8")
    entry.chmod(0o755)
    script = (
        f'source "{PORTABLE_LAUNCHER}" __probe__\n'
        f"install_macos_app_bundle {shlex.quote(str(entry))}\n"
    )
    result = subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    exe = home / "Applications" / "Demiurgos.app" / "Contents" / "MacOS" / "Demiurgos"
    assert exe.is_file()
    syntax = subprocess.run(["bash", "-n", str(exe)], capture_output=True, text=True)
    assert syntax.returncode == 0, syntax.stderr
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines() == ["start"]


@_POSIX_BASH
def test_launcher_install_keeps_the_freedesktop_path_off_darwin(tmp_path):
    """Non-Darwin POSIX systems keep the baseline freedesktop install path."""
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    _write_user_dirs(tmp_path, 'XDG_DESKTOP_DIR="$HOME/Desktop"')
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    uname = fakebin / "uname"
    uname.write_text("#!/bin/sh\necho FreeBSD\n", encoding="utf-8")
    uname.chmod(0o755)
    env = _env(tmp_path)
    env["PATH"] = f"{fakebin}:{env['PATH']}"
    result = subprocess.run(
        ["bash", str(PORTABLE_LAUNCHER), "install"],
        env=env, capture_output=True, text=True, timeout=30, cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "data" / "applications" / MENU_NAME).is_file()
    assert (home / "Desktop" / MENU_NAME).is_file()
    assert not (home / "Applications" / "Demiurgos.app").exists()
