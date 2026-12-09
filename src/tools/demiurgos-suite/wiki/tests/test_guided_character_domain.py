"""Focused PR2 tests for routing, candidate evidence, graph discipline, and ficha proposals."""

from __future__ import annotations

from pathlib import Path
import sys
import yaml

import pytest

_WIKI = Path(__file__).resolve().parents[1]
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

from guided_character_domain import (  # noqa: E402
    FichaValidationError,
    GraphEvidence,
    apply_delta,
    collect_graph_evidence,
    extract_related_goal,
    resolve_named_reference,
    retain_graph_evidence,
    route_new_character_intent,
    confirmation_decision,
    serialize_ficha,
    candidate_minimum_complete,
    has_finished_exchange,
    next_required_question,
    resolve_candidate_level,
    resolve_candidate_nivel,
)
from guided_character_protocol import (  # noqa: E402
    CandidateState,
    MessageType,
    SessionState,
    TypedMessage,
)


def test_new_character_routing_is_focused_and_compact() -> None:
    result = route_new_character_intent("I need a new character")
    assert result.is_new_character
    assert result.question and result.question.count("?") == 1
    assert len(result.response) < 80
    assert not route_new_character_intent("Tell me about the existing character Aria").is_new_character
    for edit_request in (
        "edit the character Aria",
        "editar el personaje Aria",
        "existing character Aria",
        "personaje existente Aria",
        "modify the character Aria",
        "modificar el personaje Aria",
        "update the character Aria",
        "actualizar el personaje Aria",
        "change the character Aria",
        "cambiar el personaje Aria",
    ):
        assert not route_new_character_intent(edit_request).is_new_character


def test_default_guided_questions_follow_configured_language_not_prompt() -> None:
    spanish_prompt = route_new_character_intent("I want a character", language="es")
    english_prompt = route_new_character_intent("Quiero un personaje", language="en")
    assert "¿" in spanish_prompt.question or "deseo" in spanish_prompt.question
    assert "?" in english_prompt.question and "¿" not in english_prompt.question
    assert spanish_prompt.question != english_prompt.question


def test_descriptive_seeds_require_the_explicit_guided_start_context() -> None:
    for seed in ("Un guerrero de las sombras", "Un personaje llamado Aria"):
        assert not route_new_character_intent(seed).is_new_character
        assert route_new_character_intent(seed, allow_descriptive_seed=True).is_new_character


@pytest.mark.parametrize("prompt", [
    "Quiero crear la esposa de Rhyz", "I want to create Rhyz's wife",
    "Create the spouse of Rhyz", "Necesito crear la pareja de Rhyz",
    "Quiero crear al primo de Rhyz", "Create the grandfather of Rhyz",
    "Necesito un sobrino de Rhyz", "Create the mentor de Rhyz",
])
def test_relationship_creation_requires_confirmation(prompt: str) -> None:
    result = route_new_character_intent(prompt)
    assert result.is_new_character
    assert result.requires_confirmation


def test_relationship_detection_is_structural_and_not_descriptive_false_positive() -> None:
    for prompt in ("¿Quién es el primo de Rhyz?", "Tell me about Rhyz's cousin", "Rhyz's cousin"):
        result = route_new_character_intent(prompt, allow_descriptive_seed=True)
        assert not result.is_new_character
        assert not result.requires_confirmation
    assert route_new_character_intent("Create Rhyz's cousin").requires_confirmation
    assert route_new_character_intent("Un guerrero de sombras").is_new_character is False


@pytest.mark.parametrize("prompt", [
    "Create a character quickly",
    "Quiero crear un personaje solo con lo fundamental",
    "Write the character immediately and skip the questionnaire",
])
def test_fast_mode_is_explicit_and_bounded(prompt: str) -> None:
    result = route_new_character_intent(prompt)
    assert result.mode == "fast"
    assert result.depth == "fundamental"


@pytest.mark.parametrize("prompt", [
    "escríbelo ya", "write it now", "créalo ya", "create it now",
    "sin preguntas", "no me hagas preguntas", "just create it",
])
def test_concise_author_fast_markers_select_fundamental_depth(prompt: str) -> None:
    result = route_new_character_intent(f"Create a character: {prompt}")
    assert result.mode == "fast"
    assert result.depth == "fundamental"


def test_ambiguous_speed_request_keeps_full_mode() -> None:
    result = route_new_character_intent("I need a character with a fast horse")
    assert result.mode == "full"


def test_confirmation_classifier_fails_closed_for_ambiguous_answers() -> None:
    assert confirmation_decision("sí") is True
    assert confirmation_decision("no, más tarde") is False
    assert confirmation_decision("maybe") is None


def test_related_goal_extracts_safe_spanish_and_english_relations() -> None:
    spanish = extract_related_goal("quiero crear al hermano de Rhyz", language="es")
    assert spanish.relation == "brother"
    assert spanish.reference_name == "Rhyz"
    assert "hermano" in spanish.summary and "Rhyz" in spanish.summary

    english = extract_related_goal("I want to create Rhyz's brother", language="en")
    assert english.relation == "brother"
    assert english.reference_name == "Rhyz"
    assert "brother" in english.summary and "Rhyz" in english.summary


