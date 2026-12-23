# Importer review UX redesign

Objective: make the importer review screen ("Revisión y aprobación") novice-friendly in ordered units.
Branch: `feat/world-package` · Delivery: local work-unit commits, no push/PR · Checks: `cd frontend && npm test` (vitest), `npm run typecheck`.

## Specs

- **S1 — Breakpoints.** `tablet:` only applies 768–1199; at `desktop` ≥1200 the review grids fell back to one column. Checkpoint requirement: "Agregar `desktop:` en grids relevantes." Affected: source-kind options grid, review summary tiles, candidate detail and frontmatter `<dl>`, candidate detail `<dl>` col-spans, and the image placement row layout. Every grid that is multi-column on tablet stays multi-column on desktop.
- **S2 — Hierarchy and linear guidance.** The review screen stacked ~7 dense blocks and a novice could not see the next step. Required sequence (verbatim): "1 Revisa 2 fichas con datos faltantes → 2 Confirma destinos → 3 Aprueba e importa". Collapse advanced material (H1–H5 guide, technical details) and expose one clear primary action.
- **S3 — Human language and actionable issues.** Internal jargon must be replaced in the UI (both `es` and `en` catalogues): "Grupos de aprobación", "Contenido de fichas", "Requiere tu decisión", "diagnóstico completo revisado", "La aprobación se liga al diagnóstico…". OKF issues must not leak raw backend English/fields: today `"Entity of type 'evento' is missing a required minimum; expected one of: date, fecha, orden, temporal"` reaches the user; it must read like "A esta ficha de tipo Evento le falta una fecha" in `es` (and an English equivalent in `en`). Issue copy must be actionable: say what is missing and what happens (the candidate is only imported if its review group is selected). Assumption: inline field editing has no backend endpoint in this scope, so `dejar como borrador` is represented by leaving the candidate out of the selection (excluded from approval/import), with copy that says so honestly.
- **S4 — Destinations.** "separar por rama con nombres claros y confirmación visual del mapeo; evitar badges compitiendo." The destinations block groups candidates by destination branch (Lore / Personajes / Referencias / Sin sección), shows the resolved target path as confirmation of the mapping, and replaces competing header badges with one compact count summary.
- **S5 — Selection and import CTA.** "selección por defecto razonable, checklist de revisión por fichas, y CTA 'Importar N fichas' con confirmación; destacar las 2 fichas que necesitan decisión (fechas/deseo) con campos editables o 'dejar como borrador'." Safe groups (fichas, imágenes) are selected by default; the review group is never pre-selected. One primary CTA labelled "Importar N fichas" (or "Importar N imágenes") opens a confirmation dialog; confirming performs the existing server-owned approve → execute sequence with the same token/digest and approved suggestion IDs. Review-needed fichas are highlighted at the top and in their cards.
- **S6 — Candidate details.** "cards colapsadas con badges `generado/validación/sugerencias`; priorizar pocas métricas, quitar ruido, mostrar ruta destino y estado de validación en lenguaje claro." The summary row keeps only the destination, the clear validation state, generated fallback marker (if any), image count (if any) and suggestion count (if any); technical metadata (origin, canonical id, size, preview, raw frontmatter, media diagnostics) moves into a collapsed technical-details block inside the expanded card.

## Tasks

- [x] T1 — S1 breakpoints: add `desktop:` counterparts + regression test. (inline) — `96770f2`
- [x] T2 — S2 hierarchy: guided 3-step block, numbered sections, collapse H1–H5 guide. (inline) — `5e7aed4`
- [x] T3 — S3 human language: catalogue copy ES/EN + `humanizeIssue` helper + tests. (inline) — `0a9a856`
- [x] T4 — S4 destinations: branch grouping, compact count line, mapping path preview. (inline) — `9e4e34f`
- [x] T5 — S5 selection/CTA: default selection, review highlight, unified confirmed import. (inline) — `948fbfb`
- [x] T6 — S6 candidate cleanup: summary badges, technical details collapse. (inline) — `7fd003d`

