"""Focused PR1 tests for guided contracts, state authority, and provider safety."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys

import pytest

_WIKI = Path(__file__).resolve().parents[1]
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

from guided_character_protocol import (  # noqa: E402
    Capabilities,
    CancellationToken,
    DEFAULT_DEADLINE_MS,
    ErrorCode,
    GuidedRequest,
    GuidedResponse,
    GuidedSessionStore,
    Outcome,
    PROTOCOL_VERSION,
    continue_session,
    MessageType,
    invoke_bounded,
    MAX_DEADLINE_MS,
)


def request(revision: int = 0, auth: str = "author-1") -> GuidedRequest:
    return GuidedRequest(PROTOCOL_VERSION, "req-1", "session-1", "nec", revision, auth, "I need a character")


def fields_request(revision: int, field_key: str, progress: dict, text: str = "answer") -> GuidedRequest:
    return GuidedRequest(
        PROTOCOL_VERSION, "req-1", "session-1", "nec", revision, "author-1", text,
        guided_path="fields", field_key=field_key, field_progress=progress,
    )


def capabilities() -> Capabilities:
    return Capabilities(PROTOCOL_VERSION, True, True, True, MAX_DEADLINE_MS)


async def provider_response(req: GuidedRequest, _token: CancellationToken) -> dict:
    return {"protocol_version": PROTOCOL_VERSION, "request_id": req.request_id,
            "session_id": req.session_id, "outcome": "question", "question": "What drives them?"}


def test_capabilities_require_exact_guided_contract() -> None:
    assert Capabilities.from_payload({"protocol_version": "other"}) is None
    assert capabilities().admitted()
    assert not Capabilities(PROTOCOL_VERSION, True, False, True, 8_000).admitted()


def test_default_deadline_uses_allowed_maximum_without_widening_validation() -> None:
    assert request().deadline_ms == MAX_DEADLINE_MS == DEFAULT_DEADLINE_MS == 90_000
    invalid = GuidedRequest(**{**request().__dict__, "deadline_ms": MAX_DEADLINE_MS + 1})
    error = invalid.validate()
    assert error and error.code is ErrorCode.INVALID_INPUT


def test_stale_or_wrong_authorization_does_not_mutate_state() -> None:
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1")
        stale, stale_state = await continue_session(store, provider_response, request(1), capabilities())
        unauthorized, unauthorized_state = await continue_session(
            store, provider_response, request(auth="other"), capabilities())
        assert stale.error and stale.error.code is ErrorCode.REVISION_CONFLICT
        assert unauthorized.error and unauthorized.error.code is ErrorCode.UNAUTHORIZED
        assert stale_state is unauthorized_state is None
        assert store.recover("session-1", "author-1").revision == 0  # type: ignore[union-attr]

    asyncio.run(scenario())


def test_valid_response_commits_as_proposal_and_recovers_after_reload() -> None:
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1")
        response, state = await continue_session(store, provider_response, request(), capabilities())
        assert response.outcome is Outcome.QUESTION
        assert state and state.revision == 1
        recovered = store.recover("session-1", "author-1")
        assert recovered and recovered.pending_question == "What drives them?"
        assert recovered.messages[0].message_type is MessageType.AUTHOR_INPUT
        assert recovered.messages[0].content["text"] == "I need a character"
        assert recovered.messages[1].message_type.value == "assistant_response"

    asyncio.run(scenario())


def test_commit_records_each_author_turn_in_the_transcript() -> None:
    """Every author turn must reach the transcript, not only the first one."""
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1")
        _, first = await continue_session(store, provider_response, request(), capabilities())
        assert first is not None
        second_request = GuidedRequest(
            PROTOCOL_VERSION, "req-2", "session-1", "nec", 1, "author-1",
            "His name is Ganic",
        )
        _, second = await continue_session(
            store, provider_response, second_request, capabilities())
        assert second is not None
        author_texts = [
            message.content.get("text")
            for message in second.messages
            if message.message_type is MessageType.AUTHOR_INPUT
        ]
        assert author_texts == ["I need a character", "His name is Ganic"]

    asyncio.run(scenario())


def test_relation_goal_is_persisted_in_state_and_survives_commit() -> None:
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1", relation_goal="New character: brother of Rhyz")
        recovered = store.recover("session-1", "author-1")
        assert recovered and recovered.relation_goal == "New character: brother of Rhyz"
        goal_request = GuidedRequest(**{
            **request().__dict__, "relation_goal": "New character: brother of Rhyz",
        })
        response, state = await continue_session(store, provider_response, goal_request, capabilities())
        assert response.outcome is Outcome.QUESTION
        assert state and state.relation_goal == "New character: brother of Rhyz"
        assert store.recover("session-1", "author-1").relation_goal == "New character: brother of Rhyz"  # type: ignore[union-attr]

    asyncio.run(scenario())


def test_relation_goal_budget_is_enforced_at_creation() -> None:
    store = GuidedSessionStore()
    with pytest.raises(ValueError):
        store.create("session-1", "nec", "author-1", relation_goal="x" * 4_001)


def test_confirmation_is_server_owned_and_does_not_create_candidate() -> None:
    store = GuidedSessionStore()
    store.create("session-1", "nec", "author-1")
    state = store.begin_confirmation("session-1", "author-1", "Create Rhyz's wife", "Start? (yes/no)")
    assert state and state.phase == "confirmation" and state.revision == 1
    assert state.candidate.proposals == {}
    assert state.messages[0].message_type is MessageType.AUTHOR_INPUT


def delta_provider(payload: dict) -> Callable[..., Awaitable[object]]:
    async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
        return {"protocol_version": PROTOCOL_VERSION, "request_id": req.request_id,
                "session_id": req.session_id, "outcome": "delta", "delta": dict(payload)}
    return provider


def test_incomplete_delta_is_kept_as_observations_and_keeps_its_synthesis() -> None:
    """A demoted delta must not be thrown away, and must not become public.

    The gate still asks one focused question, but the author's data survives as
    an internal observation and the provider's synthesis stays on the message.
    """
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1")

        async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
            return {"protocol_version": PROTOCOL_VERSION, "request_id": req.request_id,
                    "session_id": req.session_id, "outcome": "delta",
                    "delta": {"relation": "brother of Rhyz", "scene": "a storm at sea"},
                    "synthesis": "Queda que es hermano de Rhyz."}

        response, state = await continue_session(store, provider, request(), capabilities())
        assert response.outcome is Outcome.QUESTION
        assert response.synthesis == "Queda que es hermano de Rhyz."
        assert state and state.pending_question == response.question
        assert state.candidate.proposals == {}
        assert state.candidate.accepted_canon == {}
        assert state.candidate.observations["relation"] == "brother of Rhyz"
        assert state.candidate.observations["scene"] == "a storm at sea"

    asyncio.run(scenario())


def test_a_demoted_delta_stops_the_gate_from_reasking_the_same_fact() -> None:
    """Round trip: the name collected in turn one is never asked again."""
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1")
        _, first = await continue_session(store, delta_provider({"nombre": "Ganic"}), request(), capabilities())
        assert first and first.candidate.observations["nombre"] == "Ganic"
        assert "deseo" in (first.pending_question or "").casefold()

        response, second = await continue_session(
            store, delta_provider({"oficio": "repara Dvins"}), request(1), capabilities(),
        )
        assert response.outcome is Outcome.QUESTION
        assert response.question and "llama" not in response.question.casefold()
        assert second and second.candidate.observations["oficio"] == "repara Dvins"

    asyncio.run(scenario())


def test_full_mode_incomplete_delta_is_converted_to_one_focused_question() -> None:
    """Vague backstory data must keep asking one focused question, never a proposal."""
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1")
        provider = delta_provider({"relation": "brother of Rhyz", "age": "~30", "scene": "a storm at sea"})
        response, state = await continue_session(store, provider, request(), capabilities())
        assert response.outcome is Outcome.QUESTION
        assert response.question and response.question.count("?") == 1
        assert state and state.pending_question == response.question
        assert state.candidate.proposals == {}
        assert state.candidate.accepted_canon == {}

    asyncio.run(scenario())


def test_full_mode_delta_with_identity_and_desire_commits_as_proposal() -> None:
    """A complete candidate still reaches the proposal through the same gate."""
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1")
        provider = delta_provider({"name": "Pert", "desire": "freedom"})
        response, state = await continue_session(store, provider, request(), capabilities())
        assert response.outcome is Outcome.DELTA
        assert state and "name" in state.candidate.proposals
        assert "desire" in state.candidate.proposals

    asyncio.run(scenario())


def test_fast_mode_incomplete_delta_proceeds_with_assumptions() -> None:
    """Fast mode proceeds with marked assumptions and is not gated."""
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1", mode="fast", depth="fundamental")
        provider = delta_provider({"desire": "freedom"})
        fast_request = GuidedRequest(**{**request().__dict__, "guided_mode": "fast", "question_depth": "fundamental"})
        response, state = await continue_session(store, provider, fast_request, capabilities())
        assert response.outcome is Outcome.DELTA
        assert state and "desire" in state.candidate.proposals

    asyncio.run(scenario())


@pytest.mark.parametrize("bad", [None, {}, {"outcome": "question"},
                                  {"protocol_version": PROTOCOL_VERSION, "outcome": "delta"}])
def test_malformed_provider_output_fails_closed(bad: object) -> None:
    async def provider(_request: GuidedRequest, _token: CancellationToken) -> object:
        return bad

    result = asyncio.run(invoke_bounded(provider, request(), capabilities()))
    assert result.outcome is Outcome.ERROR
    assert result.error and result.error.code is ErrorCode.MALFORMED_OUTPUT


def test_timeout_and_cancellation_are_typed_and_never_committed() -> None:
    async def slow(_request: GuidedRequest, _token: CancellationToken) -> object:
        await asyncio.sleep(0.05)
        return {}

    async def scenario() -> None:
        short = request()
        short = GuidedRequest(**{**short.__dict__, "deadline_ms": 1})
        timed_out = await invoke_bounded(slow, short, capabilities())
        assert timed_out.error and timed_out.error.code is ErrorCode.TIMEOUT

        token = CancellationToken()
        token.cancel()
        cancelled = await invoke_bounded(slow, request(), capabilities(), token)
        # Cancellation is checked at the provider boundary, so a provider that
        # ignores the token still cannot commit its malformed/partial output.
        assert cancelled.error is not None or cancelled.outcome is Outcome.ERROR

    asyncio.run(scenario())


def test_continue_session_forwards_convergence_specimen_hint_additively() -> None:
    """R13 (④b): ``continue_session`` threads the additive convergence-specimen
    hint to ``invoke_bounded`` beside the compiled contract; the None defaults
    keep the legacy behavior byte-identical."""
    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create("session-1", "nec", "author-1")
        received: dict[str, str | None] = {}

        class CapturingProvider:
            async def invoke(self, req: GuidedRequest, _token: CancellationToken, *,
                             compiled_contract_markdown: str | None = None,
                             convergence_specimen_markdown: str | None = None) -> object:
                received["contract"] = compiled_contract_markdown
                received["specimen"] = convergence_specimen_markdown
                return await provider_response(req, _token)

        response, state = await continue_session(
            store, CapturingProvider(), request(), capabilities(),
            compiled_contract_markdown="contract-md",
            convergence_specimen_markdown="specimen-md",
        )
        assert response.outcome is Outcome.QUESTION
        assert state is not None and state.revision == 1
        assert received == {"contract": "contract-md", "specimen": "specimen-md"}

        received.clear()
        await continue_session(store, CapturingProvider(), request(1), capabilities())
        assert received == {"contract": None, "specimen": None}

    asyncio.run(scenario())


def test_system_profile_gates_a_delta_on_origin_and_limit() -> None:
    """S1/S4: the completion gate follows the session's pinned profile."""
    from guided_character_protocol import MethodologySnapshot, session_flow_profile
    from guided_flow import GuidedFlowDeclaration, resolve_profile

    profile = resolve_profile(GuidedFlowDeclaration.from_mapping({
        "flow_id": "guided-system",
        "entity_type": "sistema",
        "ui_copy_key": "system",
        "index": True,
        "intent": {"terms": ["sistema"], "verbs": ["crear"]},
    }))
    assert profile is not None

    async def delta_provider(req: GuidedRequest, _token: CancellationToken) -> dict:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "request_id": req.request_id,
            "session_id": req.session_id,
            "outcome": "delta",
            "delta": {
                "name": "Magia", "origen": "los dioses",
                "exigencia": "una ofrenda",
            },
        }

    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create(
            "session-1", "nec", "author-1",
            methodology_snapshot=MethodologySnapshot(
                skill_id="narrative-system-creation",
                skill_version="1.1",
                compiled_contract_digest="digest",
                flow_type="guided-system",
                profile=profile.as_dict(),
            ),
        )
        response, state = await continue_session(
            store, delta_provider, request(), capabilities(),
        )
        assert response.outcome is Outcome.QUESTION
        assert response.question and response.question.startswith("¿Qué no puede hacer")
        assert state is not None
        assert session_flow_profile(state) == profile

    asyncio.run(scenario())


