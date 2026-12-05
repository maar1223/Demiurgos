# Assistant runtime evolution — observability first, ownership later

Objective: keep Hermes as the assistant engine for now, make it observable (diagnostics + quality measurement) and keep it swappable, then decide engine ownership phase by phase with evidence. Delivery: phases ship as work-unit commits on branch `feat/assistant-runtime-evolution` (worktree `demiurgos-worktrees/assistant-runtime-evolution`, own `.venv` and `.codegraph`), based on `master`; push/PR/merge remain the Owner's decision. Tests: `pytest src/tools/demiurgos-suite/wiki/tests/ -q`, `cd frontend && npm test -- --run`, assistant wiring gate `python3 scripts/check_assistant_graph.py`.

## Resumen para el Autor (ES)

El asistente es el 50 % del producto, así que no se reemplaza a ciegas. Primero se congela el fork (riesgo cero) y se agrega recuperación automática del asistente (si el motor se cae, vuelve solo; si no puede, la app lo dice y ofrece un botón para reiniciarlo sin cerrar la plataforma), después se vuelve observable (logs que rotan, cola de logs en vez de descartarlos, y un `diagnostics.json` con qué se hizo y dónde falló), luego se mide su calidad con un conjunto dorado de preguntas, y recién al final se decide si el motor se escribe propio. Cada fase es chica, reversible y tiene criterio de abandono. Ninguna fase toca el camino que hoy funciona sin una red de seguridad antes.

---

## Specs

**S1 — The assistant is half the product; its engine must be observable and replaceable.**
Owner, verbatim: *"yo veo a Demiurgos completamente unido a su Asistente de IA. Para mi eso es el 50% del producto. Por eso me preocupa que no funcione adecuadamente"*.
Acceptance: at the end of Phase 2 there is an automated quality baseline and a per-turn diagnostic record; at any point the engine can be swapped by configuration without touching product code.

**S2 — Hermes stays as the engine until measurement and diagnostics exist.**
Owner, verbatim: *"me recomiendas entonces que mantenga Hermes verdad? pero que podamos observar cuando algo se rompe, correcto?"*
Acceptance: no engine replacement work starts before Phase 1 (diagnostics) and Phase 2 (golden set) are closed.

**S3 — Zero-regression posture: never replace the working path in place.**
Owner, verbatim: *"tengo miedo porque ya hoy demiurgos funciona bastante bien, me da miedo que despues de los cambios todo se caiga a pedazos y comience una incanzable caza de bugs... me da miedo que esto se convierta en un agujero interminable de tiempo"*.
Acceptance: every phase is independently shippable and revertible; Phase 5 ships behind a config switch with the current engine as default; each phase declares a time-box and an abandon criterion.

**S4 — Installation simplicity: one command, minimal footprint, actionable failures.**
Owner, verbatim: *"Me encantaria que Demiurgos sea absolutamente sencillo de instalar. 1 solo comando y listo. Que no instale tantas cosas y que el usuario no se complique tanto la vida."*
Acceptance: Phase 3 publishes a measured install budget (steps, components, sizes) and removes provisioning nothing consumes; failures keep naming expected-vs-found with a remedy.

**S5 — A bug report carries diagnostic logs of what was done and where it failed.**
Owner, verbatim: *"cuando un usuario haga un reporte de errores, tambien adjunte un archivo de logs de que fue lo que se hizo y en que falló el sistema... con esa informacion es mas simple de parte de un agente saber donde está el error y asi no dependemos al 100% de que el usuario haya situado perfectamente donde está el bugs"*.
Acceptance: a report submitted after weeks of accumulated logs still carries the last diagnostic window plus a structured record of recent operations and the failing assistant turn.

**S6 — Privacy by default: metadata, not author content.**
Acceptance: bundled diagnostics contain no world text, prompt bodies, answer bodies, `.env` values or account identity by default; content snippets are opt-in and visibly labelled; secrets are always redacted.
Owner constraint that motivates it: the relay publishes to Telegram, a channel outside the author's machine.

**S7 — Quality is measured, not assumed.**
Acceptance: a golden set of level-C questions (answer exists only inside a ficha) with expected facts, run manually and on every release/update, establishes the baseline before and after any engine change.

**S8 — Freeze the pinned fork.**
Acceptance: the pin does not move without a Demiurgos feature that requires it; the repair runbook exists and is current.
Rationale (evidence): the fork exists for ONE patch (`tool_choice: none`); past pin moves already produced a merge conflict in `gateway/platforms/api_server.py` and a new upstream trust check that could reject the configured `base_url`.

**S9 — The adapter Protocol is the swap seam.**
Acceptance: the engine is selected by configuration implementing `probe/start/status/cancel/events`; the product never imports engine internals.
Evidence: `assistant_activity.py:98-116` defines `HermesActivityAdapter`; the app consumes it structurally and the tests already use fakes.

**S10 — Every phase has an exit gate and a stop rule.**
Acceptance: a phase that misses its gate inside its time-box is paused, not extended; the previous phase stays live.

**S11 — The assistant recovers visibly and locally.**
Owner, verbatim: *"porque no hacemos que cuando hermes se caiga demiurgos se reinicie automaticamente? o al menos le diga al usuario que pasó y que si quiere usar el asistente de IA debe reiniciar (y en dicha pantalla emergente aparezca el boton de reiniciar)"*.
Acceptance: (a) a dead gateway is restarted automatically with bounded backoff and an attempt cap; (b) after the cap, the UI states a localized cause and offers a single action that restarts **only** the assistant, leaving the API and the user's in-flight work untouched; (c) no raw provider, gateway or log text is ever shown; (d) refusals a restart cannot fix (pin mismatch, invalid configuration, missing credentials) are reported with their remedy and never restart-loop.

---

## Tasks

| ID | Task | Specs | Route | Status | Commit |
|---|---|---|---|---|---|
| T0.1 | Record the fork-freeze policy and pin rationale in the runtime runbook | S8 | inline | done | 4f98d6d |
| T0.2 | Write the repair runbook (gateway down, pin mismatch, re-provision, log locations) | S8 | inline | done | 4f98d6d |
| T0.5.1 | Gateway supervisor: detect exit, bounded backoff restart, attempt cap | S11 | inline | done | 0742955 |
| T0.5.2 | Supervisor status file plus API read model | S11 | inline | done | 0742955 |
| T0.5.3 | Localized cause vocabulary and mapping (no raw text) | S11 | inline | done | 0742955 |
| T0.5.4 | `POST /api/system/assistant/restart` (authenticated, idempotent, gateway-only) | S11 | inline | done | 0742955 |
| T0.5.5 | UI recovery card/dialog with one restart action | S11 | inline | dropped (D9: the banner is the surface) | — |
| T0.5.7 | Repurpose the existing health banner action and copy (state-dependent, non-modal) | S11 | inline | done | 02294d9 |
| T0.5.6 | Tests: auto-recovery, attempt cap, no-loop on refusals, gateway-only restart | S11 | inline | done | 0742955, 02294d9, 68ab9db |
| T1.1 | Size-based rotation for `demiurgos-api.log`, `demiurgos-gateway.log`, `launcher.log` | S5 | inline | done | e48bb3f, 94dd98c |
| T1.2 | Replace all-or-nothing log assembly with a most-recent tail budget | S5 | inline | done | 88db7c6 |
| T1.3 | Persist an operations ring buffer (endpoint, world, status, duration, error code, run_id) | S5 | inline | done | 2329bd5 |
| T1.4 | Record the assistant turn (run_id, tools, evidence, gate decision, model, timings) | S5 | inline | done (activity + guided turns, L53) | c0f61ea |
| T1.5 | Add `diagnostics.json` to the report contract; bump the relay schema with the relay owner | S5, S6 | delegated (worker + independent verifier) | done in the app and the relay code (schema 3, L53); Worker deploy pending | 57e7b77 |
| T1.6 | Content policy: metadata default, content opt-in, redaction verified | S6 | inline | done | 413dbde |
| T1.7 | Tests: rotation, tail budget, redaction, cap behaviour, never-500 | S5, S6 | inline | done (inventory in L23; two never-500 gaps closed) | 413dbde |
| T2.1 | Define the golden-set corpus format (question, expected facts, must-not, level) | S7 | inline | done | bef30c9 |
| T2.2 | Build the runner `scripts/eval_assistant.py` against a live stack | S7 | inline | done | ddf85a7 |
| T2.3 | Run and record the baseline on the current install | S7 | inline | done (baseline in L30; report local) | — |
| T2.4 | Wire the golden set into the update/release checklist | S7 | inline | done | see L31 |
| T3.1 | Measure the install budget: steps, components, sizes, prerequisites | S4 | inline | done (L33) | see L33 |
| T3.2 | Remove provisioning nothing consumes; keep the one-command path | S3, S4 | inline | done (L35; browser+cua cut; ffmpeg/node are required PM packages) | see L35 |
| T3.3 | Actionable failures: expected-vs-found with remedy on every install/boot gate | S4 | inline | done (L37) | see L37 |
| T3.4 | Publish before/after measurements in the install docs | S4 | inline | done (L35, before/after in `docs/install/INSTALL_BUDGET.md`) | see L35 |
| T4.1 | Provider client for single-shot calls (reuse `assistant_provider_adapters` defaults) | S1, S3 | inline | done (L39) | cd81ab0 |
| T4.2 | Migrate one-shot call sites: import enrichment, semantic intent, edit-suggest, materialization, memory, vision | S1, S3 | inline | done: import enrichment migrated (L40-L41); materialization (L43), memory (L46) and edit-suggest (L49) measured and kept on the gateway; vision already direct; semantic intent and skill routing already `/v1/runs` (T4.4) | 3517144 |
| T4.3 | Differential parity: identical output per migrated prompt vs the gateway path | S3, S7 | inline | done (L46: tool `scripts/check_oneshot_parity.py` with a gateway-vs-gateway control; enrichment PASS 3/3, candidates measured L43/L46/L49) | fd781aa |
| T4.4 | Document the reduced Hermes contract (`/v1/runs` + `chat-completions` for 3 agent-shaped sites + direct provider for structural sites) | S1, S3, S9 | inline | done (L52) | see L52 |
| T5.1 | `OwnRunsAdapter` skeleton behind the Protocol (MCP client, model client, SSE) | S1, S9 | inline | pending | — |
| T5.2 | First-party session store and history replay | S1 | inline | pending | — |
| T5.3 | Config switch with Hermes as default and a one-line kill switch | S3, S9 | inline | pending | — |
| T5.4 | Acceptance: golden-set parity + level-C + full suite, inside the time-box | S7, S10 | inline | pending | — |
| T5.5 | Channels decision: Telegram/TTS/vision stay on Hermes or migrate separately | S1, S10 | ask-on-risk | pending | — |
| T6.1 | Retire Hermes only when S7/S9 are satisfied and channels are resolved | S1, S10 | ask-on-risk | pending | — |

---

## Phase detail

Every phase states entry criteria, exit criteria, estimated sessions (estimate, not a promise), risk and rollback.

### Phase 0 — Freeze the fork (0 sessions of code)

- **What:** write the pin policy and the repair runbook. No source changes.
- **Why:** removes the whole "upstream broke us" failure class for free. It is the cheapest risk reduction available.
- **Entry:** none.
- **Exit:** runbook covers gateway-down, pin mismatch, re-provision, where each log lives, and how to read a report bundle.
- **Risk:** none. **Rollback:** n/a.

### Phase 0.5 — Assistant survival (1–2 sessions)

- **What:** supervise the gateway and add a user-facing recovery action.
- **Why:** today a dead gateway leaves the assistant dead until the user restarts the whole platform (E15, E17), and the UI can already say "unavailable" but offers no way out (E16). Availability is the cheapest resilience win and it does not touch the engine.
- **Design constraints:**
  - The supervisor restarts **only** the gateway child; the API and the user's in-flight work are untouched.
  - **Owner (D10):** one small Python supervisor (`src/tools/demiurgos-suite/wiki/gateway_supervisor.py`) spawned by the launcher in place of `hermes gateway run`; it owns the child, the backoff loop and the structured status file. Not a launcher shell loop: one tested owner, no duplicated state.
  - Exponential backoff with a bounded attempt cap (starting proposal: 3 attempts at 5 s / 15 s / 45 s), then stop and surface the cause. Attempts reset after a gateway run that stays up past a threshold, so three crashes spread over weeks never cap a healthy install.
  - One small status file the API reads (state, attempts, last error class, last restart time); no new database. Lives beside the launcher pid files in the same runtime state dir; JSON with an explicit schema, atomic write.
  - Localized cause from a closed vocabulary. **Correction (L11):** the supervisor emits only what it can observe without parsing log text — `not_started`, `exited`, `config_invalid`. `provider_rejected` and `timeout` stay in the per-turn failure taxonomy (`assistant-failure-recovery.md` S3/S4); a pin mismatch never reaches the supervisor because the launcher already rejects the runtime at boot (`verify_product_runtime` runs `provision-hermes.sh --check`), so it presents as `not_started`. Never raw log or provider text.
  - The UI offers exactly one action: "Reiniciar asistente" → `POST /api/system/assistant/restart` (authenticated, idempotent, rate-limited) → gateway-only restart.
  - **Reuse the existing non-modal health banner** (`AIAssistantSidebar.tsx:891-905`) and its periodic recheck instead of adding a modal. Its single action becomes state-dependent: `gatewayDown` → restart the assistant; `pendingReload` → restart the assistant so it loads the new configuration; `notConfigured` → open Profile (no restart helps). Copy changes from "vuelve a iniciar Demiurgos" to the in-place action.
  - **pendingReload correction (L11):** a gateway-only restart is what loads the new `config.yaml`, but `_resolve_assistant_runtime_state` only reports `active` after a recorded acceptance for that revision. The restart action therefore also re-runs the existing bounded `_converge_assistant_acceptance` in the API, so the banner can clear without a platform restart.
  - **Background-first:** a restart that completes while idle is invisible (the banner auto-hides on the next recheck). The banner only becomes visible if a turn was lost or recovery failed.
  - No auto-restart for refusals a restart cannot fix (`config_invalid`, missing or invalid credentials): report the cause with its remedy instead.
- **Entry:** Phase 0 done.
- **Exit:** killing the gateway by hand brings it back inside the backoff window and the assistant answers again; forcing a failure past the cap shows the cause and the restart button fixes it **without reloading the app**; tests cover both paths and the no-loop rule.
- **Risk:** low-medium (child-process lifecycle). **Rollback:** one config flag disables the supervisor; manual restart keeps working.

### Phase 1 — Diagnostics in bug reports (2–3 sessions)

