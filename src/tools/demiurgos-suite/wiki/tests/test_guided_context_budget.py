"""The guided turn's own context must fit the budget its request validates.

Live regression (2026-11-08): a Vibrantes session with 61 observations produced
a 4 000-char ``known_state``; the plan-progress line was prefixed AFTER that
budget was applied, so the composed field reached 4 090 chars and
``GuidedRequest.validate()`` rejected every turn with ``invalid_input`` (422)
while the chat showed only the generic blocked copy.
"""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

_WIKI = Path(__file__).resolve().parents[1]
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

import api_server  # noqa: E402
from guided_character_protocol import (  # noqa: E402
    PROTOCOL_VERSION,
    CandidateState,
    GuidedRequest,
    MessageType,
    MethodologySnapshot,
    SessionState,
    TypedMessage,
)


def _crowded_state(entries: int = 40, size: int = 200) -> SessionState:
    state = SessionState("session-1", "nec", "conversation", 3, "author-1")
    state.candidate = CandidateState(
        observations={f"dato_{index}": "x" * size for index in range(entries)},
    )
    return state


def test_guided_turn_known_state_stays_inside_the_context_budget() -> None:
    state = _crowded_state()
    value = api_server._guided_turn_known_state(state, api_server.GUIDED_CONTEXT_BUDGET)
    assert value
    assert len(value) <= api_server.GUIDED_CONTEXT_BUDGET
    # The plan line is the part the provider must not lose; the fact list trims.
    assert value.startswith(api_server._guided_plan_state(state))


def test_the_composed_known_state_keeps_the_request_valid() -> None:
    """The exact 422: a known_state over the budget made every turn invalid."""
    state = _crowded_state()
    known_state = api_server._guided_turn_known_state(state, api_server.GUIDED_CONTEXT_BUDGET)
    request = GuidedRequest(
        PROTOCOL_VERSION, "req-1", "session-1", "nec", 3, "author-1",
        "el deseo lo dejaremos para luego", known_state=known_state,
    )
    assert request.validate() is None
    # The raw content really overflows: the composition is what clamps it.
    raw = (
        f"{api_server._guided_plan_state(state)}\n"
        f"{api_server._guided_known_state(state.candidate, budget=10**6)}"
    )
    assert len(raw) > api_server.GUIDED_CONTEXT_BUDGET


def test_guided_request_validation_names_the_oversized_field() -> None:
    request = GuidedRequest(
        PROTOCOL_VERSION, "req-1", "session-1", "nec", 3, "author-1", "hola",
        known_state="x" * (4_000 + 1), world_context="y" * (4_000 + 1),
    )
    error = request.validate()
    assert error is not None
    assert "known_state" in error.message and "world_context" in error.message
    assert error.retryable is False


def _adversarial_candidates() -> dict[str, CandidateState]:
    huge = "x" * 1_000_000
    return {
        "empty": CandidateState(),
        "one_megabyte_field": CandidateState(observations={"nombre": huge}),
        "ten_thousand_facts": CandidateState(
            observations={f"dato_{index}": "y" * 120 for index in range(10_000)},
        ),
        "non_ascii": CandidateState(
            observations={"nombre": "Ganic de Chaart 名前 🜚", "deseo": "ñ" * 50_000},
        ),
        "nested_values": CandidateState(
            observations={"nota": {"value": "z" * 90_000, "certainty": "proposed"}},
        ),
    }


@pytest.mark.parametrize("name", sorted(_adversarial_candidates()))
def test_the_composer_can_never_produce_an_invalid_request(name: str) -> None:
    """S3: for ANY candidate, size can not be the cause of a failure."""
    state = SessionState("session-1", "nec", "conversation", 3, "author-1")
    state.candidate = _adversarial_candidates()[name]
    known_state = api_server._guided_turn_known_state(state, api_server.GUIDED_CONTEXT_BUDGET)
    request = api_server._compose_guided_request(
        request_id="req-1",
        session_id="session-1",
        mundo="nec",
        revision=3,
        principal_id="author-1",
        author_input="sigue",
        reference_context="r" * 1_000_000,
        reference_name="  ",
        relation_goal="g" * 1_000_000,
        world_context="w" * 1_000_000,
        known_state=known_state,
    )
    assert request.validate() is None
    for field in ("reference_context", "relation_goal", "world_context", "known_state"):
        assert len(getattr(request, field)) <= api_server.GUIDED_CONTEXT_BUDGET
    assert request.reference_name is None


