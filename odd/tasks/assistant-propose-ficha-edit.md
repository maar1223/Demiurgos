# Assistant-driven ficha edit proposal

Objective: the assistant proposes a ficha edit by itself when the user asks for one (normal conversation, not the guided flow), shown as a Diff and applied only on explicit confirmation. Branch `feat/assistant-runtime-evolution`, worktree `demiurgos-worktrees/assistant-runtime-evolution`; delivery as work-unit commits; tests `pytest src/tools/demiurgos-suite/wiki/tests/ -q` and `cd frontend && npx vitest run`.

## Specs

**S1 — The trigger is the assistant's interpretation of the request.**
Owner, verbatim: *"esa funcion de proponer edicion no me gusta como concepto. Es algo que el Asistente de IA deberia proponer dependiendo de lo que el usuario le pida, no lo crees?"*
The assistant decides, from the user's message, whether to propose an edit. There is no manual "Proponer edición" button in the normal conversation.

**S2 — Authorized.** Owner, verbatim: *"si, adelante"*.

**S3 — Proposal, never a silent write.**
The edit is shown as a Diff (side A = current file, side B = proposed) and applied only when the author confirms. No autonomous write.

**S4 — The assistant keeps read-only authority; the proposal is confirmation-gated.**
The assistant gains a product-owned MCP tool that creates a **validated pending proposal** (never a write). The existing confirmation-gated write applies on accept.

**S5 — Product-owned, no engine coupling.**
The tool lives in the product MCP server, not in the Hermes fork; the product never imports engine internals (parent feature S8/S9).

**S6 — Remove the manual button.**
The "Proponer edición" action is removed from the normal chat UI. The underlying edit endpoints stay for the guided flow.

**S7 — Validation (server-owned).**
Target must be a safe path under a valid section (`lore`, `personajes`, `referencias`), a `.md` file, no traversal. `base_revision = sha256(full file bytes)`; `is_new_file` derived from disk; `content` non-empty and ≤ 2 MiB; the server computes `proposed_digest = sha256(content)`. A stale base revision is caught again at accept time (409).

**S8 — Fail-open.**
A tool, store or fetch failure never breaks the chat turn: the assistant still answers; the proposal is simply absent.

**S9 — Reuse the existing Diff and accept path.**
Reuse `EditProposal`, `useEditReview`, `handleGuidedReview`, `handleAcceptReview`, `edit-confirmation` + `save`/`create`.

## Tasks

| ID | Task | Specs | Route | Status | Commit |
|---|---|---|---|---|---|
| T1 | `edit_proposals.py` proposal store (mirror `relation_proposals`): add/load/remove, atomic, fail-open | S4, S7 | inline | done | working tree |
| T2 | MCP tool `propose_ficha_edit(target, content, rationale, mundo)` in `graph_mcp_server.py`: validate + store | S1, S4, S5, S7 | inline | done | working tree |
| T3 | API `GET /api/{mundo}/edits/pending?since=` returning proposals in the `EditProposal` shape (`proposed_content`) + dismiss | S3, S7, S9 | inline | done | working tree |
| T4 | Prompt guidance: call `propose_ficha_edit` when the user asks to change/create a ficha; never claim to have written | S1 | inline | done | working tree |
| T5 | Frontend: after a turn, fetch pending edits and open the Diff via `handleGuidedReview`; remove the "Proponer edición" button | S1, S3, S6, S9 | inline | done | working tree |
| T6 | Verify: backend suite, typecheck, frontend suite, build, live dev test | all | inline | done (unit/integration; live model call pending) | working tree |

## Log

**L1 (original request, verbatim):**
- *"esa funcion de proponer edicion no me gusta como concepto. Es algo que el Asistente de IA deberia proponer dependiendo de lo que el usuario le pida, no lo crees?"*
- *"si, adelante"*