- **What:** rotate logs; send the tail instead of dropping everything; add a structured `diagnostics.json`.
- **Why:** today a report after weeks of use can arrive with zero logs (see Evidence E4), and there is no record of the failing turn (E5). This is the highest-value, lowest-risk investment for real support.
- **Design constraints:**
  - The operations ring must survive a crash: append to a small JSONL under the install state dir, capped by entries and bytes (e.g. 200 entries / 512 KB).
  - Assistant turn fields: `request_id`, `run_id`, `tools[] = {name, ok, duration_ms}`, `evidence_status` (`complete|incomplete|none`), `semantic_decision` (`state`, `action`), `model`, `stage_timings`, `error_code`.
  - World identification in metadata is a hash by default; the real name is content, therefore opt-in (S6).
  - Log assembly must be deterministic: newest files first, per-file and total byte budgets, never a silent empty payload.
- **Entry:** Phase 0 done.
- **Exit:** a report generated after more than 64 KB of logs still carries (a) the last log window, (b) the operations ring, (c) the failing turn; every case covered by tests; no endpoint can 500 on a bad source.
- **Risk:** low; the report path is isolated from the assistant path. **Rollback:** revert the phase; reports keep working with text logs only.

### Phase 2 — Golden set (2–3 sessions)

- **What:** a per-world corpus of level-C questions with expected facts and must-not cases; a runner; a recorded baseline.
- **Why:** today the only acceptance of assistant quality is the Owner asking manually (`ASSISTANT_WORLD_READING.md:229`). Without a baseline, both keeping and replacing the engine are blind decisions.
- **Coverage minimum:** 15–25 level-C cases per world; must-not cases for invented canon, claimed authority, blind answers when the graph is down, wrong language/tone.
- **Entry:** Phase 1 done (so a failing case can be diagnosed).
- **Exit:** `scripts/eval_assistant.py` prints per-case PASS/FAIL, the baseline is recorded in this document, and the command is in the update checklist.
- **Risk:** low. **Rollback:** the runner is a dev tool; it never mutates the install.

### Phase 3 — Installer audit (2–3 sessions)

- **What:** measure, cut, and make failures actionable.
- **Why:** one command already exists (`curl … | bash`); the problem is what it installs (E8).
- **Entry:** Phase 1 done (diagnostics make install failures debuggable).
- **Exit:** a published install budget (components, sizes, steps) before/after; provisioning that nothing consumes is removed; every boot/install failure names expected-vs-found with a remedy.
- **Risk:** medium (installer is the support surface). **Rollback:** installer changes ship as separate commits with contract tests.

### Phase 4 — Direct provider for one-shot calls (2–4 sessions)

- **What:** talk to the configured provider directly for structural text→JSON and text→text calls; keep Hermes for `/v1/runs` (revised L52: also `chat-completions` for three measured agent-shaped sites).
- **Why:** removes most gateway call sites, the `tool_choice: none` fork dependency for those paths, and one class of failure.
- **Constraint:** one call site per commit, each with a differential check proving the same output for the same prompt.
- **Entry:** Phase 2 baseline recorded.
- **Exit:** structural one-shot sites migrated to the direct provider (import enrichment; vision already direct); the three agent-shaped sites measured and deliberately kept on `chat-completions` (L43/L46/L49); the reduced contract documented in `docs/architecture/assistant-engine-contract.md` (L52).
- **Risk:** medium-low. **Rollback:** per-call-site revert.

### Phase 5 — Own engine behind the Protocol (8–15 sessions, optional)

