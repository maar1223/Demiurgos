# Relations sidebar + portable wikilinks

Objective: rename the sidebar "Contexto" tab to "Relaciones", show a read-only
relations block derived from the graph above the entity search panel, and make
inserted wikilinks portable as `[[<stem>|<Title>]]` (display label, resolve by
target).
Branch: `feat/relations-sidebar-wikilinks` (from `fix/tree-folder-click-navigates`,
which already carries the two local wikilink/tree fixes `bad9559` and `41bf053`;
base `master` = `be585f8`). Delivery: work-unit commits; push/PR are the Owner's
decision. Runner: `cd frontend && npm test -- --run` + `python3 -m pytest
src/tools/demiurgos-suite/wiki/tests/ -q`.

## Specs

- **S1 — Tab rename.** The sidebar tab labelled "Contexto" becomes "Relaciones"
  in ES and "Context" becomes "Relations" in EN, in both the ficha editor
  (`WikiEditor`) and the entity view (`EntityPage`). The internal tab id stays
  `contexto` so the `sidebar-tab` sessionStorage value remains compatible.
- **S2 — Read-only relations block ("Relaciones de esta ficha").** Top block of
  the Relaciones sidebar, derived live from the graph: deduplicated union (by
  resolved destination entity) of frontmatter `relaciones:` and body
  `[[wikilinks]]`, resolved to visible name + type, clickable to
  `/wiki/:mundo/entity/:name`. Imported fichas whose relations live only in
  frontmatter must show them. States: loading, empty, error (retry). Refreshes
  after saving. Outgoing only (no backlinks). Self-links are skipped.
  Unresolved relations are shown muted and non-clickable (no broken links).
- **S3 — Bottom block (search to insert).** `EntitySearchPanel` sits below the
  relations block in `WikiEditor`, with copy explaining the real flow: search
  the destination ficha, enter edit mode, place the cursor in the body, click
  the result to insert. In read mode clicking does not insert (disabled and
  clarified); the search query survives entering edit mode; in edit mode
  (including the live-diff preview) clicking inserts at the cursor. In
  `EntityPage` (no editing surface) only the read-only relations block is shown.
- **S4 — Portable wikilink on insert.** Insert
  `[[<stem-del-archivo>|<Título visible>]]` (e.g.
  `[[el-muelle-alto|El Muelle Alto]]`), where the target is the destination
  file stem without `.md`, so Obsidian resolves it by filename.
- **S5 — Alias-aware rendering and parsing.** `remarkWikiLink`,
  `MarkdownViewer` and `WikiLink` accept `[[target|label]]`: display is the
  label, resolution/navigation uses the target; legacy `[[Título]]` keeps
  working. Dead state = label struck through + "Crear" (linking to create the
  target). Backend graph indexing, conflict detection, OKF validation, relation
  dedupe and DOCX export treat `target|label` as target (DOCX shows the label),
  so aliased links resolve, count backlinks and never emit false unresolved
  conflicts. Existing URL sanitization stays intact.
- **S6 — Data contract.** Reuse `GET /api/{mundo}/graph/entities` (returns
  id/name/type/path/relaciones/content/forward_links). Dedupe by destination
  entity. Frontmatter `relaciones:` keeps canonical ids (never `|Título`); no
  second relations list is written into the `.md`. `cloud`/API shape unchanged.
- **S7 — Legacy and portability note.** Legacy `[[Título]]` wikilinks in bodies
  are not auto-converted. Portable links are the body wikilinks; YAML
  `relaciones:` is metadata for the graph, not an Obsidian link by itself.

## Tasks

- [x] T1 [backend] Alias-aware wikilink parsing across shared parsers + resolution by id/stem + tests — commit `a764583`.
- [x] T2 [frontend] Pure relation derivation lib + `useGraphEntities` hook + tests.
- [x] T3 [frontend] `EntityRelations` read-only block (loading/empty/error/list/dedupe) + tests.
- [x] T4 [frontend] `EntitySearchPanel` flow hint + read-mode disabled insertion + result payload.
- [x] T5 [frontend] TabBar rename + i18n keys + WikiEditor/EntityPage wiring.
- [x] T6 [frontend] Alias wikilinks: `remarkWikiLink`, `MarkdownViewer`, `WikiLink`, insertion `[[stem|Title]]` + tests.
- [x] T7 [verify] Focused + suite tests, typecheck, build, served-bundle check.
- [x] T8 [close] Evidence, work-unit commits, feature-doc + Engram mirror, checkpoint.

