# Assistant engine contract (after Phase 4)

This document records which engine surface the product calls, why each one is
where it is, and how to revisit a call site with evidence. It is the exit
artifact of Phase 4 in `odd/tasks/assistant-runtime-evolution.md` (T4.4).

The operational side of the runtime (pin, health checks, repair) lives in
[`assistant-runtime-runbook.md`](assistant-runtime-runbook.md). The world-reading
differentiator is in
[`ASSISTANT_WORLD_READING.md`](ASSISTANT_WORLD_READING.md).

## Endpoints in use

| Surface | Path | Call sites | Why it is here |
|---|---|---|---|
| Conversational | `/v1/runs`, `/capabilities`, `/runs/{id}`, `/runs/{id}/events`, `/runs/{id}/stop` | `assistant_activity.py` (`HermesRunsActivityAdapter`), `hermes_run_probe.py` | Tool loop, session transcript, streaming and cancellation. This is the product's assistant path. |
| One-shot, agent-shaped | `/v1/chat/completions` | materialization (`idea_materialization_provider.py`), memory extraction (`memory_curator.py`), edit-suggest (`api_server.ai_edit_suggest`) | These three are generative or taxonomy-sensitive; their quality depends on the Hermes agent's own system prompt (measured below). |
| Direct provider | the configured provider's OpenAI-compatible `/chat/completions` via `assistant_direct_provider.py` | import enrichment (`api_server._direct_enrichment`, direct-first with gateway fallback); vision (`sync_lore.providers.llm`, already direct) | Structural `text -> JSON` work: the schema, not the agent persona, determines the output, so the gateway hop buys nothing. |

Semantic intent and skill routing already use `/v1/runs`; they belong to the
conversational surface.

## Why the three sites stay on the gateway

Each site was measured with `scripts/check_oneshot_parity.py` against a live
stack. The tool runs the gateway path **twice as a control** and excludes every
field that already varies between those two gateway runs, so the verdict covers
stable fields only; a single gateway-vs-direct comparison cannot separate a
regression from normal model variance.

| Site | Measured delta (direct vs gateway) | Record |
|---|---|---|
| materialization | ficha bodies systematically ~3x shorter (e.g. 805/785/772/689 vs 249/222/174 chars) | `odd/tasks/assistant-runtime-evolution.md` L43 |
| memory extraction | `kind` taxonomy unstable: the canon correction was labelled `fact` in roughly half the direct runs; `kind` drives the topic key and persistence policy | L46 |
| edit-suggest | proposals ~55% shorter (gateway 516-653 vs direct 336-382 chars); the proposal content *is* the product | L49 |

**Cause (read from the pinned runtime, not guessed):** the gateway's
`/v1/chat/completions` parses the request into the agent's system prompt and runs
the **full Hermes agent** with its own persona/tool guidance. The product sends
only a `user` message. Generative prose and the `kind` taxonomy inherit that
guidance; structural JSON does not.

**Why not replicate the prompt:** copying the agent's system prompt into product
prompts would couple the product to engine internals and break on every change to
that prompt. That contradicts S3 (zero-regression posture: never replace a
working path in place) and S9 (the product never imports engine internals). The
honest contract keeps the engine good at what it is good at.

## Fail-open contract of the direct seam

- `read_direct_provider_config()` returns `None` for any incomplete or unusable
  profile — no provider/model, an endpoint the settings layer refuses, a legacy
  `custom` profile with no key reference, a missing remote key. It never raises
  to block a caller; the caller then uses the gateway.
- The one expected exception is a malformed URL (`urlsplit` rejecting a broken
  bracket pair, e.g. `http://[::1`). It is caught as `ValueError`, logged at
  WARNING with the traceback — a real configuration defect, distinguishable from
  the intended "cannot call directly" skips — and still returns `None`.
- `_direct_enrichment()` returns `None` on any direct-path failure, so the
  importer's funnel falls back to the gateway with its fail-open behaviour
  unchanged. Failures are logged with their closed category only.

## Revisiting a call site

Only a **stable-field** match across the control and the direct path justifies a
migration. To check a candidate site:

```bash
# needs a live stack (gateway/env configure the provider)
python scripts/check_oneshot_parity.py --site <enrichment|memory> --runs 3
```

`[candidate]` in the output marks a site the product still routes through the
gateway; a candidate mode exists for `memory` so a prompt-hardening change can be
measured before it ships. `enrichment` is the migrated site and must keep passing.
The tool is a development aid, not part of the shipped payload.

## What "reduce Hermes to `/v1/runs` only" means today

That literal end state is **not** reachable without a measured quality
regression while the engine's system prompt drives generative output and the
`kind` taxonomy. The reduced contract is therefore:

- `/v1/runs` for the conversational assistant path;
- `/v1/chat/completions` for the three measured agent-shaped one-shot sites;
- the direct provider for structural one-shot sites.

This is the call-surface inventory to preserve or retire deliberately if Phase 5
replaces the engine; it is not a mandate to remove `chat-completions` at the cost
of product quality.
