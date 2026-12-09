# Ficha provenance leaves the frontmatter

Objective: stop writing the assistant-run trail into the author's ficha
frontmatter; the guided session state already persists it.
Branch: `fix/ficha-provenance` (from `origin/master` @ 1f472d26).
Delivery: one PR, one work-unit commit. Test runner: `pytest`.

## Specs

- **S1 — the serialized ficha must not carry a `provenance` block.**
  `guided_character_domain.serialize_ficha` emitted
  `"provenance": list(provenance)` into the YAML frontmatter. Measured on the
  migrated content: 2 of 535 fichas carried it, one with **76 entries** —
  40% of the file and 58% of its frontmatter — last written 2026-11-23, before
  the Windows migration. The list grows one entry per assistant run and has no
  cap or dedup (`apply_delta` does a bare `extend`).

- **S2 — the trail keeps being persisted, in the session state.**
  `guided_session_store` already persists `candidate.provenance` on every
  update and restores it on load, so the frontmatter copy was duplication. A
  pinned test asserts the candidate keeps accumulating after S1.

- **S3 — no retroactive rewrite (non-goal).**
  This change only stops NEW emissions. Files that already carry the block keep
  it until a flow rewrites their frontmatter; cleaning them is a separate
  data-migration decision on private author content, requiring an explicit
  authorization and a backup.

## Tasks

| ID | Spec | Route | Status | Commit |
|----|------|-------|--------|--------|
| T1 | S1, S2 | inline | done | bc79e5c8 |

## Log

- L1 (verbatim): "ok, pero si lo haces que es lo que cambia en el diff?" then "osea, cual es su funcion en el fronttmater?" then "vamos con B" — decision: option B, remove the trail from the ficha and keep it in the session store (not the cosmetic cap).
- L2 (evidence, 2026-12-09): `grep` over the migrated content: 535 fichas, 2 with `provenance:` (`ganic.md` 22 entries, `hesia-viltri.md` 76 entries dated 2026-11-23). Backend readers: none — `okf_contract.py` does not declare the key, no consumer parses it, and the gateway reports `stored_runs: 0`, so the run ids currently resolve to nothing.
- L3 (design, 2026-12-09): the copy is redundant — `guided_session_store.py:565` projects `candidate.provenance` into the session state and `:794` restores it. The serializer is the only writer of the frontmatter key (`guided_character_domain.py:913`).
- Risk: item 1 (persisted format of author content) — an independent verifier runs after the change's own checks.
- L4 (verification, 2026-12-09): focused suites -> 200 passed (the single failure is the pre-existing unprivileged-symlink test). Full wiki suite against `origin/master`, complete failure sets: base 43 failed / 5383 passed, branch 42 failed / 5385 passed. Zero regressions: nothing fails only on the branch. The one test that fails only in the baseline worktree (`TestWindowsPsLauncherHermesAbsent`) needs `frontend/dist` and `.venv`, which a worktree does not carry.
