# -*- coding: utf-8 -*-
"""S2a — portable POSIX launcher contract (design S2-1/S2-4/S2-5/S2-9).

The portable launcher (``scripts/start-demiurgos.sh``) must run on Linux AND
macOS bash 3.2 with zero system Python and no hardcoded absolute paths. These
are text scans of the launcher artifact (matching ``test_port_ownership`` and
the idea-capture ingress test — the launcher is a CODE artifact of the
checkout, located from this file, NOT from a configured data root) plus ONE
hermetic sourcing probe that proves the script derives its layout paths and
exits without spawning anything or writing runtime state.

Assertions map 1:1 to task 2.1: no unconditional ``ss``/``/proc``/``xdg-open``;
a ``uname -s`` branch exists; macOS equivalents present (``lsof -iTCP``,
``ps -ww -o command=``, ``open``); no system Python call sites; ``ps -ww`` for
ownership; bash 3.2 lint (no ``declare -A``/``mapfile``/``readarray``/
``${var^^}``/``&>>``); no hardcoded temp paths; no forced data-root export;
the ``_kill_descendants`` self-kill guard preserved verbatim.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
REPO_ROOT = _WIKI.parents[3]  # wiki/ -> demiurgos-suite/ -> tools/ -> src/ -> repo

PORTABLE_LAUNCHER = REPO_ROOT / "scripts" / "start-demiurgos.sh"
COMPAT_ALIAS = REPO_ROOT / "scripts" / "start-demiurgos-linux.sh"
PS_STACK = REPO_ROOT / "start-demiurgos.ps1"
PS_API = REPO_ROOT / "start-api.ps1"
PS_GATEWAY = REPO_ROOT / "start-gateway.ps1"
API_SERVER = _WIKI / "api_server.py"
SYSTEM_CONTROL = _WIKI / "system_control.py"

#: Every tracked PowerShell launcher (S2-8: PS 5.1 + ASCII/BOM).
PS_LAUNCHERS = (PS_STACK, PS_API, PS_GATEWAY)

_KILL_DESCENDANTS = """_kill_descendants() {
    local parent="$1" child
    for child in $(pgrep -P "$parent" 2>/dev/null || true); do
        [ "$child" = "$$" ] && continue
        _kill_descendants "$child"
    done
    kill -TERM "$parent" 2>/dev/null || true
}"""

_BASH_32_BANS = ("declare -A", "mapfile", "readarray", "^^}", "&>>")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _top_level_lines(text: str, needle: str) -> list[str]:
    """Lines containing ``needle`` at column 0 (outside any branch/function).

    A construct is "unconditional" exactly when it appears on such a line;
    indented occurrences and comments are inside the OS branch or a function.
    """
    return [
        line
        for line in text.splitlines()
        if needle in line and not line.startswith((" ", "\t", "#"))
    ]


class TestOSPortability:
    def test_has_uname_branch(self):
        text = _text(PORTABLE_LAUNCHER)
        assert 'OS="$(uname -s)"' in text
        assert 'case "$OS" in' in text

    def test_linux_tools_are_not_unconditional(self):
        text = _text(PORTABLE_LAUNCHER)
        for needle in ("ss ", "xdg-open", "/proc/"):
            assert _top_level_lines(text, needle) == [], needle

    def test_macos_equivalents_present(self):
        text = _text(PORTABLE_LAUNCHER)
        assert "lsof -iTCP:" in text
        assert "ps -ww -o command=" in text
        assert 'opener="open"' in text


class TestNoSystemPython:
    def test_no_system_python_call_sites(self):
        text = _text(PORTABLE_LAUNCHER)
        assert "python3" not in text

    def test_interpreter_comes_from_the_layout_venv(self):
        text = _text(PORTABLE_LAUNCHER)
        assert 'PYTHON_BIN="$APP_ROOT/.venv/bin/python"' in text


class TestProcessInspection:
    def test_ownership_uses_ps_ww(self):
        text = _text(PORTABLE_LAUNCHER)
        assert "ps -ww -o command=" in text

    def test_proc_cmdline_is_a_linux_fast_path_only(self):
        text = _text(PORTABLE_LAUNCHER)
        assert "/proc/$pid/cmdline" in text
        assert '[ "$OS" = "Linux" ]' in text

    def test_dev_tcp_listening_probe_present(self):
        text = _text(PORTABLE_LAUNCHER)
        assert "/dev/tcp" in text


class TestBash32Lint:
    def test_no_bash4_only_idioms(self):
        text = _text(PORTABLE_LAUNCHER)
        for banned in _BASH_32_BANS:
            assert banned not in text, banned


class TestLayoutContract:
    def test_no_hardcoded_tmp_paths(self):
        text = _text(PORTABLE_LAUNCHER)
        assert "/tmp" not in text

    @pytest.mark.skipif(
        os.name == "nt" or shutil.which("bash") is None,
        reason="POSIX-bash sourcing probe: on Windows a bare `bash` is the WSL stub",
    )
    def test_runtime_base_survives_an_unset_tmpdir(self):
        """A minimal env (Git Bash on Windows) must not abort on `set -u`.

        ``RUNTIME_BASE`` read ``$TMPDIR`` directly, so any environment without
        it — Git Bash on Windows, a minimal container — died with
        "TMPDIR: unbound variable" before the launcher did anything. The
        fallback must stay inside the user's home and never a hardcoded
        temp path (see ``test_no_hardcoded_tmp_paths``).
        """
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"TMPDIR", "XDG_RUNTIME_DIR", "XDG_CACHE_HOME"}
        }
        probe = '. "$1" || exit 9; printf %s "${RUNTIME_BASE:-UNSET}"'
        result = subprocess.run(
            ["bash", "-c", probe, "bash", str(PORTABLE_LAUNCHER)],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout != "UNSET" and result.stdout, "RUNTIME_BASE was not derived"
        expected = Path(os.path.expanduser("~")) / ".cache" / "demiurgos" / "runtime"
        assert result.stdout == str(expected)

    def test_no_forced_data_root_export(self):
        text = _text(PORTABLE_LAUNCHER)
        assert 'export DEMIURGOS_DATA_ROOT="$PROJECT_ROOT"' not in text
        assert '"$PROJECT_ROOT/.venv"' not in text

    def test_self_kill_guard_preserved_verbatim(self):
        text = _text(PORTABLE_LAUNCHER)
        assert _KILL_DESCENDANTS in text


@pytest.mark.skipif(
    os.name == "nt" or shutil.which("bash") is None,
    reason="POSIX-bash sourcing probe: on Windows a bare `bash` is the WSL stub",
)
def test_sourcing_probe_derives_layout_and_has_no_side_effects():
    """Hermetic: source the real script with an unknown action.

    Sourcing sets the derived top-level paths, then ``main`` prints usage and
    returns without spawning anything, creating any runtime dir, or writing
    the data-root pointer.

    The no-side-effect check compares the ``<app_root>/logs`` state before and
    after sourcing. A pre-existing dev ``<repo>/logs/`` (left behind by a real
    launcher run, S2-6) is NOT a side effect of sourcing, so its mere presence
    must not fail the probe — what must never happen is sourcing CREATING it.
    """
    logs_dir = REPO_ROOT / "logs"
    existed_before = logs_dir.exists()
    probe = (
        'source "$1" __probe__ || true; '
        'printf %s "${APP_ROOT:-UNSET}|${PYTHON_BIN:-UNSET}"; '
        '[ -e "$APP_ROOT/logs" ] && printf "|SIDE_EFFECT" || printf "|NO_SIDE_EFFECT"'
    )
    result = subprocess.run(
        ["bash", "-c", probe, "bash", str(PORTABLE_LAUNCHER)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(f"{REPO_ROOT}|{REPO_ROOT}/.venv/bin/python")
    # Sourcing must not change the logs-dir existence (never create it, never
    # delete it); comparing to the pre-existing state keeps the probe hermetic.
    exists_after = result.stdout.endswith("|SIDE_EFFECT")
    assert exists_after == existed_before, (
        "sourcing the launcher changed <app_root>/logs existence "
        f"(before={existed_before}, after={exists_after})"
    )


# ---------------------------------------------------------------------------
# S2b — Hermes optional + OS-aware dispatch (tasks 3.4/3.5/3.7)
# ---------------------------------------------------------------------------


class TestHermesOptional:
    def test_hermes_fail_hard_gate_is_removed(self):
        """S2-2: the launcher must NOT return 1 when Hermes is absent."""
        text = _text(PORTABLE_LAUNCHER)
        start_block = text[text.index("start_services()"):text.index("open_browser()")]
        # The old gate (`:345-348` in the pre-S2a script) printed a bare
        # "Hermes CLI not found" and returned 1, aborting the whole boot.
        # The new contract prints an advisory and continues.
        assert "assistant will be unavailable" in start_block
        hermes_gate = start_block[start_block.index("Hermes CLI"):]
        assert "return 1" not in hermes_gate[:150]

    def test_gateway_started_only_when_hermes_found(self):
        text = _text(PORTABLE_LAUNCHER)
        start_block = text[text.index("start_services()"):text.index("open_browser()")]
        # The gateway component start is conditional on Hermes presence...
        assert 'if [ -z "$HERMES_BIN" ] || [ ! -x "$HERMES_BIN" ]; then' in start_block
        # ...and the API start is unconditional (outside the branch).
        assert 'start_component api' in start_block

    def test_gateway_port_not_in_required_readiness(self):
        """S2-2: the gateway never gates the boot (or the browser)."""
        text = _text(PORTABLE_LAUNCHER)
        start_block = text[text.index("start_services()"):text.index("open_browser()")]
        # The API is the only REQUIRED readiness (S6-2/D6: a real HTTP 200 on
        # /health); the optional gateway is started best-effort and never
        # waited on (a socket-served runtime made the TCP wait a 20 s stall).
        assert 'if wait_for_health "$API_PORT"' in start_block
        assert 'wait_for_port "$GATEWAY_PORT"' not in text
        assert "wait_for_gateway" not in text


class TestCompatAliasRemoved:
    def test_linux_compat_alias_is_gone(self):
        """S2b removes the S2a compat alias; no call site remains."""
        assert not COMPAT_ALIAS.exists()

    def test_dispatch_has_no_stale_alias_reference(self):
        text = _text(API_SERVER)
        assert "start-demiurgos-linux.sh" not in text


class TestNoBrowserSuppression:
    def test_open_browser_honors_demiurgos_no_browser(self):
        """Incident fix (s2b-harness-gotcha): a truthy DEMIURGOS_NO_BROWSER
        (1|true|yes) skips the browser launch, so harnesses, system_control
        and CI can boot headless without ever opening a real browser."""
        text = _text(PORTABLE_LAUNCHER)
        open_browser = text[text.index("open_browser()"):text.index("show_status()")]
        assert "DEMIURGOS_NO_BROWSER" in open_browser
        assert "1|true|yes" in open_browser
        # The suppressed path must return early (no opener is even resolved).
        assert "return 0" in open_browser
        # The guard is documented at the top of the script for humans.
        assert "DEMIURGOS_NO_BROWSER" in text[:text.index("open_browser()")]

    def test_failure_is_visible_without_a_terminal(self):
        """Terminal=false is the shipped default, so a boot failure must notify."""
        text = _text(PORTABLE_LAUNCHER)
        assert "notify-send" in text
        assert "command -v notify-send" in text
        assert "notify_failure" in text
        # A harness that simulates the failure must be able to stay silent.
        assert "DEMIURGOS_NO_NOTIFY" in text
        assert "DEMIURGOS_NO_NOTIFY" in text[:text.index("notify_failure()")]

    @pytest.mark.skipif(
        os.name == "nt" or shutil.which("bash") is None,
        reason="POSIX-bash sourcing probe: on Windows a bare `bash` is the WSL stub",
    )
    def test_notify_failure_honors_demiurgos_no_notify(self, tmp_path: Path):
        """A harness that exercises the boot-failure path must not post a real
        desktop notification: the simulated failure is invisible to the Owner,
        while the default desktop launch keeps notifying."""
        stub_dir = tmp_path / "bin"
        stub_dir.mkdir()
        log = tmp_path / "notify.log"
        notifier = stub_dir / "notify-send"
        notifier.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\n', encoding="utf-8")
        notifier.chmod(0o755)
        (tmp_path / "home").mkdir()
        scrubbed = ":".join(
            part for part in os.environ.get("PATH", "").split(":")
            if part and not part.startswith("/home/")
        ) or "/usr/bin:/bin"
        env = {
            **os.environ,
            "PATH": f"{stub_dir}:{scrubbed}",
            "HOME": str(tmp_path / "home"),
            "XDG_RUNTIME_DIR": str(tmp_path / "run"),
            "DEMIURGOS_HOME": str(tmp_path / "install"),
        }
        script = f'set -e\nsource "{PORTABLE_LAUNCHER}"\nnotify_failure "boom"\n'

        run = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
        assert run.returncode == 0, run.stderr
        assert "boom" in log.read_text(encoding="utf-8")

        log.write_text("", encoding="utf-8")
        env["DEMIURGOS_NO_NOTIFY"] = "1"
        run = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
        assert run.returncode == 0, run.stderr
        assert log.read_text(encoding="utf-8") == ""

    def test_start_action_still_calls_open_browser(self):
        """The suppression switch is INSIDE open_browser: `start` keeps its
        behavior in interactive use, and every caller (start, future flags)
        inherits the headless guard. An explicit `start` always calls it,
        even when the stack is already up (2026-12-23 desktop report)."""
        text = _text(PORTABLE_LAUNCHER)
        main_block = text[text.index("main()"):]
        assert 'open_browser "http://127.0.0.1:$API_PORT"' in main_block
        assert "was_up" not in main_block


class TestPowerShell51Contract:
    def test_ps1_files_are_ascii_only(self):
        """S2-8: PS 5.1 mis-decodes BOM-less UTF-8; ASCII-only is the rule."""
        for path in PS_LAUNCHERS:
            raw = path.read_bytes()
            raw.decode("ascii")  # raises UnicodeDecodeError on non-ASCII

    def test_ps1_files_have_no_hardcoded_author_paths(self):
        for path in PS_LAUNCHERS:
            text = _text(path)
            assert "H:\\" not in text
            assert "C:\\Users" not in text

    def test_ps1_launchers_use_psscriptroot(self):
        for path in PS_LAUNCHERS:
            text = _text(path)
            assert "$PSScriptRoot" in text

    def test_ps1_launchers_resolve_hermes_portably(self):
        for path in (PS_STACK, PS_GATEWAY):
            text = _text(path)
            assert "Get-Command hermes" in text
            assert ".local\\bin\\hermes.exe" in text

    def test_ps_stack_starts_only_uvicorn(self):
        text = _text(PS_STACK)
        assert "uvicorn api_server:app" in text
        # The old stack started gateway + warmup + frontend; S2b collapses it
        # to the API only. No Vite/npm and no warmup entry points remain.
        assert "npm" not in text
        assert "warmup" not in text

    def test_ps_stack_starts_and_stops_the_optional_gateway(self):
        """Windows parity with POSIX: the optional gateway starts in the
        background and `stop` tears it down, but the API readiness remains the
        only boot gate and the browser launch is headless-guardable."""
        text = _text(PS_STACK)
        assert "start-gateway.ps1" in text
        assert "function Start-Gateway" in text
        assert "function Stop-Gateway" in text
        assert "taskkill" in text
        assert "function Open-Browser" in text
        assert "DEMIURGOS_NO_BROWSER" in text

    def test_ps_stack_keeps_tcp_ownership_validation(self):
        text = _text(PS_STACK)
        assert "Get-NetTCPConnection" in text
        # Command-line ownership: the listener pid must identify as the API
        # before it is adopted/killed (mirrors the POSIX ps -ww gate).
        assert "CommandLine" in text
        assert "uvicorn api_server:app" in text

    def test_ps_stack_readiness_covers_api_only(self):
        text = _text(PS_STACK)
        assert "/health" in text
        assert "npm" not in text
        # The exported contract env mirrors the POSIX launcher (S1-6/S2-3).
        assert "DEMIURGOS_FRONTEND_DIST" in text
        assert "DEMIURGOS_ROOT" in text
        # Runtime version identity (S1): exported from the install layout only.
        assert "DEMIURGOS_APP_VERSION" in text
        assert "Split-Path -Leaf" in text

    def test_version_export_present_in_both_launchers(self):
        """S1: both launchers export DEMIURGOS_APP_VERSION from the layout.

        POSIX: basename of the resolved `current` link inside the layout
        guard, so a dev checkout never exports an empty value. Windows: the
        junction `.Target` leaf with `@($target)[0]` array normalization.
        """
        sh_text = _text(PORTABLE_LAUNCHER)
        # The guard ties the export to the installed layout.
        assert 'basename "$(readlink "$INSTALL_ROOT/current")"' in sh_text
        assert 'readlink "$INSTALL_ROOT/current"' in sh_text
        # Never an unconditional empty export.
        assert 'export DEMIURGOS_APP_VERSION=""' not in sh_text

        ps_text = _text(PS_STACK)
        assert "$env:DEMIURGOS_APP_VERSION" in ps_text
        assert "(Split-Path -Leaf $appRoot) -eq \"current\"" in ps_text
        assert "Split-Path -Leaf @($target)[0]" in ps_text

    def test_ps_launchers_handle_data_root_pointer(self):
        for path in PS_LAUNCHERS:
            text = _text(path)
            assert "data-root.json" in text
            assert "DEMIURGOS_DATA_ROOT" in text


class TestProductRuntimeContract:
    """S5/S7 (hermes-core-runtime T6): the launchers run the product-owned
    runtime by absolute path, isolate its home/checkout, and pass the upstream
    API-server port variables while keeping the legacy names for older builds."""

    def test_posix_gateway_exports_upstream_api_server_port(self):
        text = _text(PORTABLE_LAUNCHER)
        # The new runtime reads API_SERVER_*; older builds still read the legacy
        # HERMES_GATEWAY_* names, so both must be exported for the same port.
        assert 'API_SERVER_HOST=127.0.0.1 API_SERVER_PORT="$GATEWAY_PORT"' in text
        assert 'HERMES_GATEWAY_HOST=127.0.0.1 HERMES_GATEWAY_PORT="$GATEWAY_PORT"' in text

    def test_posix_prefers_product_owned_binary_over_path(self):
        text = _text(PORTABLE_LAUNCHER)
        assert (
            'PRODUCT_HERMES_AGENT_ROOT="${DEMIURGOS_HOME:-$HOME/.demiurgos}/hermes-agent"'
            in text
        )
        # The checkout's exact-install launcher and the installer's home bin are
        # both product-owned candidates...
        assert '"$PRODUCT_HERMES_AGENT_ROOT/.hermes/bin/hermes"' in text
        assert '"$PRODUCT_HERMES_HOME/bin/hermes"' in text
        # ...and resolve before `command -v hermes`, which stays a dev fallback
        # so a user-installed Hermes can never shadow the product runtime.
        assert text.index(
            '"$PRODUCT_HERMES_AGENT_ROOT/.hermes/bin/hermes"'
        ) < text.index('candidate="$(command -v hermes')

    def test_posix_exports_product_agent_root_for_the_project_plugin(self):
        text = _text(PORTABLE_LAUNCHER)
        assert 'export HERMES_AGENT_ROOT="$PRODUCT_HERMES_AGENT_ROOT"' in text
        # Exported before either child starts, so the gateway/API inherit it.
        assert text.index("export HERMES_AGENT_ROOT") < text.index("start_component gateway")

    def test_ps_gateway_exports_upstream_api_server_port(self):
        text = _text(PS_GATEWAY)
        assert '$env:API_SERVER_HOST = "127.0.0.1"' in text
        assert '$env:API_SERVER_PORT = "$gatewayPort"' in text
        # Legacy names kept for older builds.
        assert '$env:HERMES_GATEWAY_HOST = "127.0.0.1"' in text
        assert '$env:HERMES_GATEWAY_PORT = "$gatewayPort"' in text

    def test_ps_gateway_prefers_product_owned_binary_over_path(self):
        text = _text(PS_GATEWAY)
        assert "$productAgentRoot" in text
        assert ".hermes\\bin\\hermes.exe" in text
        assert 'Join-Path $productHermesHome "bin\\hermes.exe"' in text
        # Get-Command remains the dev fallback only.
        assert text.index(".hermes\\bin\\hermes.exe") < text.index("Get-Command hermes")

    def test_ps_gateway_exports_product_home_and_agent_root(self):
        text = _text(PS_GATEWAY)
        assert "$env:HERMES_HOME = $productHermesHome" in text
        assert "$env:HERMES_AGENT_ROOT = $productAgentRoot" in text
        # A provisioned checkout is enough, even before config.yaml exists.
        assert '(Join-Path $productAgentRoot ".git")' in text

    def test_posix_verifies_the_product_pin_before_starting_gateway(self):
        """S7: a product-owned binary is only started after the checkout pin
        check; the app still boots when the check rejects the runtime."""
        text = _text(PORTABLE_LAUNCHER)
        start_block = text[text.index("start_services()"):text.index("open_browser()")]
        assert "verify_product_runtime" in start_block
        assert start_block.index("verify_product_runtime") < start_block.index(
            'if [ -z "$HERMES_BIN" ]'
        )
        assert '--check --install-root "$PRODUCT_ROOT"' in text

    def test_ps_gateway_verifies_the_product_pin_before_starting(self):
        text = _text(PS_GATEWAY)
        assert "provision-hermes.ps1" in text
        assert "-Check -InstallRoot $productRoot" in text
        assert text.index("-Check -InstallRoot $productRoot") < text.index(
            "& $hermesBin gateway run"
        )

    @pytest.mark.skipif(
        os.name == "nt" or shutil.which("bash") is None,
        reason="POSIX-bash sourcing probe (on Windows `bash` is the WSL stub)",
    )
    def test_posix_resolution_prefers_product_binary_behaviourally(self, tmp_path: Path):
        """Behavioural, hermetic: with a provisioned checkout launcher AND a
        different `hermes` on PATH, the product-owned binary wins."""
        product = tmp_path / "demiurgos"
        agent_bin = product / "hermes-agent" / ".hermes" / "bin"
        agent_bin.mkdir(parents=True)
        product_bin = agent_bin / "hermes"
        product_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        product_bin.chmod(0o755)

        user_bin = tmp_path / "user-bin"
        user_bin.mkdir()
        path_hermes = user_bin / "hermes"
        path_hermes.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        path_hermes.chmod(0o755)

        probe = (
            'source "$1" __probe__ >/dev/null 2>&1 || true; '
            'printf "%s" "${HERMES_BIN:-}"'
        )
        result = subprocess.run(
            ["bash", "-c", probe, "bash", str(PORTABLE_LAUNCHER)],
            env={
                "HOME": str(tmp_path / "home"),
                "TMPDIR": str(tmp_path / "tmp"),
                "DEMIURGOS_HOME": str(product),
                "PATH": f"{user_bin}:/usr/bin:/bin",
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == str(product_bin)


class TestSystemControlDispatch:
    def test_dispatch_resolves_per_os_launcher(self):
        text = _text(API_SERVER)
        # POSIX launcher from the S0-C contract...
        assert 'scripts" / "start-demiurgos.sh"' in text
        # ...and a Windows launcher (start-demiurgos.ps1) for nt.
        assert "start-demiurgos.ps1" in text

    def test_dispatch_validates_launcher_existence_at_boot(self):
        text = _text(API_SERVER)
        assert "is_file()" in text

    def test_missing_launcher_yields_clear_error_not_stale_dispatch(self):
        text = _text(SYSTEM_CONTROL)
        assert "launcher not available" in text

class TestExplicitStartOpensTheBrowser:
    """The desktop shortcut must always enter the app when clicked.

    2026-12-23 desktop report: the 2026-12-10 "once per boot" gate made both
    shortcuts silent no-ops whenever the services stayed running after the
    browser was closed. The keep-alive timer already sets
    DEMIURGOS_NO_BROWSER=1, so an explicit `start` always requests the browser.
    """

    def test_posix_start_always_opens_the_browser(self):
        text = _text(PORTABLE_LAUNCHER)
        start_branch = text[text.index("        start)"):]
        start_branch = start_branch[: start_branch.index(";;")]
        assert 'open_browser "http://127.0.0.1:$API_PORT"' in start_branch
        assert "was_up" not in start_branch

    def test_posix_restart_never_opens_the_browser(self):
        text = _text(PORTABLE_LAUNCHER)
        restart_branch = text[text.index("        restart)"):]
        restart_branch = restart_branch[: restart_branch.index(";;")]
        assert "open_browser" not in restart_branch

    def test_ps_start_always_requests_the_browser(self):
        text = _text(PS_STACK)
        assert "param([switch]$OpenBrowser)" in text
        assert "if ($OpenBrowser) { Open-Browser }" in text
        start_branch = text[text.index('"start" {'):]
        start_branch = start_branch[: start_branch.index("}")]
        assert "Show-Startup -OpenBrowser" in start_branch
        assert "Test-PortListening $apiPort" not in start_branch

    def test_ps_restart_never_opens_the_browser(self):
        text = _text(PS_STACK)
        restart_branch = text[text.index('"restart" {'):]
        restart_branch = restart_branch[: restart_branch.index("}")]
        assert "Show-Startup" in restart_branch
        assert "OpenBrowser" not in restart_branch