def test_character_profile_asks_desire_after_a_name_delta() -> None:
    """S5 regression through the engine: a name delta moves to the desire."""
    from guided_character_protocol import MethodologySnapshot
    from guided_flow import builtin_profile

    profile = builtin_profile("guided-character")
    assert profile is not None

    async def name_provider(req: GuidedRequest, _token: CancellationToken) -> dict:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "request_id": req.request_id,
            "session_id": req.session_id,
            "outcome": "delta",
            "delta": {"name": "Aria"},
        }

    async def scenario() -> None:
        store = GuidedSessionStore()
        store.create(
            "session-1", "nec", "author-1",
            methodology_snapshot=MethodologySnapshot(
                skill_id="guided-character-v1",
                skill_version="builtin",
                compiled_contract_digest=None,
                flow_type="guided-character",
                profile=profile.as_dict(),
            ),
        )
        response, _state = await continue_session(
            store, name_provider, request(), capabilities(),
        )
        assert response.outcome is Outcome.QUESTION
        assert response.question == "¿Cuál es el deseo que define a este personaje?"

    asyncio.run(scenario())


def _fields_store() -> GuidedSessionStore:
    store = GuidedSessionStore()
    store.create("session-1", "nec", "author-1", path="fields")
    return store


def _field_cursor(store: GuidedSessionStore) -> tuple[object, dict]:
    from guided_character_body import current_field

    state = store.recover("session-1", "author-1")
    assert state is not None
    return current_field(state.candidate, state.skipped_fields, state.settled_fields)


