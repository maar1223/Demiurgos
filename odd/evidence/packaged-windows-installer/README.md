# Packaged Windows installer prototype — evidence

Branch: `feat/faster-windows-install` (from `fix/fresh-install-assistant-world-names` @ `fed868e`,
which descends from `feat/packaged-windows-installer` @ `97fcd98` and
`feat/slim-hermes-runtime` @ `4e0d168`).
Date: 2026-12-26. Scope: single-block offline `.exe` prototype (unsigned) with a
classic next-next WinForms wizard and progress bar, now installing a **prebuilt
relocatable tree** instead of running the dependency installers on the user's
machine. The payload uses the app code with the local-dev session-status and
friendly world-name fixes plus the ISO region selector rebuild.

## Result

- Executable on the clean VM Desktop: `C:\Users\autor\Desktop\Demiurgos-Instalador.exe`
  (built as `Demiurgos-Instalador-Fixed.exe`)
  - size: `351,792,069` bytes (~336 MiB)
  - sha256: `99d93be976a80a22f9b4e91d916ea2c32a2ee04dee38accc57d7e69172da77b4`
- Clean VM snapshot: `lab-ready-spice` (Windows 10 + SSH lab + SPICE guest tools +
  vioserial driver + vdagent autostart, no Demiurgos, no `Documents\Demiurgos`,
  `LongPathsEnabled=0`, Desktop only has the `.exe`). Original `lab-ready`
  snapshot is kept as a backup without the clipboard tooling.

## Fast prebuilt-tree payload

- Template root uses a neutral placeholder `C:\DemiurgosTemplate`; the installer
  rewrites paths (raw, JSON-escaped and forward-slash forms) and the Hermes
  install-state key hash for the actual `<install root>` at install time.
- Payload tree (~967 MiB, ~23.6k files, zipped payload 336 MiB):
  - `app/0.20.0` (source + `frontend/dist` with region selector + `.venv` with
    the mandatory/optional app wheels already installed; `requirements.lock`
    included; broken console-script `.exe` wrappers removed).
  - `python/` (managed CPython 3.12.8, 57 MiB).
  - `hermes-agent/` (pruned runtime source + fork lock files `uv.lock`,
    `pm/uv.lock`, `flake.lock`; `.hermes/bin` launchers are re-minted at the
    real path during install).
  - `hermes/tools/` (prebuilt tool store, 346 MiB: CPython 3.14.9, ffmpeg,
    ripgrep, uv) and `hermes/installs/8b5c35750a2b4f8d/` (prebuilt dependency
    environment 249 MiB + `pm-runtime` + `facts.json`/`inputs/.project-root`,
    relocated to the real key by `pm.environments.install_key`).
  - `hermes/config.yaml` (placeholder graph-MCP command; merged by core at install).
  - `channel.json`, `install-offline.ps1`, `template-meta.json`.
- No `uv`, `pm.cli`, wheel extraction or `.venv` creation happens on the target
  machine. Build-time orphans (`__pycache__`/`*.pyc`, lock files were accidentally
  excluded in the first fast build and then restored; the `.hermes/bin` launchers
  and `requirements.lock` are restored/regenerated).
- `template_key` = `8b5c35750a2b4f8d` (sha256 of `C:\DemiurgosTemplate\hermes-agent` prefix).
- `install-offline.ps1` creates the `current` junction, refreshes Hermes
  activation-input stamps (`inputs/uv.lock` etc.), copies project `uv.lock` to
  each environment `workspace/uv.lock`, re-mints the Hermes launchers with the
  real store Python path, then runs the core installer twice: `DEMIURGOS_SEED_ONLY=1`
  for data-root seeds, and the idempotent `alreadyCurrent` path for shortcuts,
  Add/Remove entry, auto-start task, graph-MCP merge and repair. Progress events
  are neutral, non-technical Spanish.

## Installer flow

- `DemiurgosSetup.cs` is a WinForms wizard (`/target:winexe`, `/codepage:65001`,
  `/win32manifest:app.manifest` with `requireAdministrator` so it can enable
  `LongPathsEnabled` before extraction on a clean Windows). It extracts the
  embedded payload directly into `<install root>\.setup-<id>` using `tar.exe`,
  then runs `<stage>\install-offline.ps1 -PayloadDir <stage> -InstallRoot <root>
  -ProgressFile <file>`. Auto test mode is `DEMIURGOS_WIZARD_AUTO_RESULT`.
- The `.exe` is `stub + payload.zip + 8-byte length + "DMGSFX01"`.
- Build assembly is evidence-driven: prebuild a reference tree on the VM,
  extract/relocate/clean on the host to `fast-payload`, `zip` payload, compile
  the stub on the VM with `csc`, and append stub + payload + footer.

## Verification

### Clean-VM install (snapshot `lab-ready-spice`, cold boot, `LongPathsEnabled=0`)

- Wizard exit `0`, result `0`, elapsed **370.9 s** on a freshly booted snapshot
  (Windows/Defender first-run scanning adds to the raw extraction time; the
  earlier warm isolated install of the prebuilt tree measured **169.9 s**).
- `LongPathsEnabled` before `0` → after `1`.
- Installed root: default `%LOCALAPPDATA%\Demiurgos`; seed tree, Desktop shortcut,
  API `/health` 200 (`worlds_available:true`), gateway `http://127.0.0.1:8642/health`
  200 (`{"status":"ok","platform":"hermes-agent"}`), `demiurgos-gateway.err.log`
  contains no `out of sync`.
- Served frontend asset `assets/index-DNhbRvNN.js` (region selector).
- `POST /api/auth/local-dev/session` → 200; session status `authenticated:true`,
  `enabled:false`; `GET /api/profile/assistant` 200; `GET /api/locale` 200;
  `POST /api/worlds {"name":"Mundo de Prueba"}` → 201 `mundo-de-prueba`
  (world persisted in the data root).
- Required Hermes locks present after install (`hermes-agent/uv.lock`,
  `pm/uv.lock`, workspace `uv.lock`, `inputs/uv.lock`, `current/requirements.lock`).

### Relocation test (different root with spaces, warm VM)

- Installed to `C:\Users\autor\Prueba Rapida\Demiurgos` with data root
  `C:\Users\autor\Prueba Rapida\Datos`: wizard result `0` in `169.9 s`;
  `pyvenv.cfg`/`facts.json`/`config.yaml` all rewritten to the new root and new
  Hermes key `9799075a322a70e2`; `hermes.exe --version` reports the new install
  directory; API `/health` 200, assistant 200, world creation normalized,
  graph-MCP command points to the relocated app python.

## Known prototype gaps

- Not Authenticode-signed (SmartScreen warning expected).
- Payload assembly is manual/evidence scripts (no checked-in production builder
  yet); the `.exe` itself is not committed.
- Version label is `0.20.0`; signing key/prototype channel unchanged.
- First install on a cold Windows includes Defender scanning of ~967 MiB; warm
  repeat installs are much faster. Further savings (e.g. deduplicating the
  Hermes workspace copy, removing debug PDBs) are possible but not shipped yet.
- Pre-existing on this VM: `pymupdf`/`fitz` import fails with missing
  `msvcp140.dll`; unrelated to the installer.
