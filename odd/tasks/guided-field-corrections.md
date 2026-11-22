# Guided field corrections — edit a field already defined

Branch: `feat/guided-field-corrections`, cut from `master` with the guided-envelope parse fix as its first commit.
Delivery: work-unit commits on the feature branch; no push/PR/release unless the Owner asks.
Runners: `cd src/tools/demiurgos-suite/wiki && ../../../../.venv/bin/python -m pytest tests -q`; `cd frontend && npx vitest run && npm run typecheck && npm run build`.

## Specs

- **S1** The Owner's request, verbatim: "si claro, me parece fundamental porque un usuario podria cambiar de idea en medio del desarrollo de la ficha y de campos que ya se definieron previamente".
  Context, the live turn that exposed it, verbatim: "ok y puedes editar eso como fortalezas entonces? y en cuanto a debilidades. No me gustan demasiado tus opciones, hay que darles una vuelta de cuerda mas".
  Acceptance: in the field-by-field path, ONE turn may both keep asking the current field and apply the author's corrections to fields already settled, in the same commit, without moving the questionnaire cursor.
- **S2** Correction channel: the provider expresses a correction as `delta` entries under the **existing plan keys** it already sees in "Known so far" (`- [observed] fortalezas: …`). Never an invented key (`fortalezas_ajustadas`), never only in `observations`.
  The server applies those entries to the candidate through `apply_delta` with provenance `guided:correction`, so the corrected value overrides the previously recorded one in `_candidate_known_fields` and in the rendered sheet. `accepted_canon` is never written; acceptance stays the author's action.
- **S3** Eligibility: a delta entry is a correction only when it maps (via `field_for_probe`) to a plan field that is already in `settled_fields` AND is not the field this turn asks. A mention of a field not yet asked keeps today's observation semantics (Owner decision 2026-11-21: a mention is not an answer). Skipped fields stay skipped: a correction never un-skips.
- **S4** Server-owned report: the committed turn records `corrected_fields` as `[{key,label}]` in its `TurnDecision` (persisted, additive, legacy rows parse unchanged) and `_guided_public_state` emits `corrected_fields` **only when non-empty**. A turn with no correction keeps the exact previous payload bytes.
- **S5** UI: when the active guided session carries `corrected_fields`, the sidebar shows one server-owned line near the field card — `Ajustado: Fortalezas` / `Updated: Fortalezas` — and nothing when empty. Both languages through the catalogue with parity.
- **S6** No envelope weakening: the correction never claims acceptance and never writes canon; provider-envelope parsing/validation is untouched. A delta envelope still carries no question: on a correction turn the server asks the current field deterministically (`field_question_text`), as it already does when a delta is demoted.
- **S7** Tests, observed RED before each behavior: protocol (`continue_session`) applies a correction carried by a non-settling delta and keeps the cursor; a mention of a non-settled field is not applied; a delta that settles the current field settles it as today; both stores (in-memory and durable) apply corrections; API public state carries `corrected_fields` when corrected and omits it otherwise (including a legacy `turn_decision` without the key); the provider prompt instructs plan-key deltas; frontend renders the line when present and nothing when absent.
- **S8** Applicable existing behavior must keep working: the drift fallback keeps the provider delta (today it drops it), a demoted delta still preserves non-plan facts as observations, and the questionnaire still asks every not-settled field at its own turn.

Assumptions (marked):
- A correction is stored as a proposal, not canon (acceptance invariant unchanged).
- The line reflects the LAST committed turn, so it survives a reload until the next turn.
- Narrative-level changes mid-session are out of scope.

## Tasks

- [x] T0 `fix(guided)`: recover a duplicated or prematurely closed JSON envelope (measured turns 5136 and 5223). Files: `guided_character_provider.py`, `tests/test_guided_output_repair.py`. Route: inline (already verified before this feature started).
- [x] T1 protocol + both stores: apply corrections from a delta on the fields path, keep the cursor, record them (S1, S2, S3, S8). Route: delegated (parallel writer A).
- [x] T2 API: `TurnDecision.corrected_fields` + `_guided_public_state` (S4). Route: delegated (parallel writer A).
- [x] T3 provider prompt: corrections use plan keys in `delta` (S2, S6). Route: delegated (parallel writer A).
- [x] T4 frontend: type + sidebar line + i18n (S5). Route: delegated (parallel writer B).
- [x] T5 verification: RED/GREEN evidence, focused + full BE suite, FE vitest/typecheck/build, seam check, differential on the prompt and the public state. Route: parent.

## Log

- **L1 (Owner request, verbatim):** "si claro, me parece fundamental porque un usuario podria cambiar de idea en medio del desarrollo de la ficha y de campos que ya se definieron previamente".
- **L2 (measured diagnosis, 2026-11-22):** two live failures in session `guided-e7fbe5d2…` (Hermes messages 5136 and 5223) were provider-output pathologies, not the edit request: a repeated envelope and a prematurely closed envelope. Both are fixed by T0 and verified against the stored text. The separate gap the Owner named is real: `GuidedSessionStore.commit` applies `apply_delta` only for `Outcome.DELTA`, and `continue_session` demotes any delta that does not settle the current field, so a correction to an already-settled field can only survive as an observation — and observations never override an existing value in `_candidate_known_fields`.
- **L3 (design, 2026-11-22):** corrections ride the existing `delta` channel (no new envelope): the provider names plan keys, the server applies the entries that target already-settled fields as proposals with `guided:correction` provenance, leaves the cursor untouched, and reports `corrected_fields` in the turn decision. Mention semantics and the acceptance invariant are preserved.

- **L4 (implementation + evidence, 2026-11-22):** T1-T3 delegated to one backend writer, T4 to a frontend writer (disjoint surfaces; the parent reviewed both diffs and reverted a cosmetic re-indent the frontend writer introduced in the guided block, leaving 11 added lines there). RED observed first on both sides (BE: 6 new behavior tests failed plus the API test raising `TypeError: unexpected keyword corrected_fields`; FE: 3 positive-render tests failed, the 3 negative ones pass by design). GREEN: BE focused 101 passed + `test_api_server.py -k corrected_fields` 1 passed; FE sidebar 95 passed, catalogue parity 5 passed, `npm run typecheck` clean. Seam check: full BE suite `5325 passed, 26 skipped` (6:12), full FE `1839 passed / 139 files`, `npm run build` produced `dist/assets/index-CaI5bj0.js`. End-to-end of the actual behavior: with `observations["fortalezas"]` holding the old value, `apply_delta({"fortalezas": …})` makes `render_character_body` print the corrected value and leaves `accepted_canon` empty. Commits: `72e8f18` (backend), `b6c59f1` (frontend). Note: a turn committed as a DELTA (the completed-plan proposal path) has no `TurnDecision`, so it does not emit `corrected_fields`; the correction still lands in the proposal itself.
