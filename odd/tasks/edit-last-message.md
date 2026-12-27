# Edit the last sent message (chat + guided, composer-edit mode)

Branch: `feat/edit-last-message` (from `master` @ `1f472d2`). Delivery: beta (Anticipado), both sub-slices shipped together.
Test runners: `pytest src/tools/demiurgos-suite/wiki/tests/` (backend), `cd frontend && npm test` (vitest), `cd frontend && npm run typecheck`.

## Specs

- **S1 — Scope.** Complete = plain chat + guided flow. ONLY the last user message. Replace the turn; no edit history. Older messages are not editable.
- **S2 — Affordance.** A pencil / "Editar" appears only on the last user bubble. Hover on desktop, always visible on touch; older messages have none (this teaches the "last only" rule). `aria-label` = "Editar y reenviar el último mensaje". Disabled while the assistant is sending (the stop button owns that moment).
- **S3 — Edit mode.** On edit the bubble stays visible but de-emphasized ("Editando…"); the composer enters edit mode with a banner "Editando tu último mensaje", Cancel (Esc), and the original text prefilled. Send becomes "Guardar y reenviar" (Enter confirms, Shift+Enter newline); focus moves to the textarea.
- **S4 — Confirm.** Remove the last user message + the trailing assistant response, send the new turn, and show a brief "Mensaje actualizado y reenviado". Cancel restores everything.
- **S5 — Guided.** A free-text guided turn behaves like chat. A path/level turn shows "Cambiar elección" and reopens the choice card, not the textarea. A pending card/draft is discarded with a warning.
- **S6 — Details.** Attachments are shown as read-only chips of the original turn (not re-sent). Editing the first message recalculates the title. Esc/Enter/`aria-live`. Semantics = replace the turn.
- **S7 — Guided undo snapshot.** Guided rewind needs a one-step undo snapshot written atomically in the SAME transaction as `commit`: candidate, path, settled_fields, skipped_fields, turn_decision, pending_question, revision (and the transcript, so the replaced turn cannot leak back into context).
- **S8 — Edit-last rewind.** A new edit-last endpoint validates `base_revision == current`, restores the snapshot, invalidates the pending proposal/draft, truncates conversation memory, soft-deletes that turn's observations, and lets the normal ask/stream boundary rerun with the edited text. One semantic run per turn is preserved.
- **S9 — Stores.** `conversation_memory_store.delete_last_exchange(session_id)` (no delete/truncate exists today). `assistant_memory_store` soft-delete (`deleted_at`) is used for the turn's observations.
- **S10 — Compatibility.** Additive SQLite migration. Legacy guided sessions have no snapshot, so edit-last is unavailable until the next `commit` writes one (fail closed with a typed error).
- **S11 — Risks.** Silent stale server memory; guided state drift if any field is not restored; path/level are non-text turns; provider failure after revert; double-submit / stale revision; backward compatibility.
- **S12 — Tests.** Backend unit + API tests, frontend vitest, RED observed before implementation. Existing behavior touched by the change gets a regression test.

## Tasks

| ID | Spec | Route | Status | Commit |
|----|------|-------|--------|--------|
| T1 | S9 | inline | done | 426af10 |
| T2 | S7, S10 | inline | done | 426af10 |
| T3 | S8, S9 | inline | done | 426af10 |
| T4 | S8, S10 | inline | done | 426af10 |
| T5 | S1–S6 | inline | done | 816dc21 |
| T6 | S2–S5 | inline | done | 816dc21 |
| T7 | S12 | inline | done | 426af10 |
| T8 | S12 | inline | done | 816dc21 |

- T1 — `ConversationMemoryStore.delete_last_exchange` deletes the last user turn and everything after it (assistant reply), resets the distilled state, returns the removed count.
- T2 — `GuidedSessionStore`: additive `undo_state_json` column; `commit` writes the pre-turn state atomically; `restore_last_turn(session_id, binding, base_revision)` restores it once and clears it. Non-commit mutations clear it.
- T3 — `AssistantMemoryStore.forget_turn(source_session, source_turn)` soft-deletes live entries; guided observation capture records `source_turn = committed revision`.
- T4 — `POST /api/{mundo}/ai/edit-last`: chat truncates memory; guided validates revision, restores the snapshot, invalidates the pending proposal, forgets the turn's observations, and returns the restored public guided state. Typed `409 edit_unavailable` when no snapshot exists. The client then reruns through the existing ask/stream boundary.
- T5 — `useAIAssistantSessions`: `beginEditLast`, `cancelEditLast`, `requestEditLast`/`editLastMessage`. Remove the last user message + trailing assistant turns locally, rewind the server, then resend with no attachments; recalc the title when the first message is edited.
- T6 — Sidebar UI: pencil on the last user bubble only, edit-mode banner, "Guardar y reenviar", Esc/Cancel, `aria-live`, disabled while sending; guided path/level turns show "Cambiar elección".
- T7 — Backend tests (stores + endpoint + migration).
- T8 — Frontend tests + typecheck + build.