def test_a_trimmed_fact_list_says_how_many_it_dropped() -> None:
    """S2: truncation is visible and never cuts a fact in half."""
    candidate = CandidateState(
        observations={f"dato_{index}": "v" * 120 for index in range(200)},
    )
    value = api_server._guided_known_state(candidate, budget=1_000)
    assert len(value) <= 1_000
    assert "facts omitted)" in value
    assert value.count("\n") >= 1
    # The last kept line is whole: no marker glued onto a truncated value.
    assert "vvv…" not in value and "… (" in value


def _state_with(candidate: CandidateState) -> SessionState:
    state = SessionState("session-1", "nec", "conversation", 3, "author-1")
    state.candidate = candidate
    return state


def test_identity_is_read_from_the_nested_canon_record() -> None:
    """The name can live under ``identidad``; the target must still be named."""
    state = _state_with(CandidateState(
        accepted_canon={"identidad": {"value": {"nombre": "Ganic", "origen": "Chaart"}}},
    ))
    assert api_server._guided_entity_title(state) == "Ganic"
    assert api_server._guided_entity_slug(state) == "ganic"


def test_identity_cleans_an_observation_note() -> None:
    """``"Ganic (ya declarado…)"`` is a note, not a title."""
    state = _state_with(CandidateState(
        observations={"nombre": "Ganic (ya declarado por el autor; no volver a preguntar)"},
    ))
    assert api_server._guided_entity_title(state) == "Ganic"
    assert api_server._guided_entity_slug(state) == "ganic"


def test_identity_prefers_a_proposed_field_over_internal_notes() -> None:
    state = _state_with(CandidateState(
        proposals={"nombre": {"value": "Ganic de Chaart"}},
        observations={"nombre": "Ganic (nota vieja)"},
    ))
    assert api_server._guided_entity_title(state) == "Ganic de Chaart"
    assert api_server._guided_entity_slug(state) == "ganic-de-chaart"


def test_slug_drops_accents_and_stays_a_valid_filename() -> None:
    state = _state_with(CandidateState(proposals={"nombre": "Ñandú Pérez"}))
    assert api_server._guided_entity_slug(state) == "nandu-perez"
    assert api_server._guided_entity_title(state) == "Ñandú Pérez"


def test_identity_is_none_when_the_session_has_no_name() -> None:
    state = _state_with(CandidateState())
    assert api_server._guided_entity_title(state) is None
    assert api_server._guided_entity_slug(state) is None


def test_public_state_names_where_the_sheet_would_land() -> None:
    """The author must see the destination BEFORE anything is written."""
    state = _state_with(CandidateState(
        accepted_canon={
            "identidad": {"value": {"nombre": "Ganic"}},
            "deseo": {"value": "no ser una carga"},
        },
    ))
    profile = api_server.builtin_profile(api_server.GUIDED_CHARACTER_FLOW)
    assert profile is not None
    state.methodology_snapshot = MethodologySnapshot(
        flow_type="guided-character", profile=profile.as_dict(),
    )
    payload = api_server._guided_public_state(state)
    assert payload["target_preview"] == "personajes/ganic.md"
    # Decision B: an undecided level is exposed as None, never invented as 1º.
    assert "target_level" in payload
    assert payload["target_level"] is None


def test_public_state_does_not_invent_a_level_from_the_option_menu() -> None:
    """The real Ganic session stored the menu as 'nivel' (2026-11-08)."""
    state = _state_with(CandidateState(
        accepted_canon={
            "identidad": {"value": {"nombre": "Ganic"}},
            "deseo": {"value": "aplazado por el autor; pendiente de definir"},
        },
        proposals={"nivel": {
            "value": "pendiente de definir (1º principal, 2º secundario o 3º relleno)",
        }},
        observations={"nivel_narrativo": "sin definir por el autor"},
    ))
    profile = api_server.builtin_profile(api_server.GUIDED_CHARACTER_FLOW)
    state.methodology_snapshot = MethodologySnapshot(
        flow_type="guided-character", profile=profile.as_dict() if profile else None,
    )
    payload = api_server._guided_public_state(state)
    assert payload["target_preview"] == "personajes/ganic.md"
    assert payload["target_level"] is None