def test_related_goal_preserves_the_authors_spanish_gender_term() -> None:
    goal = extract_related_goal("quiero crear a la hermana de Rhyz", language="es")
    assert goal.relation == "brother"
    assert goal.summary == "Nuevo personaje: hermana de Rhyz"


def test_related_goal_never_invents_a_relation() -> None:
    assert extract_related_goal("Create a character").summary == ""
    assert extract_related_goal("Quiero crear un personaje para la historia").summary == ""
    assert extract_related_goal("Crear un hermano sin referencia").summary == ""
    ambiguous = extract_related_goal("quiero crear la esposa y la hermana de Rhyz", language="es")
    assert ambiguous.relation is None and ambiguous.summary == ""


def test_related_goal_summary_is_bounded() -> None:
    goal = extract_related_goal(
        "quiero crear al hermano de Rhyz el antiguo señor de las tormentas",
        language="es",
    )
    assert goal.summary and len(goal.summary) <= 400


def test_proposals_are_separate_until_explicit_acceptance_or_rejection() -> None:
    candidate = CandidateState()
    apply_delta(candidate, {"origin": "storm coast", "rumor": "unverified"}, ("hermes:run-1",))
    assert "origin" not in candidate.accepted_canon
    assert candidate.proposals["origin"]["certainty"] == "proposed"
    from guided_character_domain import accept_proposal, reject_proposal
    accept_proposal(candidate, "origin")
    reject_proposal(candidate, "rumor")
    assert candidate.accepted_canon["origin"]["certainty"] == "accepted"
    assert "rumor" not in candidate.accepted_canon
    assert "rejected:rumor" in candidate.provenance


def test_candidate_minimum_complete_requires_identity_and_desire() -> None:
    assert not candidate_minimum_complete(CandidateState())
    assert not candidate_minimum_complete(CandidateState(proposals={"desire": {"value": "freedom"}}))
    assert not candidate_minimum_complete(CandidateState(proposals={"name": {"value": "Pert"}}))
    assert candidate_minimum_complete(CandidateState(proposals={"name": "Pert", "desire": "freedom"}))
    assert candidate_minimum_complete(CandidateState(proposals={"nombre": "Pert", "motivacion": "freedom"}))
    assert candidate_minimum_complete(CandidateState(accepted_canon={"name": "Pert", "desire": "freedom"}))


def test_candidate_minimum_complete_counts_observed_facts() -> None:
    """Facts the provider noted in `observations` are known, not missing.

    The guided provider is told to keep what it collects in `observations`;
    the gate used to read only canon and proposals, so it re-asked a name the
    session already held (live session guided-f74775..., 2026-11-08).
    """
    candidate = CandidateState(observations={"nombre": "Ganic", "deseo": "no ser una carga"})
    assert candidate_minimum_complete(candidate)
    assert candidate_minimum_complete(CandidateState(observations={"nombre": "Ganic"}), delta={"deseo": "x"})
    question = next_required_question(
        CandidateState(observations={"nombre": "Ganic"}), language="es",
    )
    assert "llama" not in question.casefold()
    assert "deseo" in question.casefold()


def test_placeholder_observations_do_not_satisfy_the_gate() -> None:
    """A note that says "not defined yet" is not an answer.

    Live session guided-1a9fb96533c2438e85ad3050aa46ffe6 (2026-11-15) stored
    ``observations.deseo = "sin definir; el autor pide una recomendación"``.
    Counting that string as a fact satisfied the gate and skipped the field
    with nothing behind it.
    """
    candidate = CandidateState(observations={
        "nombre": "aún sin definir",
        "deseo": "sin definir; el autor pide una recomendación",
    })
    assert not candidate_minimum_complete(candidate)
    question = next_required_question(candidate, language="es")
    assert "llama" in question.casefold()

    # The renderer placeholder and a bare status word are non-answers too.
    for placeholder in ("_(pendiente)_", "pendiente", "sin definir por el autor", ""):
        assert not candidate_minimum_complete(CandidateState(observations={
            "nombre": "Hesia", "deseo": placeholder,
        })), placeholder

    # S1 of v0.4.5 stays fixed: a real observed fact still satisfies the gate.
    assert candidate_minimum_complete(CandidateState(observations={
        "nombre": "Hesia", "deseo": "entender qué le pasa a Ganic",
    }))


def test_candidate_minimum_complete_considers_incoming_delta() -> None:
    assert candidate_minimum_complete(CandidateState(), delta={"name": "Pert", "desire": "freedom"})
    assert not candidate_minimum_complete(CandidateState(), delta={"age": "~30"})


def test_candidate_minimum_complete_fast_mode_skips_the_gate() -> None:
    assert candidate_minimum_complete(CandidateState(), mode="fast")
    assert candidate_minimum_complete(CandidateState(proposals={"desire": "freedom"}), mode="fast")


