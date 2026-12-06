# Guided completion minimums = the method rails

Objective: the guided conversation may propose a ficha only when the method's own "rieles 40%" are answered, not when a weaker envelope minimum is met. Align the kernel minimum groups (file envelope + prompt completion) and the question plan with each method: entity = name + class + defining trait; system = name + origin + demand + limit; chronology = name + temporal location + what changed. Character is unchanged (name + desire).
Branch: `feat/guided-conversation-minimums`, based on `master` (`4d45d5c`, slice 1).
Delivery: work-unit commits; no push/PR/release unless the Owner asks.
Runners: `.venv/bin/python -m pytest src/tools/demiurgos-suite/wiki/tests/ -q`; `cd frontend && npx vitest run`; `cd frontend && npm run typecheck`.

## Specs

- **S1 (Owner decision, verbatim):** "ok esos son los minimos". The rails are the floor: entity (clase + rasgo definitorio), system (origen + qué exige/restringe + límite), chronology (ubicación temporal + qué cambió).
- **S2** The file envelope (`MINIMUM_GROUPS_BY_SHAPE`), the prompt completion gate (`PROMPT_MINIMUM_GROUPS_BY_SHAPE`) and the type extras (`OKF_MINIMUM_GROUPS_BY_TYPE`) require the rails. Chronology is two separate groups (temporal, change), not one OR group.
- **S3** The guided serializer promotes the rail fields into the ficha frontmatter (`rasgo`, `exigencia`, `fecha`) so an accepted ficha never persists "complete" without its rail.
- **S4** The question plan (`QUESTION_KEYS_BY_ENTITY_TYPE`, `DETAIL_PLAN_BY_ENTITY_TYPE`) and the server-owned copy (`_QUESTION_COPY`) walk the new rails in order: entity identity → class → trait; system identity → origin → demand → limit; chronology identity → temporal → change.
- **S5** Tests: file validation, prompt groups, question order/copy, serialization, and the API fixtures carry the new rails. Character stays byte-identical.
- **S6** No behavior change for the character flow; the `structure` capability from slice 1 still hides the path for the non-character flows.

## Tasks

- [x] T1 `okf_contract.py`: entity trait, system demand, chronology temporal+change groups; shape and prompt maps. Route: inline.
- [x] T2 `guided_flow.py`: frontmatter fields, question keys and detail plan for the new rails. Route: inline.
- [x] T3 `guided_character_domain.py`: question copy for demand/temporal/change/entity_trait. Route: inline.
- [x] T4 tests updated: `test_okf_contract.py`, `test_guided_flow.py`, `test_guided_character_domain.py`, `test_guided_flow_api.py`, `test_guided_character_api.py`, `test_guided_session.py`. Route: inline.
- [x] T5 verification: focused 435 passed; full wiki **5662 passed / 26 skipped**; full FE **1874 passed**; typecheck + build clean; `payload_manifest.json` regenerated.

## Log

- **L1 (Owner decision, verbatim):** "ok esos son los minimos, pero donde delimitamos el 'cuando parar de hacer preguntas'? al menos dentro de 1 sola sesion". The minimums are accepted; the session stop policy is the next slice.
- **L2 (design, 2026-12-06):** the kernel required less than the methods: entity name+class (no defining trait), system origin+limit (no demand), chronology one OR field for date/event. The methods say an entity is incomplete without class+trait, a system without origin+demand+limit, a chronology without temporal location+change. The kernel now matches.
- **L3 (evidence, 2026-12-06):** focused 435 passed; full wiki 5662 passed / 26 skipped; full FE 1874 passed; typecheck + build clean. The chronology API fixtures now carry `fecha` + `evento`, the system fixtures `exigencia`, the entity fixtures `rasgo`. `_public_flow` was collapsed onto `_public_profile` so the session echo and the consent suggestion cannot drift on `structure`.
