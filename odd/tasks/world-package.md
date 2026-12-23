# World package — export and import a complete world as .zip

Objective: let an author take a whole Demiurgos world to another installation as a single `.zip`, and bring it back as a NEW world, without ever overwriting the current or an existing world. Branch `feat/world-package`; delivery strategy `ask-on-risk`; tests: `pytest src/tools/demiurgos-suite/wiki/tests/` and `cd frontend && npm test` + `npm run typecheck`.

## Specs

- **S1 — Name and vocabulary.** The feature is called **"Paquete de mundo"** (English: "World package"). Actions are **"Exportar paquete de mundo (.zip)"** and **"Importar paquete de mundo (.zip)"**. It must not be confused with the existing flows: **"Importar contenido"** (documents into an existing world through analyze → review → approve), **"Respaldo"** (whole-installation backup folder), single-entry PDF/DOCX export, and skill `.zip` packages.
  - In the hub, the existing importer source type "Paquete .zip" is renamed **"ZIP de documentos"** (subtitle: Notion, `.md`, `.csv`) so it cannot be confused with "Paquete de mundo (.zip)".
  - Hub copy (ES): title "Importar / Exportar mundo"; subtitle "Trae documentos a este mundo o lleva el mundo completo a otra instalación."; path 1 title "Importar contenido" with copy "Suma fichas desde Word, PDF, Markdown o Notion. Se analiza en solo lectura y tú apruebas antes de escribir."; path 2 title "Paquete de mundo (.zip)" with copy "Lleva el mundo completo a otra instalación o tráelo de vuelta: fichas, imágenes, historial, papelera, relaciones y conflictos." and note "Crea o exporta un mundo entero (nunca sobrescribe el actual)".

- **S2 — One entry per world.** The world home `/wiki/:mundo` gets a fifth card **"Importar / Exportar mundo"** whose description is "Trae documentos a este mundo o lleva el mundo completo en un .zip." It is the only in-app entry to both import/export processes for a world. The "Importar contenido" button in the WikiEditor sidebar tree is removed (contextual empty-state / first-value links may point to the same hub, never a separate flow). The current importer view becomes the hub with two paths:
  - **Path 1 — Importar contenido**: keeps the existing importer flow unchanged (source type, select files, analyze read-only, review, approve, execute) and its "Importaciones previas" history; the preservation banner lives inside this path.
  - **Path 2 — Paquete de mundo (.zip)**: offers "Exportar este mundo (.zip)" and "Importar un mundo (.zip)". Import shows a preview/review screen before creating (package name, package metadata, editable "Nombre del mundo nuevo", counts, included layers, manifest/checksum status, inline duplicate-name error, suggestion) with buttons "Cancelar" / "Crear mundo".
  - Onboarding (step Mundo) offers "Importar paquete de mundo (.zip)" alongside creating a world, because a fresh install has no world home. Profile → Mundos keeps rename/delete/trash only; no duplicated import/export buttons.

- **S3 — Export contents and format.** Exporting a world produces a server-generated `.zip` with UTC date naming (e.g. `<mundo>-<YYYY-MM-DD>.zip`) containing at least:
  - `manifest.json`: `format: "demiurgos.world-package"`, `schema_version: 1`, `app_version`, `created_at` (UTC), `world.name`, `world.counts` (lore, personajes, referencias, wiki media, total files), `layers: ["world"]`, and `files: [{path, sha256, size}]` for every file.
  - `world/`: the complete world directory — `lore/`, `personajes/`, `referencias/`, `wiki/media/`, `conflictos/`, per-section `_order.json`, and the world's internal workshop state `.history/`, `.papelera/`, `.relations/`, `.edits/`, `.conflicts/`. Empty directories are preserved.
  - Excluded: derived data (graph index, MCP index, probes), machine state (`conversation-memory`, `import-jobs`/spool, `world-trash`, `local-state`, `sessions`), secrets, the ideas bank, global templates and global libraries.
  - Symlinks inside the world are rejected (fail loud) rather than followed. Export of the current/active world is allowed and reads it without mutating it.