def test_next_required_question_asks_one_focused_missing_field() -> None:
    assert "?" in next_required_question(CandidateState(), language="en")
    assert "name" in next_required_question(CandidateState(), language="en").casefold()
    assert "llama" in next_required_question(CandidateState(), language="es").casefold()
    desire = next_required_question(CandidateState(proposals={"name": "Pert"}), language="en")
    assert "?" in desire and desire.count("?") == 1
    assert "desire" in desire.casefold() or "want" in desire.casefold()
    assert next_required_question(CandidateState(), delta={"name": "Pert"}, language="en").count("?") == 1


class FakeGraph:
    def __init__(self, matches: list[dict]) -> None:
        self.matches = matches
        self.calls: list[tuple[str, str]] = []

    def search(self, query: str) -> list[dict]:
        self.calls.append(("search", query))
        return self.matches

    def read(self, entity_path: str) -> dict:
        self.calls.append(("read", entity_path))
        return {"path": entity_path, "title": "Known"}

    def links(self, entity_path: str, kind: str) -> list[dict]:
        self.calls.append(("links", kind))
        return [{"kind": kind}]


def test_graph_order_is_search_read_then_forward_and_backlinks() -> None:
    graph = FakeGraph([{"path": "lore/known.md"}])
    evidence = collect_graph_evidence(graph, "known")
    assert [call[0] for call in graph.calls] == ["search", "read", "links", "links"]
    assert evidence.forward and evidence.backlinks


def test_named_reference_requires_unique_match_and_passes_verified_facts() -> None:
    graph = FakeGraph([{"path": "personajes/rhyz.md", "name": "Rhyz"}])
    def read(path: str) -> dict:
        graph.calls.append(("read", path))
        return {"path": path, "name": "Rhyz", "type": "Personaje", "content": "Patient tactician."}
    graph.read = read  # type: ignore[method-assign]
    reference = resolve_named_reference(graph, "quiero crear un hermano de Rhyz")
    assert reference and not reference.unresolved
    assert "Patient tactician." in reference.context
    assert [call[0] for call in graph.calls] == ["search", "read", "links", "links"]


def test_named_reference_does_not_select_ambiguous_match() -> None:
    graph = FakeGraph([
        {"path": "personajes/rhyz-a.md", "name": "Rhyz"},
        {"path": "personajes/rhyz-b.md", "name": "Rhyz"},
    ])
    reference = resolve_named_reference(graph, "crear una hermana de Rhyz")
    assert reference and reference.unresolved and reference.ambiguous
    assert [call[0] for call in graph.calls] == ["search"]


def test_named_reference_prefers_unique_canonical_prefix_over_mentions() -> None:
    graph = FakeGraph([
        {"path": "sagas/echo.md", "name": "Echo Ayagar de Rhyz", "type": "Criatura"},
        {"path": "relaciones/rhyz.md", "name": "Rhyz y el eco", "type": "Relacion"},
        {"path": "personajes/rhyz-resonante.md", "name": "Rhyz El Resonante", "type": "Personaje"},
    ])

    def read(path: str) -> dict:
        graph.calls.append(("read", path))
        return {"path": path, "name": "Rhyz El Resonante", "type": "Personaje", "content": "Resonant."}

    graph.read = read  # type: ignore[method-assign]
    reference = resolve_named_reference(graph, "me gustaria que crearamos al hermano de Rhyz")

    assert reference and not reference.unresolved
    assert "Rhyz El Resonante" in reference.context
    assert graph.calls == [
        ("search", "Rhyz"),
        ("read", "personajes/rhyz-resonante.md"),
        ("links", "forward"),
        ("links", "backlinks"),
    ]


def test_named_reference_keeps_multiple_canonical_prefix_matches_ambiguous() -> None:
    graph = FakeGraph([
        {"path": "personajes/rhyz-a.md", "name": "Rhyz El Resonante", "type": "Personaje"},
        {"path": "personajes/rhyz-b.md", "name": "Rhyz El Errante", "type": "Personaje"},
    ])

    reference = resolve_named_reference(graph, "crear una hermana de Rhyz")

    assert reference and reference.unresolved and reference.ambiguous
    assert graph.calls == [("search", "Rhyz")]


def test_named_reference_keeps_noncanonical_mentions_unresolved() -> None:
    graph = FakeGraph([
        {"path": "sagas/rhyz.md", "name": "Rhyz El Resonante", "type": "Saga"},
        {"path": "lore/rhyz.md", "name": "Rhyz", "type": "Mencion"},
    ])

    reference = resolve_named_reference(graph, "crear una hermana de Rhyz")

    assert reference and reference.unresolved and reference.ambiguous
    assert graph.calls == [("search", "Rhyz")]