## Log

- **L1 (Owner, verbatim):** "continua desde checkpoint"
- **L2 (checkpoint resume, 2026-12-07):** `nec/checkpoint` says the next task is "editar el último mensaje" (chat + guiado), design confirmed, not started; `master` = `1f472d2` == `origin/master`, tree clean. Next step recorded: create this document with specs and start T1 (chat) / T2 (guided), delivering together as beta.
- **L3 (design confirmed by the Owner, 2026-12-07, verbatim fragments from `design/edit-last-message`):** "Scope (Owner-confirmed 2026-12-07): complete = plain chat + guided flow, ONLY the last user message, replacing the turn (no edit history)." "UX (Owner chose composer-edit mode, NOT inline)". "Guided rewind needs a one-step undo snapshot written atomically in the SAME transaction as `commit`: candidate, path, settled_fields, skipped_fields, turn_decision, pending_question, revision. No snapshot exists today." "New edit-last endpoint: validate `base_revision == current`, restore snapshot, invalidate pending proposal/draft, truncate conversation memory, soft-delete that turn's observations, rerun with the edited text." "Additive SQLite migration; legacy sessions have no snapshot, so edit-last is unavailable until the next commit writes one." "Delivery: beta (Anticipado), last-message-only, built as two internal sub-slices (chat, then guided) shipped together."
- **L4 (implementation decision):** the edit-last endpoint performs the server-side rewind and returns the restored guided state; the existing `/ai/ask/activity` → `/ai/ask` boundary then reruns the edited text. This preserves one semantic run per turn and avoids duplicating the large ask pipeline, while keeping the Owner-confirmed semantics ("replace the turn").
- **L5 (implementation decision):** the undo snapshot stores the full pre-turn `SessionState` payload (not only the enumerated fields) so the transcript is restored too; the enumerated fields are still the meaningful delta the design named.

- **L6 (implementation, 2026-12-07):** backend shipped: `ConversationMemoryStore.delete_last_exchange`, the guided one-step undo snapshot (`undo_state_json`, written atomically by `commit`, restoring the state at the START of the user turn so path/level answers reopen their card), `AssistantMemoryStore.forget_turn` + `source_turn` on guided observations, and `POST /api/{mundo}/ai/edit-last` (typed `edit_unavailable`). Frontend shipped: hook `canEditLast`/`rewindLastTurn`/`editLastMessage`, composer-edit mode, pencil on the last user bubble only, "Cambiar elección" for path/level turns, i18n copy.
- **L7 (verification, 2026-12-07):** backend `5694 passed, 26 skipped`; frontend `1881 passed`; `npm run typecheck` clean; `npm run build` clean. Focused edit-last tests: conversation-memory 5, guided-store 8, assistant-memory 2, API 8, hook 2, sidebar 3.
- **L8 (known follow-up):** chat's asynchronous durable-memory extraction (`_schedule_turn_memory`) is not rewound by edit-last because those rows carry no `source_turn`; the conversation-turn window is truncated. Guided passive observations are rewound by `(source_session, source_turn)`.

- **L9 (live verification, 2026-12-07):** started the app headless (`DEMIURGOS_NO_BROWSER=1`); `GET /health` = 200. The served bundle is `assets/index-1iHxbkbc.js`, byte-identical to `frontend/dist/assets/index-1iHxbkbc.js`, and contains the new UI strings ("Guardar y reenviar", "Cambiar elección", "Editando tu último mensaje") and the `ai/edit-last` call. The route is registered in `/openapi.json`; live API checks: chat rewind `200 {"ok":true}`, empty prompt `422 invalid_input`, guided without a principal `401 unauthorized`. The app runs in credentials mode (`authenticated:false`), so the guided/visual flow requires the Owner's login; no credentials were guessed or bypassed.
