# Assistant edits preserve the ficha frontmatter (body-only proposals)

Objective: an assistant edit of an existing ficha must never rewrite agent-owned metadata. The server keeps the on-disk frontmatter (`id`, `type`, `schema_version`, `status`, `provenance`, `relaciones`, `mundo`) and merges only the proposed body. New fichas keep the full-file behavior.
Branch: `fix/assistant-body-edit-preserve-frontmatter`, based on `master` (`f203d87`, `v0.15.0-beta.6`).
Delivery: work-unit commits; no push/PR/release unless the Owner asks.
Runners: `.venv/bin/python -m pytest src/tools/demiurgos-suite/wiki/tests/ -q`; `cd frontend && npx vitest run`; `cd frontend && npm run typecheck`.

## Specs

- **S1 (Owner decision, verbatim):** "vamos con tu recomendacion". The recommendation: for existing fichas, `propose_ficha_edit` accepts only the body and the server preserves the frontmatter; whole-file stays for new fichas.
- **S2** For an existing ficha, the tool reads the current full content, keeps its frontmatter block byte-for-byte, and replaces only the body with the proposed body. It stores the merged full content as `proposal.proposed_content`, so the existing Diff and confirmation-gated accept path work unchanged.
- **S3** The model's own frontmatter is discarded for an existing ficha, whether it sends a body-only payload or a full file. An empty proposed body is rejected (no silent wipe). `base_revision` is `sha256(current full file)` and `proposed_digest` is `sha256(merged content)`, both server-computed.
- **S4** A new ficha keeps the current behavior: `content` is the complete file including frontmatter. No new-file template is introduced in this change.
- **S5** The runtime prompt (`_EDIT_PROPOSAL_GUIDANCE`) and the tool docstring tell the model to pass only the body for an existing ficha and the full file for a new one. The frontend is unchanged: the Diff shows the merged file, and the frontmatter is identical on both sides.
- **S6** Tests: on-disk frontmatter preserved byte-for-byte; model frontmatter discarded; body-only edits work; empty body rejected; new-file behavior unchanged; `base_revision`/`proposed_digest` correct. RED before each rule, then GREEN.

## Tasks

- [x] T1 `edit_proposals.py`: add `split_frontmatter` + `merge_preserving_frontmatter` helpers (mirror the frontend `frontmatter.ts` semantics, CRLF-aware). Route: inline.
- [x] T2 `graph_mcp_server.propose_ficha_edit`: merge the on-disk frontmatter with the proposed body for existing files; reject an empty body; keep new-file behavior. Update the docstring. Route: inline.
- [x] T3 `api_server.py`: update `_EDIT_PROPOSAL_GUIDANCE` (es/en) to send the body only for edits. Route: inline.
- [x] T4 tests in `test_propose_ficha_edit.py` (S2-S6). Route: inline.
- [x] T5 verification: focused tests, full wiki suite. Route: inline. Evidence: focused 9 passed; full wiki suite 5654 passed / 26 skipped. Frontend unchanged (no new FE behavior).

## Log

- **L1 (Owner decision, verbatim):** "vamos con tu recomendacion".
- **L2 (design, 2026-12-06):** the live `0.15.0-beta.6` proposal for `personajes/ganic.md` rewrote the frontmatter and dropped `id`, `schema_version`, `status: proposed`, 22 `provenance` entries and 5 `relaciones`, while adding `mundo`/`canon_state: canon`. `propose_ficha_edit` stores the `content` verbatim, so the accept write is byte-exact and the loss is real. The normal editor already preserves the frontmatter with `splitFrontmatter`/`mergeFrontmatter`; this change applies the same invariant to the assistant proposal. The server merge keeps the stored `proposed_content` as the full merged file, so the Diff/accept path and the frontend need no change.
- **L3 (implementation + evidence, 2026-12-06):** `edit_proposals.split_frontmatter`/`merge_preserving_frontmatter` mirror the frontend helper (CRLF-aware, block re-joined byte-for-byte). `propose_ficha_edit` keeps the on-disk frontmatter and takes only the proposed body for existing fichas, rejects a frontmatter-only/empty body, and keeps the full-content behavior for new files. The runtime `_EDIT_PROPOSAL_GUIDANCE` now asks for the body only on edits. RED observed on three new tests (frontmatter preserved, model frontmatter discarded, frontmatter-only rejected), then GREEN: focused 9 passed; full wiki suite 5654 passed / 26 skipped. The stored `proposed_content` is the merged full file, so the Diff/accept path is unchanged.
