# Faster Windows offline install (prebuilt relocatable tree)

Branch: `feat/faster-windows-install` (from `fix/fresh-install-assistant-world-names` @ `fed868e`).
Delivery: local prototype branch; push/PR/release remain Owner decisions.
Runner: clean-VM install timings + pytest/pytest frontend for any app-side changes.

## Specs

- **S1 (Owner request, verbatim):** "bueno, me interesa optimizar el tiempo de instalacion lo maximo posible. Al final eso es UX. Normalmente en Windows los programas no tardan tanto en instalarse y eso es algo a lo que le pongo atencion ya que es literalmente la primera toma de contacto de los usuarios con Demiuros"
- **S2:** The optimized installer must work for any Windows user/machine, not just the VM: no dependency on the build machine's absolute paths. The installed result must keep the same behavior: app API/UI, assistant gateway + graph MCP wiring, Hermes profile, data-root seeds, Desktop/Start Menu shortcuts, Add/Remove entry, auto-start task, uninstall, and future in-app updates.
- **S3:** Keep the classic wizard with neutral, non-technical Spanish copy and a progress bar.

## Tasks

- [x] T1 / S2 — Analyze installed tree for absolute-path references/key hashes; identify relocation surface (pyvenv.cfg, activate scripts, Hermes config/facts/.project-root/finder/direct_url, Hermes launchers).
- [x] T2 / S1-S2 — Build prebuilt-tree payload + fast installer flow: wizard extracts to `<install root>\.setup-*`, enables LongPaths first (requireAdministrator manifest), script moves dirs on same volume, rewrites paths/key, re-mints Hermes launchers, refreshes activation stamps, reuses core seed-only + alreadyCurrent for shortcuts/uninstall/auto-start/graph MCP/data seeds.
- [x] T3 / S2 — Verify relocation to a different install root and clean-VM default install; confirm gateway health, assistant config, world creation, locks and served assets.
- [x] T4 / S1 — Rebuild the `.exe`, reset the VM clean, leave the new exe on the Desktop.

## Log

- L1 (Owner request, verbatim): "bueno, me interesa optimizar el tiempo de instalacion lo maximo posible. Al final eso es UX. Normalmente en Windows los programas no tardan tanto en instalarse y eso es algo a lo que le pongo atencion ya que es literalmente la primera toma de contacto de los usuarios con Demiuros"
- L2 (root cause of slow install): old offline installer extracted 389 MB payload to temp, then ran core `uv` venv + 45 app wheels, extracted slim Hermes runtime, copied 346 MB tools store, ran Hermes `pm.cli install` (98 wheels/env), then graph merge; installed tree ~1.05 GB / 35k files; slowest phases were both dependency installations plus write amplification.
- L3 (design): prebuild the install tree at build time (app `.venv`, Python 3.12, `hermes-agent`, `hermes/tools`, Hermes environment + facts, minimal config) with neutral placeholder root `C:\DemiurgosTemplate`; at install rewrite raw/escaped/forward-slash paths + Hermes key, re-mint Hermes launchers, refresh activation stamps, create junction, call core's idempotent path. Exclude state/secrets and pycache; drop broken app console `.exe` wrappers and unused `bin/uv.exe`.
- L4 (bug caught in verification): first fast template accidentally excluded every `*.lock`, stripping `hermes-agent/{uv.lock,flake.lock,pm/uv.lock}`, workspace `uv.lock` and `current/requirements.lock`; gateway reported `install out of sync (... uv.lock)`. Restored locks from the pinned fork source + repo `requirements.lock`, added stamp refresh and workspace lock copy. Gateway health 200 and no `out of sync` after fix.
- L5 (verification): warm isolated relocation install to `C:\Users\autor\Prueba Rapida\Demiurgos` (spaces, different key `9799075a322a70e2`): result `0` in **169.9 s**; `hermes.exe --version` showed the relocated dir; API 200, assistant 200, world `Mundo de Prueba`→`mundo-de-prueba`. Clean-VM cold-boot default install (`lab-ready-spice`, LongPaths 0→1): result `0` in **370.9 s**; API `/health` 200, gateway `127.0.0.1:8642/health` 200, served `assets/index-DNhbRvNN.js`, session `authenticated:true`, assistant/locale 200, world normalized, seeds/shortcut present, all locks present, no gateway out-of-sync.
- L6 (delivery): final exe `Demiurgos-Instalador-Fixed.exe` 351,792,069 bytes, sha256 `99d93be976a80a22f9b4e91d916ea2c32a2ee04dee38accc57d7e69172da77b4`; evidence updated under `odd/evidence/packaged-windows-installer/` (`DemiurgosSetup.cs`, `app.manifest`, `install-offline.ps1`, README). Clean VM snapshot `lab-ready-spice` includes SPICE clipboard tooling; VM reset to it with the exe on the Desktop.
- L7 (Owner follow-up after reviewing the wizard screens, **pending for the next installer version — do not lose**): the Welcome and Confirm screens have redundant copy. Welcome's header subtitle "Instalación sin conexión: todo lo necesario ya está incluido." is repeated in the body ("La instalación no necesita conexión a internet: todo lo necesario ya está incluido."), the body's "Windows puede pedir un único permiso de administrador" is stale after the `requireAdministrator` manifest (UAC now happens before the wizard), and Confirm repeats "La instalación es para el usuario actual y no usa internet." already covered on Welcome. Next pass: deduplicate header/Welcome/Confirm copy so each fact appears once, keep neutral non-technical Spanish, and keep the explicit task list on Confirm.