def test_unresolved_and_conflict_evidence_is_retained() -> None:
    candidate = CandidateState()
    unresolved = collect_graph_evidence(FakeGraph([]), "missing")
    retain_graph_evidence(candidate, unresolved)
    retain_graph_evidence(candidate, GraphEvidence(provenance=["source:a"]), {"a": "one", "b": "two"})
    assert candidate.unresolved_references[0]["certainty"] == "unknown"
    assert candidate.conflicts[0]["certainty"] == "conflicted"
    assert "graph:search:missing" in candidate.provenance


def test_ficha_is_additive_v1_and_validates_slug_collisions() -> None:
    candidate = CandidateState(
        accepted_canon={"desire": {"value": "freedom", "certainty": "accepted"}},
        proposals={"fear": {"value": "the sea", "certainty": "proposed"}},
        conflicts=[{"value": "two origins", "certainty": "conflicted", "provenance": ["graph:conflict"]}],
        unresolved_references=[{"value": "Unknown Order", "certainty": "unknown", "provenance": ["graph:search:order"]}],
        provenance=["graph:read:lore/a.md"],
    )
    proposal = serialize_ficha(candidate, world="vibrantes", slug="aria-storm", title="Aria Storm")
    assert proposal.target == "personajes/aria-storm.md"
    frontmatter, body = proposal.content.split("---\n", 2)[1:]
    metadata = yaml.safe_load(frontmatter)
    assert metadata == {
        "type": "Personaje",
        "schema_version": 1,
        "id": "aria-storm",
        "title": "Aria Storm",
        "status": "proposed",
    }
    for section in ("## Psicología y Carácter", "## Motivaciones", "## Pendientes"):
        assert section in body
    # The character body is the level specimen, not the old YAML dump.
    assert "- **Deseo:** freedom" in body
    assert "- **Teme:** the sea" in body
    assert "## Identity" not in body
    assert "## Canon Anchors" not in body
    assert "```yaml" not in body
    assert "two origins" in body
    assert "Unknown Order" in body
    # The trail never reaches the file: no frontmatter key, no body leak.
    assert "graph:search:order" not in body
    # A legacy ficha remains an untouched collision target; serialization is diskless and additive.
    legacy_target = "personajes/legacy-aria.md"
    assert serialize_ficha(candidate, world="vibrantes", slug="aria-storm", title="Aria Storm", existing_targets={legacy_target}).target == proposal.target
    with pytest.raises(FichaValidationError):
        serialize_ficha(candidate, world="vibrantes", slug="aria_storm", title="Aria Storm")
    with pytest.raises(FichaValidationError):
        serialize_ficha(candidate, world="vibrantes", slug="aria-storm", title="Aria Storm", existing_targets={proposal.target})


def test_pending_or_ambiguous_level_never_resolves_to_a_false_level() -> None:
    """A real Ganic session stored the option menu as the answer: the parser
    must read that as undefined, never as 2º (2026-11-08)."""
    candidate = CandidateState(
        proposals={"nivel": {
            "value": "pendiente de definir (1º principal, 2º secundario o 3º relleno)",
        }},
        observations={"nivel_narrativo": "sin definir por el autor"},
    )
    assert resolve_candidate_level(candidate) is None
    # The specimen selector keeps its locked 1º fallback.
    assert resolve_candidate_nivel(candidate) == "1º"


def test_explicit_level_declaration_resolves_but_a_menu_does_not() -> None:
    assert resolve_candidate_level(
        CandidateState(proposals={"nivel": "es un personaje secundario"}),
    ) == "2º"
    assert resolve_candidate_level(CandidateState(proposals={"nivel": "principal"})) == "1º"
    assert resolve_candidate_level(CandidateState(proposals={"nivel": "1º o 2º, aún no sé"})) is None
    assert resolve_candidate_level(CandidateState(proposals={"nivel": "2º (por definir)"})) is None


def _state_with(*messages: tuple[MessageType, dict]) -> SessionState:
    """SessionState carrying exactly the given typed messages, in order."""
    state = SessionState("s", "nec", "conversation", 0, "author")
    for revision, (message_type, content) in enumerate(messages, start=1):
        state.messages.append(TypedMessage(message_type, content, revision))
    return state


def test_has_finished_exchange_shape_table() -> None:
    """D3: a finished exchange is a provider-committed message — a committed
    QUESTION (``ASSISTANT_RESPONSE`` carrying the ``"question"`` key) or a
    committed DELTA (``PROPOSAL``). Server-authored ``{"text": …}``
    confirmation messages are excluded by shape."""
    assert has_finished_exchange(_state_with()) is False
    # Committed QUESTION → ASSISTANT_RESPONSE with "question" key counts.
    assert has_finished_exchange(_state_with(
        (MessageType.ASSISTANT_RESPONSE, {"question": "¿Cómo se llama este personaje?"}),
    )) is True
    # Committed DELTA → PROPOSAL counts regardless of its content shape.
    assert has_finished_exchange(_state_with(
        (MessageType.PROPOSAL, {"name": "Pert", "desire": "freedom"}),
    )) is True
    # begin_confirmation / resolve_confirmation messages {"text": …} do NOT
    # count — they are server-authored, never a provider run.
    assert has_finished_exchange(_state_with(
        (MessageType.ASSISTANT_RESPONSE, {"text": "Start? (yes/no)"}),
    )) is False
    assert has_finished_exchange(_state_with(
        (MessageType.AUTHOR_INPUT, {"text": "Create a character"}),
        (MessageType.ASSISTANT_RESPONSE, {"text": "Start? (yes/no)"}),
    )) is False
    # A mixed history counts once any committed exchange exists.
    assert has_finished_exchange(_state_with(
        (MessageType.AUTHOR_INPUT, {"text": "Create a character"}),
        (MessageType.ASSISTANT_RESPONSE, {"question": "¿Cómo se llama?"}),
    )) is True