- **What:** implement `probe/start/status/cancel/events` with a model client, an MCP tool loop, SSE and a first-party session store.
- **Why:** ownership of the engine is a strategic goal, not an emergency (S1). It only starts if Phases 1–4 still leave a real pain.
- **Hard gates:** golden-set parity, a level-C conversation against a real world, full suite green, kill switch proven by switching back.
- **Time-box:** if the exit gate is not met inside the box, the phase is paused and Hermes stays; the work is behind a config switch, so nothing regresses.
- **Risk:** high (the product's differentiator). **Rollback:** flip the config to Hermes.

### Phase 6 — Retire Hermes (2–3 sessions)

- **What:** remove the pinned runtime from the install once Phase 5 is accepted and Telegram/TTS/vision are resolved.
- **Entry:** Phase 5 accepted; channels decision recorded.
- **Exit:** install no longer provisions the runtime; MIT notice handling updated; uninstall path documented.
- **Risk:** medium. **Rollback:** the pinned provisioner remains available until the next release cycle.

---

## Evidence (verified 2026-11-23, read-only)

- **E1 — Swap seam exists.** `src/tools/demiurgos-suite/wiki/assistant_activity.py:98-116` defines `HermesActivityAdapter` (`probe/start/status/cancel/events`); the product consumes it structurally and the tests already use fakes. The concrete class (`HermesRunsActivityAdapter`, same file:118) is the only production implementation.
- **E2 — Gateway contract actually used.** `GET /capabilities`, `POST /runs`, `GET /runs/{id}`, `GET /runs/{id}/events` (SSE), `POST /runs/{id}/stop`; plus `POST /v1/chat/completions` and `/health`. See `assistant_activity.py:138-237`, `api_server.py:8992-9066`, `hermes_run_probe.py`.
- **E3 — Logs do land in the install root.** `scripts/start-demiurgos.sh:101-106` defines `LOG_DIR=$INSTALL_ROOT/logs` with `demiurgos-api.log`, `demiurgos-gateway.log`, `launcher.log`; redirections at `:686` and `:700`.
- **E4 — No rotation, and the cap drops everything.** No rotation exists in any script. `bug_report.py:597-603` returns `included: False` with `"logs exceed the size cap"` when the concatenated logs exceed 64 KB (`_LOGS_MAX_BYTES = 65536`).
- **E5 — No structured turn record.** The gateway path logs text previews only: `prompt[:120]`, `content[:200]`, `resp.text[:500]` (`api_server.py:12416-12516`). No run id, tool list, evidence state, gate decision or stage timings.
- **E6 — Logs are default-on and secret-redacted.** `bug_report.py:565-609, 611-625`; redaction via `content_scan.redact_secrets`. Redaction covers secrets, not world content.
- **E7 — Delivery goes through an external relay.** `bug_report.py:216-238, 276-284`: the app posts the bundle to `relay_url`; the provider credential/owner inbox live only in the relay. The relay implementation is NOT in this repository (only install scripts reference bug-report env vars), so relay schema changes require coordination.
- **E8 — The one-command install exists and is heavy.** `README.md:47` (`curl … | bash`), `install.sh` (`bootstrap_web_app` → signed core → `install-demiurgos.sh`), `scripts/provision-hermes.sh` (pinned checkout + `setup-hermes.sh` + `uv` + Python 3.14 + hash-locked deps), plus the app venv and MCP profile.
- **E9 — Hermes scale.** Pinned checkout on this machine: ~440 MB, and non-test Python: `agent/` 150,207 lines / 415 files, `gateway/` 128,974 / 345, `tools/` 129,685 / 367, `plugins/` 91,999 / 304. MIT (`Copyright (c) 2025 Nous Research`).
- **E10 — The fork exists for one patch.** `odd/tasks/hermes-core-runtime.md` S3: `tool_choice: "none"` support. Past pin moves produced a merge conflict in `gateway/platforms/api_server.py` (L8) and a new upstream trust check on bare `custom` base URLs (L10).
- **E11 — The app boots without the assistant.** Same document, S9: the web app still boots when the assistant is unavailable; readiness stays honest.
- **E12 — Wiring gate is not quality.** `scripts/check_assistant_graph.py` checks MCP wiring only; level C is manual (`docs/architecture/ASSISTANT_WORLD_READING.md:178, 229-231`). No evaluation corpus exists in the repository.
- **E13 — Channels depend on Hermes.** Telegram via `.hermes/plugins/demiurgos-idea-capture` (+ `pre_gateway_dispatch`, platform registration, media caches); TTS via `scripts/hermes_tts_voice.py`; image/voice enrichment via the gateway and bundled adapters.
- **E14 — Config is a Hermes artifact.** `assistant_settings.py` reads/writes the active profile's `config.yaml` (`model.provider`, bare `custom` + `base_url`); `assistant_provider_adapters.py` already holds provider-neutral endpoints and discovery.
- **E15 — No gateway supervision.** Launcher actions are `start|restart|stop|install` (`scripts/start-demiurgos.sh:975-993`); `restart` runs `stop_all; start_services`, i.e. the whole platform. The gateway child is started in the background (`:700`) and nothing respawns it if it exits.
- **E16 — The UI already has a non-modal health banner, but its action only re-probes.** `AIAssistantSidebar.tsx:891-905` renders a slim banner (not a modal) driven by three localized states (`assistant.health.notConfigured`, `gatewayDown`, `pendingReload`); the `Reintentar` button calls `checkHealth()` (`:466-494`), which re-probes on demand, on focus and on a periodic interval. There is no restart action, so a dead gateway keeps reporting "down" forever.
- **E17 — The only restart is platform-wide.** `POST /api/system/restart` dispatches the launcher's `restart` (`system_control.py:184-192`), which stops and starts API and gateway together; there is no gateway-only action.
- **E18 — The three launcher logs have append-only writers and no rotation.** `scripts/start-demiurgos.sh:324` (`log_event`), `:749` (`>>"$API_LOG" 2>&1`) and `:772` (`>>"$GATEWAY_LOG" 2>&1`) are the only writers; `gateway_supervisor._run_once` passes no `stdout`/`stderr` to `Popen`, so the gateway child inherits the supervisor's `O_APPEND` fd. No rotation existed in any script (E4).

## Decisions recorded

- **D1** Keep Hermes as the engine now; ownership is a later, evidence-gated decision (S1, S2).
- **D2** Diagnostics (Phase 1) ship before the golden set (Phase 2) because they fix today's support pain.
- **D3** No engine work before measurement exists (S2, S7).
- **D4** Freeze the pin; move it only for a required feature (S8).
- **D5** Diagnostics are metadata by default; content is opt-in (S6).
- **D6** The `HermesActivityAdapter` Protocol is the only swap seam (S9).
- **D7** Every phase carries a time-box and an abandon criterion (S10).
- **D8** Assistant recovery is bounded, visible and gateway-only: auto-restart with an attempt cap, then one user action that never reloads the platform; no restart-loop on refusals a restart cannot fix (S11).
- **D9** Background-first recovery: a successful restart while idle is invisible; the banner appears only when a turn was lost or recovery failed. Reuse the existing health banner instead of adding a modal.
- **D10** The gateway supervisor is one small Python process the launcher spawns in place of the gateway command; it owns the child, the bounded backoff and the JSON status file. The launcher keeps owning process lifecycle (start/stop/restart), and the API never spawns the gateway itself.
- **D11** The supervisor's cause vocabulary is limited to what it observes without parsing log text: `not_started`, `exited`, `config_invalid`. Provider refusals and timeouts remain per-turn causes (`assistant-failure-recovery.md` S3/S4); a pin mismatch is rejected at boot by the launcher and presents as `not_started`.
- **D12** Assistant restart is a launcher action (`restart-assistant`) dispatched detached by the API, exactly like the platform restart: same auth gate, same file-based stderr capture, no user input reaching the shell. The API adds idempotency/rate limiting and re-runs the bounded acceptance convergence after dispatch.
- **D13** The recovery read model is its own authenticated endpoint (`GET /api/system/assistant`) so assistant settings stays a settings contract; the UI fetches it only while the assistant is degraded.
- **D14** Log rotation is one small Python module (`log_rotation.py`) driven by the API's existing background lifecycle; the launcher stays the owner of *where* the logs live and exports `DEMIURGOS_LOG_DIR`. It rotates by copy+truncate, never by renaming a live log, because all three logs are written through `O_APPEND` shell handles that must keep pointing at the live path; archives are named `<log>.N` so the existing `*.log` glob in `bug_report` cannot read the same bytes twice. What is bounded is the archive count, not the bytes: a file that overshoots between checks is archived whole.
- **D15** The content policy is a field rule on the app's own writers, not a prose heuristic: `preview=` is the field the gateway records use for prompt/answer tails (`api_server.py`, `Hermes GW START/DONE`), so the report replaces that payload and keeps the rest of the record (`len=`, session, timing, outcome). The opt-in travels as the `x-bugreport-content` header rather than a payload field because the relay validates an exact key set and a new field would need a schema bump on a service outside this repo. The label (`== content snippets included at the reporter's request ==`) lives inside `logs`, is charged to the same byte budget, and is decided on the shipped text — never on what the sources contained. The policy is re-enforced on `/submit` and `/fallback`, so the panel is not a trust boundary.

- **D16** The golden set is a per-world corpus under `src/tools/demiurgos-suite/wiki/tests/fixtures/assistant-golden/`, mirroring the intent-corpus layout: a `README.md` contract, closed vocabularies in `labels.yaml`, a JSON Schema (`schema.json`) for a `cases.yaml` document and the world descriptor, and one world directory per `<slug>`. A world declares `source: fixture` (its fichas live under the corpus root — deterministic, CI-safe; the graph indexer already ignores the descriptor and cases because it scans only `lore/`, `personajes/`, `referencias/`) or `source: data-root` (a real world resolved from `DEMIURGOS_DATA_ROOT/mundos/<name>`, for a release baseline on the Owner's install). Assertions are facts (`expected_facts` with `any_of`), the citation (`source_paths`), deterministic forbidden strings, and judged `must_not` codes — never the reply prose. The corpus is a dev fixture: no runtime path reads it.

- **D17** The golden-set runner is `scripts/eval_assistant.py`, a read-only stdlib-only dev tool that follows the documented Hermes API server contract (`/capabilities`, `POST /runs`, `GET /runs/{id}/events`) and is not part of the payload, exactly like `scripts/check_assistant_graph.py`. It has two modes: `--validate-only` (schema rules + OKF ficha validation for fixture worlds; deterministic, no network) and live (ask each case's `question`, fold the SSE stream, evaluate). Live by default only runs `source: data-root` worlds, because a fixture world lives in the corpus and is not indexed by the running gateway's `mundos`; `--allow-fixture-live` overrides only for a stack configured to index it. Evaluation is deterministic (every `expected_facts` group matches an `any_of`, no `must_not.strings`, at least one `source_paths` cited) plus an advisory language heuristic; semantic `invented_canon`/`claimed_authority`/`blind_answer`/`wrong_tone` are written as `judge:` flags for a human, never silently passed. The report carries metadata and per-case verdicts, not answer text unless `--include-answers` (S6). **Correction (T2.2 fix):** the runner first shipped against the gateway `/v1/runs`; that measures the raw engine, not the product, because it bypasses `_build_ai_ask_prompt`. It now measures the product path `POST /api/{mundo}/ai/ask/activity` with a loopback local-dev session; the 5/16 → 15/16 gap is the product prompt's contribution.

## Open questions (need the Owner or the relay owner)

1. Relay ownership: who owns the endpoint and who can bump the schema to carry `diagnostics.json`? **App side landed 2026-11-24 (schema 3 + one-step downgrade, L19)**; the relay still has to accept schema 3, and until it does every report pays one rejected probe before the downgraded retry.
2. Are Telegram, TTS and vision **must-keep** product features, or nice-to-have? (Decides the true cost of Phase 6.)
3. Is the world name acceptable diagnostic metadata, or must it be hashed even though the recipient is the Owner?
4. ~~Log rotation owner: launcher (shell) or a small Python writer inside the API? (Prefer one owner, tested.)~~ **Resolved 2026-11-24 (D14):** `log_rotation.py`, run by the API's boot thread; the launcher exports `DEMIURGOS_LOG_DIR` and stays the owner of the location.
5. ~~Should `collect-diagnostics.sh` produce the same `diagnostics.json` format, so manual and automated bundles are interchangeable?~~ **Resolved 2026-11-24 (L19): yes**, the script calls the same module and writes the identical document.
6. Supervisor owner: launcher shell loop or a small Python supervisor with structured state and logs? (Prefer one owner, tested.)
7. Recovery surface: non-blocking banner in the assistant panel, or a modal dialog? (A modal interrupts imports and edits in progress; a banner does not.)
8. Backoff parameters: is 3 attempts at 5 s / 15 s / 45 s the right starting point, or should the last attempt be manual-only?
9. Does a gateway-only restart suffice for `pendingReload` (the new configuration is read on start), or does that state still require a platform restart?
10. ~~**T4.4 premise (raised by L43/L46):** several one-shot sites depend on the Hermes agent system prompt (generative prose, memory-kind taxonomy). Do they stay on `chat-completions` (T4.4 becomes "document the reduced contract" instead of "remove it"), or does each product prompt get hardened to be self-sufficient and re-measured with `scripts/check_oneshot_parity.py`?~~ **Resolved 2026-11-29 (L52, Owner):** the three system-prompt-dependent sites stay on `chat-completions`; T4.4 documents the reduced contract. Hardening product prompts is deferred and only revisited per site with `scripts/check_oneshot_parity.py`; the contract lives in `docs/architecture/assistant-engine-contract.md`.

## Resume protocol (for future sessions)

1. Search Engram for `odd/assistant-runtime-evolution/tasks` and read the full observation; then read this file.
2. Read `nec/checkpoint`.
3. Read `## Tasks`; the next unfinished task is the entry point. Do not start a later phase before the previous exit gate is observed.
4. Quote the task by reference: `Spec: odd/tasks/assistant-runtime-evolution.md, T1.2, S5`.
5. Record in `## Log` the task outcome, the evidence and the next step; mirror at every phase transition.

---

## Log

**L1 (Owner request, verbatim, 2026-11-23):** *"ok, crea una documentacion por fases de este cambio. Todo bien detallado, y le daremos en sesiones futuras paso a paso, te parece bien?"*

**L2 (scope-defining Owner statements, verbatim, same conversation):**
- *"yo veo a Demiurgos completamente unido a su Asistente de IA. Para mi eso es el 50% del producto. Por eso me preocupa que no funcione adecuadamente"*
- *"lo que me preocupa es tener una herramienta que se puede romper y que no pueda reparar adecuadamente ya que no es 100% mia. Y que se caiga el sistema en una pc que no sea la mia. Me encantaria que Demiurgos sea absolutamente sencillo de instalar. 1 solo comando y listo. Que no instale tantas cosas y que el usuario no se complique tanto la vida."*
- *"tengo miedo porque ya hoy demiurgos funciona bastante bien, me da miedo que despues de los cambios todo se caiga a pedazos y comience una incanzable caza de bugs. Lo de Engram fue facil. Pero me da miedo que esto se convierta en un agujero interminable de tiempo"*
- *"cuando un usuario haga un reporte de errores, tambien adjunte un archivo de logs de que fue lo que se hizo y en que falló el sistema... con esa informacion es mas simple de parte de un agente saber donde está el error y asi no dependemos al 100% de que el usuario haya situado perfectamente donde está el bugs que está reportando"*
- *"me recomiendas entonces que mantenga Hermes verdad? pero que podamos observar cuando algo se rompe, correcto?"*

**L3 (analysis, read-only session):** mapped the real Hermes surface (E1–E14). Conclusion: the assistant's *brain* (prompt, memory, world context, skill routing, semantic gates, graph tools, evidence, validation) is already Demiurgos-owned; Hermes is the *engine* (model transport, tool loop, session transcript, skills injection, streaming). The only indispensable engine capability is the tool loop plus sessions. Everything else is single-shot calls or channels.

**L4 (decision):** keep Hermes; invest first in observability and measurement (D1–D3). Phase ordering: freeze → diagnostics → golden set → install audit → direct provider → optional own engine → optional retirement.

**L5 (evidence used to prioritize Phase 1):** the bug-report log path exists end to end (E3, E6, E7), but three defects make it fail the Owner's goal: no rotation with an all-or-nothing 64 KB drop (E4), no structured turn record (E5), and no content policy (E6). These are small, isolated fixes with no runtime risk.

**L6 (assumption, marked):** effort estimates are session-count estimates, not commitments. Relay-side behaviour is unverified from this repository (E7) and is listed as an open question.

**L7 (Owner request, verbatim, 2026-11-23):** *"ok y porque no hacemos que cuando hermes se caiga demiurgos se reinicie automaticamente? o al menos le diga al usuario que pasó y que si quiere usar el asistente de IA debe reiniciar (y en dicha pantalla emergente aparezca el boton de reiniciar)"*
Scope added: Phase 0.5 (S11, T0.5.1–T0.5.6). Verified gaps: no gateway supervisor (E15), the UI already models unavailability but exposes no recovery (E16), and the only restart is platform-wide (E17). Decision D8: bounded, visible, gateway-only recovery; never restart-loop on refusals a restart cannot fix. This phase does **not** detect silent degradation — that remains Phase 2's job.

**L8 (Owner question, verbatim, 2026-11-23):** *"y no se podria reiniciar en segundo plano sin molestar al usuario?"*
Answer recorded: yes, background-first is the default (D9). Evidence correction: the UI banner is already non-modal and already re-probes on focus and on an interval (`AIAssistantSidebar.tsx:891-905`, `:466-494`), so the visible surface is mostly built and auto-hides. Remaining work is the supervisor, the gateway-only restart endpoint, and making the banner's existing button state-dependent (T0.5.7). Visible only when a turn was lost or recovery failed.

**L9 (Owner authorization, verbatim, 2026-11-23):** *"seguimos con el plan del checkpoint"*. Scope: Phase 0 complete plus the core of Phase 0.5, on an isolated worktree (Owner chose "Worktree aislado (Recomendado)" over the current checkout). Technical decisions taken without asking: the supervisor is one small Python process with structured state (not a launcher shell loop), and the starting backoff is 3 attempts at 5 s / 15 s / 45 s, configurable. `pendingReload` is a code question, verified before the banner mapping is written.

**L10 (T0.1/T0.2 evidence, commit `4f98d6d`):** `docs/architecture/assistant-runtime-runbook.md`. Verified against the source before writing: pin `d046ff99…` and the fork URL come from `scripts/provision-hermes.sh:36-37`; the `no_tools` tree check is `:144-145`; the staging/backup provisioning (`hermes-agent.previous-<timestamp>`, scratch HOME) is `:148-197`; the profile seeding is `:204-226`; the layout and `--check` mode are `:47-124`; logs are `scripts/start-demiurgos.sh:101-106` with redirections at `:686` and `:700`; the launcher actions are `:975-996` and the entry point is `<root>/bin/demiurgos` (`:922-938`); the report payload/redaction/64 KB drop are `bug_report.py:78,96-97,470-492,565-609`; the manual bundle is `scripts/collect-diagnostics.sh`; the payload ships both scripts (`scripts/install-local.sh:251-253`). Phase 0 exit gate met: gateway-down, pin mismatch, re-provision, log locations and bundle reading are all covered. Route: inline; docs-only, so structural readback is the proportional check.

**L11 (Phase 0.5 design verified in code, 2026-11-23):** corrections that the implementation follows.

- The launcher already rejects a pin mismatch at boot: `verify_product_runtime` (`scripts/start-demiurgos.sh:738-744`) runs `provision-hermes.sh --check` and clears `HERMES_BIN`; a mismatch therefore presents as "the runtime was never started", never as a restart loop. The supervisor does not duplicate the pin check (D11).
- `pendingReload` is not "needs a restart": `_resolve_assistant_runtime_state` (`api_server.py:1190-1213`) returns it whenever the gateway is live but this revision has no recorded `runtime: accepted` evidence. Only the bounded `_converge_assistant_acceptance` (`api_server.py:1106-1160`, started once at boot at `:395`) records it. A gateway-only restart loads the new `config.yaml`, and the restart action must also re-run convergence, or the banner never clears without a platform restart.
- The provider/timeout causes are already classified per turn (`assistant-failure-recovery.md` T3/T4); parsing gateway log text in the supervisor would duplicate them and break S11(c).
- The launcher kills descendants of a component pid (`_kill_process` + `pgrep -P`), and the port fallback gates on the cmdline; the supervisor's cmdline must therefore be recognised by `is_gateway_cmdline` (it will be, because it carries the Hermes path and `gateway run`), and a pid-file stop must terminate the child through the supervisor's own signal handling.
- The UI comment in `AIAssistantSidebar.tsx:471-476` already claims "the launcher restarts Hermes without touching this page"; today that is false (E15). Phase 0.5 makes it true.

Frozen contract for the implementation:

- Status file: `<launcher state dir>/gateway-supervisor.json`, schema `demiurgos.gateway-supervisor/v1`, keys `{schema, state: starting|running|restarting|failed|stopped, cause: null|not_started|exited|config_invalid, attempts, max_attempts, last_exit_code, last_restart_at, updated_at, supervisor_pid, gateway_pid}`; atomic write; unknown state/schema fails closed in the reader.
- Env tuning: `DEMIURGOS_GATEWAY_SUPERVISOR=0` disables the wrapper (spawn once, current behavior); `DEMIURGOS_GATEWAY_BACKOFF="5,15,45"`; `DEMIURGOS_GATEWAY_MAX_ATTEMPTS=3`; `DEMIURGOS_GATEWAY_RESET_AFTER_SECONDS` resets attempts after a healthy run.
- `GET /api/system/assistant` → `{gateway_running, state, cause, attempts, can_restart, updated_at}` (authenticated, fail-closed).
- `POST /api/system/assistant/restart` → `{action: "assistant-restart", accepted: true|false, coalesced?: true, error?: string}`; authenticated, idempotent inside a 5 s window, dispatches the launcher `restart-assistant` detached, then re-runs the bounded acceptance convergence.
- Launcher action `restart-assistant`: `stop_component gateway`, wait for the gateway port to be free, then `start_services` (which re-exports the runtime env, re-verifies the pin and re-seeds the key) without touching the API.
- i18n keys: `assistant.health.restart`, `assistant.health.restarting`, `assistant.health.restartFailed`, `assistant.health.configInvalid` (es/en).
- Tests: supervisor (cap, no-loop on `config_invalid`, kill switch, attempts reset, status schema), reader/view mapping (each cause and `can_restart`), endpoint (auth, idempotent window, gateway-only action, convergence hook), frontend banner (restart on gatewayDown/pendingReload, cause copy, failure copy), and one existing-behavior test per touched surface (system restart/shutdown unchanged; banner notConfigured unchanged).


**L12 (Phase 0.5 implementation + independent verification, 2026-11-23):** Phase 0.5 core is implemented on `feat/assistant-runtime-evolution` and its two candidate-caused blockers were fixed in `68ab9db`.

- Worktree setup: `demiurgos-worktrees/assistant-runtime-evolution`, own `.venv` (requirements.txt + pytest) and own `.codegraph` index; `frontend/node_modules` is a local symlink to the main checkout and `frontend/dist` was built (`index-gO4a79yV.js`). `.venv` and `node_modules` are untracked local artifacts, never committed.
- Commits: `4f98d6d` runbook, `8f6a19e`/`106d3fe` plan+contract docs, `0742955` backend, `02294d9` frontend, `21a73da` cherry-picked test-hermeticity guard (b97f892 from `feat/methodology-field-rules`; without it a full suite run hits the operator's live gateway — live incident 2026-11-22), `4ab928b` payload manifest, `68ab9db` verification fixes.
- Tests authored before implementation in each unit; the first full execution happened after it, so no RED is claimed. The frontend tests were mutation-checked (`canRestartAssistant = false` made both new action tests fail) to prove they bite.
- Independent verifier (`gentle-ai-verify`, read-only) found B1 (high) and B2 (medium), plus F1-F7. Fixed: B1 (supervisor 3 s escalation inside the launcher's 6 s window + the launcher kills the recorded gateway pid, with two regression tests), B2 (restart action gated on `key_configured` and `can_restart`, plus the `unavailable` remedy copy), F2 (failed dispatch returns one fixed string, never launcher stderr), F3 (cmdline match narrowed to `-m gateway_supervisor`), F4 (20 s coalescing window covers a real restart), F7/S8 (runbook now documents the supervisor, `gateway-supervisor.json`, the closed supervisor vocabulary and `restart-assistant`). Deferred with rationale: F5 (a pin mismatch surfaces as `not_started`; the launcher rejects it at boot and the runbook names the remedy), F6 (`restart-assistant` may *start* a down API through `start_services`; it can never stop it).
- Full backend suite with the guard and no live-E2E opt-in: **5358 passed, 37 skipped, 0 failed** (baseline `master` + the guard: 11 environmental failures). Frontend: **1837 passed** (139 files) before the last two banner tests, **95 passed** in the sidebar file after them; `npm run typecheck` clean; `npm run build` clean. Assistant wiring gate: `python3 scripts/check_assistant_graph.py` → `VERDICT: PASS (2 warnings)`.
- Payload: `scripts/derive_payload_manifest.py --check` is fresh (192 files) after adding the two new modules.
- Not exercised end-to-end: a real kill of the live gateway (would touch the operator's running install). The supervisor behavior is covered by process tests with a fake child; the Owner's live check (kill the gateway → it returns; force past the cap → the cause appears and the button fixes it) remains the Phase 0.5 exit gate.

**L13 (native RDD review, 2026-11-23):** the Owner granted the candidate consent through the native `question` envelope ("Revisar este cambio"). The lineage `review-d3b28d2fe8a10597` froze the target `sha256:018bf333…` over `d3b8700..HEAD` with lenses `review-risk, review-resilience, review-readability, review-reliability`.

- Captured with `admission_decision: completed`: `review-risk`, `review-readability`, `review-reliability`.
- `review-resilience` never produced a result on this OpenCode host: the Task returned `opencode_task_output_empty` on the first grouped launch and on two bound-STSATUS retries (including a withdrawn-and-reoffered slot). It was declared unachievable with the provider's own command (`review capture-unachievable --reason host_agent_output_empty`), which is the documented continuation for that slot.
- The lineage is therefore terminal with `stop/unachievable_lens_slot` and **no approval receipt**: no reduction ran, so no lens findings were surfaced, and no delivery was attempted. Delivery remains the Owner's decision under ordinary repository policy; this is a host-side capture defect, not a candidate verdict.
- Risk coverage for the process-lifecycle surface did happen outside the native review: the independent verifier found and we fixed B1 (orphaned TERM-ignoring gateway) and B2 (banner offered a restart it could not fix), each with regression tests. A scoped re-review (smaller candidate or a single lens) is the clean way to obtain a native receipt if the Owner wants one before publishing.

**L14 (Phase 0.5 live exit gate, 2026-11-23, dev stack from this worktree):** the Owner confirmed Demiurgos was not running, so the gate ran on a fresh dev stack (ports 8000/8642 free, `start-demiurgos.sh --build-if-stale`) and the machine was left stopped afterwards.

- Boot: API `/health` 200; exactly one gateway process listening on 8642 (`hermes`, pid 181891) with `gateway.pid` holding supervisor 180752 and `gateway-supervisor.json` = `{state: running, attempts: 0, max_attempts: 3}`.
- Auto-recovery (S11a): `SIGTERM` to the gateway child → supervisor wrote `restarting` and spawned a new child after the 5 s backoff (new pid 181098, attempts 1); the port reopened once the runtime warmed. API stayed 200 the whole time.
- Bounded cap (S11a): three consecutive exits inside the reset window produced attempts 1→2→3 and then `failed/exited` (last_exit_code -15), the supervisor exited, the gateway stayed down, the port closed and the API still answered 200. No restart loop.
- Manual assistant-only restart (S11b, the exact launcher action the banner dispatches): `start-demiurgos.sh restart-assistant` printed `Already running api (pid 180756)`, started a new supervisor (182654) with attempts reset to 0, and the gateway returned; the API pid was unchanged before/after.
- Shutdown: `start-demiurgos.sh stop` reported `Stopped gateway (pid 182654)` and `Stopped api (pid 180756)`; the supervisor wrote `state: stopped` on TERM, and both ports are free again.
- Not exercised by the agent: the authenticated browser banner (local-dev login requires the Owner's session). The read model is unit-tested (`test_assistant_recovery.py`, `test_assistant_recovery_routes.py`) and the banner's action is the launcher call proven above; the Owner can confirm the visual leg at will.

**L15 (T1.1 rotation, commit `e48bb3f`, 2026-11-24):** size-based rotation for the three launcher logs, verified before writing: the only writers are the launcher's own `log_event` (`scripts/start-demiurgos.sh:324`), the API spawn (`:749`, `>>"$API_LOG" 2>&1`) and the gateway supervisor spawn (`:772`, `>>"$GATEWAY_LOG" 2>&1`); `gateway_supervisor._run_once` passes no `stdout`/`stderr` to `Popen`, so the child inherits that `O_APPEND` fd and never opens the log itself (E18).

- Decision D14 (open question 4 resolved): one Python owner, `log_rotation.py`, started by the API's boot thread; the launcher exports `DEMIURGOS_LOG_DIR` so the location still has a single owner. Copy+truncate instead of rename because truncation keeps every live `O_APPEND` handle on the live path (a rename would move the writes into the archive and leave the live path empty until the next restart). Archives are `<log>.N`, which cannot match `bug_report._default_log_source`'s `*.log` glob, so today's report payload is unchanged.
- Tests authored before the module (RED = collection `ModuleNotFoundError`), then GREEN. `test_log_rotation.py` (27) covers the caps, the shift order, the `*.log` glob, the symlink and missing-dir paths, settings and the loop; `test_log_rotation_safety.py` (8) is the verifier's durable probe set: a real `O_APPEND` fd and a real bash `>>` fd keep writing to the live path across a rotation with no NUL hole, filesystem failures are inert, the archive count is bounded, and the archive keeps the live file's mode.
- Checks: focused 35 passed; full wiki suite 5384 passed / 37 skipped / 4 failed, and all four are environmental (`/` has 1.99 GiB free, the installer tests demand 2 GiB — same class as the 11 baseline failures in L12); `scripts/derive_payload_manifest.py --check` fresh (193 files, new module listed); `scripts/check_assistant_graph.py` → `VERDICT: PASS (2 warnings)`.
- Independent verifier: S5 for T1.1 **MET**, no blockers. Advisories taken: A1 fixed (the archive now inherits the live mode, plus a test); A2 fixed (the docstring now says the archive count is bounded, not the bytes). Advisories recorded and left as-is: A3 (bytes appended inside the copy→truncate window are lost; documented, and the window runs every 300 s), A4 (`rotate_log_dir` rotates every `*.log` in a directory the launcher owns, not only the three names), A5 (until T1.2 a post-rotation report reads only the live files, so it can carry a short window), A6 (copy+truncate across a live fd was proven on Linux only; on Windows an `os.truncate` failure returns `[]` and leaves the log untouched — unverified on Windows).
- Route: inline (one coherent change, ~690 authored lines including tests; splitting it would separate the behavior from its proof). Risk: item 5 (the payload manifest and the launcher export are delivery surface — a missing module would ship a broken feature).
- Native review (RDD on, consent granted by the Owner through the native envelope): lineage `review-5dfd6190f1e035da`, target `sha256:469d57a2…eb427905`, `cb8c815..f15ac2b`, lenses `review-risk`, `review-resilience`, `review-reliability` — the resilience lens captured this time, unlike L13. All three admitted (`admission_decision: completed`); state `approved`; receipt acknowledged and authority burned (`gentle-ai.review-acknowledged/v1`). No blockers; nine non-blocking findings.
- Review advisories closed in `94dd98c` (three that change behaviour): copy-then-evict (a failed copy no longer destroys retained generations, plus its test), a logged warning instead of a silent per-pass failure (plus its test), and a private-mode staged copy so a hardened log is never briefly world-readable (plus its test). The shell append probe now waits on a sentinel instead of a 1 s sleep. Left as recorded advisories: the copy→truncate window still loses in-flight bytes (documented), rotation still covers every `*.log` in the launcher-owned directory (A4), `DEMIURGOS_LOG_DIR` is still only exercised through the Python seam (a launcher-level test would duplicate the wiring), and the return value still underreports a truncate-only failure. After the fixes: focused 38 passed; full suite 5394 passed / 37 skipped / 5 failed, all five environmental (the 2 GiB disk gate; the fifth appeared only because free space dropped to 1.93 GiB).

**L16 (T1.2 newest log window, commit `88db7c6`, 2026-11-24):** the assembler no longer drops every log when the redacted text passes the cap.

- Shape: `_default_log_source` walks newest first — the live `*.log` (at most `_LOG_SOURCE_MAX_BYTES` = 16 KiB of its newest bytes, read with a seek so a 5 MiB log is never loaded whole), then its `<log>.N` archives in numeric order (`_archives_of`, `.1` newest). Families are ordered by live name, so the window is deterministic instead of mtime-dependent.
- Budget: `_assemble_logs` appends `_tail_window(redacted, …)` per source while the joined payload fits `_LOGS_MAX_BYTES` (64 KiB), then keeps the newest bytes of the first source that overflows and stops. Both cuts drop the partial first line, so the window starts on a record boundary; a single unterminated line longer than the budget is returned as-is rather than discarded. The UTF-8 byte budget is stricter than the relay's UTF-16 unit cap, so the assembled content can never be rejected downstream.
- The `logs exceed the size cap` reason is gone; an empty log set still reports `included: False` with `no logs available`.
- Tests authored first (RED: 7 failures — no archives, drop-everything on oversize), then GREEN. `test_bug_report_log_budget.py` (9) covers the over-cap window and its line boundary, archive order, the total budget dropping older families, a small log carried whole, the honest absent case, redaction inside the tail window, byte-identical repeat assembly, and archive names beyond `.1`.
- Checks: focused 68 passed (9 new + 59 existing bug-report router tests); full wiki suite 5401 passed / 37 skipped / **7 failed, all environmental** — the installer's 2 GiB disk gate again, and the count grew only because free space fell to 1.92 GiB while the suite's temp trees grew; `derive_payload_manifest.py --check` fresh (193 files).
- Route: inline (one module plus its seam tests). Risk: item 2/3? No — the change alters what a diagnostic bundle carries but exposes nothing new: the allow-list, the redaction and the source directory are untouched, so risk is none beyond the delivery surface already covered by T1.1 (no payload file added).

**L17 (T1.3 operations ring, commit `2329bd5`, 2026-11-24):** the API now journals what it was asked to do and where it failed.

- Store (`operations_ring.py`): one append-only `<state dir>/operations-ring.jsonl`, `MAX_ENTRIES` = 200 and `MAX_BYTES` = 512 KiB, compacted atomically (temp + `os.replace`) whenever either bound is crossed, so the newest records survive and a crash mid-compaction cannot corrupt the ring. Two origins survive a crash: one `write` per line, and a torn trailing line is skipped by the reader instead of poisoning the file.
- Fixed schema, no author content: `ts`, `run_id`, `method`, `endpoint` (the matched route template), `world_hash` (16 hex chars of the world name's sha256), `status`, `duration_ms`, `error_code`. Free text is clipped to 300 chars; the world is hashed inside the middleware, so even a custom recorder never receives the raw name (S6).
- Middleware (ASGI, like the backup write signal, so no response is buffered): records `/api/*` requests that failed (`status >= 400`) or mutated (POST/PUT/PATCH/DELETE). Successful reads are skipped on purpose — the UI polls graph/health on a timer and would otherwise evict every real operation. `endpoint` is the route template read from `scope["route"]` after the app handled the request; an unmatched path records `unmatched`, so raw path segments never reach the file. The stable error code comes from the structured error body, which is passed through byte-identical. Recording never breaks a request (`DEMIURGOS_OPERATIONS_RING=0` disables it).
- One existing test changed on purpose: `test_guided_canon_safety_holds_when_semantic_provider_writes`-adjacent assertion `list(tmp_path.rglob("*")) == [vibrantes]` asserted "a guarded request writes nothing". The ring is a deliberate diagnostic side effect, so the test now asserts the real invariant (world tree untouched) plus the bounded allow-list (`operations-ring.jsonl` is the only state file). Recorded here because changing an existing test is a decision, not a detail.
- Tests authored first (RED: collection `ModuleNotFoundError`), then GREEN: `test_operations_ring.py` (18) covers append/read across processes, world hashing, entry and byte caps, malformed-line tolerance, an unwritable ring, the kill switch, and the middleware's recording rules (200 GET skipped, mutating recorded, failed read recorded with its code, unmatched path recorded without raw segments, body passed through, non-http passthrough, and the production wiring).
- Checks: focused 86 passed (18 + the guided-character module); every module except the two installer ones 5211 passed / 26 skipped / 0 failed; `test_installer_contract.py` + `test_payload_audit.py` 205 passed / 10 failed with every failure being the installer's `at least 2 GiB of free disk space` gate (the machine sits at ~1.95–2.02 GiB free, so the count fluctuates run to run — same class as L12's baseline). Manifest regenerated (194 payload files).
- Route: inline. Risk: item 1? No stored author data is touched — the ring is a new diagnosis-only artifact under the state dir with a fixed schema. Item 5 applies (a new module in the shipped payload).

**L18 (T1.4 assistant turn record, commit `c0f61ea`, 2026-11-24):** each activity turn leaves one bounded, non-content record.

- Store: `assistant_turns.py`, `<state dir>/assistant-turns.jsonl`, 100 turns / 256 KiB, sharing `operations_ring.append_bounded_record` / `read_recent_records` — the bounded-JSONL mechanics moved out of the ring so both journals have one compaction and one crash story (the ring's 18 tests stayed green through the refactor).
- Record: `request_id`, `run_id`, `world_hash`, `model` (read from the active profile's `model.default`; None when unreadable, never a guess), `semantic_state`/`semantic_action` from the gate, `tools[] = {name, ok, duration_ms}` (from the translated activity events, capped at 20, names clipped), `evidence_status`, `stage_timings = {gate_ms, run_ms}`, `status`, `close_reason`, `error_code`.
- Two vocabularies defined here rather than inherited: `evidence_status` is `complete` when at least one world source reached the turn (injected ficha or a successful tool), `incomplete` when a tool was attempted and none succeeded, `none` when nothing was used — it describes the evidence, not the outcome; `status` is `completed`, `failed`, `disconnected` or `unknown`, and a non-completed turn gets `error_code = assistant.<close_reason>`.
- Wiring: `turn_started_at` before the semantic gate (so `gate_ms` covers the whole admission wait), tool notes inside the stream's `emit`, and the record built in the stream's `finally`, wrapped so a recording failure only logs. The SSE envelope, the prompts and the answers are untouched.
- Gap stated plainly: the **guided** turn (`/guided-character/turn`) is not instrumented yet; only the activity turn is. T1.4 is marked done for the activity path.
- Tests authored first (RED: collection `ModuleNotFoundError`, then three mapping failures that forced the evidence taxonomy to be written down), then GREEN: `test_assistant_turns.py` (16) covers the mapping, the tool cap, hashing, caps, unwritable storage and the model reader; one new end-to-end test in `test_per_flow_activation_api.py` drives the real activity endpoint and asserts the recorded turn (and that the world name never appears).
- Checks: focused batch 695 passed / 14 skipped (api_server, integration, attachments, semantic e2e, assistant activity, turns, ring); every module except the two installer ones 5227 passed / 26 skipped / 0 failed; manifest regenerated (195 payload files). The two installer modules remain the environmental 2 GiB disk gate.
- Route: inline. Risk: item 5 (a new module in the shipped payload). The assistant stream is the product's differentiator, which is why the batch above exercises every existing activity path, including the semantic end-to-end one, and no envelope changed.

**L19 (T1.5 diagnostics document and relay schema 3, commit `57e7b77`, 2026-11-24):** the report now carries what the app did, not only what it logged.

- `diagnostics.py`: reads the two bounded journals through `operations_ring.recent_operations` and `assistant_turns.recent_turns` (newest 50 operations / 20 turns), redacts every string value with `content_scan.redact_secrets`, and trims the globally oldest record until the serialized document fits `MAX_BYTES` = 24 KiB, setting `truncated` instead of cutting silently. `redacted_lines` is recomputed after trimming so it counts only placeholders that survived (verifier A1). The CLI (`python -m diagnostics --out PATH`) measures the INDENTED serialization it writes, so the manual file is bounded too (verifier A4).
- `bug_report.py`: the document is built SERVER-SIDE at delivery; a client-supplied `diagnostics` field stays outside `ALLOWED_FIELDS` and is rejected (test proves 400 and zero relay calls). `/assemble` also returns it. Relay ladder: first attempt `schema: 3` with diagnostics (and `context` when present); on a contract-rejection 4xx (400/413/415/422 only — 401/403/404/409/429 are not contract rejections) retry ONCE with the pre-diagnostics shape (`schema: 2` + context, or `schema: 1` without) and no diagnostics, answering `{"ok": true, ..., "diagnostics": "dropped"}`. 5xx, timeout, transport error and non-ok 2xx never retry: a duplicate report is worse than a missing payload. The retry shares the request, so it never spends a second rate-limit token (test pins five rejected-then-accepted submits inside one budget).
- `scripts/collect-diagnostics.sh` emits the identical `diagnostics.json` through the app's Python (`PYTHONPATH=<wiki> python -m diagnostics`), best effort: missing, non-executable or failing Python prints one skip line and the tarball is still produced under `set -eu`.
- Open question 1 stays open on the relay side: the app is ready for schema 3, and until the relay accepts it every report pays one rejected probe before the downgrade. Open question 5 resolved: yes, one format for both bundles.
- Tests authored before the implementation (RED: both modules failed collection with `ModuleNotFoundError: diagnostics`), then GREEN: `test_diagnostics.py` (12) and six relay-ladder tests plus the verifier's own six in `test_bug_report_router.py`. Focused set 127 passed; every module except the two installer ones 5241 passed / 26 skipped / 0 failed; manifest fresh (196 payload files); `bash -n` clean; CLI smoke produced the empty shape on this dev box.
- Independent verifier (`gentle-ai-verify`): S5 and S6 **MET** for T1.5, **no blockers**. Advisories taken: A1 (honest `redacted_lines`) and A4 (CLI file bounded by its own serialization), both with tests. Left as recorded: A2 (dict keys are not redacted — the writers only produce the fixed schema keys), A3 (a hand-edited journal is copied verbatim — the threat model is the app's own writers), A5 (a pathological pair of max-size journals can starve the operations list, which is the specified oldest-first policy). Relay-side acceptance of schema 3 is unverified until it is deployed.
- Route: delegated writer with the design above plus one independent verifier (the unit names a shared contract others consume: the relay schema). Risk: item 3 (the relay contract version) and item 5 (the shipped shell script and manifest).

**L20 (native RDD review of T1.2–T1.5, 2026-11-24):** assessed `high` (`process_boundary` + `shell_source` on `scripts/collect-diagnostics.sh`, 16 paths, 2623 lines) → review due. The Owner granted the candidate consent through the native envelope. Lineage `review-5dec151958d01dea`, target `sha256:1ad1c02b…3822e8bb`, range `f15ac2b..HEAD`, lenses `review-risk`, `review-resilience`, `review-reliability`.

- Admitted: `review-risk` and `review-reliability` (`admission_decision: completed`).
- `review-resilience` produced `opencode_task_output_empty` on the grouped launch AND on the one bound-STATUS relaunch the provider reoffered — the same deterministic host defect recorded in L13 for the previous lineage. Declared with the provider's own command (`review capture-unachievable --reason host_agent_output_empty`), which is the documented continuation for that slot.
- Outcome: `stop/unachievable_lens_slot` — the lineage is terminal with **no approval receipt**. No reduction ran, so the two admitted lenses' findings were never surfaced and no delivery was attempted; this is a host-side capture defect, not a verdict on the candidate.
- What the candidate still has as evidence: the independent verifier (`gentle-ai-verify`) returned S5/S6 **MET** with no blockers, and every module except the two installer ones runs 5241 passed / 26 skipped / 0 failed. The installer modules fail only on their 2 GiB free-disk gate.
- To obtain a native receipt the remaining route is a deliberately smaller candidate (a second review of `diagnostics.py` + `bug_report.py` alone with two lenses) or turning RDD off for this clone; both are the Owner's call, and neither is needed for correctness.

**L21 (re-review and advisory closure, 2026-11-24):** the Owner asked for the smaller re-review L20 proposed.

- New lineage `review-80d57c5c029bd812`, target `sha256:5e211a67…588f8d2d`, same range `f15ac2b..HEAD`, lenses `review-risk` + `review-reliability` (the two this host can capture; `review-resilience` was declared unachievable in the previous lineage). Consent granted through the native envelope.
- Both lenses admitted (`admission_decision: completed`); the reduction ran and the lineage is **approved**. Receipt acknowledged and authority burned (`gentle-ai.review-acknowledged/v1`). **No blockers**; five non-blocking findings.
- Closed in `7cd7be6`: R1-weak-world-hash (128 bits instead of 64, and the docstring stops over-claiming); R1-pattern-only-redaction (the document copies only the keys each journal schema defines, so an unknown key cannot smuggle world text); R3-001 (`logs.redacted_lines` counts the placeholders in the shipped content, not the ones the budget trimmed); R3-002 (the CLI budgets its trailing newline); R3-003 (the symlink and non-archive guards, including the `.rotating` leftover, are now tested).
- Checks after the fixes: focused 97 passed; every module except the two installer ones 5256 passed / 26 skipped / 0 failed; manifest fresh (196 payload files). The two installer modules remain the environmental 2 GiB disk gate.
- The lesson worth keeping: the host cannot capture `review-resilience`, so a three-lens candidate on this machine ends terminal without a receipt. Two lenses over the same range produced an approved receipt.

**L22 (T1.6 content policy, commit `413dbde`, 2026-11-25):** a report is metadata by default; author content travels only on an explicit opt-in.

- Unit: `content_scan.py` gains `CONTENT_PREVIEW_PLACEHOLDER`, `count_content_previews` and `redact_content_previews` — the rule replaces everything after a `preview=` field to the end of the line, keeps `len=`/session/timing/outcome, is idempotent, and ignores a plain `preview = obs.get(...)` assignment. The four writers that put author text into a log line are the gateway records (`api_server.py:12358, 12383, 12417, 12449`); a grep of the module and the launcher found no other one.
- `bug_report.py`: `_wants_content` reads `x-bugreport-content` (out of band, so `_deliver` still sends schema 3 with the same keys); `_apply_content_policy` is applied inside `_validate_and_cap`, so `/submit` AND `/fallback` enforce the policy on whatever the client posted — the caps are measured on the payload as sent, before scrubbing, so a scrub can never rescue an oversized payload. `_apply_content_policy` deliberately does NOT re-run `redact_secrets`: assemble already replaces a matching line whole and the public fallback body is scrubbed structurally with `scrub_all`, so re-redacting there would replace the fallback's `<email>`/`<hostname>` placeholders with whole-line redactions (it also keeps `test_fallback_scrubs_privacy_findings` honest).
- `/assemble` now answers `content_policy = {included, scrubbed_lines}`. `_assemble_logs` builds the window once, and only when the SHIPPED content still has a preview does it pay for `== content snippets included at the reporter's request ==`: it re-trims the joined content to `_LOGS_MAX_BYTES - len(marker)`; if that trim would drop the last payload it rebuilds metadata-only instead of shipping content without its label. `scrubbed_lines` is counted on the shipped text (`content.count(placeholder)`), the same rule `redacted_lines` already followed.
- Frontend: the opt-in is OFF by default and not persisted (a sticky preference would weaken "by default"); toggling re-assembles server-side, re-locks the mandatory preview gate, and a failed opt-in fetch reverts once to the metadata-only bundle instead of leaving the panel claiming content it does not have. The flag travels with submit and fallback; the card shows the omitted count or the included label; i18n in es/en.
- Route: inline (~840 changed lines, ~450 of them tests; splitting the policy from its proof would leave the report contract half-asserted). Risk: item 3 (what the report contract carries to an external relay and to the Owner) and item 5 (shipped payload/manifest).
- Checks: focused 139 passed; every module except the two installer ones 5275 passed / 26 skipped / 0 failed (those two remain the environmental 2 GiB disk gate: `install-demiurgos.sh` reports 2010272 KiB found); frontend 139 files / 1844 tests; `npm run typecheck`; `npm run build`; `derive_payload_manifest.py --check` fresh (196 files).
- Independent verifier (`gentle-ai-verify`): S5 **MET**, S6 **NOT MET** with blocker B1 — the marker's own 58-byte re-trim could orphan the label (`included: true` with no preview left) — plus A1: `scrubbed_lines` counted the working build, not the shipped text. Correction batch closed both; the narrow recheck reported B1 no longer reproduces (marker ⇔ content, `49153` bytes with preview and label) and A1 no longer overcounts (`scrubbed_lines == content.count("[content omitted]")`), with 400 randomized fixtures green and both durable probes now in `test_bug_report_router.py`.
- Advisories recorded: A2 a hand-made opt-in client posting `/submit` directly gets no marker (the label is a property of the server-assembled bundle; delivery still enforces the privacy default); A3 the `Hermes GW HTTP ...: resp.text` provider body and the `CRASH` line are not `preview=` fields (provider text, secret-redacted, bounded); A4 the log window carries real world names in API log lines although `diagnostics.json` hashes them (pre-existing; only relevant if S6's "world text" includes the name); A5 `_tail_window`'s `errors="replace"` can expand a multibyte cut, pre-existing at `0017017`, only for an unterminated multibyte line; A6 a hand-edited log line containing the literal marker makes a substring label check ambiguous (the app never writes it there).

**L23 (T1.7 test inventory, 2026-11-25):** Phase 1's exit gate is covered, and the inventory found two real gaps.

| Gate clause | Where |
|---|---|
| (a) the last log window after > 64 KB of logs | `test_bug_report_log_budget.py` (11): over-cap window, line boundary, archive order, total budget, redaction inside the window, byte-identical repeat |
| (b) the operations ring survives a crash | `test_operations_ring.py` (18): append/read across processes, world hashing, entry/byte caps, torn line, unwritable ring, kill switch, middleware rules |
| (c) the failing assistant turn | `test_assistant_turns.py` (16) + the end-to-end assertion in `test_per_flow_activation_api.py` |
| no endpoint can 500 on a bad source | `test_bug_report_router.py`: **two tests added in `413dbde`** — a raising `log_source` degrades to `included: false` / `log source unavailable`, and a raising `build_diagnostics` yields `{unavailable: true}` while the bundle still ships. Neither had a test before, although both code paths existed since T1.2/T1.5. |
| rotation, cap behaviour, kill switch | `test_log_rotation.py` (23) + `test_log_rotation_safety.py` (11) |
| redaction and the content policy | `test_content_scan.py` (22) + the T1.6 router tests |
| the bounded diagnostics document | `test_diagnostics.py` (13): schema keys, redaction, trimming, unknown-key denial, the CLI budget |

Phase 1 exit gate: **met** — a report produced after more than 64 KB of logs carries the last window, the operations ring and the failing turn, every clause above is pinned by a test, and the report path cannot 500 on a bad source. The relay still has to deploy schema 3 (open question 1); until then each report pays one rejected probe before the downgrade.

**L24 (RDD assessment of `0017017..b87e773`, 2026-11-25):** `gentle-ai review assess --base-ref 0017017 --committed-only` (untracked `.venv/` and `frontend/node_modules` declared `--untracked-scope=exclude`) → `risk: medium`, 11 changed paths / 1033 lines, reason `executable_change` on the runbook's bash block, `review_due: false`, `review_due_reason: under_budget`. No native review was started; the reviewed boundary stays at `0017017` until a later commit reaches the budget or the Owner asks for a review.

**L25 (T2.1 golden-set corpus format, commit `bef30c9`, 2026-11-25):** Phase 2 starts by pinning the format before any runner exists.

- Layout: `src/tools/demiurgos-suite/wiki/tests/fixtures/assistant-golden/` with `README.md` (contract), `labels.yaml` (closed levels and `must_not` codes with severity), `schema.json` (JSON Schema 2020-12 for a `cases.yaml` document plus the `worldDescriptor` definition), and `worlds/<slug>/`. The descriptor and cases sit at the world root on purpose: `EntityGraphIndex._scan_mundo` scans only `lore/`, `personajes/`, `referencias/`, so they are never treated as entities.
- World descriptor: `{name, description, source: fixture|data-root, language?}`. `fixture` worlds carry their fichas under the corpus (deterministic, CI-safe); `data-root` worlds resolve a real install for a release baseline.
- Case: `{id, level: C, question (verbatim), language?, source_paths[], expected_facts[{name, any_of[]}], must_not{codes[], strings[]}, notes?}`. Every fact group must match at least one `any_of`; at least one source path must be cited; blocking codes fail; wording is never asserted.
- Worked example: `worlds/example-chaart/` — a synthetic OKF world (one `lugar` ficha, one `personaje` ficha) and two cases (climate; founder+year) that demonstrate a single-fact and a two-fact case plus forbidden strings.
- Evidence: `schema.json` validates both `cases.yaml` and `world.yaml`; both fichas pass `okf_contract.validate` (`ok=true`, after adding the `personaje` `motivacion` minimum); `EntityGraphIndex.build("example-chaart")` returns exactly the two fichas and ignores `world.yaml`/`cases.yaml`; the schema rejects an invalid `level: Z`. `derive_payload_manifest.py --check` fresh (196 files): the corpus is a dev fixture and is not shipped.
- Route: inline. Risk: none — fixtures and docs only, no runtime path reads it and no shipped file changed. The runner is T2.2; the baseline is T2.3.

**L26 (RDD assessment of `0017017..HEAD` after T2.1, 2026-11-25):** `gentle-ai review assess --base-ref 0017017 --committed-only --untracked-scope=exclude --expected-untracked-inventory <digest>` (digest from selectorless STATUS) → `risk: medium`, 18 changed paths / 1400 lines, reason `executable_change` on `docs/architecture/assistant-runtime-runbook.md`, `review_due: false`, `review_due_reason: under_budget`. No native review started; the reviewed boundary stays at `0017017`. T2.1 added only fixtures and docs, so it did not move the tier.

**L27 (T2.2 golden-set runner, commit `ddf85a7`, 2026-11-25):** the runner exists and its logic is pinned; the live baseline is T2.3.

- `scripts/eval_assistant.py` (dev tool, stdlib + PyYAML, not in the payload): `--validate-only` validates each world's descriptor and cases against the same rules as `schema.json` and, for `source: fixture`, checks every `source_paths` ficha exists and passes `okf_contract.validate`; live mode probes `/capabilities` (the five required features), starts `POST /runs` per question and folds `/runs/{id}/events` into `(answer, tools, status)`.
- Evaluation: every `expected_facts` group matches at least one `any_of` (accent/case-insensitive), no `must_not.strings` appears, at least one `source_paths` is cited (full path or basename), language is an advisory marker heuristic, and `tool_evidence` records whether a graph tool succeeded. Semantic `invented_canon`/`claimed_authority`/`blind_answer`/`wrong_tone` become `judge:` flags — the runner never claims to judge them.
- Live-scope decision (D17): only `source: data-root` worlds by default, because a fixture world is not in the running gateway's `mundos`; `--allow-fixture-live` is the explicit override. The report goes to `odd/evidence/assistant-golden/<date>-<sha>.md` and omits answer text unless `--include-answers` (S6).
- Tests authored first (RED: the runner did not exist, 16 failures), then GREEN. `test_eval_assistant.py` (18) covers: normalize; pass/missing-fact/forbidden/uncited/basename-citation; multiple fact groups; language advisory; tool evidence; corpus digest stability; `validate_world` on the shipped example and on a bad level; `consume_events` (deltas + tools; terminal-only output); `evaluate_world` end-to-end with fake answers (one PASS, one FAIL); the report counts; and the `--validate-only` CLI on the example (exit 0) and a broken corpus (exit nonzero).
- Evidence: new tests 18 passed; `test_eval_assistant.py` + `test_assistant_graph_gate.py` 22 passed; `python3 scripts/eval_assistant.py --validate-only` → `OK example-chaart (2 cases, source=fixture)`, digest `5b5b397050d42ec9`; live mode against a dead gateway fails cleanly with "gateway unreachable … start Demiurgos first"; whole suite collects 5547 tests with no errors; `derive_payload_manifest.py --check` fresh (196 files) — the runner is not shipped.
- Route: inline. Risk: none — a new dev tool plus its test, no shipped file and no runtime path changed.

**L28 (RDD assessment of `0017017..HEAD` after T2.2, 2026-11-25):** `gentle-ai review assess --base-ref 0017017 --committed-only --untracked-scope=exclude --expected-untracked-inventory <digest>` → `risk: high`, reason `process_boundary` on `scripts/eval_assistant.py` (signal `shell_process`), 20 changed paths / 2437 lines, `review_due: true`, `review_due_reason: high_risk`. The signal comes from the runner's `subprocess.run(["git", "rev-parse", ...])` (fixed argv, no user input) and its urllib transport; it is a read-only dev tool and not shipped. RDD is on (`default`), so a native review is due for this candidate: pending the Owner's decision to run it now (2 lenses `review-risk` + `review-reliability`, avoiding the host's deterministic `review-resilience` capture defect) or to continue to T2.3 and review at the feature boundary before publishing.

**L29 (native RDD review of T2.1–T2.2, 2026-11-25):** the Owner ran the native review on the committed slice.

- Consent given through the native envelope; lineage `review-9a26e030d6cedcad`, target `sha256:2f14df9f…967c1d`, committed range `0017017..ab29b87` (20 paths / 2439 lines), lenses `review-risk` + `review-reliability` (avoiding the host's deterministic `review-resilience` capture defect). Untracked `.venv/`/`node_modules` excluded via `--untracked-scope=exclude` + the canonical inventory digest.
- Both lenses admitted (`admission_decision: completed`); state **approved**; receipt acknowledged and authority burned (`gentle-ai.review-acknowledged/v1`, `consumed_revision sha256:d5c731c5…`, `authority: burned`). **No blockers.**
- Six non-blocking advisories (later work, never a reason to re-run this candidate): R1-cleartext-key (WARNING — the runner sends the gateway key over the resolved base URL with no plaintext warning and echoes the base URL into the report), R1-sourcepath-traversal (SUGGESTION — `validate_world` joins `source_paths` without containment), R3-001 (WARNING — the per-case `--timeout` is enforced only when `iter_sse` yields, so a stream that never completes an event can hang), R3-002 (WARNING — blocking `must_not` codes stay `judge:` flags and do not fail the case or `--fail-on-fail`, which contradicts the corpus "blocking codes fail" wording), R3-003 (SUGGESTION — live `load_world` is unguarded, so malformed YAML aborts the run), R3-004 (SUGGESTION — the live transport is untested).
- The runbook/docs content in the same candidate (T1.6/T1.7 rotation-and-content sections) was reviewed as part of the slice and produced no findings.

**L30 (T2.3 baseline on the current install, 2026-11-25):** the golden set ran live against the real world; the aggregate is the baseline, the per-case report stays local.

- Setup: dev stack started from the worktree (`scripts/start-demiurgos.sh start`, `DEMIURGOS_NO_BROWSER=1`), gateway on `127.0.0.1:8642` with the graph MCP pointing at the data root (`check_assistant_graph.py` → PASS). Corpus: a **local** `source: data-root` world (`odd/evidence/assistant-golden/.local/worlds/vibrantes/`, gitignored) with 16 level-C cases grounded in real fichas, digest `f31d0b5543a658b9`. Command: `HERMES_GATEWAY_KEY=… python3 scripts/eval_assistant.py --gateway http://127.0.0.1:8642/v1 --corpus odd/evidence/assistant-golden/.local/worlds --world vibrantes`.
- Result: **5/16 pass** under the corpus rule. Breakdown: **14/16** answers carried every expected fact (the assistant did read the world); only **5/16** cited the source ficha path, so 9 otherwise-correct answers failed on `uncited_source`; 1 case returned a wrong answer in this snapshot. All 16 turns used graph tools (`tool_evidence: complete`); no transport error and no `claimed_authority`/`blind_answer` observed.
- Interpretation: world-reading (facts) is strong; **source citation is the gap**. The level-C acceptance in `docs/architecture/ASSISTANT_WORLD_READING.md` §5 explicitly wants the ficha path cited, so this is a real product-quality signal, not an evaluator artifact (a manual re-run that cited `chaae.md` passed the same case).
- Nondeterminism: verdicts are a snapshot; re-running a case can flip it (one case answered wrong in the batch and right on a manual re-run). The baseline records the observed rate, not a fixed verdict set.
- Transport finding (fix with the review advisories, R3-004): the live gateway exposes `/v1/capabilities` and `/v1/runs`; the runner's `resolve_base` default resolves to the host root and 404s, so this run passed `--gateway http://127.0.0.1:8642/v1` explicitly. The gateway key is read from the data-root `.env` (`HERMES_GATEWAY_KEY`). The per-case report lives at `odd/evidence/assistant-golden/.local/report-2026-11-25-3010c92.md` (gitignored: it names world facts).

**L31 (T2.4 + runner hardening, 2026-11-25):** the golden set is in the release checklist and the timeout path is typed.

- `docs/RELEASING.md` "Checklist antes de publicar": a golden-set step — `python3 scripts/eval_assistant.py --api http://127.0.0.1:8000 --mundo <mundo> --corpus <corpus local>`, review per-case PASS/FAIL, never release with red fact/citation cases; plus `scripts/check_assistant_graph.py` → PASS.
- `scripts/eval_assistant.py`: `ask_product` now returns a typed `timeout`/`transport_error` status instead of letting `TimeoutError`/`URLError` escape (addresses the escalated `R3-timeout-abort` finding). Tests 22 passed.
- Corpus: `vibrantes-02-atherr-cuevas` refined (dropped the over-specified `Lumnar` group); local digest now `0f337afc0e8fc91a`.
- Phase 2 exit gate **met**: the runner prints per-case PASS/FAIL, the baseline is recorded (product path 15/16, citation 16/16; case 2 refined so the next run should be 16/16), and the command is in the update checklist.

**L32 (CI red on PR #80, 2026-11-25):** the pushed slice turned one check red, and it was ours, not the environment.

- `Payload audit parity (posix)` failed: `test_posix_no_default_allowlist_still_disables_the_shared_list` asserted the literal `content_scan.py:48: author-path`, but T1.6 added a docstring block above those rule literals, so the scanner now reports them at `:54` and `:79`. The test pinned a line number instead of the invariant it protects (the scanner's own author-path literals are still flagged when the allow-list is disabled).
- Fix: assert exactly two `author-path` hits from `content_scan.py` regardless of their line numbers. Focused `test_payload_audit.py` + `test_content_scan.py` → 95 passed / 6 skipped. Test-only change, no runtime path, no payload change.
- The other five failing checks (`Backend wheels-only` ×4 and `Launcher (windows-latest)`) fail identically on `master` (CI run `44982223965`, head `d3b8700`) — pre-existing CI debt, out of this feature's scope; the PR diff touches neither `scripts/install-local.sh` nor the launcher. Recorded so the merge decision is made with that context, not mistaken for a regression from this branch.

**L33 (T3.1 install budget, 2026-11-25):** Phase 3 starts by measuring, not cutting. The budget is `docs/install/INSTALL_BUDGET.md`.

- Method: the **published one-command path** (`install.sh` from the public channel, version `0.13.1`) into a disposable `/mnt/.../odd-scratch/t31/root`, Linux x86_64 glibc, warm network. Two runs: app-only with `DEMIURGOS_HERMES_SKIP=1`, then the real `provision-hermes.sh` against the same root, so a provisioning failure could not lose the app measurement. Scratch stayed outside the worktree.
- App-only: **430 MiB installed / ~74 MiB downloaded / 14.5 s**, 8,302 files. Breakdown: version tree 317 MiB (payload 7.5 MiB / 223 files + `.venv` 310 MiB), uv 38 MiB, CPython 3.12.14 76 MiB, data root 135 KiB. Mandatory closure is 179 MiB alone; the best-effort optional extras (markitdown/magika/onnxruntime, pdfplumber, watchdog) add 131 MiB. Retention keeps two version trees → ~634 MiB once a second version exists.
- Default with the assistant: **2.8 GiB / ~4 min 25 s**. The assistant runtime is the whole story: `hermes-agent` checkout 388 MiB (shallow; `.git` 112 MiB, `tests` 82 MiB, `apps` 60 MiB, `website` 30 MiB) plus the dedicated profile **2.0 GiB**, dominated by `hermes/tools` 1.4 GiB of prebuilt binaries (ffmpeg 438, chromium 363, python 3.14 253, node 225, cua-driver 87, uv 37, npm 16 MiB). `hermes/installs` 587 MiB and `hermes/cache` 386 MiB overlap with `tools` through hardlinks, so they do not sum to the profile total. Provisioning alone is 4 min 10 s.
- Interpretation for S4: the web app is modest; **the assistant runtime is 85 % of the default install**, and it arrives after the app is already usable, so its failure costs four minutes. The big subtrees are recorded as **candidates**, never as cuts: proving that no Demiurgos feature and no used Hermes skill consumes ffmpeg/chromium/cua/node is T3.2's job, and the assistant is the product's differentiator.
- Environment note (not a product defect): the sandbox's scratch tree is root-owned, so `git` refused it with `dubious ownership`; the measurement used the documented `DEMIURGOS_GIT` seam with `git -c safe.directory=*`. A real install is unaffected. The run also wrote `~/.local/share/applications/Demiurgos.desktop` pointing at the scratch root; it was removed after the measurement (verified it targeted the scratch tree first).
- Route: inline, read-only measurement plus one doc. Risk: none — no source, installer or payload file changed.

**L34 (RDD assessment + T3.2 probes, 2026-11-25):** `gentle-ai review assess --base-ref f85c77c --committed-only --untracked-scope=exclude --expected-untracked-inventory sha256:81f1f282…` → `risk: medium`, 4 paths / 138 lines, reason `executable_change`, `review_due: false`, `review_due_reason: under_budget`. No native review started; the reviewed boundary stays at `f85c77c`; the pending slice is the CI test fix (`c489e26`) plus the T3.1 doc (`4fb5ead`).

- T3.2 probes done before proposing any cut (read-only, against the measured install): `hermes/tools/facts.json` declares the prebuilt store, not Demiurgos: chromium with `PLAYWRIGHT_BROWSERS_PATH` (browser automation), `cua-driver` on `PATH` (computer use), `ffmpeg` on `PATH` (media), plus node/npm and a second CPython. The profile's `skills/` is the full Hermes catalog (apple, autonomous-ai-agents, creative, devops, email, social-media, software-development, web, …), not only the Demiurgos narrative skills.
- Consequence: T3.2 cannot cut on "nothing consumes it" from the installer side. The decision needs the product side — which capabilities the Demiurgos assistant is allowed to expose. T5.5 already records that Telegram/TTS/vision stay on Hermes (so ffmpeg/media may be consumed), while browser and computer-use have no Demiurgos feature attached. That is an Owner product decision, not an implementation detail; recorded here instead of guessing.
- Route: inline, read-only. Risk: none — nothing was modified.


**L35 (Owner decision + T3.2/T3.4 research-only assistant, 2026-11-25):** the cut is implemented, measured and documented.

- Owner decision, verbatim: *"no, solo que pueda investigar y leer paginas, no quiero nada de eso otro"*. Scope: keep `web_search`/`web_extract` (HTTP research), drop browser automation, desktop control and audio. Research never needed the bundled Chromium: `tools/web_tools.py` drives pluggable search/extract vendor backends over HTTP, while `browser_*` is a separate toolset that drives Playwright/Chromium.
- Provisioning (`scripts/provision-hermes.sh` + `.ps1`): `seed_declined_packages` / `Invoke-SeedDeclinedPackages` write PM's own per-installation record (`<HERMES_HOME>/installs/<sha256(checkout)[:16]>/declined-packages.json`, schema 1, `chromium` + `cua-driver`) **after the checkout exists and before the setup's bare `pm install`**. That is the same persisted mechanism `install.sh --skip-browser/--skip-computer-use` uses, so updates never re-add them; an existing record (a user's explicit choice) is left untouched. Key ordering mattered: seeding before the checkout silently warned and did nothing — the first fresh run proved it and the call moved after `provision_checkout`.
- Profile (`hermes_profile_config.merge_disabled_toolsets`): `agent.disabled_toolsets` gains `browser` + `computer_use` (idempotent, preserves siblings, atomic write, tolerant of scalar/non-mapping YAML). Wired in `scripts/install-demiurgos.{sh,ps1}`, the CLI-stack `install.sh`, and `provision_test_profile`. The gateway reads that list per turn, so no tool is offered whose binary is absent.
- Tests authored first (RED: 6 failures), then GREEN: `test_hermes_profile_config.py` (3 merge cases) and `test_provision_hermes.py` (seed writes the exact record, respects an existing one, PS1 mirror, installer wiring). Focused 90 passed; installer/provision/profile files green.
- Measured on a fresh install root (real PM install, runtime check pass): `hermes/tools` **1,4 GiB → 973 MiB** (−450 MiB), profile **2,0 → 1,6 GiB**, assistant root **2,4 → 2,0 GiB**; projected default total **2,8 → ~2,4 GiB**. `chromium-*`/`cua-driver-*` absent from the store. Wall time unchanged (network-bound, 4m16s). Before/after published in `docs/install/INSTALL_BUDGET.md` (T3.4).
- Limits stated plainly: `ffmpeg` (438 MiB), `node` (225 MiB), `npm`, the pm CPython 3.14 and `ripgrep` are **required** PM packages — `pm install --without` refuses them, and cutting them needs a fork change, which S8 forbids without a Demiurgos feature that requires it (recorded as a fork-level follow-up). Existing installs keep chromium/cua because PM records the decline but does not prune staged binaries. The checkout's `tests`/`website`/`apps` (185 MiB) and `hermes/cache` stay as candidates pending proof.
- Route: inline (multi-file but one coherent behavior, tests alongside). Risk: item 5 (installer/provisioning is the delivery surface). Focused verification run; RDD assessment recorded after the commit.

**L36 (native review of the research-only cut, 2026-11-25):** approved, receipt burned, no blockers.

- `gentle-ai review assess` on `f85c77c..HEAD` → `high` (`process_boundary` + `shell_source`); the Owner granted consent through the native envelope. Lineage `review-b74822ed7b4140df`, target `sha256:490d3f6d…e6c5`, 12 paths / 497 lines, lenses `review-risk` + `review-reliability`. Both admitted; risk found nothing; state **approved**; `gentle-ai.review-acknowledged/v1` → `authority: burned` (`consumed_revision sha256:6fa39b94…`).
- Four non-blocking advisories (later work, never a reason to re-run this candidate):
  - **R3-001 (WARNING, fix first)** `scripts/provision-hermes.sh:253`: the `key="$(… | sha256_hex | cut -c1-16)"` pipeline ends in `cut`, which exits 0 on empty input, so the `||` warn path never fires when no sha256 tool exists; the record would land one directory too high and the run would log success while chromium/cua still install. Every supported target ships `sha256sum` or `shasum`, so it is unreachable in practice, but the failure mode reports success — fix by checking the hash variable is non-empty.
  - **R3-002 (WARNING)** no automated test drives a real `pm install` to prove PM honors the record, and the PS1 key input (`Resolve-Path`) is not proven equal to the POSIX `pwd -P`/Python `resolve()` on symlinked roots. The real fresh-install measurement is the current evidence.
  - **R3-003 (SUGGESTION)** the parity fix still pins the count (`== 2`); deriving the expected count from the scanner source would be stronger.
  - **R3-004 (SUGGESTION)** a non-mapping user config is replaced by a minimal mapping (the module's existing deliberate behavior); warn/refuse would be safer.
- Delivery remains ordinary policy: the commits are local and unpushed until the Owner says so.

**L37 (T3.3 actionable failures + R3-001, 2026-11-25):** audited every hard failure on the install and boot gates; closed the ones that did not name expected-vs-found plus a remedy.

- Already compliant before this task (kept as-is): floors (`computer says macOS X, glibc Y, free disk Z` vs the required constant), version resolve, download/signature/checksum failures, uv provisioning, staged require-hashes install, `check_runtime` (runtime path, pin and launcher each with expected/found/re-run).
- Improved (now expected-vs-found + remedy), POSIX and PS1 in parity: `provision-hermes` git/remote/fetch/checkout/pin-mismatch/no_tools-patch/move-aside/install-checkout failures; core `unsupported architecture` (expected x86_64/aarch64, found the actual), `current` flip (expected an atomic rename inside the install root), unreadable data-root pointer (expected a JSON record; fix or delete); PS1 `current` not-a-junction (expected the installer's junction); launcher pin rejection now names the repair action.
- **R3-001 closed by evidence, not by guessing:** `provision-hermes.sh` sets `set -euo pipefail` (line 33), so a failing `sha256_hex` propagates through the pipeline and the `||` branch does fire. Added an explicit non-empty `key` guard anyway so an empty hash can never become a path segment, and the warning now names the expected tools. Text-pinned in the tests.
- Tests (text contracts on both platforms, same style as the existing provisioner contract tests): `test_provision_hermes.py` gained `test_provisioner_failures_name_expected_found_and_remedy` and `test_installer_and_boot_gates_name_expected_found_and_remedy`. Evidence: 225 passed / 5 skipped (provision, profile, installer contract) and 68 passed (launcher suites).
- Route: inline (message contracts across the existing gates, tests alongside). Risk: item 5 (installer/launcher is the delivery surface). No behavior change beyond the wording and the defensive guard.

**L38 (native review of T3.3, 2026-11-25):** approved, receipt burned, no blockers.

- `gentle-ai review assess` on `e93d080..HEAD` → `high` (`process_boundary` + `shell_source`); the Owner granted consent through the native envelope. Lineage `review-3ff8112f833b440a`, target `sha256:6e2b972e…a4b4`, 7 paths / 99 lines, lenses `review-risk` + `review-readability` + `review-reliability`. Risk found nothing; state **approved**; `gentle-ai.review-acknowledged/v1` → `authority: burned`.
- Three non-blocking advisories (later work): R2-001 the empty-key guard duplicates the warn text of the pipeline-failure branch (consolidate); R2-002 the POSIX pin-mismatch renders `nothing` while PS1 renders the raw empty value (align); R3 the empty-key branch itself is not executed by a test (only the warning text is pinned).
- Delivery: the Owner authorized the push after the phase closed.

**L39 (T4.1 direct provider client, 2026-11-28):** the seam exists; no call site is wired yet.

- New `src/tools/demiurgos-suite/wiki/assistant_direct_provider.py`: `read_direct_provider_config()` resolves provider/base_url/model/key from the active profile (normalized `assistant_settings` block first, legacy `model` block second), validates the endpoint with `assistant_provider_adapters._endpoint` (so a userinfo/query URL is refused), and resolves the key through the documented env name or the config's own `${VAR}` reference — never by guessing a vendor name. It returns `None` (fail open) for missing config/YAML, refused endpoints, a legacy `custom` profile with no reference, and a missing remote key; local runtimes need no secret.
- `DirectProviderClient` does one OpenAI-compatible `POST {base}/chat/completions`: configured model, optional `response_format: {"type": "json_object"}`, optional `reasoning_effort`, bounded retries (transport failures + 429, 1 s/2 s backoff), a sync mirror for the importer bridge, and a closed `ProviderCallError` vocabulary (`unreachable`, `timeout`, `auth`, `quota`, `rejected`, `invalid-output`). Headers reuse `sync_lore.providers.llm.chat_headers`, so `x-opencode-session` cannot be forgotten on OpenCode Go.
- Secret/body boundary: the config's `api_key` is `repr=False`; raw provider bodies are logged bounded (300 B) for diagnosis but never reach the exception. Every `httpx` transport failure maps to a category instead of escaping raw — otherwise the httpx exception would expose the request's `Authorization` header.
- Tests (RED first — collection failed with the module missing — then GREEN): `tests/test_assistant_direct_provider.py`, 21 cases — normalized/legacy config resolution, fail-open matrix, text vs JSON payloads, OpenCode session header (shared + fallback), retry/backoff, non-retryable auth, 429 retry, malformed output, no key/body in errors, sync mirror, trailing-slash URL. Full wiki suite: **5547 passed / 37 skipped / 0 failed**; payload manifest regenerated and `--check` green (197 files).
- Independent verification (`gentle-ai-verify`, Risk item 2): **0 blockers**; all S1/S3 unit claims met. Five advisories — A1 (raw transport errors escaping with the Authorization header) fixed in this unit; A3 (fallback session id) and A4 (trailing slash) fixed; A2 (raw body logged, bounded) mirrors the accepted gateway pattern and stays; A5 (adapter accepts cleartext `http://` for remote providers) is inherited, not introduced here.
- RDD: `gentle-ai review assess --base-ref 976b05b --committed-only` → `risk: medium` (`configuration_change` on `payload_manifest.json`), `review_due: false`, `review_due_reason: under_budget`; boundary stays at `976b05b`, this commit is a pending slice. Commit `cd81ab0` (local; no push).
- Next: T4.2 — one call site per commit with a differential check. Suggested order: the sync import bridge (`_sync_hermes_enricher` → `_make_import_enricher`) first, because it already carries a 120 s budget and a fake-runner test seam; then materialization (its provider test injects a client), then the async structure/legacy runners, then memory curator, then edit-suggest.

**L40 (T4.2 differential parity, live, 2026-11-28):** the same enrichment prompt through both routes, with the Owner's approval to start the stack.

- Setup: installed platform `0.14.0-beta.3+local` at `~/.demiurgos` (gateway pin `d046ff99`), profile `opencode-go` / `https://opencode.ai/zen/go/v1` / `deepseek-v4.1-flash`. Gateway on `127.0.0.1:8642`; synthetic fixture (2 candidates, 1,632-char prompt) — no author world data left the machine.
- Route A: the product's current gateway payload (`model: "hermes-agent"`, `tool_choice: "none"`, one user message). Route B: `DirectProviderClient.complete_sync(..., json_mode=True)` with the configured model. Two runs (4 provider calls total).
- Result, both runs: same valid classification count (2) and the same types per candidate — `lugar` (0.97/0.98) and `organizacion` (0.94/0.95, 0.95/0.92). Raw text differs in length/format (expected: nondeterministic generation), and the validated relationship set is empty on **both** paths for the same reason: the model emits the relation type under `type` instead of `relationship_type`, so `validate_suggestions` drops every entry. That is pre-existing product behaviour on both routes, not introduced here; recorded as a prompt-hardening advisory, not a Phase 4 blocker.
- Conclusion: parity accepted for the enrichment site at the level the product consumes (validated classifications), with the gateway path unchanged as the reference.

**L41 (T4.2 first call site + live independence proof, 2026-11-28):** import enrichment is direct-first, gateway-fallback.

- `api_server._direct_enrichment()` resolves the active profile per prompt, sends the same prompt to the provider with `response_format: {"type": "json_object"}`, and passes the importer's own `DEFAULT_TIMEOUT_SECONDS` (120 s) as the per-call timeout, so an overshoot aborts the request instead of billing in the background. `_sync_hermes_enricher()` keeps its contract (never raises, returns raw text) and delegates to the unchanged gateway bridge (`_gateway_enricher`) when the direct path is disabled, the profile is incomplete/legacy, or the call fails. `HERMES_HOME`-based resolution means the legacy `custom` profile on this machine also works through the `${VAR}` key reference.
- Tests: 6 new (`tests/test_import_enrichment_direct.py`) covering direct-first, gateway fallback on `ProviderCallError`/config-missing/unexpected error, disabled seam, and the exact client kwargs (`json_mode=True`, timeout = 120). `tests/conftest.py` gained an autouse `quiet_direct_oneshot` fixture that disables the seam for the whole suite, because resolving the operator's real `HERMES_HOME` inside tests would read their profile and spend their quota.
- Live independence proof: with the **gateway and API stopped** (`launcher stop`, both ports closed), `_sync_hermes_enricher` still answered — 833 raw chars, both candidates classified (`lugar` 0.99, `organizacion` 0.97) — and the request went to `https://opencode.ai/zen/go/v1/chat/completions` directly. The gateway is no longer on this path.
- Full suite: **5553 passed / 37 skipped / 0 failed**; payload manifest `--check` green (unchanged, 197 files). Commit `3517144` (local; no push). The platform was returned to its prior stopped state.
- Remaining T4.2 sites: semantic intent and skill routing already use `/v1/runs` (T4.4 decides whether they stay); materialization, the async structure/legacy runners (`_run_hermes`), memory curator and edit-suggest still use the chat gateway.

**L42 (RDD assessment of the open Phase 4 slice, 2026-11-28):** `gentle-ai review assess --base-ref 976b05b --committed-only` over `cd81ab0`, `637b62b`, `3517144`, `ce4f707` → `risk: medium` (`executable_change`), 7 paths / 1,119 lines, `review_due: false`, `review_due_reason: under_budget`. No native review started; the reviewed boundary stays at `976b05b` and the whole Phase 4 slice remains pending until a later commit reaches the budget. Untracked scope acknowledged with the canonical inventory digest (`sha256:81f1f282…`) because the worktree carries a local `.venv` and a `node_modules` symlink.

**L43 (T4.2 materialization attempt — measured, reverted, 2026-11-28):** the creative call site does NOT pass the differential and stays on the gateway.

- Design tried locally (then reverted, no production change): `HermesMaterializationProvider` gained an optional async `direct_completer`; `invoke()` tried it first and fell back to the unchanged gateway path; `api_server` supplied `_direct_materialization_completer` gated by the same `DIRECT_ONESHOT_ENABLED`/`DIRECT_ONESHOT_SEAM` flags. 5 provider tests + 5 seam tests were green (28 total with the existing suite).
- Live differential (installed stack, synthetic idea, same `MaterializationRequest`, validated with `MaterializationResponse.from_provider`): both envelopes were valid on every sample, but the direct body was systematically ~3× shorter. Gateway bodies: 805, 785, 772, 217, 689 chars; direct (JSON mode): 249, 215, 174, 288, 222; direct without `response_format`: 327, 194. Relations: gateway 2/1/1/1/1, direct 1/1/1/1/1.
- Cause, read from the pinned runtime (not guessed): `gateway/platforms/api_server_openai_routes.py:883-975` parses the request's `system` messages into `ephemeral_system_prompt` and runs the **full Hermes agent** with its own system prompt; the product sends only a `user` message, so the agent persona/tool guidance shapes the output. The direct client sends no system prompt. Structural JSON tasks are insensitive to that (L40 parity held because the schema dominates); generative prose is not.
- Decision: materialization stays on the gateway for now. Shipping a 3× shorter ficha body would be a silent product-quality regression, and the spec's differential constraint is explicit. The seam design and these measurements are recorded so the decision can be revisited deliberately (either accept shorter bodies, or replicate a system prompt — the latter is engine-internal and conflicts with S9).
- Consequence for the rest of T4.2: migrate only sites whose parity is structural (memory extraction, structure inference). Treat `edit-suggest` as generative and measure it before deciding. Semantic intent and skill routing already use `/v1/runs` and are T4.4's call.

**L44 (T4.2 memory extraction + live independence proof, 2026-11-28):** memory extraction is direct-first, gateway-fallback.

- Measured before writing code (live, installed stack, synthetic correction turn, 3 samples): gateway and direct produced the same candidate count (2), the same kinds (`canon`, `preference`), the same scopes (`global`, `project`) and the same topics, with comparable statement lengths (gateway 51/76 chars; direct 36-51 / 76-85). Wording differs — expected for extraction — but the persisted shape is the same. This is the structural-parity class, unlike materialization (L43).
- `api_server._direct_text_completion()` is now the shared async one-shot seam: resolves the profile, sends the same user-only prompt the gateway path sends (no system prompt, no `response_format`), forwards `reasoning_effort`, and returns `None` on any failure. `_complete_memory()` tries it and falls back to the unchanged `_run_hermes(prompt, reasoning_effort="none")`; `_memory_curator()` wires `_complete_memory` instead of the lambda.
- 6 new routing tests (`tests/test_memory_curator_direct.py`): direct-first, fallback on missing config/`ProviderCallError`, disabled seam, exact client kwargs (`reasoning_effort="none"`, no `json_mode`), and the curator wiring. Full suite **5559 passed / 37 skipped / 0 failed**; manifest `--check` green.
- Live independence proof: with the gateway and API stopped, `_memory_curator().extract(...)` still returned its candidate via `https://opencode.ai/zen/go/v1/chat/completions`.
- Commit `d7c6511` (local; no push). The platform was returned to its prior stopped state.

**L45 (RDD assessment of the open slice after T4.2 memory, 2026-11-28):** `assess --base-ref 976b05b --committed-only` → `risk: medium` (`executable_change`), `review_due: false`, `review_due_reason: under_budget`; the reviewed boundary remains `976b05b` and the Phase 4 slice stays pending.

**Remaining T4.2 map (deliberate):** import enrichment and memory extraction are migrated. `materialization` stays on the gateway (L43: generative prose depends on the Hermes agent system prompt). `edit-suggest` is generative JSON and must be measured the same way before any migration. `vision` is already direct (`sync_lore.providers.llm`). `semantic intent` and skill routing already use `/v1/runs` and belong to T4.4's reduced-contract decision.

**L46 (T4.3 control-based differential: memory reverted, tool shipped, 2026-11-28):** a single gateway-vs-direct comparison cannot separate a regression from an LLM's normal variance, so the check was redesigned with a control.

- New dev tool `scripts/check_oneshot_parity.py` (not in the payload): runs the gateway path TWICE as a control and excludes from the verdict every field that already varies between those two gateway runs; the verdict covers the stable fields only. It calls the product's own functions (`_run_hermes_sync`/`_run_hermes`, `_direct_enrichment`, and for a candidate site the call a migration would make), uses synthetic fixtures only, prints PASS/FAIL per run or `--json`, and exits non-zero on divergence. 10 unit tests cover the control semantics and the CLI.
- Result on the migrated site: **enrichment PASSED 3/3 runs and 2/2 reruns** (classifications stable and equal; relationships were variable in the control, so they were correctly excluded). The direct path stays for enrichment.
- Result on memory: the control (two gateway runs) produced the stable pair `[canon, preference]` in 4/4 dedicated samples, while the direct path labelled the canon correction as `fact` in roughly half its runs (3 of 5 earlier samples, 1 of 2 in the tool). `kind` drives the topic key and the persistence policy, so this is a real behaviour change, not wording variance. **Commit `d7c6511` was reverted (`cb3dbb6`)**; memory extraction stays on the gateway. The cause is the same as L43: the gateway runs the full Hermes agent with its own system prompt, and that guidance is what keeps the kind taxonomy stable.
- The probe keeps a `memory` **candidate** mode (`[candidate]` in the output, not migrated) so a future prompt-hardening change can be measured before it ships.
- Consequence for T4.4: the exit "Hermes only `/v1/runs`" is not reachable as written while system-prompt-dependent sites exist. Either those sites stay on `chat-completions` (T4.4 documents the reduced contract instead of removing it) or each product prompt is hardened to be self-sufficient and re-measured. Recorded as open question 10; it is the Owner's decision at T4.4.
- State after this entry: T4.2 has one migrated site (import enrichment); materialization (L43) and memory (this entry) are measured and kept on the gateway; `edit-suggest` still needs a measurement; `vision` is already direct; semantic intent and skill routing already use `/v1/runs`. Full suite green with the revert and the tool; manifest unchanged.

**L47 (native review of the Phase 4 slice — approved after one bounded correction, 2026-11-28):** the RDD lifecycle ran end to end on the open slice.

- `assess --base-ref 976b05b --committed-only` → `high` (`process_boundary` on `scripts/check_oneshot_parity.py`), 9 paths / 1,730 lines, `review_due: true`. The Owner granted consent through the native envelope. Lineage `review-e3a4b0c382188aa5`; lenses `review-risk` + `review-readability` + `review-reliability` (resilience omitted: deterministically unachievable on this host, as in L36/L38).
- Three reviewer captures admitted. The refuter corroborated **R3-001 (CRITICAL)**: `complete()` applied the caller's timeout to *each* retry attempt, so `_direct_enrichment`'s 120 s importer budget could occupy the funnel for ~3 × 120 s plus backoff before the gateway fallback — contradicting the documented budget promise. One bounded correction (forecast 60 lines) was applied as `5f3ae28`: one total deadline per call, each attempt gets the remaining time, retries sleep only while time remains, and an exhausted budget raises the closed `timeout` category. A fake clock makes the bound deterministic (22 client tests).
- Targeted validation passed; the corrected candidate reached **approved**; the exact acknowledgement burned authority (`target sha256:8ed8ef3e…06fe5b`, `consumed_revision sha256:bc04bff3…c441e`, `authority: burned`). The reviewed boundary advances to `5f3ae28` (+ the generated-manifest refresh `1b766d9`).
- Nine non-blocking advisories, later work (never a reason to re-run this candidate): R1 cleartext-HTTP key transit (pre-existing adapter rule, already A5 in L39); R1 provider error body logged bounded (accepted pattern); **R2-001 the parity tool's `[candidate]` marker is clobbered when `variable_fields` is non-empty** (a real output defect of the new tool — fix next); R2-002 `run_site` is dead helper logic; R2-003 `_sync_hermes_enricher` still reads Hermes-only; R2-004 the parity probe hardcodes 120 s; R3-002 the worker-thread sync bridge is unproved (the named test runs on the main thread); R3-003 the fail-open guard stops before `default_base_url`/`_endpoint`, so an unknown provider with no base_url is untested; R3-004 the parity docstring names `_complete_memory` but the memory mode builds its own client.
- Manifest: the correction's `time` import moved the recorded `sync_lore` evidence line, so `payload_manifest.json` was regenerated in `1b766d9`; `--check` green (197 files). Full suite at closure: **5,564 passed / 37 skipped / 0 failed**.
- Delivery remains ordinary policy: everything is local; no push, no PR, no merge. The next assessed boundary is `1b766d9`.

**L48 (review follow-ups closed, 2026-11-28):** commit `31bc7f0` closes the actionable advisories from L47.

- R2-001 fixed: the parity tool accumulates the output markers, so a candidate site keeps `[candidate]` even when it has variable fields (test added).
- R2-002 fixed: the unused `run_site` helper is gone.
- R2-004 fixed: the memory probe uses `DEFAULT_TIMEOUT_SECONDS` instead of a bare `120.0`.
- R3-004 fixed: the tool docstring now states that a candidate site calls the client directly because the product still routes it through the gateway.
- R3-003 fixed: endpoint resolution lives inside `read_direct_provider_config`'s fail-open contract (unknown provider, no default and no base_url → `None`, never a raise; test added).
- R3-002 addressed with a test that runs `complete_sync` from a `ThreadPoolExecutor` worker, mirroring the import bridge.
- R2-003 (rename `_sync_hermes_enricher`) deliberately not done: it would touch ~20 references across tests for no behaviour change; the docstring names the routing.
- `payload_manifest.json` regenerated in the same commit (the guard moved the recorded import line). Full suite: **5,567 passed / 37 skipped / 0 failed**.

**L49 (T4.2 edit-suggest measured — kept on the gateway, 2026-11-28):** the last unmapped one-shot site was measured with the same live protocol and does not pass the differential either.

- Fixture: existing `lore/faro-de-vael.md` ficha, base revision from its bytes, request "corrige el año a 1187 AE y agrega un párrafo sobre el incendio de 1210 AE". Validation used the product's own `_extract_proposal_json` + `_validate_proposal_payload`.
- Both routes produced a **contract-valid proposal** on every sample, both mentioned 1187 and 1210 and kept the title. Content length: gateway 653, 641, 641, 641, 623, 516, 585 chars (it varies between its own runs); direct 368, 336, 382 (~55 % of the gateway's typical output). A session-id probe (623/516/585) ruled out a stable cache as the explanation.
- The proposal content *is* the product here, so a systematically shorter proposal is the same class of quality change as materialization (L43). Decision: **edit-suggest stays on the gateway**. The parity tool keeps no candidate mode for it (it is not a structural site); re-measuring it is only needed if the product prompt is ever hardened to be self-sufficient.
- T4.2 is now fully mapped: **import enrichment migrated**; materialization (L43), memory (L46) and edit-suggest (this entry) measured and kept on the gateway; vision already direct; semantic intent and skill routing already `/v1/runs` (T4.4's decision).

**L50 (native review of the review follow-ups — approved, 2026-11-28):** the second candidate in the phase.

- `assess --base-ref 1b766d9 --committed-only` → `high` (`process_boundary` on the parity tool), 6 paths / 118 lines, `review_due: true`. The provider selected base `5f3ae28` for the candidate (the corrected tree), with the manifest refresh inside it. Lenses: `review-readability` + `review-reliability` (no new credential or network surface). The Owner granted consent through the native envelope; lineage `review-d1758ca1566033be`.
- Both reviewers admitted; the review reached **approved directly, no refuter and no correction** (only WARNING/SUGGESTION findings). Acknowledgement burned authority: target `sha256:c4477c9d…6414`, `consumed_revision sha256:b41c7829…900b`, `authority: burned`.
- Three non-blocking advisories: **R2-001 / R3-001 (same code)** — the new broad `except Exception` around `default_base_url`/`_endpoint` logs at INFO with no traceback, so a genuine resolution defect becomes indistinguishable from the intended "no base_url, cannot call directly" outcome; narrow the catch or log at warning. **R3-002** — the marker test pins `[candidate]+variable=` but not `[candidate]+mismatches=` (the refactored ordering is unproved).
- No code changed after the approval; the reviewed boundary advances to the follow-up commit `31bc7f0` (+ this docs entry). Delivery remains ordinary policy: local only, no push.

**L51 (L50 advisories R2-001/R3-001 and R3-002 closed, 2026-11-29):** one small unit, tests first.

- **R3-001 (with R2-001):** the broad `except Exception` around `default_base_url`/`_endpoint` in `read_direct_provider_config` now catches only `ValueError` — the sole expected raise, from `urlsplit` rejecting a malformed URL (an unterminated IPv6 host: `http://[::1`) — and logs it at WARNING with the traceback. The documented refusals still return `None` from `_endpoint` with no exception, so the fail-open contract (never block a caller) is intact; a genuine resolution defect is no longer indistinguishable from an intended skip. New test `test_malformed_endpoint_fails_open_and_logs_a_warning` drives that URL and asserts `None` plus a WARNING record carrying `exc_info` (RED first: the old code logged at INFO without a traceback).
- **R3-002:** added `test_candidate_marker_survives_the_mismatches` for the `[candidate]` + `mismatches=` ordering. The behaviour was already correct (the test is green immediately); this closes the coverage gap the reviewer named, not a bug.
- **Manifest:** the extra comment lines moved the recorded `sync_lore` import from line 237 to 242, so `payload_manifest.json` was regenerated (197 files, `--check` green); `source_commit` follows HEAD as usual.
- Checks: focused 49 passed; full wiki suite **5569 passed / 37 skipped / 0 failed**. No happy-path behaviour change. Delivery is local only (no push, no PR).
- Commit `3190550`. RDD assessment `--base-ref 31bc7f0 --committed-only` → `risk: medium` (`executable_change`), `review_due: false` (`under_budget`); the reviewed boundary remains `31bc7f0` and the pending slice accumulates this unit.

**L52 (T4.4 decision: the reduced contract, 2026-11-29):** the Owner resolved open question 10 in favour of keeping the measured sites.

- Owner asked "que es lo que me recomiendas?" and, after the recommendation, accepted with "ok hagamos eso": the three system-prompt-dependent one-shot sites (materialization L43, memory L46, edit-suggest L49) **stay on `chat-completions`**; T4.4 becomes "document the reduced contract", not "remove `chat-completions`".
- Rationale kept in the record: the deltas are systematic behaviour (the gateway-vs-gateway control already excludes model variance), not wording noise; replicating the Hermes agent system prompt inside product prompts couples the product to engine internals and breaks on every prompt change, contradicting S3 (zero-regression) and S9 (never import engine internals); Hermes is retired in Phase 5/6 anyway, so optimizing `chat-completions` now is effort that is thrown away. The parity tool stays as the per-site revisit instrument.
- New doc `docs/architecture/assistant-engine-contract.md`: the endpoint inventory (`/v1/runs` conversational; `chat-completions` for materialization, memory and edit-suggest; direct provider for import enrichment and vision), the measured deltas and their cause, the direct seam's fail-open contract (including the L51 `ValueError`/WARNING behaviour), and how to revisit a site with `scripts/check_oneshot_parity.py`.
- T4.4 marked done; the Phase 4 exit records the reduced contract; open question 10 closed.
- Checks: docs-only — the proportional check is structural readback (new doc links resolve, cited records and commands match the code); no payload change (docs are not shipped) so `payload_manifest.json --check` stays green. T4.4 has no runnable RED; this is the documented passive-documentation exception.
- Commit `0642905`. RDD assessment of the accumulated pending slice `--base-ref 31bc7f0 --committed-only` → `risk: medium` (`executable_change`), 6 paths / 208 lines, `review_due: false` (`under_budget`); no native review; the reviewed boundary stays `31bc7f0` and the slice keeps accumulating.

**L53 (Phase 1 pendings closed, 2026-11-30):** T1.4 and T1.5 are complete.

- **T1.4 guided turn.** `_record_guided_turn` in `api_server.py` writes a bounded, fail-open assistant-turn record for the guided path (`_internal_guided_turn` around `_guided_continue`), reusing `assistant_turns.build_turn`/`record_turn`: request_id, run_id (`provider_run_id` when reachable, else `""`), world (hashed by build_turn), model, tools `[]`, context_count from the recovered reference context, run_ms around the guided turn, and `completed`/`failed` with the closed `stream_error` reason. Recording never breaks the turn. 4 tests (RED→GREEN). Honest limit: `_guided_continue` returns the public-state dict, not `provider_run_id`, so run_id stays `""` unless a future change surfaces it.
- **T1.5 relay schema 3.** The relay (`relay/`) accepts `schema: 3` and carries the app's `diagnostics` document into the full Telegram bundle as a labelled JSON section; schemas 1/2 stay byte-identical (differential check); a non-object diagnostics is refused; unknown top-level keys and the 98 KB cap are unchanged. 146/146 relay tests. The actual `wrangler deploy` is still a deployment step, so reports keep downgrading to schema 2 until the Worker is deployed.
- Checks: full wiki suite **5587 passed / 37 skipped / 0 failed**; relay **146/146**; manifest fresh (198 files).
- Route: two delegated bounded writers with disjoint surfaces (backend vs relay); parent spot checks: new guided test 4 passed, relay 146 passed.
