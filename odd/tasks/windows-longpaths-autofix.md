# Windows long-paths auto-enable on clean install

Feature: a clean Windows 10/11 install must not fail because `LongPathsEnabled` ships disabled; the installer enables it once with a single bounded administrator consent. Branch: feat/uninstall-and-reinstall. Test runner: `pytest src/tools/demiurgos-suite/wiki/tests/test_installer_contract.py` + VM check.

## Specs

- S1: On Windows, when `HKLM\SYSTEM\CurrentControlSet\Control\FileSystem\LongPathsEnabled` is absent or 0, the installer tries a direct write first (works when the session is already elevated) and, if that fails, asks Windows for ONE administrator consent (UAC) whose only action is writing that DWORD to 1. The installation itself continues in the original non-elevated process (all files under the user profile).
- S2: If the user declines the UAC or no administrator is available, the installer fails fast BEFORE creating the install root (`%LOCALAPPDATA%\Demiurgos`) or downloading anything, with a message containing the manual copy-paste command for an elevated PowerShell and the existing re-run instruction. `DEMIURGOS_FAKE_LONGPATHS` stays a pure test seam and never touches the real registry.
- S3: When the value is already 1, no prompt and no registry write occurs. Linux/macOS are unaffected. The public bootstrap stays elevation-free.
- S4: The contract ("no elevated install") is restated precisely: no operation installs or runs elevated except the single bounded `LongPathsEnabled` registry write, never with user-controlled input. Tests pin the single `-Verb RunAs` call site and its registry-only payload; tests pin that `Invoke-FloorsCheck` runs before the install root is created.
- S5: Docs: ONE_SCREEN_GUIDE, README.md and README.en.md state that Windows may show one administrator prompt the first time to enable long paths and that the install itself remains per-user. The Windows CI installer job stops pre-enabling the registry and instead forces it to 0 before the fresh install, then asserts the installer set it to 1.
- S6: Validated in the Windows VM: restore `lab-ready` (LongPathsEnabled=0), run the updated installer core, accept the UAC once, confirm the install proceeds and the registry value is 1.

## Tasks

- T1 (S1, S2): `scripts/install-demiurgos.ps1` — `Request-LongPathsElevation` + `Enable-LongPathsIfNeeded`, reorder floors before install-root creation, update header contract comments. Route: inline.
- T2 (S4): `test_installer_contract.py` — replace the blanket no-elevation assertion with the bounded-UAC contract tests + ordering tests. Route: inline.
- T3 (S5): ONE_SCREEN_GUIDE + READMEs + `release.yml` Windows job reset/assert. Route: inline.
- T4 (S6): VM verification with `lab-ready` snapshot. Route: inline.

## Log

- L1 (2026-12-25): "eso que tuviste que habilitar no puede pasar en produccion. Es un problema de verdad. Hay que solucionarlo. Como podriamos hacerlo?" → "Vamos con la opcion recomendada que me acabas de dar."
- L2: Evidence — clean Windows 10 Pro 22H2 es-MX VM: `LongPathsEnabled=0`; published 0.20.0 installer stopped in `Invoke-FloorsCheck` with the long-paths error; guide omits the step; CI pre-enables the registry. After enabling it without reboot, the installer completed (`CHILD_EXIT=0`) and PowerShell wrote a 464-char path.
- L3: Runtime validation in the clean Windows VM (via the new install.cmd launcher): LongPathsEnabled went 0 -> 1 (direct elevated write in the automated run; the single-UAC prompt path remains the one the Owner exercises on the real double-click), minisign auto-provisioned, public bootstrap verified, 0.20.0 installed and layout created (Hermes skipped in the fast run, exit 0).