**L2 (design map, read-only exploration):** the assistant runs on Hermes `/v1/runs` with MCP graph tools; tool results are NOT exposed to the frontend (`ActivityEvent` carries only operation/status/path). MCP is a separate stdio process sharing only the filesystem with the API. Therefore the proposal travels out-of-band: the tool persists a pending proposal under the world dir; the API exposes it; the frontend fetches it after the turn and opens the existing Diff. The confirmation-gated write is `edit-confirmation` + `save`/`create` (digest + base-revision + single-use token), already wired in `useEditReview`/`handleAcceptReview`. Gap found: `ai/edit-suggest` returns `content` while the frontend `EditProposal` reads `proposed_content`; the new surface standardizes on `proposed_content`.

**L3 (implemented, 2026-11-30):** the feature is built end to end.

- T1 `edit_proposals.py`: atomic store under `<world>/.edits/proposals.json`, deduped by target (newest wins), fail-open; the server computes `proposed_digest`.
- T2 MCP tool `propose_ficha_edit(target, content, rationale, mundo)`: safe-section/`.md`/no-traversal target, computes `base_revision = sha256(full file)`, `is_new_file`, validates content, stores; never writes the ficha.
- T3 `GET /api/{mundo}/edits/pending?since=<ms>` (EditProposal shape with `proposed_content`, newest first, capped 5) + `POST /api/{mundo}/edits/dismiss`.
- T4 prompt `_EDIT_PROPOSAL_GUIDANCE` appended after the citation rule: call the tool only when the author asks to change/create a ficha, pass the complete content, never claim to have written.
- T5 frontend: `fetchPendingEdits`; the sidebar watches the send→idle transition and opens the proposal via `onEditProposal` (wired to `handleGuidedReview`, the existing Diff + confirmation-gated accept). The "Proponer edición" button and its `onProposeEdit` plumbing are gone.
- Checks: backend focused 14 passed; full wiki suite **5583 passed / 37 skipped / 0 failed**; frontend focused 181 passed; full frontend **1848 passed**; `npm run typecheck` clean; manifest fresh (198 files); dev stack restarted and `GET /edits/pending` verified live (store→API, `since` filter).
- Process note: the store/tool/API code was written before its tests (the ODD test-first order was not followed for this unit); tests were added immediately after and are green. No RED was observed for those three modules.
- Live acceptance pending: a real conversation must make the model call `propose_ficha_edit` (the MCP server must expose it after restart) and the Diff must open. If the model does not call it, inspect the gateway log and the tool registration.
- Known follow-up: `ai/edit-suggest` still returns `content` while the frontend `EditProposal` reads `proposed_content`; the normal-chat path no longer uses it (button removed), so it is only a latent mismatch.

**L4 (gate blocker fixed, 2026-12-06):** the live acceptance exposed a blocker *before* the runtime. For "antes de seguir quiero que modifiques la ficha con lo que ya aprendimos" the semantic pre-gate returned `require_confirmation`/`proposal_ready` with `guided: false` **and** a `continuation`; the strict validator rejects any non-guided continuation, so all three attempts failed closed as `invalid_output` and the runtime never ran (the model never got the chance to call `propose_ficha_edit`). Fix: the gate prompt now says editing/extending an existing ficha is a plain `allow` (the runtime proposes; the author confirms in the Diff) and never emits a continuation when `guided: false`; `_normalize_output` also downgrades that meaningless non-guided continuation to `allow` before strict validation, so a repeat of the model's shape is salvaged instead of failing closed. The strict validator is unchanged. Evidence: RED→GREEN in `test_semantic_intent.py`, full wiki suite 5650 passed / 26 skipped. Remaining live acceptance: confirm the runtime now calls `propose_ficha_edit` and the Diff opens.

**L5 (Diff clobber bug, 2026-12-06):** after `0.15.0-beta.6` the runtime finally called `propose_ficha_edit` (first live call) and the proposal was stored with the full content, but the Diff opened with both sides identical. Root cause: the `WikiEditor` effect that initialises `editedContent` "when the file path actually changes" re-seeded side B with the on-disk file whenever the proposal navigated to its target ficha, silently discarding `proposal.proposed_content`. Fix: the effect skips the re-seed while a review whose `target` equals `${section}/${filePath}` is active. Regression test: `WikiEditor.test.tsx` "keeps the proposed content when the proposal navigates to another ficha" (RED observed: the diff showed the original), then GREEN. Full FE 1873 passed / 139 files, typecheck and build clean.
