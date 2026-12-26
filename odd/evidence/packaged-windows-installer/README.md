# Packaged Windows installer prototype — evidence

Branch: `feat/packaged-windows-installer` (from `feat/slim-hermes-runtime` @ `4e0d168`).
Date: 2026-12-26. Scope: first single-block offline `.exe` prototype; unsigned; built
from the current branch payload + the slim Hermes runtime (pin `d046ff99…`).

## Result

- Executable: `Demiurgos-Instalador.exe` (built as `Demiurgos-Instalador-Offline.exe`)
  - size: `388,978,998` bytes (~371 MiB)
  - sha256: `07dd2ff48b3b67a4d863b57d915cad2ca7fa2522b82877de5dd108c54a95f729`
  - clean VM location: `C:\Users\autor\Desktop\Demiurgos-Instalador.exe`
- VM state: `demiurgos-win` reverted to snapshot `lab-ready` (Windows 10 + SSH lab,
  no Demiurgos, LongPathsEnabled=0, 21.25 GB free). Only the `.exe` was placed on
  the Desktop; it was NOT run on the clean VM yet (Owner first look).

## Offline payload (inside the .exe, appended zip ~389 MB)

- App payload built from this branch: `demiurgos-app-0.20.0-windows-amd64.zip`
  (2.6 MiB, sha256 `c113c4504ef4de4ee94f2563123938e722aae947e34423d0d09acc103924fd1c`).
- App wheels for win_amd64 CPython 3.12 (downloaded on host from PyPI with
  `pip download --platform win_amd64 --python-version 3.12 --only-binary=:all:`):
  mandatory 45 wheels (56 MiB, `requirements.lock` + `pywin32==312`), optional
  29 wheels (68 MiB, `requirements-optional.txt`).
- Python 3.12.8 managed runtime (copied from the earlier normal install,
  `%LOCALAPPDATA%\Demiurgos\python`).
- Local signed channel: offline `SHA256SUMS` + `SHA256SUMS.minisig` signed with
  a prototype minisign key (public key `RWQdqd98tlup59btDeYDvHFjoEvPHzy81MKYGyicpPcD/TkvzJG1++bm`,
  not the production key), core scripts, payload, hosted `uv 0.5.24` zip,
  `uv-shas.env`, `tools/minisign.exe`.
- Hermes slim runtime archive: `hermes-runtime-d046ff9905b8.tar.gz` (23 MiB,
  sha256 `f1f9a8a75f8872598391912c4e2afc3550e2a9c10511d0ff5c4f78b7cb463c4d`).
- Hermes prebuilt tools store from the slim runtime test (`tools/facts.json` is
  `{{store}}`-templated, so it is relocatable): uv 0.13.5, CPython 3.14.9, ffmpeg
  9.0.1 gpl-shared pruned, ripgrep 15.2.0 (~345 MB uncompressed).
- Hermes wheels for Python 3.14 win_amd64: 98 wheels (58 MiB) resolved from the
  patched fork's `uv.lock` via `uv export --extra web --extra mcp --extra telegram
  --extra edge-tts` and PyPI JSON hash matching (`build_hermes_wheelhouse.py`).

## Installer flow

`DemiurgosSetup.cs` is a ~82 KB .NET Framework console stub compiled with the
built-in `csc.exe` (`/win32icon:demiurgos.ico`). The `.exe` is `stub + payload.zip +
8-byte length + "DMGSFX01"`. The stub extracts the payload with `tar.exe` to a
temp dir and runs `install-offline.ps1 -PayloadDir`.

`install-offline.ps1` works with no network:
1. Copies bundled Python 3.12 to `<install root>\python`.
2. Runs the repo's real core installer (`scripts/install-demiurgos.ps1`) against
   the local `file://` channel with `DEMIURGOS_HERMES_SKIP=1`,
   `UV_OFFLINE=1 UV_NO_INDEX=1 UV_FIND_LINKS=<app wheels>`, and a test minisign
   public key via `MINISIGN_PUBKEY`. The core installs the app, `.venv`, seeds,
   shortcuts, Add/Remove entry and auto-start task; `channel.json` is rewritten
   to the official channel base afterwards.
3. Extracts the slim Hermes archive to `hermes-agent`, copies the prebuilt tools
   store to `hermes/tools`, writes the declined-packages record, and runs the
   bundled CPython 3.14 `pm.cli install --tools-only --trust-recorded` plus
   `pm.cli install --extra web --extra mcp --extra telegram --extra edge-tts`
   with `UV_OFFLINE=1 UV_NO_INDEX=1 UV_FIND_LINKS=<hermes wheels>`.
4. Seeds `hermes/config.yaml` (`model: {}`) and `.env` (`API_SERVER_ENABLED=true`)
   and runs the same graph-MCP merge as the core.

## Verification before cleaning the VM

Run in a separate test root (`C:\Users\autor\FinalOfflineTest`, data
`FinalOfflineData`) so the production paths stayed untouched:
- exe exit code 0 in **400 s**; log showed all phases and `[Demiurgos] Listo`.
- Installed root: **1,260.5 MiB** (app + Python 3.12 + slim Hermes + profile).
- `mcp_servers.demiurgos-graph` wired to the installed app venv
  `mcp_launcher.py`, `disabled_toolsets: [browser, computer_use]`.
- App imports (`fastapi, pydantic, yaml, mcp`) OK; 135 app site-packages dirs.
- Gateway `/health` → 200 `{"status":"ok",...}`.
- `current/scripts/start-demiurgos.ps1 start` → API `/health` 200
  `{"status":"ok","worlds_available":true}` and gateway `/health` 200;
  stopped cleanly afterwards.

## Known prototype gaps

- Not Authenticode-signed (SmartScreen warning expected).
- Payload assembly is manual/evidence scripts (not yet a checked-in production
  builder or pinned channel asset); the `.exe` itself is not committed.
- Version label is `0.20.0` with the branch payload; the embedded channel uses a
  prototype signing key.
- Clean VM has `LongPathsEnabled=0`: running the `.exe` interactively will ask
  the one-time Windows UAC prompt via the core installer (same as install.cmd).
- Pre-existing on this VM/clean Windows: importing `pymupdf`/`fitz` fails with
  missing `msvcp140.dll` in **both** the original normal install and the offline
  install (VC++ runtime not installed); unrelated to the offline bundle.