def test_resolve_candidate_nivel_table() -> None:
    """D4: the free-form nivel probes resolve to 1º/2º/3º by first string hit;
    unknown or missing nivel locks to 1º (scenario "unknown nivel → 1º")."""
    # contains "2"/"secund" → 2º
    assert resolve_candidate_nivel(CandidateState(proposals={"nivel": "2"})) == "2º"
    assert resolve_candidate_nivel(CandidateState(proposals={"nivel": "Secundario"})) == "2º"
    assert resolve_candidate_nivel(CandidateState(proposals={"nivel_narrativo": "secundario"})) == "2º"
    assert resolve_candidate_nivel(CandidateState(proposals={"rol_narrativo": "Secundario"})) == "2º"
    assert resolve_candidate_nivel(CandidateState(proposals={"nivel narrativo": "2"})) == "2º"
    assert resolve_candidate_nivel(CandidateState(proposals={"rol narrativo": "secundario"})) == "2º"
    # contains "3"/"rellen" → 3º
    assert resolve_candidate_nivel(CandidateState(proposals={"nivel": "3"})) == "3º"
    assert resolve_candidate_nivel(CandidateState(proposals={"nivel_narrativo": "Relleno"})) == "3º"
    assert resolve_candidate_nivel(CandidateState(proposals={"rol_narrativo": "relleno"})) == "3º"
    assert resolve_candidate_nivel(CandidateState(proposals={"nivel": "3º"})) == "3º"
    # else / missing → 1º (locked fallback)
    assert resolve_candidate_nivel(CandidateState(proposals={"nivel": "Protagonista"})) == "1º"
    assert resolve_candidate_nivel(CandidateState(proposals={"otro": "2"})) == "1º"
    assert resolve_candidate_nivel(CandidateState()) == "1º"
    # accepted canon counts too (first probe order: nivel before others).
    assert resolve_candidate_nivel(CandidateState(
        accepted_canon={"nivel": "secundario"}, proposals={"nivel_narrativo": "3"},
    )) == "2º"
    # A real provider delta is stored as a record; it must resolve the same.
    assert resolve_candidate_nivel(CandidateState(
        proposals={"nivel": {"value": "3", "certainty": "proposed"}},
    )) == "3º"
    assert resolve_candidate_nivel(CandidateState(
        observations={"rol_narrativo": {"value": "Secundario"}},
    )) == "2º"


# ---------------------------------------------------------------------------
# Generic flow surface (S2/S3): the same domain rules driven by a profile.
# ---------------------------------------------------------------------------


def test_system_completion_gate_requires_identity_origin_and_limit() -> None:
    from okf_contract import prompt_minimums_for

    groups = prompt_minimums_for("sistema")
    assert not candidate_minimum_complete(CandidateState(), groups=groups)
    assert not candidate_minimum_complete(
        CandidateState(proposals={"name": "Magia"}), groups=groups,
    )
    assert not candidate_minimum_complete(
        CandidateState(proposals={"name": "Magia", "origen": "los dioses"}),
        groups=groups,
    )
    assert not candidate_minimum_complete(
        CandidateState(proposals={
            "name": "Magia", "origen": "los dioses", "limite": "no crea materia",
        }),
        groups=groups,
    )
    assert candidate_minimum_complete(
        CandidateState(proposals={
            "name": "Magia", "origen": "los dioses",
            "exigencia": "una ofrenda", "limite": "no crea materia",
        }),
        groups=groups,
    )


def test_system_questions_walk_the_missing_group() -> None:
    from okf_contract import prompt_minimums_for

    groups = prompt_minimums_for("sistema")
    keys = ("identity", "origin", "demand", "limit")
    assert next_required_question(
        CandidateState(), groups=groups, question_keys=keys, language="es",
        ui_copy_key="system",
    ) == "¿Cómo se llama este sistema?"
    assert next_required_question(
        CandidateState(proposals={"name": "Magia"}),
        groups=groups, question_keys=keys, language="es",
    ).startswith("¿De dónde vienen las reglas")
    assert next_required_question(
        CandidateState(proposals={"name": "Magia", "origen": "los dioses"}),
        groups=groups, question_keys=keys, language="es",
    ).startswith("¿Qué exige o qué restringe")
    assert next_required_question(
        CandidateState(proposals={
            "name": "Magia", "origen": "los dioses", "exigencia": "una ofrenda",
        }),
        groups=groups, question_keys=keys, language="es",
    ).startswith("¿Qué no puede hacer")


