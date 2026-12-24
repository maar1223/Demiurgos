# Wikilink pipe targets

Feature: stop canonical ids containing `|` from being wrapped as `[[...]]` relations (ambiguous with the alias separator) and migrate existing corpus entries. Branch: feat/relations-sidebar-wikilinks. Test runner: `pytest src/tools/demiurgos-suite/wiki/tests` / `cd frontend && npx vitest run`.

## Specs

- S1: Relation writers never serialize a target containing `|`, `[` or `]` inside `[[...]]`. Such a target is emitted as a bare scalar (quoted when YAML needs it) instead of `[[target]]`, because `[[a | b]]` is parsed as target `a` + label `b`.
- S2: Every importer-side `relaciones` writer applies the same rule: `import_service.render_frontmatter_document`, `idea_materialization_domain` ficha skeleton, `inter_doc_relationships._append_relaciones`, `import_enrichment._wrap_wikilink` / `apply_approved_suggestions`.
- S3: Existing world `relaciones` entries of the form `- "[[<inner>]]"` where `<inner>` contains `|` and equals an existing entity `id` are rewritten to bare quoted scalars (`- "<inner>"`); no other bytes change.
- S4: Regression tests: a canonical id with `|` survives render → YAML parse → graph index resolution (no dangling relation), and the frontend relation derivation resolves a bare id containing `|`.

## Tasks

- T1 (S1, S2): shared `relation_entry` helper in `okf_contract.py` + apply to all writers; update affected tests. Route: inline. Done — tests green.
- T2 (S3): migrate the 41 entries across 25 Vibrantes fichas; verify zero `[[...|...]]` relation entries remain. Route: inline. Done — 41 rewritten, 0 remain; graph rebuild resolves all migrated links (only 7 unrelated pre-existing dangling relations for `pendientes-de-revision-vado-ceniza` remain).
- T3 (S4): backend + frontend regression tests; run suites and typecheck. Route: inline. Done — pytest 5833 passed / 47 skipped; vitest 1944 passed; tsc clean.

## Log

- L1 (2026-12-24): "ok, pero si lo corriges en todas las fichas (y en todos los ejemplos de ese estilo) como nos aseguramos que ya no volverá a pasar? porque entiendo que es un problema del importador, eso ya está solcionado?"
- L2: Investigation — current importer still wraps canonical ids in `[[...]]` unconditionally (`render_frontmatter_document` and peers); ids with `|` truncate on read via `wikilink_target`. 41 entries in 25 Vibrantes fichas match the pattern; all inners equal existing entity ids.
- L3: Implemented `relation_entry` in `okf_contract.py`; applied to `import_service.render_frontmatter_document`, `idea_materialization_domain._skeleton`, `inter_doc_relationships._append_relaciones`, `import_enrichment._wrap_wikilink` and `apply_approved_suggestions`. Regenerated `payload_manifest.json` (stale source_commit + shifted type-only import line).
- L4: Data migration backed up under /tmp/opencode/wikilink-pipe-backup; 41 entries rewritten across 25 files. Verification: direct graph rebuild + detect_conflicts on Vibrantes shows migrated links resolved. Installed locally; served asset `assets/index-C5KzmTbS.js`.