def test_fields_delta_settles_the_current_field_and_asks_the_next_one() -> None:
    """S4: answer Nombre with a delta -> the same turn asks Apodo, never Nombre."""

    async def scenario() -> None:
        store = _fields_store()
        field, progress = _field_cursor(store)
        assert field is not None and field.key == "nombre"

        async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
            return {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": req.request_id,
                "session_id": req.session_id,
                "outcome": "delta",
                "synthesis": "Queda Hesia Viltri.",
                "delta": {"nombre": "Hesia Viltri"},
            }

        response, state = await continue_session(
            store, provider, fields_request(0, "nombre", progress), capabilities(),
        )
        assert response.outcome is Outcome.QUESTION
        assert state and state.settled_fields == ["nombre"]
        assert state.turn_decision is not None
        served = state.turn_decision.field_progress
        assert served is not None and served["key"] == "apodo"
        from guided_character_body import field_for
        assert response.question == field_for("1º", "apodo").question

        field, progress = _field_cursor(store)
        assert field is not None and field.key == "apodo"

        async def second(req: GuidedRequest, _token: CancellationToken) -> dict:
            return {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": req.request_id,
                "session_id": req.session_id,
                "outcome": "delta",
                "delta": {"apodo": "Viltri"},
            }

        response, state = await continue_session(
            store, second, fields_request(1, "apodo", progress), capabilities(),
        )
        assert response.outcome is Outcome.QUESTION
        assert state and state.settled_fields == ["nombre", "apodo"]
        from guided_character_body import field_for
        assert response.question == field_for("1º", "edad").question

    asyncio.run(scenario())


