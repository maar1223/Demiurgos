# Official Windows installer as a single-block .exe

Feature: make official releases publish the packaged Windows installer `.exe`
(prebuilt relocatable tree + WinForms wizard with real progress) instead of
the channel bootstrap (`install.cmd` / `install.ps1` + app zip). Branch:
`feat/official-exe-installer` from `master`. Delivery: release `v0.22.0`
(Recomendado) after clean-VM verification.

Test runners: backend `pytest src/tools/demiurgos-suite/wiki/tests/`, frontend
`cd frontend && npm test`, release workflow dry run on `master`.

## Specs

- S1 (Owner correction, verbatim): "epa ya va, yo queria que ahora las versiones oficiales sean como el .exe que hicimos, no como antes. Para eso hicimos todo este trabajo en windows, no para dejar la version anterior"
- S2 (Owner decision, verbatim): "ok, vamos entonces segun tu recomendacion" — the `.exe` replaces `install.cmd`/`install.ps1` as the official Windows installer (website and updater); the old Windows bootstrap is no longer the official path.
- S3: The release workflow builds the Windows `.exe` on a Windows runner from the release's own artifacts: it installs the version into the neutral placeholder root `C:\DemiurgosTemplate` with the real core installer (from a hermetic channel built from the packaged app zip + pinned Hermes runtime archive + pinned uv), then assembles the payload (`app\<version>`, `python`, `hermes-agent`, `hermes\tools`, `hermes\installs\<key>`, `hermes\config.yaml`, `channel.json`, `install-offline.ps1`, `template-meta.json`), compiles `DemiurgosSetup.cs` with `csc` and icon/manifest, and combines `stub + payload.zip + length + DMGSFX01`.
- S4: The production builder lives in the repository (`windows-installer/` + `scripts/build-windows-installer.ps1`) and contains no VM-only or manual steps.
- S5: The publish job uploads the versioned installer `Demiurgos-Instalador-<version>.exe` plus its `.sha256` as assets of the `demiurgos-releases` GitHub Release (not the channel repo; it exceeds the 100 MB file limit), and keeps the existing channel files for POSIX.
- S6: The official Windows download path (README, ONE_SCREEN_GUIDE, website sync) points to the release `.exe` asset, not to the PowerShell one-liner.
- S7: A clean Windows VM installs from the published `v0.22.0` `.exe` offline-capable with the wizard, real progress, then boots API + gateway, the assistant reads the world, and the test world/key files are untouched.
- S8: The old channel bootstrap remains published only as fallback/compatibility; nothing in the official docs offers it as the primary Windows install.

## Tasks

- [ ] T1 / S3-S4 — Production builder script + canonical `windows-installer/` sources; verify on the VM against the current release channel.
- [ ] T2 / S3 — Release workflow job `windows-installer-exe` (hermetic channel + core install to `C:\DemiurgosTemplate` + builder + artifact) and new `hermes-runtime` artifact job.
- [ ] T3 / S5 — Publish the `.exe` + `.sha256` as release assets; keep channel publish for POSIX.
- [ ] T4 / S6 — Update README/docs/website download path to the release `.exe`; tests for workflow/docs contracts.
- [ ] T5 / S7 — Clean-VM verification from the published release; then release `v0.22.0`.

## Log

- L1 (Owner correction, verbatim): "epa ya va, yo queria que ahora las versiones oficiales sean como el .exe que hicimos, no como antes. Para eso hicimos todo este trabajo en windows, no para dejar la version anterior"
- L2 (diagnosis): `v0.21.1` published the old channel bootstrap (`install.cmd`/`install.ps1` + `demiurgos-app-*.zip`); the `.exe` existed only as a manual prototype in `odd/evidence/packaged-windows-installer/` (README: "no checked-in production builder yet") and was never built or published by the release workflow.
- L3 (Owner decision): "ok, vamos entonces segun tu recomendacion" — exe becomes the official Windows installer; release target `v0.22.0`.
- L4 (payload prototype on VM): installed `v0.21.1` with the real core installer into `C:\DemiurgosTemplate` (DEMIURGOS_HOME, v0.21.1 channel, no HERMES_SKIP): RC=0 in 507 s; tree has app/0.21.1 (265 MB), python (61 MB), hermes-agent (72 MB), hermes (654 MB: tools 362 MB, installs 293 MB, config.yaml), channel.json; install key `8b5c35750a2b4f8d` matches the evidence payload; 657 `__pycache__` dirs / 6186 `.pyc`; `.venv\Scripts` has 21 generated console `.exe` launchers besides python/pythonw.
- L5 (production builder + VM verification): moved `DemiurgosSetup.cs`, `install-offline.ps1`, `app.manifest` to `windows-installer/`; added `scripts/build-windows-installer.ps1` (stages app/<version>, python, hermes-agent, hermes/tools, hermes/installs/<key>, config.yaml, channel.json, install-offline.ps1, template-meta.json; excludes `__pycache__`/`*.pyc` via robocopy; drops console `.exe` wrappers and the template `.hermes\bin` launchers; compiles the stub with csc + icon + manifest; zips with tar.exe; assembles stub+zip+8-byte length+`DMGSFX01`). First VM run produced a 352,137,240-byte exe; its auto install failed at extraction (`error 123`) because tar.exe writes `./` entry names and DemiurgosSetup did not normalize them: fixed by stripping leading `.\` in `ExtractPayloadTo`.
- L6 (VM re-test + launcher note): recompiled stub against the same payload; auto install to `C:\Users\autor\OfficialTest` returned `EXE_RC=0 RESULT=0` in 299 s; venv python OK (3.12.8, PyYAML 6.0.3), config rewritten to the real root, hermes installs key changed to `63bbdb7df9ca18bc`. `hermes.exe --version` still reported the placeholder root only because the test VM still had `C:\DemiurgosTemplate` present and Hermes' `_kept_shared_launcher` keeps a live foreign interpreter; the builder now removes the template `.hermes\bin` launchers so the target always re-mints them.
- L7 (release pipeline + docs): added `hermes-runtime` and `windows-installer-exe` jobs to `.github/workflows/release.yml` (hermetic channel from the packaged app zip + pinned runtime + pinned uv; real core install at `C:\DemiurgosTemplate`; builder; upload `windows-installer` artifact); publish uploads versioned `Demiurgos-Instalador-<ver>.exe` + `.sha256` and stable `Demiurgos-Instalador.exe` + `.sha256` beside the release on `demiurgos-releases`. README.md, README.en.md and ONE_SCREEN_GUIDE point Windows to `releases/latest/download/Demiurgos-Instalador.exe`. Website PR `maar1223/demiurgos-web#1` swaps the panel download to the exe and removes the legacy `.cmd`.
- L8 (tests): `test_official_exe_installer.py` 5 passed; `test_installer_contract.py` 156 passed, 5 skipped; payload manifest fresh; release.yml YAML parses.
