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
  (final v5i build: v5g stub with the full 7-size Demiurgos icon and
  `requireAdministrator` manifest + payload with the current `frontend/dist`,
  the fresh-install `model: {}` placeholder fix in `assistant_settings.py`,
  the Telegram capture wiring fix, the world-import staging ACL fix in
  `world_package.py`, the `.hermes/plugins/demiurgos-idea-capture` project
  plugin, core installers enabling it in `plugins.enabled`, and the
  idea_capture runtime compatibility fixes; "Abrir Demiurgos ahora" launches
  through the Least-Privilege auto-start task instead of running elevated)
  - size: `350,321,442` bytes (~334 MiB)
  - sha256: `ac5d6b8406f04e6c41a5bbb60ef4468db7e9f9fbc61ec0d72b04689028a63154`
- Clean VM snapshot: `lab-clean` (Windows 10 + SSH lab + SPICE guest tools +
  vioserial driver + vdagent autostart + the final installer + the complete
  `Marescalia-2026-12-24.zip` package (web sample export, sha256 `44b2eb9a…`)
  + VM key, no Demiurgos, no
  `Documents\Demiurgos`). Parent `lab-ready-spice` keeps the earlier clean
  baseline; original `lab-ready` snapshot is kept as a backup without the
  clipboard tooling.

## Progress implementation (v5)

- The extract phase no longer copies the payload to a temp zip and runs
  `tar.exe`. `DemiurgosSetup.cs` reads the zip straight out of the exe
  (footer `DMGSFX01`), extracts entries with `ZipArchive`, and reports real
  progress: bytes written (drives the bar, 0→75 %) and files done
  (`Extrayendo archivos (X de Y)`); elapsed time is shown separately as time
  only.
