# Assistant organises world files (create folders / move / rename) — with approval

Objective: the Demiurgos assistant can propose creating folders and moving/renaming `.md` files inside a world; the author reviews a structural preview in the central panel (same surface as the Diff) and approves; only then does the server revalidate and apply atomically with a single-use token and undo. Branch `feat/assistant-organize-files`; delivery as work-unit commits; tests `pytest src/tools/demiurgos-suite/wiki/tests/ -q` and `cd frontend && npx vitest run`.

## Specs

**S1 — Assistant proposes organisation, never writes.** Owner, verbatim: *"la creacion de carpetas y la organizacion de archivos deberia ser algo que si que podria hacer. Al final es un Asistente y tiene que ASISTIR al usuario, no lo crees?"* and *"que no tenga permisos para borrar datos de manera autonoma me parece perfecto, ni tampoco crear fichas sin la aprobacion previa"*. One product MCP tool `propose_structure_change(moves, create_folders, rationale, mundo)` creates a validated pending proposal (never writes world files, never deletes) and appends prompt guidance: call it only on an explicit author request; never claim the change was applied.

**S2 — Fixed scope and defaults (Owner: "fijalas").** Same world only; allowed sections `lore`, `personajes`, `referencias`; moves stay within the same section; only regular `.md` files and directories whose subtree contains only regular `.md` files (no symlinks anywhere in the subtree); reject dotfiles/hidden names, section roots, cross-section moves, control/Windows-invalid characters, Windows reserved names, trailing dots/spaces, non-NFC text; case-insensitive collision check; max 100 operations, max 200 affected files, max path length 240, max component length 100, max folder depth 8; no delete operation (rename is a move).

**S3 — One canonical path grammar and safe world resolution.** MCP and API share the same validation module. The MCP world segment must resolve to a direct, visible child directory of `mundos/` (single segment, no traversal, no hidden/reserved world) before any proposal is stored.

**S4 — Separate proposal store.** Structural proposals live in their own store (`<world>/.structure/proposals.json`), not mixed with ficha edit proposals and with no per-target dedupe; each proposal has a unique id and the server-computed digest of `{world, operations, base_digest}`. Pending proposal list and dismiss endpoints are independent from `/edits/*`. If the same world has pending edit and structural proposals, both stay visible.

**S5 — Structural preview in the central panel (same review surface as the Diff).** Owner: *"ese es precisamente el modo de uso que tenia en mi imaginacion"*. The author sees the resulting tree (new folders marked, moved files with `← origin`, counts `+N carpetas`, `N movidos`, `sin colisiones`), a truthful note about path-based references (no claim of rewriting links/media/history that is not implemented), and Rechazar / Aprobar cambios. Reject calls dismiss (not local-only). Stale/approval errors show a clear error state with Aprobar disabled. Applied state shows the summary and a "Deshacer" action. The assistant sidebar lists all pending structural proposals after a turn as cards ("Ver propuesta"), not just the first pending edit.

**S6 — Approval integrity.** Approval requires a trusted principal; `confirmation` only signs the stored proposal by `proposal_id` (never a client-supplied operation list); token is single-use, TTL-bound, bound to principal + world + proposal id + proposal digest; apply re-reads the stored proposal, revalidates the whole plan and base digest under a cross-process world lock, and consumes the token only when the binding matches.

**S7 — Atomic apply, rollback and undo.** Apply is all-or-nothing: a durable journal records the steps; on any failure the already-applied steps roll back (moves reversed, created folders removed if empty) and the proposal stays pending; on success the journal is archived to the applied history (bounded), pending proposal removed, `_order.json` entries rewritten for affected sections, API graph cache invalidated, and the MCP index refreshes (watchdog handles moved files/directories). `POST /structure/undo` requires its own confirmation token, verifies the world still matches the recorded post-state, reverses the operations, updates the order manifest and invalidates the graph; it refuses with 409 when the world changed.

**S8 — Honest consequences.** Order-manifest paths are updated and both graph indexes refresh. Path-based references that are not rewritten (portada/media/history buckets) are stated in the preview, not silently promised. History buckets stay per-path; this limitation is documented.

**S9 — Fail-open reads.** Pending list/dismiss/confirm/apply failures never crash unrelated routes; corrupt store behaves as empty; MCP tool returns a structured error, never raises, and never writes world content.

**S10 — Integration and progress.** Endpoints, MCP tool and prompt guidance work with the existing assistant turn flow; sidebar fetches pending structural proposals after each turn (and on mount in the editor); `onEditProposal`/Diff flow unchanged. Docs (README ES/EN) updated. Tests observe RED before each behaviour and then GREEN.

## Tasks

| ID | Task | Specs | Route | Status | Commit |
|---|---|---|---|---|---|
| T1 | `structure_proposals.py`: path grammar, world resolve, proposal store, base digest, validate/plan/apply/rollback/undo, order manifest, world lock + tests | S1-S3, S4, S6-S9 | inline | done | `7dbb196` |
| T2 | API routes (`/structure/proposals`, `/dismiss`, `/confirmation`, `/apply`, `/undo-confirmation`, `/undo`) + prompt guidance + tests | S4-S7 | inline | done | `f1dc6ea` |
| T3 | MCP tool `propose_structure_change` + graph watcher `on_moved` + tests | S1, S3, S7 | inline | done | `f1dc6ea` |
| T4 | Frontend: API/types, sidebar proposal cards, structural preview in central panel, i18n, tests | S5, S10 | inline | done | `d5b2428` |
| T5 | Docs + full suites + differential check + work-unit commits | all | inline | done | `1c975c7` |

