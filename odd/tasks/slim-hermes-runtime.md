# Slim Hermes runtime (pruned pinned archive + minimal extras)

Feature: reduce the Windows/Linux Hermes runtime install time and footprint by provisioning a pruned, product-built source archive with minimal extras instead of a full git checkout plus `setup-hermes` test environment. Branch: `feat/slim-hermes-runtime`. Delivery: work-unit commits on the feature branch; push/PR/release remain the Owner's decision. Tests: `python -m pytest src/tools/demiurgos-suite/wiki/tests/test_provision_hermes.py` and the installer/launcher suites; real install test on the Windows VM (`demiurgos-win`). Plan evidence: Engram `analysis/hermes-slimming-plan` (#4365).

## Specs

S1 — Owner request (verbatim): "ok me parece bien, pero esto lo podemos hacer en una rama de pruebas para asegurarnos de no romper algo por accidente? y hacer las pruebas de instalacion y demas con esos recortes y ver que todo funcione bien?" Implement the approved Hermes slimming plan on a dedicated test branch before any release/push decision.

S2 — Owner note for later (verbatim): "Aun asi me parece que la mejor opcion igualmente será crear un programa empaquetado para que todo se descargue en 1 solo bloque y para la instalacion ya todo esté en la pc y no se necesite descargar nada mas a parte. No lo crees? me parece que eso podria acelerar bastante mas el tiempo de instalacion de Demiurgos. Aunque tengamos que sacrificar lo de que windows no vea segura la instalacion de la herramienta" — recorded as a follow-up idea; NOT part of this task.

S3 — Runtime source is a pinned, product-built pruned archive fetched from the signed channel, not a git checkout: no `git` requirement, no `.git`, no MinGit on Windows. The archive carries `.demiurgos-pin` (the 40-hex pin); `--check`/boot verify the marker (legacy `.git` at the pin still accepted for existing installs). Download verifies the SHA-256 from the signed `SHA256SUMS` (env seam `DEMIURGOS_HERMES_RUNTIME_SHA256` for hermetic tests).

S4 — The pruned archive keeps runtime-required paths (`agent`, `gateway`, `hermes_cli`, `tools`, `plugins`, `pm`, `providers`, `locales`, `skills`, `assets`, `cron`, `scripts`, `tui_gateway`, `plugin-catalog`, top-level modules, `pyproject.toml`, `uv.lock`, `LICENSE`) and drops `tests`, `tests-js`, `apps`, `website`, `optional-skills`, `optional-mcps`, `ui-tui`, `web`, `contributors`, `evals`, `docs`, `docker`, `nix`, `.github`, `.git`.

S5 — Product build patches applied to the pinned fork tree at archive-build time (no fork push in this branch): Nodejs/Npm `optional = True`; ffmpeg pinned to BtbN `gpl-shared` artifacts for win32-x64/arm64 and linux-x64/arm64 (same version `9.0.1`/autobuild tag) with a `Ffmpeg.stage` prune of `ffplay`, docs/man/include/presets, win `lib` dev import libs and non-runtime posix lib files, keeping shared libs and license; `setup-hermes.{sh,ps1}` gain a Demiurgos runtime mode (`--demiurgos-runtime` / `-DemiurgosRuntime`) that installs `pm.cli install --tools-only` then `pm.cli install --extra web --extra mcp --extra telegram --extra edge-tts` and exits before test-environment/.env/shell/skills steps.

S6 — Provisioners (`scripts/provision-hermes.{sh,ps1}`) run the patched setup in Demiurgos runtime mode with the scratch HOME/env, seed the dedicated profile, record declined defaults (chromium, cua-driver), delete `$HERMES_HOME/cache/uv` after provisioning, and keep the existing isolation/pin/no_tools contracts. Existing installs at the pin with the launcher remain a fast path (seed declines + profile).

S7 — Windows `install.cmd` no longer provisions MinGit. `install-demiurgos.ps1`/`.sh` pass the channel base + verified `SHA256SUMS` path to the provisioner and remove `.staging` work dirs on successful installs (Windows parity with POSIX). Launcher/gateway boot checks recognize the new marker (and keep legacy `.git` detection).

S8 — Release workflow builds the pruned runtime archive into the channel tree (deterministic filename `hermes-runtime-<pin12>.tar.gz`) and publishes it; installer/boot tests remain green. Existing behavior that shares changed code stays green: dedicated-profile seed, world-reading MCP wiring, disabled toolsets, launcher suites, installer contract and hermetic Windows installer tests.

S9 — Verification includes the Windows VM: fresh/re-provisioned runtime with the cuts, measured time and footprint, gateway `/health`, assistant runtime usable, graph MCP wiring intact, `provision-hermes --check` OK, and staging/cache/tool leftovers absent.

