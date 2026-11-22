# Methodology-owned field rules — v1.5

Branch: `feat/methodology-field-rules`, cut from `feat/guided-session-fork` (stacked).
Delivery: work-unit commits on the feature branch; no push/PR/release unless the Owner asks.
Runners: `cd src/tools/demiurgos-suite/wiki && ../../../../.venv/bin/python -m pytest tests -q`; `cd frontend && npx vitest run && npm run typecheck && npm run build`.

## Specs

- **S1** Owner decision, verbatim: "arranca con eso de una vez, cuando termines con todo ahi si haremos las pruebas". Context (previous turn): the field rules must stop living in app code and must work for any world and any user, not just Vibrantes/the Owner.
- **S2** The methodology OWNS its field rules. The app keeps only the plan (field keys/order) and a documented convention: a `## Reglas por campo` section in the method source, with one `### <field_key>` subsection per field. Content is read from the PINNED method's published source; never from app code.
- **S3** Fallback for pins that predate the convention: when the pinned source has no rule section and the pinned skill is the shipped foundational one (`narrative-character-creation`, the factory pin, or no pin), the server reads the rule from the SHIPPED SEED source (`data/methodology/seeds/narrative-character-creation/source.md`). A custom method with its own skill_id never receives the default rules.
- **S4** The parser is strict and bounded: it only looks inside `## Reglas por campo`, matches the heading against the exact field key (case-insensitive, trimmed), stops at the next `##`/`###`, returns `None` when absent, and caps the returned text (1200 chars at the injection site).
- **S5** The rules currently in `guided_field_references.py` move VERBATIM into the seed source under `### arquetipo`, `### eneatipo`, `### subtipo`, `### alineamiento_inicial`, `### alineamiento_revelado`, `### teme`, `### fortalezas`, `### debilidades`, `### conflicto_interno`, `### conflicto_externo`, `### arco`, `### mini_arc`. `guided_field_references.py` is deleted; `Field.reference` is removed from the plan.
- **S6** Publish + activate: the shipped seed becomes `narrative-character-creation` v1.5 (manifest version + source section + regenerated checksums). The live library publishes v1.5 through the existing seed path (`reconcile_seed_root` + `install_seeds`), and Vibrantes/guided-character is activated to v1.5. No method version is deleted; v1.4 stays published for pinned sessions.
- **S7** Behaviour: the running v1.4 session keeps its rules through S3; a forked session pins v1.5 and reads them from the published source; the contextual notice (`methodology_update`) now reports `1.5` because v1.5 is newer and active. The contract projection stays bounded (the new section sits after the 4 KB excerpt).
- **S8** Tests (RED first): parser extraction/boundaries/bounded/absent; seed content carries a rule for every field the plan expects; `_guided_field_brief` resolves from a pinned source and falls back per S3, never for a foreign skill; the plan no longer carries `reference`; the full suites stay green.
- **S9** No world data and no provider calls are added. The methodology content remains world-agnostic.

## Tasks

- [x] T1 seed v1.5: append the rules section to `source.md`, bump `manifest.yaml` to 1.5, regenerate `checksums.json` (S5, S6). Route: delegated (worker).
- [x] T2 parser + resolution: new `field_rules.py`, `_guided_field_brief` resolves the pinned/seed source, delete `guided_field_references.py`, remove `Field.reference` (S2-S5). Route: delegated (worker).
- [x] T3 tests: parser, seed coverage, brief resolution/fallback, plan shape (S8). Route: delegated (worker).
- [x] T4 publish + activate on the live library, then deploy (S6). Route: parent (live data write).
- [x] T5 seam: full BE/FE, typecheck, build, live verification (`methodology_update` = 1.5, v1.4 session still gets rules, fork pin = 1.5) (S7). Route: parent.

## Log

- **L1 (Owner decision, verbatim):** "arranca con eso de una vez, cuando termines con todo ahi si haremos las pruebas".
- **L2 (design, 2026-11-22):** the convention lives in Markdown (no new attachment schema, no manifest field): authors edit their own skill source; the server parses one documented section. The shipped seed is the default methodology, so the fallback for pre-convention pins reads DATA (the seed), never code. Custom methods keep full control: no section, no rules, no default leakage.

- **L3 (implementation + evidence, 2026-11-22):** the seed becomes v1.5 (manifest + `## Reglas por campo` with the twelve keys copied verbatim from the deleted module; a script compared 12/12 with zero mismatches; only manifest/source checksums changed). New `field_rules.py` parser: section-scoped, key-normalized, boundary-stopped, 1200-char cap, never raises. `_method_field_rule` resolves the pinned published source and falls back to the shipped seed only for `None`/factory/`narrative-character-creation`; a foreign skill_id gets no default. `Field.reference` and `guided_field_references.py` are gone. RED first (parser collection error, plan-shape, pinned/foreign brief), GREEN focused 75. The mandated bump invalidated 23 pre-existing `1.4`/`dff3b2ef…` pin assertions outside the unit's surface; the parent authorized a pin-only edit of the five test files (only version/digest literals changed, no assertion weakened or deleted), after which the full suite is **5355 passed, 26 skipped**. Live publish: `reconcile_seed_root` upgraded the data-root seed (1.4→1.5), `install_seeds` published 1 (digest `911f8c18b174116a651d1b55fd93ae742b53a86cbf0762658928b48f7d2295bc`), and Vibrantes/guided-character was activated to 1.5 (v1.4 stays published for pinned sessions). Live verification against the real session: pinned 1.4, `methodology_update` now reports 1.5, the arquetipo brief still carries the 7x7 rule through the seed fallback, and the active snapshot for new sessions is 1.5.