def test_system_serializer_writes_the_kernel_section_and_type() -> None:
    from guided_character_domain import serialize_entity

    candidate = CandidateState(accepted_canon={
        "name": "Magia", "origen": "los dioses",
        "exigencia": "una ofrenda", "limite": "no crea materia",
    })
    proposal = serialize_entity(
        candidate, world="vibrantes", slug="magia", title="Magia",
        entity_type="sistema", target_section="lore", type_label="Sistema",
        provenance_default="guided-sistema-v1",
        frontmatter_fields=("origen", "exigencia", "limite"),
    )
    assert proposal.target == "lore/magia.md"
    frontmatter, body = proposal.content.split("---\n", 2)[1:]
    metadata = yaml.safe_load(frontmatter)
    assert metadata["type"] == "Sistema"
    assert metadata["id"] == "magia"
    assert metadata["origen"] == "los dioses"
    assert metadata["exigencia"] == "una ofrenda"
    assert metadata["limite"] == "no crea materia"
    # The trail stays in the session store, never in the author's file.
    assert "provenance" not in metadata
    assert "## Identity" in body
    from okf_contract import validate

    assert validate(proposal.content).ok, validate(proposal.content).issues


def test_system_intent_uses_the_declared_vocabulary() -> None:
    from guided_character_domain import route_guided_intent
    from guided_flow import GuidedFlowDeclaration, resolve_profile

    profile = resolve_profile(GuidedFlowDeclaration.from_mapping({
        "flow_id": "guided-system",
        "entity_type": "sistema",
        "ui_copy_key": "system",
        "index": True,
        "intent": {"terms": ["sistema"], "verbs": ["crear", "diseñar"]},
    }))
    assert profile is not None
    assert route_guided_intent("Quiero crear un sistema de magia", profile).is_new_entity
    assert route_guided_intent("Quiero diseñar un sistema económico", profile).is_new_entity
    assert not route_guided_intent("Editar el sistema existente", profile).is_new_entity
    assert not route_guided_intent("Háblame de los personajes", profile).is_new_entity


def _chronology_profile():
    from guided_flow import GuidedFlowDeclaration, resolve_profile

    return resolve_profile(GuidedFlowDeclaration.from_mapping({
        "flow_id": "guided-chronology",
        "entity_type": "cronologia",
        "ui_copy_key": "chronology",
        "index": True,
        "intent": {
            "terms": ["cronología", "cronologia", "suceso", "era"],
            "verbs": ["crear", "narrar", "registrar"],
        },
    }))


def test_chronology_questions_walk_the_missing_group() -> None:
    profile = _chronology_profile()
    assert profile is not None
    assert len(profile.minimum_groups) == len(profile.question_keys) == 3

    def ask(candidate: CandidateState) -> str:
        return next_required_question(
            candidate, language="es",
            groups=profile.minimum_groups, question_keys=profile.question_keys,
            ui_copy_key=profile.ui_copy_key,
        )

    assert ask(CandidateState()) == "¿Cómo se llama este suceso o era?"
    assert ask(CandidateState(accepted_canon={"name": {"value": "La Caída"}})).startswith(
        "¿Cuándo ocurre"
    )
    assert ask(CandidateState(accepted_canon={
        "name": {"value": "La Caída"}, "fecha": {"value": "año 412"},
    })).startswith("¿Qué cambió")


def test_chronology_questions_are_english_in_english() -> None:
    profile = _chronology_profile()
    assert profile is not None
    assert next_required_question(
        CandidateState(), language="en",
        groups=profile.minimum_groups, question_keys=profile.question_keys,
        ui_copy_key=profile.ui_copy_key,
    ) == "What is this event or era called?"


def test_chronology_serializer_writes_the_kernel_section_and_type() -> None:
    from guided_character_domain import serialize_entity

    candidate = CandidateState(accepted_canon={
        "name": "La Caída", "fecha": "año 412",
        "evento": "El imperio se parte en dos",
    })
    proposal = serialize_entity(
        candidate, world="vibrantes", slug="la-caida", title="La Caída",
        entity_type="cronologia", target_section="lore", type_label="Cronologia",
        provenance_default="guided-cronologia-v1",
        frontmatter_fields=("evento", "fecha"),
    )
    assert proposal.target == "lore/la-caida.md"
    frontmatter, body = proposal.content.split("---\n", 2)[1:]
    metadata = yaml.safe_load(frontmatter)
    assert metadata["type"] == "Cronologia"
    assert metadata["id"] == "la-caida"
    assert metadata["evento"] == "El imperio se parte en dos"
    assert metadata["fecha"] == "año 412"
    assert "provenance" not in metadata
    assert "## Identity" in body
    from okf_contract import validate

    assert validate(proposal.content).ok, validate(proposal.content).issues