## Log

**L1 (original request, verbatim):** "estoy en Demiurgos y me acabo de dar cuenta de algo y es que la herramienta no tiene capacidad para crear carpetas ni para mover archivos [Image 1] esto fue decision de producto en algun momento verdad? esas son funciones agenticas que me parecen demasiado utiles. Ok, que no tenga permisos para borrar datos de manera autonoma me parece perfecto, ni tampoco crear fichas sin la aprobacion previa. Pero la creacion de carpetas y la organizacion de archivos deberia ser algo que si que podria hacer. Al final es un Asistente y tiene que ASISTIR al usuario, no lo crees?"

**L2 (verbatim):** "ko y donde se veria que cambiaria? vale la pena hacer una pantalla central para eso? en donde se apruebe ese tipo de deciiones de manera explicita como ya se hace con el diff?"

**L3 (verbatim):** "ese modal sdonde se ve? no me quedo claro"

**L4 (verbatim):** "bueno, ese es precisamente el modo de uso que tenia en mi imaginacion hace rato pero lo describí mal. Ahora, quiero que me dibujes lo que se veria en el panel central para hacerme una idea de como quedará"

**L5 (verbatim):** "si, para navegarlo"

**L6 (verbatim):** "si, me parece bien. Ahora antes de lanzar el codigo quiero que dos agentes paralelos hagan un premortem de esta funcionalidad para ver donde se rompe antes de que la creemos. Al manejar archivos creo que es facil que se cometa algun error o se pase algo por alto y eso es algo que no quiero que suceda en produccion"

**L7 (verbatim):** "no me pases el borrador pero fijalas. Y con todo esto que podria pasar ahora si programalo"

**L8 (design decisions locked, 2026-12-23):** Contextual approval in the central panel (same place as the Diff), no central inbox. Structural preview, not text Diff. Fixed premortem defaults: same world; sections `lore`/`personajes`/`referencias`; same-section moves; regular `.md` files and `.md`-only directories; no symlinks/dotfiles/section roots; all-or-nothing with journal; undo; caps (100 ops / 200 files / path 240 / component 100 / depth 8); separate proposal store; server-bound digest/token; truthful preview. One atomic MCP tool (`propose_structure_change`) instead of separate create/move tools so create-folder + moves into it are one reviewable plan.

**L9 (premortem findings, 2026-12-24):** two independent explore agents converged on: unauthenticated `/move`; confirmation signing client content; non-atomic apply/token-before-durable-success; MCP world traversal; symlink/case/Unicode/reserved path gaps; proposal dedupe hiding edits; stale separate MCP index without `on_moved`; order-manifest/history/media coupling; multi-tab `since` races. Full report in Engram `assistant/organizacion-premortem`.

**L10 (implemented + verified, 2026-12-24):**

- T1 `structure_proposals.py` (`7dbb196`): canonical path grammar shared by MCP/API (`validate_path`, `resolve_world_dir`); fixed scope (lore/personajes/referencias, same-section `.md`/`.md`-only moves, caps 100 ops / 200 files / path 240 / component 100 / depth 8); separate `.structure/proposals.json` + applied history + journals; base/post digests; cross-process world lock; all-or-nothing apply with rollback; order-manifest rewrite; undo validated against recorded post-state. Tests: 35 passed.
- T2 (`f1dc6ea`): `/api/{mundo}/structure/{proposals,dismiss,confirmation,apply,undo-confirmation,undo}`; principal required on every mutation; token bound to principal+world+proposal+digest and burned only after apply/undo success; stale world → 409; API graph cache invalidated; `_STRUCTURE_PROPOSAL_GUIDANCE` appended to the assistant prompt. Tests: 7 passed.
- T3 (`f1dc6ea`): MCP `propose_structure_change` (never writes; structured errors; safe world resolution); `graph_indexer._handle_moved` + watchdog `on_moved` refresh files and rebuild directories. Tests: 4 passed.
- T4 (`d5b2428`): `api/structureProposals.ts`, `StructureReview.tsx` (structural preview: counts, resulting tree, new/created folder, `← origin`, solo cambios/ver todo, truthful path-reference notice, stale error, applied + Deshacer), assistant sidebar pending cards (all pending, not just first), WikiEditor central-panel integration (same surface as the Diff), neutral ES/EN i18n. Tests: `StructureReview` 7 + sidebar 116 passed; `tsc --noEmit` clean; build OK.
- T5 (`1c975c7`): README ES/EN updated; payload manifest regenerated (202 payload files, includes `structure_proposals.py`, `fcntl`, `msvcrt`). Checks: full backend `5807 passed, 47 skipped`; full frontend `142 files / 1915 tests passed`; differential against base `a31c579` on shared surfaces (`test_propose_ficha_edit.py` + `test_graph_indexer.py`: 38/38; `test_api_server.py -k "move or edits"`: 34/34) matched; `scripts/check_assistant_graph.py` PASS (2 warnings; live B/C still need a live request).
- Risk lines: T1/T2/T3 = item 1 (stored data / irreversible moves; guarded by digest+token+lock+journal+rollback+tests); item 6 covered by new tests. T4 = none (presentation only). High-risk commits kept separate (`7dbb196`, `f1dc6ea`; UI `d5b2428`).
- Known limits (stated in preview): path-based references are not rewritten (portada/media/history buckets); only `.md` files and `.md`-only folders inside the three content sections, same-section moves. Live acceptance pending: a real assistant turn calling `propose_structure_change` and showing the review; requires the running app + assistant model call.
