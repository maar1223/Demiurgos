# Windows portability: launcher path, data-root pointer, graph MCP interpreter

Objective: remove the three Windows defects verified during the 2026-12-09 migration
so a clean install from the repo behaves like POSIX.
Branch: `fix/windows-portability` (from `origin/master` @ 1f472d26).
Delivery: one PR, three work-unit commits. Test runner: `pytest`.

## Specs

- **S1 — the graph MCP interpreter must be the one that provisions the profile.**
  `merge_graph_mcp_server` currently writes `"command": "python3"`
  (`hermes_profile_config.py`, canonical block). On Windows there is no
  `python3.exe`: the 2026-12-09 machine had only `python.exe` / `pythonw.exe`,
  so the MCP never launched and the assistant lost world reading silently.
  The written command must be the absolute path of the interpreter running the
  merge (the app venv), and a stale `python3` entry must be corrected on re-run.

- **S2 — one data-root pointer location on Windows.** The PowerShell launcher and
  installer read/write `%APPDATA%\demiurgos\data-root.json`
  (`start-demiurgos.ps1`, `install-demiurgos.ps1`), but `data_root._config_dir()`
  uses `platformdirs.user_config_dir("demiurgos")`, which on Windows returns
  `%LOCALAPPDATA%\demiurgos\demiurgos`. Evidence from the migration: the observed
  path was `C:\Users\lul\AppData\Local\demiurgos\demiurgos\data-root.json`.
  On Windows `pointer_path()` must return `%APPDATA%\demiurgos\data-root.json`;
  POSIX keeps `platformdirs` (`~/.config/demiurgos`).

- **S3 — the system launcher path must resolve to a launcher that exists.**
  `api_server._system_launcher_path()` returns `<code root>/scripts/start-demiurgos.ps1`
  for a dev checkout, but the repo ships `scripts/start-demiurgos.sh` (POSIX) and
  the Windows launchers at the repository root. Live evidence:
  `System launcher missing at C:\Users\lul\projects\demiurgos\scripts\start-demiurgos.ps1;
  /api/system restart/shutdown will fail closed`. In a dev checkout the resolver
  must prefer `<code root>/scripts/<launcher>` when present and otherwise fall
  back to `<code root>/<launcher>`. The installed layout keeps
  `<install root>/current/scripts/<launcher>`.

## Tasks

| ID | Spec | Route | Status | Commit |
|----|------|-------|--------|--------|
| T1 | S3 | inline | done | ed5642c2 |
| T2 | S2 | inline | done | 8b212551 |
| T3 | S1 | inline | done | 5e80a035 |

Route: inline. One understood change per task, each with its focused test; the
three defects share one root cause (assuming POSIX) but have disjoint edit
surfaces.

## Log

- L1 (verbatim): "ok una pregunta, todos los errores que sucedieron al migrar a windows, pasarian igualmente si hacemos una instalacion limpia desde el repo de guihub en otra pc con windows?"
- L2: "ok pero necesitamos poder actualizar en github, no lo crees?"
- L3: "vamos con tu recomendacion" — decision: runtime interpreter resolution for S1, one PR with three commits, push `feat/edit-last-message` first (done: 4eff1763 on origin).
- Risk: item 1 (persisted data-root pointer resolution) and item 3 (contracts shared with the PowerShell launchers) — an independent verifier runs after the change's own checks.
- L4 (discovery, 2026-12-09; CORRECTED 2026-12-10): the original note claimed the payload ships no Windows launcher. That was wrong, and it came from reading `payload_manifest.json` alone. The manifest is the derived allow-list, not the whole payload: release.yml adds explicit extras on top, and the Windows launcher is one of them since AUD-03 — `cp start-demiurgos.ps1 "$stage/scripts/start-demiurgos.ps1"` on the POSIX assembly (lines 146-150, allow-list entry at 166) and `$launcherDest = ... 'scripts/start-demiurgos.ps1'` on the Windows assembly (lines 261-264, allow-list at 279). The installed payload carries the launcher exactly where `_system_launcher_path()` looks, so there is no packaging gap and nothing to fix. L4 is closed.
- L5 (verification, 2026-12-09): RED observed on the three touched files (5 failures). GREEN: 52 passed, 8 skipped. Full wiki suite compared file-by-file against `origin/master` in a separate worktree: baseline 40 failed / 373 passed, branch 39 failed / 374 passed over the same 15 files — zero regressions, and `test_installer_contract.py::TestWindowsPsLauncherHermesAbsent::test_powershell_stack_serves_without_hermes` starts passing because the launcher now resolves. The 39 remaining failures are pre-existing Windows/environment failures (unprivileged symlinks, installer fixtures that need the release channel, tests that assume an installed layout).
- L6 (verifier, 2026-12-09): the first L5 measurement was taken from truncated output and missed `test_assistant_graph_gate.py::test_merge_preserves_extra_entry_keys`, which asserted the old no-op merge. Corrected in 4e216bb0. The verifier also found the installed-layout fallback contradicting S3 (fixed in 12a0ca83, now pinned by a test) and stale docstrings (fixed in ee1d069f). Re-measured on the COMPLETE suite: master 43 failed / 5383 passed, branch 41 failed / 5389 passed — zero regressions, two tests fixed (`TestWindowsPsLauncherHermesAbsent`, `test_system_launcher_uses_current_after_an_update`). A UTF-8 BOM introduced in the launcher test was stripped.
