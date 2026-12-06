# Methodology structure capability (structured vs conversational fichas)

Objective: the system must know, per skill, whether its ficha output is **structured** (a finite, answerable field plan) or **conversational** (the body emerges from questions). The UI uses it to offer only the paths the method can honor, and new skills created by the skill madre get a safe default instead of repeating the "Creación de Entidades asks for a step-by-step that does not exist" confusion.
Branch: `feat/methodology-structure-capability`, based on `master` (`d754d68`, `v0.15.0-beta.7`).
Delivery: work-unit commits; no push/PR/release unless the Owner asks.
Runners: `.venv/bin/python -m pytest src/tools/demiurgos-suite/wiki/tests/ -q`; `cd frontend && npx vitest run`; `cd frontend && npm run typecheck`.

## Specs

- **S1 (Owner decision, verbatim):** "no lo se, me parece que solo personaje es estructurado, porque de los otros no creé ejemplos definidos porque literalmente las posibilidades son infinitas, no hay una manera correcta de hacerlo". Only `personaje` is `structured`; `sistema`, `cronologia` and `entidad` are `conversational`.
- **S2** Each methodology may declare `guided_flow.structure: "structured" | "conversational"`. The field is optional: when absent, the kernel resolves the default per entity type (`personaje` structured; everything else conversational), so published methods and new skills stay safe without a migration.
- **S3** The resolved `GuidedFlowProfile` carries `structure` and exposes it in `as_dict`; the server's flow echo (`_public_profile`) includes it, so the UI always knows what kind of ficha the active method produces.
- **S4** The creation-path question ("Descubrir / Completar paso a paso") and its UI card are gated on `structure == "structured"`, not on `ui_copy_key == "character"` or `entity_type == "personaje"`. The narrative-level question stays character-only (it is a character concept).
- **S5** A skill created by the skill madre that omits `structure` resolves by its entity type; an unknown entity type defaults to `conversational`. The validator accepts the field and rejects any value outside the enum.
- **S6** Tests: declaration/default resolution, invalid value rejected, profile/echo expose `structure`, character shows the path card, entity/system/chronology hide it, consent-fieldset gating. RED before each rule, then GREEN.

## Tasks

- [x] T1 `guided_flow.py`: `structure` constants + `STRUCTURE_BY_ENTITY_TYPE`, declaration field/default, validator, profile field/`as_dict`/`from_dict`. Route: inline.
- [x] T2 `api_server.py`: `_public_profile` includes `structure`; the path question (and only it) gates on `structure == "structured"`. Route: inline. The level and field-cursor guards stay character-specific.
- [x] T3 frontend: `GuidedFlowEcho.structure`, `toFlowEcho` parsing, `guidedPathPending` gated on `structure === "structured"`. The consent fieldset keeps its `consentFlowKey === "character"` gate (it already only renders for the character flow). Route: inline.
- [x] T4 seed manifests: **resolved by the kernel default** (`personaje` structured; everything else conversational), so the seeds and published records need no migration. The field is optional and explicit in any new manifest. Route: inline.
- [x] T5 tests: backend (`test_guided_flow.py`) default/override/invalid/round-trip; frontend entity hides the path card, character shows it. Route: inline.
- [x] T6 verification: focused 294 passed; full wiki **5659 passed / 26 skipped** (after regenerating `payload_manifest.json`); full FE **1874 passed / 139 files**; typecheck + build clean.

## Log

- **L1 (Owner decision, verbatim):** "no lo se, me parece que solo personaje es estructurado, porque de los otros no creé ejemplos definidos porque literalmente las posibilidades son infinitas, no hay una manera correcta de hacerlo".
- **L2 (design, 2026-12-06):** the live entity session (`guided-4c4eb63f…`, method `narrative-entity-creation`) kept `path === ""`; the server only asks the path question for `entity_type == "personaje"`, but the frontend showed the card for any guided session with `path === ""`. Two hardcoded sources of truth drifted. The capability makes both read the same profile field; the entity method's own description ("SIN registro fijo") is the reason it is `conversational`. New skills default by entity type, so the skill madre cannot reintroduce the confusion.
- **L3 (slice 1 evidence, 2026-12-06):** `structure` resolves per entity type (`personaje` structured; `sistema`/`cronologia`/`entidad` conversational), can be overridden per method, and rides the profile → `_public_profile` → `GuidedFlowEcho`. The server path question and the frontend `guidedPathPending` card both read it, so an entity session with `path === ""` no longer offers "Completar paso a paso". RED observed in the new entity test before the gate, then GREEN. Full BE 5659 passed / 26 skipped; full FE 1874 passed; typecheck + build clean.