- **S4 — Import is always a NEW world, never an overwrite.** Importing a package ALWAYS creates a new world. It NEVER writes, merges, replaces, or touches the active/current world or any existing world — even when invoked from a world's hub.
  - The destination name is chosen by the user in the preview, prefilled from the package name (sanitized to the safe alphabet if needed). Validation reuses the create-world rules (`normalize_world_name`): single safe segment `[A-Za-z0-9_-]`, not starting with `.`/`_`, not reserved (`Ideas`, `trash`). A name that collides (case-insensitive) with any existing world or file is rejected (409) with an inline error and a suggestion; there is never a "replace" or "merge" option.
  - Server-side validation also runs at install time; installation is atomic (staging directory under `mundos/` then a single rename into `mundos/<name>`), and any failure removes staging without leaving partial files. The current world's bytes are unchanged after an import.
  - The preview explicitly states "Se creará un mundo NUEVO: <name>" and "El mundo actual (<current>) no se modificará." On success the UI offers "Abrir mundo importado" (switches the active UI world) without writing to the previous world.
  - The same package may be imported multiple times under different names (e.g. `Marescalia`, `Marescalia-tormenta`), producing independent parallel worlds that coexist in one installation.
  - Safety: bounded extraction similar to the importer (max entries 10,000, depth 16, 500 MB per file, 200:1 ratio guard, 5 GB aggregate), reject path traversal/absolute paths/symlink entries, reject files outside `manifest.json` + `world/**`, and verify manifest sha256/size for every file before publishing. Accept also a legacy simple zip like the Marescalia sample (no manifest: locate the single world folder containing canonical sections, e.g. `Marescalia/lore/...`, ignore `LEEME.md`/`CREDITOS.md`), still creating a new world.

- **S5 — Verification.** Backend tests cover: full round-trip (export then import reproduces all files including media and `.history`/`.relations`/`.conflicts`/`.edits`/`.papelera`/`conflictos`/`_order.json`), export manifest correctness, import into a colliding name returns 409 and mutates nothing, importing while an active/current world exists leaves it byte-identical, same package imported twice under different names yields two independent worlds, legacy Marescalia-shaped zip imports, checksum mismatch is rejected before publish, traversal/symlink/oversized/zip-bomb entries are rejected, invalid names rejected, auth gate consistent with world creation. Frontend tests cover: world home card navigation, hub two-path render, sidebar button gone, export download call, import preview editable name + duplicate inline error + confirm, no overwrite wording. `pytest` suite, `npm test -- --run`, `npm run typecheck` and `npm run build` pass.

**Non-goals (this cut).** Layer B outside the world folder (per-world methodology activations/companions, assistant memory, world aliases) is deferred. No diff/merge between parallel worlds, no overwrite/merge/import-into-current path, no change to document importer behavior, no change to backup, no auto-sync.

## Tasks

- T1 (S1–S5, inline): feature doc + Engram mirror (`odd/world-package/tasks`) + branch `feat/world-package`.
- T2 (S3–S5, delegated): backend `world_package.py` + routes in `wiki/api_server.py` + pytest tests.
- T3 (S1–S2, S4–S5, delegated): frontend hub (`/wiki/:mundo/import-export`), world home card, remove sidebar button, API client, i18n ES/EN, tests; onboarding package entry.
- T4 (S5, inline): review, focused tests + suites, diff check, docs if needed, work-unit commits.

## Log

- L1 (Owner, original request): "como se importa y exporta un mundo completo en demiurgos? no en documentos word, sino preparado ya en un .zip"
- L2 (Owner): "ok, vamos a organizar las ideas, Demiurgos debe empaquetar todo el mundo para que en un otra instalacion todo quede perfectamente puesto. Al menos todo el taller de Mundo."
- L3 (Owner): "1 Como llamaremos a esta funcion nueva de demiurgos para que no se confunda con lo que ya existe? 2 Donde colocaremos esa funcionalidad? es necesario que se entienda a la perfeccion que es y en que momento hay que usarla"
- L4 (Owner): "y no consideras entonces que este boton de importar contenido no deberia estar alli sino afuera tambien? aqui me refiero, ser una tarjeta de Importar/Exportar Mundo. y aqui adentro rediseñemos completamente esta vista para que realmente muestre los 2 caminos a la hora de hacer los procesos."
- L5 (Owner): "ok, si se importa un mundo hay que tener en cuenta que será un mundo nuevo. NO SE PUEDE SOBREESCRIBIR JAMAS EL MUNDO EN EL QUE SE ESTÁ"
- L6 (Owner): "ok pero el usuario puede cambiar el nombre del mundo a la hora de crearlo? eso puede ser una funcion bastante util. Se podria hacer purebas de importacion en una misma iinstalacion de Demiurgos para ver o hacer mundos paralelos en donde cambien ciertos acontecimientos, no lo crees?"
- L7 (Owner, approving the wireframe): "me gusta mucho como lo planteaste, si, dejalo asi."
- L8 (Assumption, not answered by Owner): layer B (per-world methodology activations/companions, assistant memory, aliases) is deferred to a later cut; this cut ships the complete World Workshop folder (S3). Reopen if Owner asks to include it.
