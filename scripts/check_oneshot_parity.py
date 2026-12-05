#!/usr/bin/env python3
"""One-shot parity check: gateway path vs direct provider (dev tool, T4.3).

Phase 4 moves single-shot calls (text->text / text->JSON) off the Hermes
gateway. Before a call site is migrated, the product's two actual paths must
produce the same *contract-stable* structural result for the same prompt.

Raw text is never compared: an LLM is nondeterministic. The check therefore
runs the gateway path TWICE as a control and removes from the verdict every
field that already varies between those two gateway runs (for example
free-form relationship extraction or memory topics). The verdict is emitted
only over the stable fields. A field that is stable on the gateway and
diverges on the direct path is a real regression.

A generative site is expected to fail this check (see L43 in
``odd/tasks/assistant-runtime-evolution.md``): the gateway runs the full Hermes
agent with its own system prompt, so creative prose legitimately differs.

The runner calls the product's own functions, not a reimplementation:

- gateway: ``api_server._run_hermes_sync`` (enrichment) and
  ``api_server._run_hermes`` (memory), the exact payloads the product sends;
- direct: ``api_server._direct_enrichment`` for the migrated site, and for a
  candidate site (memory) the exact ``DirectProviderClient`` call a migration
  would make, because the product still routes that site through the gateway.

It is read-only, uses only synthetic fixtures (no author content), never
prints a credential, and is not part of the install payload.

Usage::

    .venv/bin/python scripts/check_oneshot_parity.py                 # both sites, 1 run
    .venv/bin/python scripts/check_oneshot_parity.py --runs 3 --json
    HERMES_HOME=~/.demiurgos/hermes \\
        .venv/bin/python scripts/check_oneshot_parity.py --site enrichment

Environment (all optional, with the launcher's defaults):
``HERMES_HOME``, ``HERMES_GATEWAY_URL``, ``HERMES_GATEWAY_KEY``,
``DEMIURGOS_DATA_ROOT``, ``DEMIURGOS_STATE_ROOT``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
WIKI = REPO_ROOT / "src" / "tools" / "demiurgos-suite" / "wiki"
TOOLS = WIKI.parent
for _p in (str(WIKI), str(TOOLS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

SITES = ("enrichment", "memory")
#: ``enrichment`` is migrated (the direct path is the product's). ``memory`` is
#: a CANDIDATE probe: the product still uses the gateway (L46), and this mode
#: sends the same prompt through the direct client so a future migration can be
#: measured before it ships. A prompt-hardening change must re-run it.
MIGRATED = {"enrichment": True, "memory": False}
FIELDS = {
    "enrichment": ("classifications", "relationships"),
    "memory": ("count", "kinds", "scopes", "topics"),
}


# ---------------------------------------------------------------------------
# Synthetic fixtures (no author content leaves the machine)
# ---------------------------------------------------------------------------


def _candidates() -> list:
    from import_models import Candidate, Provenance

    def one(identity: str, preview: str) -> Any:
        return Candidate(
            candidate_id=hashlib.sha256(identity.encode()).hexdigest()[:16],
            job_id="job-parity",
            world="fixture",
            normalized_identity=identity,
            source_hash=f"sha256:{identity}",
            provenance=Provenance(
                source_path=f"lore/{identity}.md",
                source_kind="loose",
                source_hash=f"sha256:{identity}",
            ),
            content_preview=preview,
            size_bytes=len(preview),
        )

    return [
        one(
            "Ciudad de Vael",
            "Vael es una ciudad portuaria fundada en 1200 AE por la Casa Ordan. "
            "Su faro de basalto guia a los barcos de la Ruta de la Sal.",
        ),
        one(
            "Casa Ordan",
            "La Casa Ordan es una familia noble de Vael. Fundo la ciudad en 1200 AE "
            "y conserva el titulo de Guardian del Faro.",
        ),
    ]


MEMORY_TURN = {
    "world": "Vael",
    "user_text": (
        "Ojo: la Casa Ordan no fundo Vael en 1200 AE, la fundo en 1187 AE. "
        "Prefiero que las fichas de lugares usen un tono seco, sin adjetivos."
    ),
    "assistant_text": (
        "Anotado: Vael fue fundada por la Casa Ordan en 1187 AE. "
        "Tambien tendre en cuenta el tono seco para las fichas de lugares."
    ),
    "skill_hints": ["importador"],
}


# ---------------------------------------------------------------------------
# Structural signatures and the control-based comparison
# ---------------------------------------------------------------------------


def enrichment_signature(raw: str) -> dict[str, Any]:
    from import_enrichment import parse_hermes_response, validate_suggestions

    parsed = parse_hermes_response(raw or "")
    classifications, relationships = validate_suggestions(parsed, _candidates())
    return {
        "classifications": sorted((c.candidate_id, c.type) for c in classifications),
        "relationships": sorted(
            (
                r.source_candidate_id,
                r.target_candidate_id or r.target_name or "",
                r.relationship_type,
            )
            for r in relationships
        ),
    }


def memory_signature(raw: str) -> dict[str, Any]:
    from memory_curator import parse_candidates

    candidates = parse_candidates(raw or "")
    return {
        "count": len(candidates),
        "kinds": sorted(c.kind for c in candidates),
        "scopes": sorted({c.scope for c in candidates}),
        "topics": sorted(c.topic for c in candidates),
    }


SIGNATURES: dict[str, Callable[[str], dict[str, Any]]] = {
    "enrichment": enrichment_signature,
    "memory": memory_signature,
}


def _measure(field: str, signature: dict[str, Any]) -> Any:
    value = signature.get(field)
    return len(value) if isinstance(value, (list, tuple)) else value


def compare(
    site: str, control_a: str, control_b: str, direct: str
) -> dict[str, Any]:
    """Compare the direct path against the gateway's own run-to-run variance.

    ``control_a``/``control_b`` are two gateway runs of the same prompt. A field
    that differs between them is *variable* and is excluded from the verdict;
    every other field must match between the control and the direct path.
    """
    signature = SIGNATURES[site]
    sig_a = signature(control_a)
    sig_b = signature(control_b)
    sig_d = signature(direct)
    variable = [f for f in FIELDS[site] if sig_a.get(f) != sig_b.get(f)]
    checked = [f for f in FIELDS[site] if f not in variable]
    mismatches = [f for f in checked if sig_a.get(f) != sig_d.get(f)]
    return {
        "site": site,
        "migrated": MIGRATED[site],
        "parity": not mismatches,
        "variable_fields": variable,
        "checked_fields": checked,
        "mismatches": mismatches,
        "metric": {
            field: [_measure(field, sig_a), _measure(field, sig_d)]
            for field in FIELDS[site]
        },
        "detail": {"control": sig_a, "direct": sig_d},
    }


def compare_enrichment(
    control_a: str, control_b: str, direct: str
) -> dict[str, Any]:
    return compare("enrichment", control_a, control_b, direct)


def compare_memory(control_a: str, control_b: str, direct: str) -> dict[str, Any]:
    return compare("memory", control_a, control_b, direct)


# ---------------------------------------------------------------------------
# Product calls (the real functions, not a reimplementation)
# ---------------------------------------------------------------------------


def _ensure_environment() -> None:
    """Fill the launcher's defaults without touching the operator's state."""
    os.environ.setdefault("HERMES_GATEWAY_URL", "http://127.0.0.1:8642/v1/chat/completions")
    scratch = Path(tempfile.gettempdir()) / "demiurgos-oneshot-parity"
    (scratch / "data").mkdir(parents=True, exist_ok=True)
    (scratch / "state").mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("DEMIURGOS_DATA_ROOT", str(scratch / "data"))
    os.environ.setdefault("DEMIURGOS_STATE_ROOT", str(scratch / "state"))


def _gateway_key() -> str:
    """The launcher's shared gateway key, read from the documented places."""
    key = os.environ.get("HERMES_GATEWAY_KEY", "").strip()
    if key:
        return key
    paths = []
    data_root = os.environ.get("DEMIURGOS_DATA_ROOT", "").strip()
    if data_root:
        paths.append(Path(data_root) / ".env")
    hermes_home = os.environ.get("HERMES_HOME", "").strip()
    if hermes_home:
        paths.append(Path(hermes_home) / ".env")
    for path in paths:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("API_SERVER_KEY=") or stripped.startswith(
                "HERMES_GATEWAY_KEY="
            ):
                return stripped.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _prompt_for(site: str) -> str:
    if site == "enrichment":
        from import_enrichment import build_enrichment_prompt

        return json.dumps(
            build_enrichment_prompt(_candidates()), ensure_ascii=False, sort_keys=True
        )
    if site == "memory":
        from memory_curator import build_extraction_prompt

        return build_extraction_prompt(**MEMORY_TURN)
    raise SystemExit(f"unknown site: {site}")