## Log

L1 (verbatim Owner request, 2026-12-24): "de momento guarda en checkpoint y lo
haremos todo en una siguiente sesion. Cual es el listado de las cosas que harás?"
— followed by "continua desde checkpoint".

L2 (verbatim Owner, 2026-12-24): "por cierto, cuando se importa no se crean
wikilinks, o si? me parece que estos son el grafo pero que el usuario puede
navegar, y es interesante que estén aunque sea al fondo de cada ficha, no lo
crees? la cosa es que hay que mantenerlos, como enfocamos eso para que no se
vuelva un infierno de llevar a buen puerto? no quiero que lo hagas aun, solo que
veamos si es viable"

L3 (verbatim Owner, 2026-12-24): "me gusta la opcion 1, pero consideras que es
mejor al pie de ficha? o en la cabeza de la ficha en una seccion especialmente
diseñada para ella? en una ficha larga las relaciones de wikilinks se pueden
perder muy facilmente si están hasta el final de la ficha.\n\notra idea que me
parece que puede ser una manera bastante inteligenre de encarar este problema es
reconfigurar la seccion del sidebar de Contexto. Y llamarla Relaciones. Alli en
la parte superior iria todas las relaciones que tiene esa ficha para que usuario
pueda navegarlas. La parte de colocar las relaciones a manos con el buscador que
está me parece que puede ir en un segundo bloque debajo del que te acabo de
describir. Ahi hay que aclarar que para colocar las relaciones manualmente el
las fichas hay que estar en la ficha en modo edicion, colocar el cursor en donde
quieres el wikilink y hacer dar click en ficha que buscaste previamente. \n\nClaro,
la idea es ordenar esas ideas porque me parece que te las expliqué horrible.
Espero que me hayas entendido. De todas maneras confirmame antes de hacer nada"

L4 (verbatim Owner, 2026-12-24): "no me interesa tanto que muestre links
duplicados (frontmatter y otro en el cuerpo de la ficha) como si que los
wikilinks esten rotos y no redirijan a la ficha destino"

L5 (verbatim Owner, 2026-12-24): "ok, me parece bien que sea asi. Esto es para
las personas que les guste trabajar sus mundos de manera mas artesanal. Y asi las
relaciones quedan incluso si en algun dia se llevan los datos a obsidian o otra
herramienta. Y no deberia dar problemas de duplicacion verdad?"

L6 (verbatim Owner, 2026-12-24): "ok excelente. Y pregunta, en el frontmatter
tambien se configuran los wikilinks asi a partir de ahora? o no tiene nada que
ver?"

L7 (agreed design, stored in `wiki/relations-sidebar-design`): frontmatter
`relaciones:` keeps canonical ids; portability comes from body wikilinks
`[[<stem>|<Title>]]`; no auto-conversion of legacy links; dedupe only in the UI;
outgoing only (backlinks are unconfirmed); dead wikilink shows struck label +
"Crear"; existing `[[Title]]` remains valid.

L8 (assumption, this session): `EntityPage` has no body editor, so its
Relaciones tab shows only the read-only relations block; the search-to-insert
block lives in `WikiEditor`. Unresolved relations render muted, non-clickable.

L9 (T1 evidence): RED observed for 8 new backend tests (alias in body/relaciones
indexing, conflict detection, OKF validation, DOCX label, `relaciones_entry_key`)
plus the underscore-stem search test; GREEN after `okf_contract.wikilink_target`
+ parser wiring + exact id/name/stem boost in `EntityGraphIndex.search` and
`_resolve_entity_path` id/stem resolution. Payload manifest regenerated
(`scripts/derive_payload_manifest.py`). Native assess over `41bf053..a764583`:
risk `medium`, `review_due: false` (`under_budget`); no auto review.

L10 (T2-T7 evidence): full frontend suite `146 files / 1940 tests` passed,
typecheck clean, build produced `assets/index-KqXY6DSS.js`; dist copied to the
local install (`~/.demiurgos/current` = `app/0.17.0`) and the served bundle
reports the new asset. Full backend suite `5825 passed, 47 skipped` after the
manifest refresh. Product code stays world-agnostic: example names
(`Marescalia`, `El Muelle Alto`, `Kael Thornwood`) live only in tests/comments.
