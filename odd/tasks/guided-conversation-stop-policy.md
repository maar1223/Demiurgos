# Guided conversation: non-coercive stop + partial save

Objective: the guided conversation never forces the author to keep answering. The author can stop at any turn; the server stops asking and always lets the author save what exists as a draft. There is no conversational turn cap. Branch: `feat/guided-conversation-stop-policy`, based on `master` (`6ac18cd`, slice 2). Delivery: work-unit commits; no push/PR/release unless the Owner asks. Runners: `.venv/bin/python -m pytest src/tools/demiurgos-suite/wiki/tests/ -q`; `cd frontend && npx vitest run`; `cd frontend && npm run typecheck`.

## Specs

- **S1 (Owner decision, verbatim from checkpoint):** "No deliberation cap. Author stop always wins." When the author signals a stop, the server stops asking in that same turn; the provider is not called.
- **S2 (Owner decision, verbatim from checkpoint):** "Partial save always available (draft with notes + pending)." Any session holding material (canon, proposals, observations, or deliberation notes) can be serialized as a `status: draft` ficha with a "Notas y pendientes" section, before the method rails are met.
- **S3 (Owner decision, verbatim from checkpoint):** "No-new-material = reflect/offer, not force." A deliberation turn reflects what exists and offers to close; it never manufactures another question to keep the loop going. Deliberation facts are kept as internal notes and do not satisfy the completeness gate.
- **S4 (Owner decision, verbatim from checkpoint):** "Soft offer to close after rails." Once the rails are met the surface offers to close/propose; it never forces more questions.
- **S5 (Owner decision, verbatim from checkpoint):** "Only technical (context/cost) cap → save + continue next session." There is no conversational turn cap.
- **S6** Backend: `CandidateState.notes` holds deliberation notes that the completeness gate ignores; `intent: "deliberate"` routes this turn's observations to notes (never to the gate); `is_stop_request` detects an author stop; partial serialization writes `status: draft` + "Notas y pendientes"; the serialize endpoint accepts a `partial` flag.
- **S7** Frontend: a persistent "Guardar lo que hay / Cerrar y proponer" action is available whenever the session holds material, independent of gate completeness and of an open questionnaire. It opens the draft diff.
- **S8** Tests: backend (stop detection, deliberate routing, notes persistence, partial serialization, API partial flag) and frontend (persistent save action visible and opening the draft). Turns without stop/deliberate/partial stay byte-identical (S9).
- **S9** No behavior change for ordinary turns: existing envelopes and serializations stay byte-identical.

## Tasks

- [x] T1 `guided_character_domain.py`: `is_stop_request`, `missing_required_labels`, `serialize_entity(partial, pending)`; gate ignores notes. Route: inline. Commit: backend work unit.
- [x] T2 `guided_character_protocol.py` + `guided_session_store.py`: `CandidateState.notes`, deliberate intent routing, notes persistence. Route: inline. Commit: backend work unit.
- [x] T3 `guided_character_provider.py`: bounded deliberate/no-new-material instruction. Route: inline. Commit: backend work unit.
- [x] T4 `api_server.py`: stop turn (no provider), `can_save_partial`/`stopped` in the public state, notes in known-state, partial serialize API flag. Route: inline. Commit: backend work unit.
- [x] T5 backend tests updated. Route: inline. Commit: backend work unit.
- [x] T6 frontend: types, partial serialize fn, hook action, persistent save button, i18n copy, tests. Route: inline. Commit: frontend work unit.
- [x] T7 verification: full backend **5670 passed / 26 skipped**; full frontend **1876 passed**; typecheck + build clean.

## Log

- **L1 (Owner request, verbatim, current session):** "continua desde checkpoint". The checkpoint (`nec/checkpoint`) names this slice and its confirmed design: "No deliberation cap. Author stop always wins. Partial save always available (draft with notes + pending). Soft offer to close after rails. No-new-material = reflect/offer, not force. Only technical (context/cost) cap → save + continue next session."
- **L2 (root question, verbatim, prior session):** "ok esos son los minimos, pero donde delimitamos el 'cuando parar de hacer preguntas'? al menos dentro de 1 sola sesion". Author may need many turns to discover the ficha; a hard cap is wrong.
- **L3 (design, 2026-12-06):** stop is a server-owned turn (no provider call) that clears the pending question and points at the always-available draft save. Deliberation is an `intent` on a question turn; its observations become `notes`, which the gate ignores but the prompt reads. Partial serialization reuses the existing diskless proposal path with `status: draft` and a "Notas y pendientes" section.
- **L4 (evidence, 2026-12-06):** focused guided subset 632 passed / 6 skipped; full backend 5670 passed / 26 skipped; full frontend 1876 passed; `tsc --noEmit` clean; production build clean. The only pre-existing envelope assertions touched are the two exact-key-set tests, updated to admit the additive `can_save_partial` key.

- **L5 (bugfix, 2026-12-07):** the Owner observed "Guardar lo que hay" disappear mid-review. Root cause: `showPartialGuidedReview` carried `!showFullGuidedReview`, so the partial save hid as soon as any candidate material made the full review available — contradicting S7 and the commit intent ("available whenever the session holds material"). Fix: removed the mutual exclusion so both actions coexist; added a regression test pinning the case (material + full review available). No data was lost. Evidence: frontend **1882 passed**; `tsc --noEmit` clean; build clean (`dist/assets/index-BsRjuHuw.js`).