- Long path handling: `CreateDirectoryW`/`CreateFileW` via P/Invoke with a
  `\\?\` prefixed path, a `HashSet` cache for already-created directories,
  and an 8 KiB write buffer per file.
- v5 exe: 350,215,804 bytes, sha256
  `87ec42310d1a6ac22a4db8cbb862faeeb7974ca375aa4479afb29b412b23a7c0`.
  VM run: `rc=0`, `result=0`, elapsed **238.9 s**; progress log monotonic
  77→100; no VM error in the final run (the `Demiurgos-instalador-error.log`
  content is stale from an earlier run).
- Final v5b exe (Desktop): the v5 stub was recompiled with the real
  `docs/Logos-Demiurgos/dorado/03_ico_dorado/demiurgos.ico` (all 7 sizes; the
  earlier build had a single 32×32 icon) and `/win32manifest:app.manifest`,
  keeping the same payload tail (sha256 of zip+footer unchanged:
  `b0ff245943d5fc68962e8128c7eccfbba1eccab54f7188dd9a2693592ff91b2e`).
  Size `350,289,532` bytes, sha256
  `e0c9eda5c8d2f496381f671953e95fd989b7491d509889d18179708a0a380fd2`.
- Final v5c exe (Desktop): the v5b stub was kept and only the payload's
  `app/0.20.0/frontend/dist` was replaced with a fresh host build
  (`assets/index-CSRhh4bT.js`; old chunk files removed; 25,872 entries), so
  the installed app no longer ships the dead onboarding link, the "Pendiente"
  badge or the manual "Descubrir modelos" button. Size `350,290,867` bytes,
  sha256 `f8a65b59f4a58053c06aac7e6835d5abc5d7f701623aeef6e1368ad735ba2332`.
- Final v5d exe (Desktop): payload `app/0.20.0/frontend/dist` replaced again after
  the dark-default change (`assets/index-D_iCmu6r.js`; theme defaults to dark
  unless the user picks light). Size `350,290,654` bytes, sha256
  `f99cf7dad9fc47673994eabab660f50844eca18ddb643d87809f424174b3ab57`.
- Final v5e exe (Desktop): payload
  `app/0.20.0/src/tools/demiurgos-suite/wiki/assistant_settings.py` replaced
  after fixing the duplicate `model:` key on fresh installs (`model: {}`
  placeholder). Size `350,290,754` bytes, sha256
  `6bb7320b6202215e3be2c420bcdb7bd599589abc9cacd03e1e09f572db504470`.
- Final v5f exe (Desktop): payload updated with the Telegram capture wiring
  fix (`start-demiurgos.ps1` and `start-gateway.ps1` bridge
  `TELEGRAM_BOT_TOKEN` from the data-root `.env`; Windows `restart-assistant`
  action; `system_control.py` Windows `.ps1` dispatch; `idea_capture_ui.py` /
  `api_server.py` auto-restart on Telegram config save; `frontend/dist`
  rebuilt to `assets/index-LQZQcs_E.js` with the corrected panel copy).
  Size `350,292,637` bytes, sha256
  `f925fe88808cb8492d65542454b8b423feb4591dfd6d11bbf7c796dd4d1491e4`.
  Verified on the running VM: token only in `Documents\Demiurgos\.env`
  (removed from `hermes/.env`), normal boot via `Demiurgos-AutoStart`
  connected `telegram` (`Gateway running with 2 platform(s)`), and the
  launcher's `restart-assistant` action restarted only the gateway
  (new pid, API pid unchanged, port 8000 up) with Telegram reconnected.
  `lab-clean` still records v5e; the running VM holds the Owner's install.
- Final v5g exe (Desktop): v5g stub (wizard `LaunchApp` now triggers the
  Least-Privilege `Demiurgos-AutoStart` task and opens the browser via the
  shell, instead of starting the stack from the elevated wizard) + payload
  with `world_package.py` creating its staging dir with `mkdir` (inherits the
  parent ACL) instead of `tempfile.mkdtemp` (Windows protected DACL owned by
  the creating token; an elevated first run left imported worlds
  admin-owned, so a later normal launch hit WinError 5 on `lore/` and
  `/health` answered 500). Size `350,294,120` bytes, sha256
  `ee4da1d81e868fe89e5bd26592193b1b436f412383abf8aab9f71fa9a2ec9bb4`.
  Verified on the VM: `icacls ...\mundos\Marescalia /reset /T` restored the
  inherited ACL (`/health` 200, `/api/worlds` 200), and an elevated import
  through the fixed `world_package.py` produced a world with inherited ACLs
  (`protected=False`, `autor:FullControl` inherited).
- Final v5h exe (Desktop): payload adds the project plugin
  `app/0.20.0/.hermes/plugins/demiurgos-idea-capture/` (mandated in
  `payload_manifest.json`), both core installers merge
  `plugins.enabled: [demiurgos-idea-capture]`, the plugin preserves the
  bundled Telegram `env_overrides`/auth metadata and seeds Hermes'
  `allow_from`/`dm_policy` from `config/idea-capture.yaml`, `idea_capture`
  falls back to `ruamel.yaml` (Hermes runtime has no PyYAML), and the vision
  profile resolves `HERMES_HOME/config.yaml`. Size `350,321,211` bytes,
  sha256 `6c533374739d6d5c3ad150899fe534e3b059162e068e6449da4bfd034017cce4`.
  Verified on the VM: plugin loaded (`idea-capture mode: ai`), auth probe
  `allow_from=['1908667029']`, gateway `telegram connected` with 2 platforms.
- Final v5i exe (Desktop): `capture_adapter.py` additionally seeds the single
  authorized DM as Hermes `home_channel` (suppresses the one-time English
  "No home channel is set for Telegram" setup notice on first contact).
  Size `350,321,442` bytes, sha256
  `ac5d6b8406f04e6c41a5bbb60ef4468db7e9f9fbc61ec0d72b04689028a63154`.
- Clean baseline (`lab-clean`, 2026-12-26 17:38, shutoff, running): v5e exe,
  `Marescalia-2026-12-24.zip`, and `clave deepseek.txt` (62 bytes, sha256
  `1553e33dfc7b556805671da9ba6f1199a9cf27c994d2c5e01202676a1e494e71`) on the
  Desktop; no Demiurgos installed.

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
  embedded payload directly into `<install root>\.setup-<id>` by reading the
  zip out of the exe stream (`SegmentStream` window + `ZipArchive`); long
  path segments are created with the Win32 `CreateDirectoryW`/`CreateFileW`
  (managed `Directory`/`FileStream` reject the `\\?\` prefix on .NET
  Framework). It then runs `<stage>\install-offline.ps1 -PayloadDir <stage>
  -InstallRoot <root> -ProgressFile <file>`. Auto test mode is
  `DEMIURGOS_WIZARD_AUTO_RESULT`.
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