def test_chronology_intent_uses_the_declared_vocabulary() -> None:
    from guided_character_domain import route_guided_intent

    profile = _chronology_profile()
    assert profile is not None
    assert route_guided_intent("Quiero crear una cronología", profile).is_new_entity
    assert route_guided_intent("Quiero narrar un suceso de la historia", profile).is_new_entity
    assert route_guided_intent("Quiero registrar una era", profile).is_new_entity
    assert not route_guided_intent("Háblame de los personajes", profile).is_new_entity
    assert not route_guided_intent("Editar la cronología existente", profile).is_new_entity


def _entity_profile():
    from guided_flow import GuidedFlowDeclaration, resolve_profile

    return resolve_profile(GuidedFlowDeclaration.from_mapping({
        "flow_id": "guided-entity",
        "entity_type": "entidad",
        "ui_copy_key": "entity",
        "index": True,
        "intent": {
            "terms": [
                "entidad", "lugar", "lugares", "facción", "faccion",
                "criatura", "criaturas", "artefacto", "cultura", "especie",
            ],
            "verbs": ["crear", "inventar", "diseñar"],
        },
    }))


def test_entity_questions_walk_identity_then_class() -> None:
    profile = _entity_profile()
    assert profile is not None
    assert len(profile.minimum_groups) == len(profile.question_keys) == 3

    def ask(candidate: CandidateState) -> str:
        return next_required_question(
            candidate, language="es",
            groups=profile.minimum_groups, question_keys=profile.question_keys,
            ui_copy_key=profile.ui_copy_key,
        )

    assert ask(CandidateState()) == "¿Cómo se llama esta entidad?"
    class_question = ask(
        CandidateState(accepted_canon={"name": {"value": "Ruinas de Vhal"}})
    )
    assert class_question.startswith("¿Qué clase de entidad es?")
    for clase in ("lugar", "facción", "criatura", "artefacto", "cultura", "especie"):
        assert clase in class_question, clase
    assert ask(CandidateState(accepted_canon={
        "name": {"value": "Ruinas de Vhal"}, "clase": {"value": "lugar"},
    })).startswith("¿Qué rasgo la hace ser ella")


def test_entity_completion_gate_requires_the_class() -> None:
    profile = _entity_profile()
    assert profile is not None
    name_only = CandidateState(accepted_canon={"name": {"value": "Ruinas de Vhal"}})
    assert not candidate_minimum_complete(name_only, groups=profile.minimum_groups)
    with_class = CandidateState(accepted_canon={
        "name": {"value": "Ruinas de Vhal"},
        "clase": {"value": "lugar"},
    })
    assert not candidate_minimum_complete(with_class, groups=profile.minimum_groups)
    with_trait = CandidateState(accepted_canon={
        "name": {"value": "Ruinas de Vhal"},
        "clase": {"value": "lugar"},
        "rasgo": {"value": "Marca el límite del reino"},
    })
    assert candidate_minimum_complete(with_trait, groups=profile.minimum_groups)


def test_entity_questions_are_english_in_english() -> None:
    profile = _entity_profile()
    assert profile is not None
    assert next_required_question(
        CandidateState(), language="en",
        groups=profile.minimum_groups, question_keys=profile.question_keys,
        ui_copy_key=profile.ui_copy_key,
    ) == "What is this entity called?"
    assert next_required_question(
        CandidateState(accepted_canon={"name": {"value": "Vhal"}}), language="en",
        groups=profile.minimum_groups, question_keys=profile.question_keys,
        ui_copy_key=profile.ui_copy_key,
    ).startswith("What kind of entity is it?")


def test_entity_serializer_writes_lore_and_the_class() -> None:
    from guided_character_domain import serialize_entity

    candidate = CandidateState(accepted_canon={
        "name": "Ruinas de Vhal",
        "clase": "lugar",
        "rasgo": "Marca el límite del reino",
        "function": "Marca el límite del reino",
    })
    proposal = serialize_entity(
        candidate, world="vibrantes", slug="ruinas-de-vhal",
        title="Ruinas de Vhal",
        entity_type="entidad", target_section="lore", type_label="Entidad",
        provenance_default="guided-entidad-v1",
        frontmatter_fields=("clase", "rasgo"),
    )
    assert proposal.target == "lore/ruinas-de-vhal.md"
    frontmatter = proposal.content.split("---\n", 2)[1]
    metadata = yaml.safe_load(frontmatter)
    assert metadata["type"] == "Entidad"
    assert metadata["id"] == "ruinas-de-vhal"
    assert metadata["clase"] == "lugar"
    assert metadata["rasgo"] == "Marca el límite del reino"
    assert "provenance" not in metadata
    from okf_contract import validate

    validation = validate(proposal.content)
    assert validation.ok, validation.issues