## Log

**L1 (2026-12-23, Owner):** "ok, vamos en orden"

**L2 (2026-12-23, Owner):** "seguimos desde checkpoint, que hay para hoy?"

**L3 (prior checkpoint, `nec/checkpoint` #2351):** pending work was the redesign of `Revisión y aprobación` in `frontend/src/pages/WorldImporter.tsx`; the checkpoint listed the Tailwind breakpoint bug, hierarchy/strategy, human language (including the OKF `missing-minimum` issue copy), destinations, group selection flow, and candidate details. Preview on `:8010` is gone, so verification runs through vitest/typecheck/build plus the removed preview state being recreated only if needed.

**L4 (2026-12-23, route):** Task is large (six ordered UX units across one screen and the catalogue); tracked here and mirrored to Engram. Route: direct inline, sequential units (same file surface, no parallel writers). Each task commits its code, tests and catalogue together.

**L5 (2026-12-23, T1–T6 implementation):** six work-unit commits on `feat/world-package`:

- `96770f2` (T1, S1): added `desktop:` counterparts to the source-kind grid, review summary tiles, candidate meta/frontmatter `<dl>` (including `desktop:col-span-2`) and image placement rows; regression test asserts the desktop classes.
- `5e7aed4` (T2, S2): added `review-guide` (three numbered steps with done/attention state computed from review-needed and destination warnings), numbered section headings (`1 · Revisa las fichas`, `2 · Confirma los destinos`, `3 · Elige qué importar`), moved the H1–H5 guide below the selection area inside the same collapsed `<details>`.
- `0a9a856` (T3, S3): replaced jargon ("Grupos de aprobación", "Contenido de fichas", "Requiere tu decisión", "diagnóstico completo", "Validación OKF pendiente", "validación", "ubicación ambigua") in ES/EN; added `humanizeIssue` translating `missing-minimum` (event date → "A esta ficha de tipo Evento le falta una fecha.", character motivation → "… le falta un deseo o motivación."), collision/section/reference/version codes, advisory label, exclude hint; raw server message only as unknown-code fallback.
- `9e4e34f` (T4, S4): destinations grouped by branch (Lore, Personajes, Referencias, Sin sección, Mixta), compact summary line replacing header badges, per-row mapping path with check icon (`destination-mapping-<candidate>`), group selectors unchanged.
- `948fbfb` (T5, S5): safe groups preselected via effect keyed on job id/revision/step/candidate count (review group never preselected); `review-needed-list` panel highlights fichas needing a decision with their human reason; single primary CTA `Importar N fichas` / `Importar N imágenes` opens `ConfirmDialog`; confirming runs `approveImportGroups` then `executeImport` with the same token/digest and `approvedSuggestionIds`. Removed the two-phase approve-then-import panel.
- `7fd003d` (T6, S6): candidate summary row now shows destination section, clear validation state (`lista para importar` / `necesita tu revisión` badge plus the human reason line), optional frontmatter state, image count and suggestion count; technical metadata (origin, canonical id, size, preview) moved into a collapsed nested `details` (`technical-details-<id>`); media warnings moved into the media diagnostics block.

**L6 (2026-12-23, verification):** `npx tsc --noEmit` exit 0; full frontend suite `npm test` → 141 files / 1901 tests passed (including the catalogue and hardcoded-literal guards); `npm run build` exit 0 (bundle `index-JbrOZLVu.js`); `impeccable detect --json frontend/src/pages/WorldImporter.tsx` → `[]`. TDD note: T1, T2, T4 and T6 had an observed RED before implementation; T3 and T5 were written together with their updated tests (pre-existing tests pinned the old copy/flow and were updated deliberately; no RED was observed for those two units). No backend changes, so backend suites were not rerun. Delivery remains local only: no push, no PR.