def test_fields_delta_that_does_not_settle_the_current_field_keeps_asking_it() -> None:
    """S3: an extraction about another field is context, not this field's answer."""

    async def scenario() -> None:
        store = _fields_store()
        _field, progress = _field_cursor(store)

        async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
            return {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": req.request_id,
                "session_id": req.session_id,
                "outcome": "delta",
                "delta": {"deseo": "entender a Ganic"},
            }

        response, state = await continue_session(
            store, provider, fields_request(0, "nombre", progress), capabilities(),
        )
        assert response.outcome is Outcome.QUESTION
        from guided_character_body import field_for
        assert response.question == field_for("1º", "nombre").question
        assert state and state.settled_fields == []
        assert state.candidate.observations["deseo"] == "entender a Ganic"

    asyncio.run(scenario())


def test_fields_plan_never_turns_an_in_plan_delta_into_a_proposal() -> None:
    """S5: name+desire present is not the finish line while the plan has fields."""

    async def scenario() -> None:
        store = _fields_store()

        def delta_provider(payload: dict, observations: dict | None = None):
            async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
                return {
                    "protocol_version": PROTOCOL_VERSION,
                    "request_id": req.request_id,
                    "session_id": req.session_id,
                    "outcome": "delta",
                    "delta": dict(payload),
                    "observations": dict(observations or {}),
                }
            return provider

        _field, progress = _field_cursor(store)
        _response, state = await continue_session(
            store, delta_provider({"nombre": "Hesia"}, {"deseo": "entender a Ganic"}),
            fields_request(0, "nombre", progress), capabilities(),
        )
        assert state is not None

        field, progress = _field_cursor(store)
        assert field is not None and field.key == "apodo"
        _response, state = await continue_session(
            store, delta_provider({"apodo": "Viltri"}), fields_request(1, "apodo", progress),
            capabilities(),
        )
        assert state is not None

        field, progress = _field_cursor(store)
        assert field is not None and field.key == "edad"
        response, state = await continue_session(
            store, delta_provider({"edad": "24"}), fields_request(2, "edad", progress),
            capabilities(),
        )
        assert response.outcome is Outcome.QUESTION
        from guided_character_body import field_for
        assert response.question == field_for("1º", "raza").question
        assert state and state.candidate.proposals == {}

    asyncio.run(scenario())