def test_public_state_exposes_the_recorded_level() -> None:
    state = _state_with(CandidateState(
        accepted_canon={
            "identidad": {"value": {"nombre": "Ganic"}},
            "deseo": {"value": "no ser una carga"},
        },
        proposals={"nivel": {"value": "2"}},
    ))
    profile = api_server.builtin_profile(api_server.GUIDED_CHARACTER_FLOW)
    state.methodology_snapshot = MethodologySnapshot(
        flow_type="guided-character", profile=profile.as_dict() if profile else None,
    )
    assert api_server._guided_public_state(state)["target_level"] == "2º"


def test_public_state_exposes_the_fields_path_and_progress() -> None:
    state = _state_with(CandidateState(
        accepted_canon={
            "identidad": {"value": {"nombre": "Ganic"}},
            "deseo": {"value": "no ser una carga"},
        },
    ))
    state.path = "fields"
    # S1/S3: a value in the candidate is a mention, not an answer; only an
    # explicit settlement advances the cursor.
    state.settled_fields = ["nombre"]
    profile = api_server.builtin_profile(api_server.GUIDED_CHARACTER_FLOW)
    state.methodology_snapshot = MethodologySnapshot(
        flow_type="guided-character", profile=profile.as_dict() if profile else None,
    )
    payload = api_server._guided_public_state(state)
    assert payload["path"] == "fields"
    progress = payload["field_progress"]
    assert progress["index"] == 2  # nombre is covered; apodo is the cursor
    assert progress["key"] == "apodo"
    assert progress["label"] == "Apodo"
    assert progress["complete"] is False
    assert progress["total"] > 1


def test_field_skip_input_is_narrow_and_explicit() -> None:
    assert api_server._is_field_skip_input("saltar")
    assert api_server._is_field_skip_input("Saltar este campo.")
    assert api_server._is_field_skip_input("siguiente")
    assert api_server._is_field_skip_input("no sé")
    # The English UI control must work too.
    assert api_server._is_field_skip_input("Skip this field")
    assert api_server._is_field_skip_input("skip this field.")
    assert api_server._is_field_skip_input("Skip field")
    # A real answer that merely mentions moving on is not a skip.
    assert not api_server._is_field_skip_input("su aspecto es alto y delgado")
    assert not api_server._is_field_skip_input("")


def test_field_brief_names_the_current_field_and_expectation() -> None:
    brief = api_server._field_brief({
        "index": 2, "total": 30, "label": "Aspecto Físico",
        "hint": "Un rasgo memorable y un defecto.", "examples": ["Alto y encorvado"],
        "complete": False,
    })
    assert "Aspecto Físico (2 of 30)" in brief
    assert "Un rasgo memorable y un defecto." in brief
    assert "Alto y encorvado" in brief
    assert "complete" in api_server._field_brief({"complete": True})


def test_public_state_has_no_target_preview_while_the_candidate_is_incomplete() -> None:
    state = _state_with(CandidateState())
    profile = api_server.builtin_profile(api_server.GUIDED_CHARACTER_FLOW)
    state.methodology_snapshot = MethodologySnapshot(
        flow_type="guided-character", profile=profile.as_dict() if profile else None,
    )
    assert "target_preview" not in api_server._guided_public_state(state)
    assert "target_level" not in api_server._guided_public_state(state)


def test_field_brief_reflects_an_earlier_mention_without_settling_it() -> None:
    """S2: a partial idea from an earlier answer is carried into the brief."""
    progress = {
        "nivel": "1º", "index": 27, "total": 36, "key": "deseo", "label": "Deseo",
        "hint": "Lo que lo mueve.", "examples": [], "optional": False,
        "covered": [], "skipped": [], "complete": False,
    }
    brief = api_server._field_brief(progress, prior="entender a Ganic")
    assert "Deseo" in brief
    assert "Earlier mention from the author (NOT settled" in brief
    assert "entender a Ganic" in brief
    assert "enrich" in brief


def test_guided_field_brief_reads_the_incidental_mention() -> None:
    """S2/S3: the mention comes from the candidate; settlement is not assumed."""
    from guided_character_body import current_field

    state = SessionState("s-mention", "Vibrantes", "conversation", 2, "author")
    state.path = "fields"
    state.candidate = CandidateState(
        observations={"nombre": "Hesia", "apodo": "Dos Llaves"},
    )
    state.settled_fields = ["nombre"]
    _field, progress = current_field(
        state.candidate, state.skipped_fields, state.settled_fields,
    )
    assert progress["key"] == "apodo"

    brief = api_server._guided_field_brief(state, progress)
    assert "Apodo" in brief
    assert "Dos Llaves" in brief
    assert "Earlier mention from the author (NOT settled" in brief


