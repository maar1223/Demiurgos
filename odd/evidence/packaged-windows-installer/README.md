# Packaged Windows installer prototype — evidence

Branch: `fix/fresh-install-assistant-world-names` (built on `feat/packaged-windows-installer` @ `97fcd98`,
which sits on `feat/slim-hermes-runtime` @ `4e0d168`).
Date: 2026-12-26. Scope: single-block offline `.exe` prototype (unsigned) with a
classic next-next WinForms wizard and progress bar; payload built from the
current branch (includes the local-dev session-status and friendly world-name
normalization fixes) plus the slim Hermes runtime (pin `d046ff99…`).

## Result

- Executable on the clean VM Desktop: `C:\Users\autor\Desktop\Demiurgos-Instalador.exe`
  - built as `Demiurgos-Instalador-Wizard.exe`
  - size: `389,008,344` bytes (~371 MiB)
  - sha256: `5501242eca413417c8709cb8d8619a5541fba53ff45eac9ffd6d2d949b25b5d8`
- VM state: `demiurgos-win` reverted to snapshot `lab-ready` (Windows 10 + SSH lab,
  no Demiurgos, no `Documents\Demiurgos`, `LongPathsEnabled=0`, Desktop empty except
  the `.exe`). Left unrun on the clean VM for the Owner's fresh install.

## Offline payload (inside the .exe, appended zip ~389 MB)

- App payload built from this branch: `demiurgos-app-0.20.0-windows-amd64.zip`
  (2,678,874 bytes, sha256 `c52c45bdfd87dfc33f2d87f6884382234c7ac1ced9e3aae3e41cd85960138282`,
  includes `api_server.py` `62763d83…`, `world_authority.py` `1d16ef02…`, and the
  rebuilt frontend asset `assets/index-q3GrRSlq.js`).
- Local signed channel: offline `SHA256SUMS` + `SHA256SUMS.minisig` signed with
  the prototype minisign key (public key `RWQdqd98tlup59btDeYDvHFjoEvPHzy81MKYGyicpPcD/TkvzJG1++bm`,
  not the production key), core scripts, payload, hosted `uv 0.5.24` zip,
  `uv-shas.env`, `tools/minisign.exe` (channel zip sha256 `fd34d495…`).
- App wheels for win_amd64 CPython 3.12 (mandatory 45 wheels + optional 29 wheels).
- Python 3.12.8 managed runtime (copied from the installed runtime).
- Hermes slim runtime archive: `hermes-runtime-d046ff9905b8.tar.gz` (23 MiB,
  sha256 `f1f9a8a75f8872598391912c4e2afc3550e2a9c10511d0ff5c4f78b7cb463c4d`).
- Hermes prebuilt tools store (uv 0.13.5, CPython 3.14.9, ffmpeg 9.0.1 gpl-shared
  pruned, ripgrep 15.2.0).
- Hermes wheels for Python 3.14 win_amd64: 98 wheels resolved from the patched
  fork's `uv.lock` via `uv export --extra web --extra mcp --extra telegram
  --extra edge-tts` and PyPI JSON hash matching (`build_hermes_wheelhouse.py`).

## Installer flow

`DemiurgosSetup.cs` is a WinForms wizard (`/target:winexe`, compiled with the
built-in `csc.exe`, `/win32icon:demiurgos.ico`) with Welcome → Confirm → Progress
→ Finish pages and a progress bar. `DEMIURGOS_WIZARD_AUTO_RESULT` switches it to
a non-interactive auto mode for tests (auto-start, writes `0`/`1` and exits).
The `.exe` is `stub + payload.zip + 8-byte length + "DMGSFX01"`. The stub
extracts the payload with `tar.exe` to a temp dir and runs
`install-offline.ps1 -PayloadDir ... -ProgressFile ...`; the script emits
`P|pct|msg`, `S|pct|cap|sec|msg` and `E|msg` progress events.

`install-offline.ps1` works with no network:
1. Copies bundled Python 3.12 to `<install root>\python`.
2. Runs the repo's real core installer (`scripts/install-demiurgos.ps1`) against
   the local `file://` channel with `DEMIURGOS_HERMES_SKIP=1`,
   `UV_OFFLINE=1 UV_NO_INDEX=1 UV_FIND_LINKS=<app wheels>`, and the prototype
   minisign public key via `MINISIGN_PUBKEY`. The core installs the app, `.venv`,
   seeds, shortcuts, Add/Remove entry and auto-start task; `channel.json` is
   rewritten to the official channel base afterwards.
3. Extracts the slim Hermes archive to `hermes-agent`, copies the prebuilt tools
   store to `hermes/tools`, writes the declined-packages record, and runs the
   bundled CPython 3.14 `pm.cli install --tools-only --trust-recorded` plus
   `pm.cli install --extra web --extra mcp --extra telegram --extra edge-tts`
   with `UV_OFFLINE=1 UV_NO_INDEX=1 UV_FIND_LINKS=<hermes wheels>`.
4. Seeds `hermes/config.yaml` (`model: {}`) and `.env` (`API_SERVER_ENABLED=true`)
   and runs the same graph-MCP merge as the core.

## Clean-VM verification (snapshot `lab-ready`, then reverted again)

Ran the new `.exe` from scratch in default paths via the wizard auto mode
(`DEMIURGOS_WIZARD_AUTO_RESULT`), elevated admin SSH session:
- wizard result `0`; progress events `P|1` → `P|100|Instalacion completada.`;
  installer log ended with `[Demiurgos] Listo`; installed root `1238.9 MiB`;
  desktop shortcut `Demiurgos.lnk` created.
- Installed `api_server.py` / `world_authority.py` hashes matched the branch;
  served asset was `assets/index-q3GrRSlq.js`.
- `POST /api/auth/local-dev/session` → 200; `GET /api/auth/session/status`
  → `{"mode":"local-dev","enabled":false,"authenticated":true,"label":"Local development user","provider":"local-dev"}`;
  `GET /api/profile/assistant` → 200 (assistant config loadable, bug fixed).
- `POST /api/worlds {"name":"Mundo de Prueba","lore_skeleton":false}` normalized
  to `mundo-de-prueba` (present in `GET /api/worlds`; bug fixed).
- `hermes/config.yaml` has `mcp_servers.demiurgos-graph` wired to the installed
  app venv `mcp_launcher.py` with `disabled_toolsets: [browser, computer_use]`.

After the test, the VM was reverted to `lab-ready` again, verified clean
(no install root, no `Documents\Demiurgos`, `LongPathsEnabled=0`), and only
`Demiurgos-Instalador.exe` was copied to the Desktop (size/hash verified).

## Known prototype gaps

- Not Authenticode-signed (SmartScreen warning expected).
- Payload assembly is manual/evidence scripts (not yet a checked-in production
  builder or pinned channel asset); the `.exe` itself is not committed.
- Version label is `0.20.0` with the branch payload; the embedded channel uses a
  prototype signing key.
- Clean VM has `LongPathsEnabled=0`: running the `.exe` interactively will ask
  the one-time Windows UAC prompt via the core installer (same as install.cmd).
- Pre-existing on this VM/clean Windows: importing `pymupdf`/`fitz` fails with
  missing `msvcp140.dll` in both the normal install and the offline install
  (VC++ runtime not installed); unrelated to the offline bundle.