def test_fields_proposal_arrives_only_when_the_plan_is_complete() -> None:
    """S5: the last settled field may commit the proposal; earlier ones never do."""
    from guided_character_body import questionnaire_fields

    async def scenario() -> None:
        store = _fields_store()
        plan = questionnaire_fields("1º")
        for index, field in enumerate(plan):
            _current, progress = _field_cursor(store)
            assert progress["key"] == field.key

            def provider(payload_key: str = field.key, seed_desire: bool = index == 0):
                async def invoke(req: GuidedRequest, _token: CancellationToken) -> dict:
                    return {
                        "protocol_version": PROTOCOL_VERSION,
                        "request_id": req.request_id,
                        "session_id": req.session_id,
                        "outcome": "delta",
                        "delta": {payload_key: f"valor {payload_key}"},
                        "observations": {"deseo": "libertad"} if seed_desire else {},
                    }
                return invoke

            response, state = await continue_session(
                store, provider(), fields_request(index, field.key, progress, f"answer {index}"),
                capabilities(),
            )
            assert state is not None
            assert state.settled_fields[-1] == field.key
            if index < len(plan) - 1:
                assert response.outcome is Outcome.QUESTION
                assert state.candidate.proposals == {}

        assert response.outcome is Outcome.DELTA
        assert state.candidate.proposals

    asyncio.run(scenario())


def test_completed_plan_missing_minimum_asks_it_even_on_a_question_turn() -> None:
    """S5: skipping the last field must still ask a missing platform minimum."""

    async def scenario() -> None:
        from guided_character_body import current_field, questionnaire_fields

        store = _fields_store()
        plan = questionnaire_fields("1º")
        for field in plan:
            if field.key in {"deseo", plan[-1].key}:
                continue
            state = store.recover("session-1", "author-1")
            assert state is not None
            request = GuidedRequest(
                PROTOCOL_VERSION, "seed", "session-1", "nec", state.revision,
                "author-1", "valor", guided_path="fields", field_key=field.key,
            )
            response = GuidedResponse(
                PROTOCOL_VERSION, "seed", "session-1", state.revision, Outcome.QUESTION,
                question="siguiente",
                observations={"nombre": "Hesia"} if field.key == "nombre" else None,
            )
            assert store.commit(request, response, settle=field.key) is not None
        assert store.skip_field("session-1", "author-1", "deseo") is not None
        assert store.skip_field("session-1", "author-1", plan[-1].key) is not None

        state = store.recover("session-1", "author-1")
        assert state is not None
        current, progress = current_field(
            state.candidate, state.skipped_fields, state.settled_fields,
        )
        assert current is None and progress["complete"] is True

        async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
            return {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": req.request_id,
                "session_id": req.session_id,
                "outcome": "question",
                "question": "¿Revisamos la ficha?",
            }

        response, _state = await continue_session(
            store, provider,
            GuidedRequest(
                PROTOCOL_VERSION, "req-1", "session-1", "nec", state.revision,
                "author-1", "saltar", guided_path="fields", field_key="",
                field_progress=progress,
            ),
            capabilities(),
        )
        assert response.outcome is Outcome.QUESTION
        assert "deseo" in (response.question or "").casefold()

    asyncio.run(scenario())