def _prepare() -> Any:
    """Resolve the environment once and return the imported product module."""
    _ensure_environment()
    key = _gateway_key()
    if key:
        os.environ["HERMES_GATEWAY_KEY"] = key
    import api_server

    return api_server


def run_site_many(site: str, count: int) -> list[dict[str, Any]]:
    """Run a site ``count`` times: two gateway controls + one direct per run.

    Memory extraction shares the gateway's module-level ``httpx.AsyncClient``,
    which is bound to the event loop that created it. Every memory call for this
    process therefore happens on ONE loop; a per-run ``asyncio.run`` would close
    that loop and make the next gateway call fail (the product itself lives on
    the app's single long-lived loop).
    """
    api_server = _prepare()
    prompt = _prompt_for(site)
    n = max(1, count)
    if site == "enrichment":
        return [
            compare_enrichment(
                api_server._run_hermes_sync(prompt),
                api_server._run_hermes_sync(prompt),
                api_server._direct_enrichment(prompt) or "",
            )
            for _ in range(n)
        ]

    async def _direct_candidate() -> str:
        """The call a memory migration WOULD make (measured, not shipped)."""
        from assistant_direct_provider import (
            DEFAULT_TIMEOUT_SECONDS,
            DirectProviderClient,
            read_direct_provider_config,
        )

        config = read_direct_provider_config()
        if config is None:
            return ""
        return await DirectProviderClient(config).complete(
            prompt, reasoning_effort="none", timeout=DEFAULT_TIMEOUT_SECONDS
        )

    async def _many() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for _ in range(n):
            control_a = await api_server._run_hermes(prompt, reasoning_effort="none")
            control_b = await api_server._run_hermes(prompt, reasoning_effort="none")
            direct = await _direct_candidate()
            out.append(compare_memory(control_a, control_b, direct))
        return out

    return asyncio.run(_many())


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", choices=(*SITES, "all"), default="all")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    chosen = SITES if args.site == "all" else (args.site,)
    reports: list[dict[str, Any]] = []
    for site in chosen:
        try:
            site_reports = run_site_many(site, args.runs)
        except Exception as exc:  # noqa: BLE001 — report, never crash the check
            site_reports = [
                {"site": site, "parity": False, "error": type(exc).__name__}
            ]
        for index, report in enumerate(site_reports, start=1):
            report["run"] = index
            reports.append(report)

    ok = all(report.get("parity") for report in reports)
    if args.as_json:
        print(json.dumps({"ok": ok, "reports": reports}, ensure_ascii=False, indent=2))
    else:
        print("one-shot parity (gateway vs direct, control-based)")
        for report in reports:
            status = "PASS" if report.get("parity") else "FAIL"
            metric = report.get("metric") or report.get("error") or ""
            parts = []
            if not report.get("migrated", True):
                parts.append("[candidate]")
            if report.get("variable_fields"):
                parts.append(f"variable={','.join(report['variable_fields'])}")
            if report.get("mismatches"):
                parts.append(f"mismatches={','.join(report['mismatches'])}")
            extra = (" " + " ".join(parts)) if parts else ""
            print(f"  {report['site']:<11} run {report['run']}  {status}  {metric}{extra}")
        print(f"overall: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