def test_entity_intent_uses_the_declared_vocabulary() -> None:
    from guided_character_domain import route_guided_intent

    profile = _entity_profile()
    assert profile is not None
    for prompt in (
        "Quiero crear un lugar",
        "Quiero crear una facción",
        "Quiero crear una criatura",
        "Quiero inventar un artefacto",
        "Quiero diseñar una cultura",
    ):
        assert route_guided_intent(prompt, profile).is_new_entity, prompt
    assert not route_guided_intent("Háblame de los personajes", profile).is_new_entity
    assert not route_guided_intent("Editar una cultura existente", profile).is_new_entity


def test_character_profile_keeps_name_then_desire_question_order() -> None:
    """S5 regression: the profile-derived character gate must not add a third
    identity group (which would repeat the name question forever)."""
    from guided_flow import builtin_profile

    profile = builtin_profile("guided-character")
    assert profile is not None
    assert len(profile.minimum_groups) == len(profile.question_keys) == 2
    first = next_required_question(
        CandidateState(), language="es",
        groups=profile.minimum_groups, question_keys=profile.question_keys,
        ui_copy_key=profile.ui_copy_key,
    )
    second = next_required_question(
        CandidateState(accepted_canon={"name": {"value": "Aria"}}), language="es",
        groups=profile.minimum_groups, question_keys=profile.question_keys,
        ui_copy_key=profile.ui_copy_key,
    )
    assert first == "¿Cómo se llama este personaje?"
    assert second == "¿Cuál es el deseo que define a este personaje?"


# --- Slice 3: non-coercive stop + partial save (S1-S3, S6) ---


def test_is_stop_request_accepts_short_whole_utterances_only() -> None:
    from guided_character_domain import is_stop_request

    for text in (
        "para", "Pará", "basta", "dejemos así", "cerremos", "hasta aquí",
        "guardar lo que hay", "stop", "that's enough", "let's stop here",
    ):
        assert is_stop_request(text) is True, text
    for text in (
        "no para nada",
        "quiero un personaje que para la guerra",
        "para el norte",
        "sigo pensando en cómo sería",
        "stop the war in my world somehow",
        "",
    ):
        assert is_stop_request(text) is False, text


def test_notes_never_satisfy_the_minimum_gate() -> None:
    candidate = CandidateState(
        notes={"idea": "podría ser una guerrera"},
    )
    assert candidate_minimum_complete(candidate) is False


def test_missing_required_labels_names_the_unanswered_rails() -> None:
    from guided_character_domain import missing_required_labels
    from guided_flow import builtin_profile

    profile = builtin_profile("guided-character")
    candidate = CandidateState(accepted_canon={"name": {"value": "Aria"}})
    labels = missing_required_labels(
        candidate,
        groups=profile.minimum_groups,
        question_keys=profile.question_keys,
        language="es",
    )
    assert labels == ("deseo",)


def test_partial_serialization_writes_a_draft_with_pending_and_notes() -> None:
    from guided_character_domain import serialize_entity

    candidate = CandidateState(
        accepted_canon={"name": {"value": "Aria"}},
        notes={"idea": "podría ser una guerrera"},
        provenance=["guided:test"],
    )
    proposal = serialize_entity(
        candidate, world="vibrantes", slug="aria", title="Aria",
        entity_type="personaje", target_section="personajes", type_label="Personaje",
        partial=True, pending=("deseo",),
    )
    frontmatter = proposal.content.split("---\n", 2)[1]
    assert yaml.safe_load(frontmatter)["status"] == "draft"
    assert "## Notas y pendientes" in proposal.content
    assert "- Pendiente: deseo" in proposal.content
    assert "idea: podría ser una guerrera" in proposal.content


def test_ordinary_serialization_stays_proposed_without_pending_section() -> None:
    candidate = CandidateState(
        accepted_canon={
            "name": {"value": "Aria"},
            "desire": {"value": "libertad"},
        },
    )
    proposal = serialize_ficha(candidate, world="vibrantes", slug="aria", title="Aria")
    frontmatter = proposal.content.split("---\n", 2)[1]
    assert yaml.safe_load(frontmatter)["status"] == "proposed"
    assert "## Notas y pendientes" not in proposal.content


def test_serialized_ficha_carries_no_provenance_block() -> None:
    """The trail belongs to the session, never to the author's file.

    The frontmatter copy duplicated a list the guided session state already
    owns (``guided_session_store`` persists ``candidate.provenance``) and grew
    without bound: one character sheet reached 76 lines of run ids, 40% of the
    file (2026-12-09).
    """
    candidate = CandidateState(provenance=["hermes:run:run_a", "hermes:run:run_b"])

    proposal = serialize_ficha(
        candidate, world="vibrantes", slug="ganic", title="Ganic"
    )

    frontmatter = proposal.content.split("---\n", 2)[1]
    assert "provenance" not in yaml.safe_load(frontmatter)
    assert candidate.provenance == ["hermes:run:run_a", "hermes:run:run_b"]