def test_a_placeholder_delta_does_not_settle_the_field() -> None:
    """S3: an empty or 'undefined' delta is not an answer; the field stays."""

    async def scenario() -> None:
        for placeholder in ("", "aún sin definir", None):
            store = _fields_store()
            _field, progress = _field_cursor(store)

            async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
                return {
                    "protocol_version": PROTOCOL_VERSION,
                    "request_id": req.request_id,
                    "session_id": req.session_id,
                    "outcome": "delta",
                    "delta": {"nombre": placeholder},
                }

            response, state = await continue_session(
                store, provider, fields_request(0, "nombre", progress), capabilities(),
            )
            assert response.outcome is Outcome.QUESTION
            from guided_character_body import field_for
            assert response.question == field_for("1º", "nombre").question
            assert state and state.settled_fields == []

    asyncio.run(scenario())


def _settle_through(store: GuidedSessionStore, target_key: str) -> list[str]:
    """Settle every questionnaire field up to and including ``target_key``."""
    from guided_character_body import questionnaire_fields

    settled: list[str] = []
    for field in questionnaire_fields("1º"):
        state = store.recover("session-1", "author-1")
        assert state is not None
        seed_request = fields_request(
            state.revision, field.key, {"key": field.key, "nivel": "1º"},
        )
        seed_response = GuidedResponse(
            PROTOCOL_VERSION, seed_request.request_id, seed_request.session_id,
            seed_request.base_revision, Outcome.QUESTION, question="next",
        )
        assert store.commit(seed_request, seed_response, settle=field.key) is not None
        settled.append(field.key)
        if field.key == target_key:
            break
    return settled


def test_a_correction_rides_a_non_settling_delta_and_keeps_the_cursor() -> None:
    """S1/S2/S3: fixing a settled field does not move the questionnaire cursor."""

    async def scenario() -> None:
        from guided_character_body import current_field

        store = _fields_store()
        settled = _settle_through(store, "fortalezas")
        state = store.recover("session-1", "author-1")
        assert state is not None
        field, progress = current_field(
            state.candidate, state.skipped_fields, state.settled_fields,
        )
        assert field is not None and field.key == "debilidades"

        async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
            return {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": req.request_id,
                "session_id": req.session_id,
                "outcome": "delta",
                "delta": {"fortalezas": "una voluntad de hierro"},
            }

        response, state = await continue_session(
            store, provider,
            fields_request(state.revision, "debilidades", progress),
            capabilities(),
        )
        assert state is not None
        # The correction is a proposal with its own provenance...
        assert state.candidate.proposals["fortalezas"]["value"] == "una voluntad de hierro"
        assert state.candidate.proposals["fortalezas"]["provenance"] == ["guided:correction"]
        # ...never an observation and never canon.
        assert "fortalezas" not in state.candidate.observations
        assert "fortalezas" not in state.candidate.accepted_canon
        # The cursor did not move.
        assert state.settled_fields == settled
        from guided_character_body import field_for
        assert response.question == field_for("1º", "debilidades").question
        assert state.turn_decision is not None
        assert state.turn_decision.corrected_fields == (
            {"key": "fortalezas", "label": "Fortalezas"},
        )

    asyncio.run(scenario())


def test_a_mention_of_a_not_yet_asked_field_is_not_a_correction() -> None:
    """S3: a mention keeps observation semantics; it is never a correction."""

    async def scenario() -> None:
        store = _fields_store()
        _field, progress = _field_cursor(store)

        async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
            return {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": req.request_id,
                "session_id": req.session_id,
                "outcome": "delta",
                "delta": {"deseo": "entender a Ganic"},
            }

        response, state = await continue_session(
            store, provider, fields_request(0, "nombre", progress), capabilities(),
        )
        assert state is not None
        assert state.candidate.observations["deseo"] == "entender a Ganic"
        assert "deseo" not in state.candidate.proposals
        assert state.settled_fields == []
        from guided_character_body import field_for
        assert response.question == field_for("1º", "nombre").question
        assert state.turn_decision is not None
        assert state.turn_decision.corrected_fields == ()

    asyncio.run(scenario())


def test_a_delta_that_settles_the_current_field_still_settles_and_advances() -> None:
    """S8: the ordinary questionnaire path is untouched by correction handling."""

    async def scenario() -> None:
        store = _fields_store()
        _field, progress = _field_cursor(store)

        async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
            return {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": req.request_id,
                "session_id": req.session_id,
                "outcome": "delta",
                "delta": {"nombre": "Hesia Viltri"},
            }

        response, state = await continue_session(
            store, provider, fields_request(0, "nombre", progress), capabilities(),
        )
        assert state is not None
        assert state.settled_fields == ["nombre"]
        from guided_character_body import field_for
        assert response.question == field_for("1º", "apodo").question
        assert state.turn_decision is not None
        assert state.turn_decision.corrected_fields == ()
        assert "nombre" not in state.candidate.proposals

    asyncio.run(scenario())