def test_guided_field_brief_has_no_prior_block_without_a_mention() -> None:
    from guided_character_body import current_field

    state = SessionState("s-clean", "Vibrantes", "conversation", 1, "author")
    state.path = "fields"
    _field, progress = current_field(state.candidate, (), ())
    brief = api_server._guided_field_brief(state, progress)
    assert "Earlier mention" not in brief


def test_guided_entity_memory_surfaces_the_full_name_from_an_earlier_session(
    monkeypatch,
) -> None:
    """A surname stored by an earlier session must reach the guided prompt."""

    class Entry:
        kind = "entity"
        statement = "Hesia Viltri pertenece a una familia bastante adinerada."

    class Memory:
        def entity_profile(self, entity: str, *, world: str = "", limit: int = 5):
            assert entity == "Hesia" and world == "Vibrantes"
            return [Entry()]

    monkeypatch.setattr(api_server, "_ASSISTANT_MEMORY", Memory())
    state = SessionState("s-entity", "Vibrantes", "conversation", 1, "author")
    state.messages = [
        TypedMessage(MessageType.AUTHOR_INPUT, {"text": "vamos a crear la ficha de Hesia"}, 0),
    ]

    block = api_server._guided_entity_memory("Vibrantes", state)
    assert "Known about Hesia" in block
    assert "Hesia Viltri" in block
    assert len(block) < 1_000


def test_guided_world_context_injects_the_entity_memory_and_keeps_the_subject(
    monkeypatch,
) -> None:
    class Entry:
        kind = "entity"
        statement = "Hesia Viltri pertenece a una familia bastante adinerada."

    class Memory:
        def entity_profile(self, entity: str, *, world: str = "", limit: int = 5):
            return [Entry()] if entity == "Hesia" else []

    captured: dict[str, str] = {}

    def fake_memory_context(mundo: str, query: str, *, limit: int = 5) -> str:
        captured["query"] = query
        return ""

    monkeypatch.setattr(api_server, "_ASSISTANT_MEMORY", Memory())
    monkeypatch.setattr(api_server, "_world_lore_context", lambda *args, **kwargs: "")
    monkeypatch.setattr(api_server, "_memory_context", fake_memory_context)
    state = SessionState("s-entity", "Vibrantes", "conversation", 3, "author")
    state.messages = [
        TypedMessage(MessageType.AUTHOR_INPUT, {"text": "vamos a crear la ficha de Hesia"}, 0),
        TypedMessage(MessageType.AUTHOR_INPUT, {"text": "en una conversacion pasada dejé el apellido de ella"}, 3),
    ]

    context = api_server._guided_world_context(
        "Vibrantes", state, "en una conversacion pasada dejé el apellido de ella",
    )
    assert "Known about Hesia" in context
    assert "Hesia Viltri" in context
    assert "Hesia" in captured["query"]


# --- The field brief carries the field-scoped method reference ---------------

def _arquetipo_progress() -> dict:
    return {
        "nivel": "1º",
        "index": 24,
        "total": 36,
        "key": "arquetipo",
        "label": "Arquetipo",
        "hint": "",
        "examples": [],
        "complete": False,
    }


def test_the_arquetipo_brief_carries_the_7x7_reference() -> None:
    state = SessionState("s-arq", "Vibrantes", "conversation", 3, "author")
    brief = api_server._guided_field_brief(state, _arquetipo_progress())

    assert "Current field: Arquetipo (24 of 36)." in brief
    assert "Innovación" in brief and "Alerta" in brief
    assert "Anarquista" in brief and "Controlador" in brief
    assert "Busca" in brief and "consigue" in brief


def test_another_field_brief_does_not_carry_the_arquetipo_reference() -> None:
    state = SessionState("s-metas", "Vibrantes", "conversation", 3, "author")
    progress = {
        "nivel": "1º", "index": 13, "total": 36, "key": "metas",
        "label": "Metas", "hint": "Lo que persigue.",
        "examples": [], "complete": False,
    }
    brief = api_server._guided_field_brief(state, progress)
    assert "Metas" in brief
    assert "Anarquista" not in brief


