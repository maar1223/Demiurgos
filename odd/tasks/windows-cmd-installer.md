# Windows download installer (install.cmd)

Feature: a double-click `install.cmd` launcher for Windows, downloadable from the public website, replacing the copy-paste PowerShell blocks. Branch: feat/uninstall-and-reinstall (app) + main (website). Test runner: `pytest src/tools/demiurgos-suite/wiki/tests/test_installer_contract.py`; website `npm run check && npm test && npm run build`.

## Specs

- S1: `install.cmd` (repo root, ASCII, CRLF) is a thin readable batch launcher with an embedded PowerShell block after a whole-line marker `#PS_START#`. Double-click runs it; `DEMIURGOS_NO_PAUSE=1` skips the final pause for automation.
- S2: It requires no Scoop, git, Node or Python. If `minisign` is absent it downloads the pinned official build (`minisign-0.12-win64.zip`) and verifies its SHA-256 (`37b60034...9479`) before extracting `x86_64/minisign.exe` under `<install_root>\tools\minisign`.
- S3: It enables `LongPathsEnabled=1` when Windows ships it off, with one bounded UAC prompt that only writes that registry value (same contract as the core fix); declining fails with the manual command. It then delegates to the public bootstrap `install.ps1` from the channel (verifying signature + checksums as always).
- S4: Release workflow copies `install.cmd` to the public channel and attaches it to the GitHub release; CI parses the embedded PowerShell block with PowerShell 5.1; contract tests pin ASCII, no private repo URL, bounded elevation, pinned minisign hash and delegation.
- S5: Website `/instalar/` and `/en/install/` Windows panel shows a "Descargar para Windows" button pointing to `/downloads/Demiurgos-Installer.cmd` (a byte-identical copy served with `Content-Disposition: attachment`), steps, normal-warnings block (browser "not commonly downloaded" → Keep; SmartScreen "Windows protected your PC" → More info → Run anyway; single UAC for long paths), and keeps the PowerShell method as a collapsed advanced section. Website tests cover the download and link.

## Tasks

- T1 (S1-S3): `install.cmd` + fix marker split (whole-line regex). Route: inline. Verified in clean Windows VM: LongPaths 0→1, minisign auto-provisioned, bootstrap verified channel, 0.20.0 installed (`CHILD_EXIT=0`, Hermes skipped in fast run).
- T2 (S4): release.yml channel/release lists, ci.yml embedded PS parse, `test_installer_contract.py` (`TestWindowsCmdLauncher`). Route: inline.
- T3 (S5): website Windows panel download UI, warnings, copy ES/EN, CSS, `_headers`, `public/downloads/Demiurgos-Installer.cmd`, tests, docs. Route: inline. `astro check` 0 errors, build 10 pages, `npm test` 6/6.

## Log

- L1 (2026-12-25): "En vez de colocar los codigos que están en la powershell, que tan viable vez que en la seccion de instalar de la web dejemos un archivo ejecutable como ese CMD que tiene el fix..." → "hagamos que cualquiera pueda usarlo primero, que pueda instalar sin problemas con el .cmd y sin errores. Luego modifica la web para que refleje lo que ahora el usuario debe descargar con las instrucciones y advertencias para que no se espante si su sistema operativo le dice algo raro. Y luego con ese archivo (que manualmente yo habré descargado desde el link en la web) yo haré la instalacion de Demiurgos".
- L2: First VM attempt failed: the split marker `#PS_START#` also appeared in the batch command line, so PowerShell received the wrong slice. Fixed with an anchored whole-line split `(?m)^#PS_START#\r?$`; verified the extracted block parses in PS 5.1 and the full launcher then installed cleanly in the clean VM.
- L3: Website changes local, verified with `npm run check` (0/0/0), `npm test` (6/6), `npm run build` (10 pages); install.cmd copied byte-identically to `public/downloads/Demiurgos-Installer.cmd` and `_headers` forces attachment.
- L4 (2026-12-25): Website pushed to `origin/main` (commit `accef6a`; Cloudflare auto-deploy) and live `https://demiurgos.app/downloads/Demiurgos-Installer.cmd` verified HTTP 200 with `content-disposition: attachment` and SHA-256 `08372999071d344d97564dc2bf341af8af96929924f7baf6377b0d7befbd3e64` (byte-identical to repo); `/instalar/` serves the download button and warnings. App commit `a1bcc17` kept local on `feat/uninstall-and-reinstall` (no app release published). VM restored to clean `lab-ready` (LongPaths=0, no Demiurgos/Scoop, no downloaded files) for the Owner's manual install from the live link.
- L5 (2026-12-25): First full .cmd install in the clean VM failed in Hermes provisioning (`provision-hermes.ps1:118`: git not found) because the launcher had dropped the Scoop/git prerequisite. Fixed by auto-provisioning pinned official MinGit (v2.56.1.windows.2, 64-bit zip, SHA-256 verified) into `<install_root>\tools\git` when git is absent, setting `DEMIURGOS_GIT` and prepending its `cmd` dir to PATH; website warnings copy updated accordingly ("no instala Scoop ni Node; descarga sus propias herramientas verificadas").
