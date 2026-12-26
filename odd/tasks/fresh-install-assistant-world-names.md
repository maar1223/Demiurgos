# Fresh-install assistant settings + friendly world names

Branch: `fix/fresh-install-assistant-world-names` (from `feat/packaged-windows-installer` @ `97fcd98`).
Delivery: local work-unit commits; push/PR/release remain Owner decisions.
Runner: pytest `.venv/bin/python -m pytest`, frontend `npm test` / `npm run typecheck`.

## Specs

- **S1 (Owner bug 1, verbatim report).** "Assistant does not work and cannot be configured from the start (`Perfil → Conexiones`: card shows `Asistente no configurado` and red `No se pudo cargar la configuración`)." On a fresh install, the assistant must be configurable; `Perfil → Conexiones → Asistente de Demiurgos` must load and allow saving provider/model/key.
- **S2 (Owner bug 2, verbatim report).** "World-name creation rejects names not matching the strict slug format (`[A-Za-z0-9_-]+`); Owner expects automatic normalization." Friendly names with spaces/accents/punctuation must normalize automatically instead of being rejected (e.g. `Mi Mundo` → `mi-mundo`, `Café del Sur` → `cafe-del-sur`), while existing safe paths/traversal rules (`..`, `/`, `\`, hidden/`_`-prefixed, reserved `Ideas`/`trash`) stay rejected.

## Tasks

- [x] T1 / S1 — Backend `GET /api/auth/session/status` resolves the active local-dev session even with the vault OFF (`authenticated` true after AuthGate starts the loopback session; `enabled` stays `_vault_active()`). Commit `161b6a4`.
- [x] T2 / S2 — `normalize_world_name` keeps safe names verbatim and slugifies friendly input; create/rename/package import share it; frontend `worldName.ts` mirrors it for package import validation and rename returns `new_name`. Commit `837b691`.

## Log

- L1 (Owner report, from session checkpoint): (1) assistant does not work / cannot be configured on fresh install — `Perfil → Conexiones` shows `Asistente no configurado` and red `No se pudo cargar la configuración`; (2) world-name creation rejects names not matching `[A-Za-z0-9_-]+`; Owner expects automatic normalization.
- L2 Evidence: Root cause S1 — fresh install runs `DEMIURGOS_AUTH_MODE=local-dev` with vault OFF; `_session_status` only resolved sessions when `enabled` (`_vault_active()`) was true, so `authenticated=false` was reported even though AuthGate had started the loopback local-dev session. Profile panels gate their `/api/profile/assistant` and `/api/idea-capture/status` fetches on `authenticated` and fell into the load-error UI. Fix: resolve `_session_for_request(request)` unconditionally; regression test in `test_api_server_auth_default.py`.
- L3 Evidence: S2 — `normalize_world_name` previously rejected any value outside `[A-Za-z0-9_-]`. Now safe values are preserved verbatim (existing case/underscore identities survive) and friendly values are NFKD-folded, ASCII-filtered, lowercased and hyphen-joined. Unsafe paths/traversal/hidden/reserved are rejected before and after normalization. Tests: `test_okf_contract.py`, `test_api_server.py`, `test_world_package.py`, `frontend/src/__tests__/worldName.test.ts`, `WorldImportExport.test.tsx`.
- L4 Checks (host): targeted backend suites 772 passed (89s); full backend suite `.venv/bin/python -m pytest src/tools/demiurgos-suite/wiki/tests -q` → 5924 passed, 47 skipped, 1 failed (`test_skill_renderer.py::test_unsafe_world_token_falls_back_to_slug_and_flags`). That test used a friendly name (`Nueva Aldoria`) as the unsafe token; updated to use `Nueva/Aldoria` for the fallback case and added `test_friendly_world_scope_normalizes_without_fallback`; `test_skill_renderer.py` re-run → 28 passed (only the test changed after the full run). Frontend: `npm test` 151 files / 1976 tests passed; targeted 19 passed; `npm run typecheck` clean; `npm run build` ok (index-q3GrRSlq.js, index-DiLRc9HK.css).
- L5 VM verification (installed app at `C:\Users\autor\AppData\Local\Demiurgos\current`, patched files + rebuilt `frontend/dist` pushed and API restarted): served asset `assets/index-q3GrRSlq.js`; after `POST /api/auth/local-dev/session`, `GET /api/auth/session/status` → `{"mode":"local-dev","enabled":false,"authenticated":true,"label":"Local development user","provider":"local-dev"}` and `GET /api/profile/assistant` → 200 with config JSON (S1). `POST /api/worlds {"name":"Mundo de Prueba","lore_skeleton":false}` → 201 `{"kind":"created","name":"mundo-de-prueba"}` and folder created (S2); test world moved to trash and purged afterwards. Remaining cleanup verified: `/api/worlds` lists only the Owner's `mi-primer-mundo`.
- L6 Next: rebuild the packaged offline `.exe` payload with these fixes (and wizard UI if continued); push/PR/release still require explicit Owner approval.