def test_a_pinned_method_source_supplies_the_rule(monkeypatch) -> None:
    """S2: a pinned custom method's own section is the source of the rule."""
    from types import SimpleNamespace

    source = (
        "## Reglas por campo\n\n"
        "### arquetipo\n"
        "REGLA DEL MÉTODO PINNEADO\n"
    )

    class _Library:
        def get_published(self, skill_id: str, version: str) -> object:
            return SimpleNamespace(source=source)

    monkeypatch.setattr(api_server, "_methodology_library", lambda: _Library())
    state = SessionState("s-pinned", "Vibrantes", "conversation", 3, "author")
    state.methodology_snapshot = MethodologySnapshot(
        skill_id="custom-character-method",
        skill_version="1.0",
        compiled_contract_digest="d" * 64,
        flow_type="guided-character",
    )

    brief = api_server._guided_field_brief(state, _arquetipo_progress())
    assert "REGLA DEL MÉTODO PINNEADO" in brief
    assert "Anarquista" not in brief


def test_a_foreign_skill_pin_never_receives_the_default_rule(monkeypatch) -> None:
    """S3: no section + a custom skill_id means no rule, never the seed default."""
    from types import SimpleNamespace

    source = "## Metodología\n\nSin reglas por campo.\n"

    class _Library:
        def get_published(self, skill_id: str, version: str) -> object:
            return SimpleNamespace(source=source)

    monkeypatch.setattr(api_server, "_methodology_library", lambda: _Library())
    state = SessionState("s-foreign", "Vibrantes", "conversation", 3, "author")
    state.methodology_snapshot = MethodologySnapshot(
        skill_id="custom-character-method",
        skill_version="1.0",
        compiled_contract_digest="d" * 64,
        flow_type="guided-character",
    )

    brief = api_server._guided_field_brief(state, _arquetipo_progress())
    assert "Current field: Arquetipo" in brief
    assert "Anarquista" not in brief
    assert "Innovación" not in brief


def _progress(key: str, label: str, index: int) -> dict:
    return {
        "nivel": "1º", "index": index, "total": 36, "key": key, "label": label,
        "hint": "", "examples": [], "complete": False,
    }


def test_each_field_with_a_method_rule_carries_its_own_rule_only() -> None:
    state = SessionState("s-rules", "Vibrantes", "conversation", 3, "author")

    eneatipo = api_server._guided_field_brief(state, _progress("eneatipo", "Eneatipo", 22))
    assert "Observador–Avaricia" in eneatipo
    assert "Anarquista" not in eneatipo

    conflicto = api_server._guided_field_brief(
        state, _progress("conflicto_interno", "Conflicto interno", 28),
    )
    assert "INTERNO" in conflicto and "Sí Mismo" in conflicto
    assert "Observador–Avaricia" not in conflicto

    alineamiento = api_server._guided_field_brief(
        state, _progress("alineamiento_inicial", "Alineamiento inicial", 25),
    )
    assert "Benigno" in alineamiento and "Caótico" in alineamiento

    metas = api_server._guided_field_brief(state, _progress("metas", "Metas", 13))
    assert "Anarquista" not in metas and "Benigno" not in metas


def test_the_composed_brief_with_a_rule_stays_inside_the_context_budget() -> None:
    from guided_character_body import field_for

    state = SessionState("s-fit", "Vibrantes", "conversation", 3, "author")
    for key in ("arquetipo", "subtipo", "eneatipo", "teme", "alineamiento_inicial"):
        spec = field_for("1º", key)
        assert spec is not None
        brief = api_server._guided_field_brief(state, _progress(key, spec.label, 24))
        assert len(brief) <= api_server.GUIDED_CONTEXT_BUDGET


def test_field_question_text_prefers_the_authored_question() -> None:
    from guided_character_protocol import field_question_text

    progress = _progress("alineamiento_revelado", "Alineamiento revelado", 26)
    progress["question"] = "¿Cómo es en el fondo cuando la presión lo obliga a mostrar quién es?"
    assert field_question_text(progress) == progress["question"]
    # A legacy progress without the key keeps the documented fallback.
    legacy = _progress("metas", "Metas", 13)
    legacy["hint"] = "Lo que persigue."
    assert "Metas" in field_question_text(legacy)
