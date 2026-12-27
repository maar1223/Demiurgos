# Packaged Windows installer (.exe, offline single-block)

Feature: build a single-block Windows installer executable that carries the app payload, its Python/wheel closure, and the slim Hermes runtime so a clean Windows installs with no network download (GitHub Releases can host the asset; Authenticode signing is a later concern). Prototype/test deliverable: clean Windows VM and the `.exe` on its Desktop for the Owner's first look. Branch: `feat/packaged-windows-installer`. Delivery: local test branch; push/PR/release remain the Owner's decision.

## Specs

S1 — Owner request (verbatim): "ok, haz en .exe y hagamos una prueba. Limpia windows y deja el ejecutable en el escritorio primero para ver como va"

S2 — Owner context (verbatim, previous task): "crear un programa empaquetado para que todo se descargue en 1 solo bloque y para la instalacion ya todo esté en la pc y no se necesite descargar nada mas a parte. No lo crees? me parece que eso podria acelerar bastante mas el tiempo de instalacion de Demiurgos. Aunque tengamos que sacrificar lo de que windows no vea segura la instalacion de la herramienta"

S3 — The prototype `.exe` installs Demiurgos offline on clean Windows: app payload + Python 3.12 + app wheels + slim Hermes runtime (pruned archive + tools store + offline uv sync of minimal extras) with no network access; creates the account-level install root, `current`, desktop/Start Menu entries, data root seeds, Hermes profile + graph MCP wiring, and leaves the assistant runtime bootable.

S4 — Verification: run on the clean VM snapshot, confirm offline install completes and the app/gateway boot; leave the built executable on `C:\Users\autor\Desktop` on the cleaned VM for the Owner.

## Tasks

| ID | Task | Specs | Route | Status | Commit |
|---|---|---|---|---|---|
| T1 | Build offline bundle components (app payload current branch, app wheels, Python 3.12, runtime archive, Hermes tools store, Hermes wheels, minisign + local signed channel) | S3 | inline | done — see evidence README | pending commit |
| T2 | Offline installer script (core app install offline + Hermes offline setup + graph wiring) and self-extracting `.exe` wrapper | S3 | inline | done | pending commit |
| T3 | Offline install verification on VM (test root) | S4 | inline | done — exe rc 0 in 400 s; API+gateway /health 200 | pending commit |
| T4 | Revert VM to clean snapshot, leave `.exe` on Desktop, report size/result | S4 | inline | done — lab-ready, Desktop\Demiurgos-Instalador.exe 388,978,998 bytes | pending commit |

## Log

L1 (Owner request, verbatim): "ok, haz en .exe y hagamos una prueba. Limpia windows y deja el ejecutable en el escritorio primero para ver como va"

L2 (scope) — Branch `feat/packaged-windows-installer` from `feat/slim-hermes-runtime` (`4e0d168`). Prototype bundles are built for the existing app version 0.20.0 test flow; signing is not included in this first look.

L3 (result) — Built `Demiurgos-Instalador-Offline.exe` (388,978,998 bytes, sha256 `07dd2ff48b3b67a4d863b57d915cad2ca7fa2522b82877de5dd108c54a95f729`, self-extracting stub + payload zip). Tested offline in `C:\Users\autor\FinalOfflineTest` on `demiurgos-win`: exit 0 in 400 s; installed root 1,260.5 MiB; app imports OK; graph MCP wired; gateway `/health` 200; `start-demiurgos.ps1 start` API `/health` 200 (`worlds_available:true`) and gateway `/health` 200. Then reverted VM to snapshot `lab-ready` (no Demiurgos, LongPaths=0), copied the exe to `C:\Users\autor\Desktop\Demiurgos-Instalador.exe` (hash/size verified), and left it unrun for the Owner first look. Evidence scripts + README under `odd/evidence/packaged-windows-installer/`.

L4 (Owner request, verbatim): "si, y limpia la VM para poder instalar desde 0" — after the Owner's first install exposed the assistant-settings and world-name bugs (`fix/fresh-install-assistant-world-names`, commits `161b6a4`, `88d69e2`), rebuilt the payload from that branch with the WinForms wizard + progress bar (`DemiurgosSetup.cs`, `install-offline.ps1 -ProgressFile`). New exe `Demiurgos-Instalador-Wizard.exe`: 389,008,344 bytes, sha256 `5501242eca413417c8709cb8d8619a5541fba53ff45eac9ffd6d2d949b25b5d8`; embedded app payload sha256 `c52c45bd…`; channel zip `fd34d495…`. Clean-VM (`lab-ready`) auto-mode install returned result `0`, progress to 100%, installed root 1,238.9 MiB, desktop shortcut created; installed hashes match the branch, API `/health` 200, served asset `assets/index-q3GrRSlq.js`; local-dev session status `authenticated:true` and `/api/profile/assistant` 200; `POST /api/worlds "Mundo de Prueba"` normalized to `mundo-de-prueba`; Hermes config has graph MCP wired. VM reverted to `lab-ready` again (clean: no root, no `Documents\Demiurgos`, LongPaths=0) with the new exe on the Desktop. Evidence updated under `odd/evidence/packaged-windows-installer/` (`DemiurgosSetup.cs`, `install-offline.ps1`, `vm-build-wizard.ps1`, README).

L5 (fast prebuilt-tree iteration, Owner request "bueno, me interesa optimizar el tiempo de instalacion lo maximo posible..."): implemented on branch `feat/faster-windows-install`; see `odd/tasks/faster-windows-install.md` and updated evidence. Final exe `Demiurgos-Instalador-Fixed.exe` 351,792,069 bytes sha256 `99d93be976a80a22f9b4e91d916ea2c32a2ee04dee38accc57d7e69172da77b4`, verified clean (result 0, API+gateway healthy, locks restored, region selector asset) and relocated-root; VM left clean at `lab-ready-spice` with exe on Desktop.

