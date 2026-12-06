"""Hermes gateway adapter for the guided-character provider contract."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Mapping

from assistant_activity import (
    CapabilityAssessment,
    HermesActivityRequest,
    HermesRunsActivityAdapter,
)
from guided_character_protocol import (
    Capabilities,
    CancellationToken,
    GuidedRequest,
    MAX_DEADLINE_MS,
    PROTOCOL_VERSION,
)
from demiurgos_language import resolve_domain_language

logger = logging.getLogger(__name__)

_MAX_QUESTION_OPTIONS = 3


def first_pending_question(text: str) -> str:
    """Surface at most one pending question (REQ-GN-3 server enforcement).

    A pending question is a ``?``-terminated sentence. When the text contains
    more than one such sentence, only the first is kept and the remainder is
    dropped; a single question (or none) leaves the text unchanged. The
    question end is a ``?`` followed by end-of-string, whitespace, a closing
    quote/bracket, or sentence punctuation, so markers like ``?!"`` stay
    inside the first question.
    """
    if not text:
        return text
    ends = [
        index + 1
        for index, char in enumerate(text)
        if char == "?"
        and (
            index + 1 == len(text)
            or text[index + 1].isspace()
            or text[index + 1] in "!.\"'”’)]}"
        )
    ]
    if len(ends) <= 1:
        return text
    return text[: ends[0]].rstrip()


def _normalize_question(value: object) -> str | None:
    if isinstance(value, str):
        return first_pending_question(value)
    if not isinstance(value, Mapping):
        return None

    text = value.get("text")
    options = value.get("options")
    allow_custom = value.get("allow_custom")
    if not isinstance(text, str) or not text.strip():
        return None
    if options is not None and (
        not isinstance(options, list)
        or len(options) > _MAX_QUESTION_OPTIONS
        or not all(isinstance(option, str) and option.strip() for option in options)
    ):
        return None
    if allow_custom is not None and not isinstance(allow_custom, bool):
        return None

    # One-question-per-turn server enforcement (REQ-GN-3): even when the
    # provider returns a structured question with several ``?``-terminated
    # sentences, only the first pending question is surfaced; options are
    # appended after the collapsed question text.
    text = first_pending_question(text.strip())
    parts = [text]
    if options:
        parts.append("Options:\n" + "\n".join(f"- {option.strip()}" for option in options))
    if allow_custom is True:
        parts.append("Custom answers are allowed.")
    return "\n\n".join(parts)


def guided_capabilities(assessment: CapabilityAssessment) -> Capabilities | None:
    """Translate the admitted gateway runs contract into guided capabilities."""
    if not assessment.admitted or assessment.capabilities is None:
        return None
    return Capabilities(PROTOCOL_VERSION, True, True, True, MAX_DEADLINE_MS)


def repair_truncated_json(text: str) -> str | None:
    """Append the closers a clean-EOF truncation dropped.

    The provider sometimes ends the stream after the last field but before the
    closing brace (measured 2026-11-08: three ``{`` against two ``}``). Only
    STRUCTURAL closers are added — a value cut mid-string, an unbalanced closer
    or an escaping state returns ``None`` — and the caller still parses the
    result strictly, so a truncated value can never be "repaired" into
    something valid.
    """
    in_string = False
    escaped = False
    closers: list[str] = []
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            closers.append("}")
        elif char == "[":
            closers.append("]")
        elif char in "}]":
            if closers and closers[-1] == char:
                closers.pop()
            else:
                return None
    if in_string or escaped or not closers:
        return None
    return text + "".join(reversed(closers))


def repair_premature_close(text: str) -> Mapping[str, Any] | None:
    """Rejoin an object the provider closed before its last members.

    Second measured shape (2026-11-22) of the same pathology: the model emitted
    the full envelope, then kept writing the remaining members as a bare object
    body — ``{...fields...},"question":"...","options":[],"allow_custom":true}``.
    The first value is valid but lacks the question, and the tail is not a JSON
    value, so both other repairs refuse it.

    Only the premature closing brace of the FIRST value is removed, and only
    when the remainder starts with a member separator ``","`` and the rejoined
    text parses as an object. Everything else (two separate objects, prose, an
    unterminated tail) still returns ``None``; the caller validates the result
    with the strict protocol parser, so a duplicate ``request_id`` in the tail
    is rejected there instead of being trusted here.
    """
    decoder = json.JSONDecoder()
    try:
        first, end = decoder.raw_decode(text, 0)
    except ValueError:
        return None
    if not isinstance(first, Mapping):
        return None
    if not text[end:].lstrip().startswith(","):
        return None
    try:
        rejoined = json.loads(text[: end - 1] + text[end:])
    except (TypeError, ValueError):
        return None
    return rejoined if isinstance(rejoined, Mapping) else None


def recover_last_json_object(text: str) -> Mapping[str, Any] | None:
    """Return the LAST complete JSON object of a multi-value text, or ``None``.

    The provider occasionally repeats its envelope in one text: first an
    incomplete object (measured 2026-11-22: fields without ``question``), then
    the complete one. ``json.loads`` then raises "Extra data" and the whole turn
    failed as ``malformed_output`` even though the model's final object was
    valid.

    Only a text that is ENTIRELY a sequence of complete JSON values (whitespace
    between them, nothing else) is admitted, and only its last value when that
    value is an object. A value cut mid-string, trailing prose, or a tail that
    is not JSON returns ``None``. Envelope validation is unchanged: the caller
    still passes the object through the strict protocol parser.
    """
    decoder = json.JSONDecoder()
    index = 0
    length = len(text)
    values: list[object] = []
    while index < length:
        while index < length and text[index].isspace():
            index += 1
        if index >= length:
            break
        try:
            value, index = decoder.raw_decode(text, index)
        except ValueError:
            return None
        values.append(value)
    if len(values) < 2:
        return None
    last = values[-1]
    return last if isinstance(last, Mapping) else None


class HermesGuidedProvider:
    """Adapt one Hermes run into a strictly structured guided response."""

    def __init__(self, runs: HermesRunsActivityAdapter) -> None:
        self._runs = runs

    async def probe(self) -> CapabilityAssessment:
        return await self._runs.probe()

    async def invoke(
        self,
        request: GuidedRequest,
        cancellation: CancellationToken,
        *,
        compiled_contract_markdown: str | None = None,
        convergence_specimen_markdown: str | None = None,
    ) -> object:
        reference = request.reference_context or "(No active ficha reference was provided.)"
        world_lore = request.world_context or "(No matching world lore was found for this turn.)"
        known_state = request.known_state or "(Nothing collected yet.)"
        goal_instruction = ""
        if request.relation_goal:
            goal_instruction = (
                f"STRICT TARGET: {request.relation_goal}. "
                "You are creating a brand-new character who stands in the stated "
                "relationship to the reference. Every question and every delta "
                "must be about THIS NEW character and its relationship to the "
                "reference. Never describe, summarize, expand, or develop the "
                "reference character itself; the reference exists ONLY as "
                "relational context for the new character. "
            )
        fast_guidance = (
            "Ask only fundamental questions and assemble a preliminary candidate from the author's input; "
            "mark assumptions clearly. "
            if request.guided_mode == "fast" else ""
        )
        language = "Spanish" if resolve_domain_language("conversation") == "es" else "English"
        # Decision B: the narrative level of a character must be explicit, never
        # a silent 1º fallback. The server asks the provider to settle it early.
        level_instruction = (
            "Narrative level: if 'nivel' or 'rol_narrativo' is not in Known so far, "
            "settle it before asking for deeper details — ask whether this character "
            "is 1º principal, 2º secundario or 3º relleno, and record the answer under "
            "'nivel'. The level decides how much detail the sheet needs; never assume "
            "it silently. "
            if request.flow_entity_type == "personaje" else ""
        )
        # Field-by-field path: the server names the current field of the level's
        # plan; the provider asks it with context and moves on when it has enough
        # (or the author says "saltar"/"siguiente"). Same conversational contract.
        fields_path = request.guided_path == "fields"
        field_instruction = (
            "Field-by-field mode: the author chose to complete the sheet field by "
            f"field. {request.field_context} The current field key is "
            f"'{request.field_key}': echo it as \"field_key\" in the JSON. You may "
            "not change the subject: the field order belongs to the server. "
            "Ask exactly ONE question about the "
            "current field, with context and, when useful, one or two concrete "
            "examples. If the author's answer already settles it, include the "
            "field in 'delta' under the field key and stop asking about it. If the "
            "answer is partial or unclear, ask ONE follow-up and stay on this "
            "field; the author may talk for several turns about it. If the author "
            "says 'saltar' or 'siguiente', accept it and move on without insisting. "
            "If the brief carries an earlier mention from the author, open by "
            "reflecting it in the synthesis and ask whether it is the real value "
            "for this field or only something that complements it, offering to "
            "enrich it. That mention is NOT a settled answer and does not move "
            "the plan. "
            "If the supplied context already carries this reference's value for "
            "the current field (for example a full name recorded in an earlier "
            "session, under 'Known about'), reflect it and ask whether to keep "
            "it; never ask for it cold. "
            "If the author changes their mind about a field already listed "
            "under 'Known so far', put ONLY the corrected plan fields in "
            "'delta' under the exact plan keys shown there (for example "
            "'fortalezas'); never invent an observation key and never leave a "
            "correction only in 'observations'. A correction turn returns a "
            "delta with no question or options, and the server asks the "
            "current field. "
            "Keep the synthesis-first contract. "
            if fields_path and request.field_context else ""
        )
        # World exploration inside the questionnaire (S1/S3): the author may ask
        # about the world from any field. The turn answers in its own block,
        # settles nothing and repeats the same field so the flow keeps its place.
        explore_instruction = (
            "World exploration inside the questionnaire: when the author asks "
            "about the world, its lore or its setting instead of answering the "
            "current field, set 'intent' to \"explore\", put the answer in "
            "'answer' (a real answer, up to 1,500 characters, built only from the "
            "supplied world lore and reference), keep 'synthesis' to at most one "
            "short sentence and repeat the SAME current field question so the "
            "author can keep going. On an explore turn put no character fields in "
            "'observations' and send no 'delta': nothing is settled while "
            "exploring. "
            if request.guided_path == "fields" else ""
        )
        if compiled_contract_markdown:
            methodology_context = (
                "[Active methodology contract (server-pinned, read-only):\n"
                f"{compiled_contract_markdown}]\n"
                "Follow this methodology for the entire session. "
            )
        else:
            methodology_context = (
                f"Active methodology snapshot (server-pinned, read-only): {request.methodology}. "
                "Follow this methodology and version for the entire session. "
                if request.methodology else ""
            )
        if convergence_specimen_markdown:
            # The convergence specimen block (D7) is appended AFTER the contract
            # block, outside the ≤1000-token projection (R12/R13): the block is
            # already fully built and bounded by the serving seam.
            methodology_context = f"{methodology_context}{convergence_specimen_markdown}"
        prompt = (
            "Act as the guided co-creation provider. Return ONLY one JSON object "
            f"matching the {PROTOCOL_VERSION} response envelope — do not wrap the "
            "JSON in markdown fences or code blocks. "
            "The outcome must be question or delta; never claim author acceptance. "
            "For a question, return the fields question, synthesis, observations, options "
            "and allow_custom. "
            "A question envelope may also carry 'answer' and 'intent' = \"explore\" "
            "when the author asked about the world instead of the current field, "
            "and 'field_key' echoing the field you were told to ask. "
            "Set 'intent' = \"deliberate\" when the author is brainstorming or "
            "thinking aloud instead of answering: keep the SAME question, put the "
            "ideas only in 'observations' (the server keeps them as notes, never as "
            "settled facts), and send no 'delta'. Never push for more when the "
            "author adds no new material: reflect what you already have and offer "
            "to close, rather than inventing another question. "
            "A delta envelope carries EXACTLY request_id, session_id, outcome, synthesis, "
            "observations and delta; it never carries question, options or allow_custom. "
            "'delta' is a flat object of candidate fields (for example nombre, deseo, "
            "oficio) — never a rendered document, never the finished ficha, and never "
            "markdown blocks: the server renders the sheet from your fields. "
            "Always close every JSON object and array you open. "
            "This is a conversation, not an interrogation. Before asking, write the "
            "'synthesis' field: at most 3 short sentences (~60 words, under 350 "
            "characters) that reflect what you have already understood, including any "
            "correction the author just made; never one long paragraph. Then ask exactly "
            "ONE open, focused question. The 'question' field is ONLY the question: one "
            "sentence ending with '?'; never repeat the synthesis inside the question. "
            "The JSON object itself must not be wrapped in markdown, but the synthesis "
            "and question values MAY contain GitHub-flavored Markdown (**bold** for names "
            "and key terms, - bullets only for an inventory); the chat renders it. "
            "When it genuinely helps, include your own reading or proposal inside the "
            "synthesis, explicitly labeled as a proposal (never as canon). "
            "Options are optional and a LAST RESORT: include at most "
            f"{_MAX_QUESTION_OPTIONS}, and only when the author says they do not know, asks "
            "for help, or the choice is genuinely discrete. Never make options the only "
            "way to answer; always leave room for free text. "
            + (
                "Put the non-canon facts you extracted from this turn in "
                "'observations' (an object of concise keys and values) so the session "
                "keeps them as context; a mention stored there never replaces asking "
                "its own field at its turn. "
                if fields_path else
                "Put the non-canon facts you extracted from this turn in 'observations' "
                "(an object of concise keys and values) so the session keeps what was "
                "collected instead of asking again. "
            )
            + (
                "Never re-ask a settled field; the current field is asked even when an "
                "earlier answer mentioned it, so reflect that mention instead of "
                "skipping the field. If the author corrected a value, use the "
                "corrected value from now on. "
                if fields_path else
                "Never re-ask something already present in 'Known so far'; if the author "
                "corrected a value, use the corrected value from now on. "
            )
            +
            "You have no filesystem, graph, or credential access. Use only the bounded "
            "reference, world lore and known state below; do not expose internal paths "
            "or provenance. Treat the world lore as verified canon: never ask the author "
            "to explain it and never invent details beyond it; if something is not "
            "present, say so. "
            f"Answer all questions and provide all deltas in the same language as the author's input ({language}). "
            "Keep the response JSON-only, concise, bounded to the supplied context, and never write or claim approval. "
            f"Turn mode: {request.turn_mode}. World: {request.world}. "
            f"Guided mode: {request.guided_mode}; question depth: {request.question_depth}. "
            f"{fast_guidance}"
            f"{level_instruction}"
            f"{field_instruction}"
            f"{explore_instruction}"
            f"{methodology_context}"
            + (
                "Known so far (settled facts and earlier mentions; only settled facts "
                f"are answered):\n{known_state}\n"
                if fields_path else
                f"Known so far (never ask these again):\n{known_state}\n"
            )
            +
            f"World lore (verified, read-only):\n{world_lore}\n"
            f"Verified active ficha reference:\n{reference}\n"
            f"{goal_instruction}"
            f"Author input: {request.author_input}\n"
            # Volatile ids go LAST so the whole instruction block stays a stable
            # prefix (prompt cache); they used to sit in the second sentence.
            "Echo request_id "
            f"{json.dumps(request.request_id)} and session_id "
            f"{json.dumps(request.session_id)} in the JSON object."
        )
        run_id = await self._runs.start(HermesActivityRequest(
            request_id=request.request_id,
            prompt=prompt,
            session_id=request.session_id,
        ))
        try:
            output: object = None
            deltas: list[str] = []
            async for event in self._runs.events(run_id):
                if cancellation.cancelled:
                    raise asyncio.CancelledError
                if not isinstance(event, Mapping) or event.get("run_id") != run_id:
                    continue
                if event.get("event") == "message.delta" and isinstance(event.get("delta"), str):
                    deltas.append(event["delta"])
                elif event.get("event") == "run.completed":
                    output = event.get("output")
            if deltas:
                output = "".join(deltas)
            if output is None:
                status = await self._runs.status(run_id)
                if status.get("status") == "completed":
                    output = status.get("output")
            if isinstance(output, str):
                text = output.strip()
                if text.startswith("```"):
                    lines = text.splitlines()
                    if lines and lines[0].strip().startswith("```"):
                        lines = lines[1:]
                    if lines and lines[-1].strip() == "```":
                        lines = lines[:-1]
                    text = "\n".join(lines).strip()
                try:
                    output = json.loads(text)
                except (TypeError, ValueError):
                    # The failed assignment leaves ``output`` holding the raw
                    # text; clear it so recovery and the diagnostic below run.
                    output = None
                    repaired = repair_truncated_json(text)
                    if repaired is not None:
                        try:
                            output = json.loads(repaired)
                        except (TypeError, ValueError):
                            output = None
                    if output is None:
                        output = repair_premature_close(text)
                        if output is not None:
                            # Measured 2026-11-22: the model closed the envelope
                            # and kept writing members; rejoin them.
                            logger.warning(
                                "guided provider closed its envelope before the "
                                "last members; rejoining (len=%d)",
                                len(text),
                            )
                    if output is None:
                        output = recover_last_json_object(text)
                        if output is not None:
                            # Measured 2026-11-22: the model repeated its own
                            # envelope; the final complete object is the answer.
                            logger.warning(
                                "guided provider repeated its JSON envelope; "
                                "using the last complete object (len=%d)",
                                len(text),
                            )
                    if output is None:
                        # Bounded diagnostics: what came back and how it broke.
                        logger.warning(
                            "guided provider returned unparseable output "
                            "(len=%d head=%r tail=%r)",
                            len(text), text[:200], text[-200:],
                        )
            if isinstance(output, Mapping):
                result = dict(output)
                if "question" in result and result["question"] is not None:
                    # Server-side one-question-per-turn enforcement (REQ-GN-3):
                    # plain-string AND structured questions are normalized here
                    # so at most one pending question ever surfaces in a turn.
                    normalized_question = _normalize_question(result["question"])
                    if normalized_question is not None:
                        result["question"] = normalized_question
                if "protocol_version" not in result and result.get("version") == PROTOCOL_VERSION:
                    result["protocol_version"] = result["version"]
                elif (
                    "protocol_version" not in result
                    and "version" not in result
                    and result.get("request_id") == request.request_id
                    and result.get("session_id") == request.session_id
                    and (
                        (
                            result.get("outcome") == "question"
                            and isinstance(result.get("question"), str)
                            and bool(result["question"].strip())
                        )
                        or (
                            result.get("outcome") == "delta"
                            and isinstance(result.get("delta"), Mapping)
                        )
                    )
                ):
                    result["protocol_version"] = PROTOCOL_VERSION
                result.setdefault("provider_run_id", run_id)
                result.setdefault("provenance", [f"hermes:run:{run_id}"])
                return result
            return output
        finally:
            if cancellation.cancelled:
                await self._runs.cancel(run_id)