def test_the_drift_fallback_keeps_the_provider_delta() -> None:
    """S8: a field-drift question must not drop the author's extracted data."""

    async def scenario() -> None:
        store = _fields_store()
        _field, progress = _field_cursor(store)

        async def provider(req: GuidedRequest, _token: CancellationToken) -> dict:
            return {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": req.request_id,
                "session_id": req.session_id,
                "outcome": "question",
                "question": "¿Y su deseo?",
                "field_key": "apodo",
                "delta": {"deseo": "entender a Ganic"},
            }

        response, state = await continue_session(
            store, provider, fields_request(0, "nombre", progress), capabilities(),
        )
        assert response.field_key == "nombre"
        from guided_character_body import field_for
        assert response.question == field_for("1º", "nombre").question
        assert response.delta == {"deseo": "entender a Ganic"}
        assert state is not None and state.settled_fields == []

    asyncio.run(scenario())


def test_turn_decision_without_corrections_keeps_the_legacy_shape() -> None:
    """S4: a normal decision serializes without ``corrected_fields``."""

    from guided_character_protocol import TurnDecision

    decision = TurnDecision(
        kind="field", question="Debilidades.", field_key="debilidades",
        field_label="Debilidades",
    )
    assert "corrected_fields" not in decision.as_dict()
    legacy = TurnDecision.from_mapping(decision.as_dict())
    assert legacy is not None and legacy.corrected_fields == ()

    tampered = TurnDecision.from_mapping({
        **decision.as_dict(),
        "corrected_fields": [{"key": "", "label": "Fortalezas"}],
    })
    assert tampered is not None and tampered.corrected_fields == ()

    corrected = TurnDecision(
        kind="field", question="Debilidades.", field_key="debilidades",
        field_label="Debilidades",
        corrected_fields=({"key": "fortalezas", "label": "Fortalezas"},),
    )
    assert corrected.as_dict()["corrected_fields"] == [
        {"key": "fortalezas", "label": "Fortalezas"},
    ]
    parsed = TurnDecision.from_mapping(corrected.as_dict())
    assert parsed is not None
    assert parsed.corrected_fields == ({"key": "fortalezas", "label": "Fortalezas"},)


# ---------------------------------------------------------------------------
# Guided session fork (S4/S6): a fresh conversation that copies the draft
# ---------------------------------------------------------------------------


def _fork_fields_source(store: GuidedSessionStore) -> object:
    """A fields-path source with settled/skipped fields and copied metadata."""
    store.create(
        "source-1", "nec", "author-1",
        reference_context="Hesia vive en el puerto.", reference_name="Hesia",
        relation_goal="hermana", mode="fast", depth="fundamental", path="fields",
    )
    for key in ("nombre", "apodo"):
        state = store.recover("source-1", "author-1")
        assert state is not None
        store.commit(
            GuidedRequest(
                PROTOCOL_VERSION, "seed", "source-1", "nec", state.revision,
                "author-1", "valor", guided_path="fields", field_key=key,
            ),
            GuidedResponse(
                PROTOCOL_VERSION, "seed", "source-1", state.revision, Outcome.DELTA,
                delta={key: f"{key}-value"}, provenance=("test",),
            ),
            settle=key,
        )
    store.skip_field("source-1", "author-1", "edad")
    source = store.recover("source-1", "author-1")
    assert source is not None
    return source


def _fork_cursor(source):
    from guided_character_body import current_field
    from guided_character_protocol import TurnDecision, field_question_text

    field, progress = current_field(
        source.candidate, source.skipped_fields, source.settled_fields,
    )
    assert field is not None
    question = field_question_text(progress)
    decision = TurnDecision(
        kind="field", question=question, field_key=field.key,
        field_label=field.label, field_progress=dict(progress),
        source="server", revision=0,
    )
    return field, progress, question, decision