## Tasks

| ID | Task | Specs | Route | Status | Commit |
|---|---|---|---|---|---|
| T1 | Build script for pruned pinned runtime archive + product patches | S3, S4, S5 | inline | done — builder + deterministic fixture tests | `5519923` |
| T2 | Rewrite provision-hermes.sh/ps1 for archive fetch/verify/marker + runtime-mode setup + cache cleanup | S3, S5, S6 | inline | done — archive flow verified, real Linux run 47.6s | `3ee80c5` |
| T3 | Core installers: pass URL base + SUMS, staging cleanup, drop MinGit from install.cmd, update launch/boot marker checks | S7 | inline | done | `3ee80c5`, `6fcd7c6` |
| T4 | Release workflow: build + include runtime archive in channel/release | S8 | inline | done | `5519923` |
| T5 | Tests: provisioner unit/behavioural probes, build-script tests, installer/contract/release tests | S3-S8 | inline | done — full suite 5919 passed, 47 skipped | `5519923`, `3ee80c5`, `6fcd7c6` |
| T6 | Windows VM real provisioning test + measurements + assistant/graph verification | S9 | inline | done — see L3 | `3ee80c5` |
| T7 | Docs: runtime runbook, install budget, releasing | S8, S9 | inline | done | — |

## Log

L1 (Owner request, verbatim): "ok me parece bien, pero esto lo podemos hacer en una rama de pruebas para asegurarnos de no romper algo por accidente? y hacer las pruebas de instalacion y demas con esos recortes y ver que todo funcione bien?

Aun asi me parece que la mejor opcion igualmente será crear un programa empaquetado para que todo se descargue en 1 solo bloque y para la instalacion ya todo esté en la pc y no se necesite descargar nada mas a parte. No lo crees? me parece que eso podria acelerar bastante mas el tiempo de instalacion de Demiurgos. Aunque tengamos que sacrificar lo de que windows no vea segura la instalacion de la herramienta"

L2 (plan approved) — Previous session's investigation (Engram `analysis/hermes-slimming-plan`, #4365) was approved: pruned pinned tarball (~23 MB vs 109 MiB git pack + 53 MB MinGit), minimal extras [web, mcp, telegram, edge-tts], no test-environment, node/npm optional, ffmpeg gpl-shared (72.9 MB vs 169.2 MB; pruned payload ~168 MB vs 427 MB), uv cache removal, `.staging` cleanup. Expected Hermes runtime ~2.42 GB -> ~690 MB, downloads ~-290 MB. Branch `feat/slim-hermes-runtime` created from `feat/uninstall-and-reinstall` HEAD `1afb8b2`.

L3 (execution + verification) — product patches live in `scripts/build_hermes_runtime.py` (applied at archive build time; no fork push in this branch): Nodejs/Npm `optional=True`, ffmpeg `gpl-shared` lock pins for win32-x64/arm64 + linux-x64/arm64 + `Ffmpeg.stage` prune, `setup-hermes.{sh,ps1}` `--demiurgos-runtime`/`-DemiurgosRuntime` mode. Built archive: 23 MiB, sha256 `f1f9a8a75f8872598391912c4e2afc3550e2a9c10511d0ff5c4f78b7cb463c4d` for pin `d046ff99…` (deterministic on repeated runs). Real Linux provision (`scripts/provision-hermes.sh`, local archive): 47.6 s, ffmpeg shared pruned to bin 688K + lib 169M, boot `/health` OK. Windows VM (`demiurgos-win`, fresh root `C:\Users\autor\DemiurgosSlimTest`, local HTTP channel): provisioner RC=0 in 406 s; total 692.8 MiB (hermes 624.2: ffmpeg 160.1, python 149.4, uv 31.1, ripgrep 4.4, environments 276.2, pm-runtime 2.9; hermes-agent 68.6); no `.git`, no cache/uv, no node/npm, no test-environment; `provision-hermes.ps1 -Check` exits 0; ffmpeg.exe shared runs and transcodes mp3 -> libopus; gateway boots and answers `/health` 200. Full pytest suite: 5919 passed, 47 skipped (includes new `test_build_hermes_runtime.py` + rewritten `test_provision_hermes.py`). Release workflow now builds and uploads `hermes-runtime-<pin12>.tar.gz` into the signed channel; `install.cmd` MinGit bootstrap removed; core installers pass URL_BASE + verified SUMS_FILE to the provisioner and clean `.staging` on Windows success paths.
Remaining for release (Owner decision): push branch/PR, publish; the release job builds the archive and signs SHA256SUMS (no manual pin bump needed). Follow-ups not in this task: packaged single-block installer (S2), fresh product profile does not yet write TTS command provider/menu/STT language; STT voice extra remains lazy.