def test_fork_copies_the_draft_and_starts_a_fresh_transcript() -> None:
    """S4: the fork copies the draft, starts at revision 0, and leaves the source."""
    from guided_character_protocol import MethodologySnapshot

    store = GuidedSessionStore()
    source = _fork_fields_source(store)
    field, progress, question, decision = _fork_cursor(source)
    snapshot = MethodologySnapshot(
        skill_id="narrative-character-creation",
        skill_version="1.0",
        compiled_contract_digest="digest-1.0",
        flow_type="guided-character",
    )

    forked = store.fork(
        "source-1", "author-1", "fork-1",
        methodology_snapshot=snapshot, pending_question=question, decision=decision,
    )
    assert forked is not None
    assert forked.session_id == "fork-1"
    assert forked.phase == "conversation"
    assert forked.revision == 0
    assert forked.messages == []
    assert forked.candidate == source.candidate
    assert forked.settled_fields == source.settled_fields
    assert forked.skipped_fields == source.skipped_fields
    assert forked.path == "fields"
    assert forked.mode == "fast"
    assert forked.depth == "fundamental"
    assert forked.reference_context == source.reference_context
    assert forked.reference_name == "Hesia"
    assert forked.relation_goal == "hermana"
    assert forked.pending_question == question
    assert question == field.question
    assert "?" in question
    assert forked.turn_decision == decision
    assert forked.turn_decision is not None
    assert forked.turn_decision.kind == "field"
    assert forked.turn_decision.revision == 0
    assert forked.turn_decision.field_progress == progress
    assert forked.methodology_snapshot == snapshot
    assert forked.fork_root_id == "source-1"
    assert forked.fork_number == 1
    # The source is byte-identical.
    assert store.recover("source-1", "author-1") == source


def test_second_fork_is_numbered_per_root() -> None:
    """S6: numbering is MAX(fork_number)+1 within the root, forks included."""
    store = GuidedSessionStore()
    _fork_fields_source(store)

    first = store.fork("source-1", "author-1", "fork-1")
    second = store.fork("source-1", "author-1", "fork-2")
    assert first is not None and first.fork_number == 1
    assert second is not None and second.fork_number == 2
    assert second.fork_root_id == "source-1"

    # Forking a fork keeps the ORIGINAL root (never a chain of roots).
    third = store.fork("fork-1", "author-1", "fork-3")
    assert third is not None
    assert third.fork_root_id == "source-1"
    assert third.fork_number == 3


def test_fork_of_a_complete_plan_carries_the_complete_decision() -> None:
    """S4: a completed plan forks with the 'plan complete' server decision."""
    from guided_character_body import current_field, questionnaire_fields
    from guided_character_protocol import TurnDecision

    store = GuidedSessionStore()
    store.create("done-1", "nec", "author-1", path="fields")
    for field in questionnaire_fields("1º"):
        state = store.recover("done-1", "author-1")
        assert state is not None
        store.commit(
            GuidedRequest(
                PROTOCOL_VERSION, "seed", "done-1", "nec", state.revision,
                "author-1", "valor", guided_path="fields", field_key=field.key,
            ),
            GuidedResponse(
                PROTOCOL_VERSION, "seed", "done-1", state.revision,
                Outcome.QUESTION, question="next",
            ),
            settle=field.key,
        )
    source = store.recover("done-1", "author-1")
    assert source is not None
    field, progress = current_field(
        source.candidate, source.skipped_fields, source.settled_fields,
    )
    assert field is None
    assert progress["complete"] is True
    question = "El plan de la ficha está completo. Revisá la propuesta cuando quieras."
    decision = TurnDecision(
        kind="complete", question=question, field_progress=dict(progress),
        source="server", revision=0,
    )

    forked = store.fork(
        "done-1", "author-1", "fork-done",
        pending_question=question, decision=decision,
    )
    assert forked is not None
    assert forked.pending_question == question
    assert forked.turn_decision is not None
    assert forked.turn_decision.kind == "complete"
    assert forked.revision == 0


def test_a_provider_crash_is_logged_with_its_cause(caplog) -> None:
    """Live incident 2026-11-22: a gateway 401 surfaced only as opaque "internal"."""
    import logging as _logging

    async def boom(_request, _token):
        raise RuntimeError("gateway rejected the api key (401)")

    store = _fields_store()
    field, progress = _field_cursor(store)
    assert field is not None
    with caplog.at_level(_logging.WARNING):
        response, _state = asyncio.run(
            continue_session(store, boom, fields_request(0, field.key, progress), capabilities()),
        )
    assert response.outcome is Outcome.ERROR
    assert "401" in caplog.text
    assert "RuntimeError" in caplog.text
