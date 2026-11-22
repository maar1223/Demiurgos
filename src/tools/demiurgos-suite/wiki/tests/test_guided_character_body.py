# -*- coding: utf-8 -*-
"""Character body renderer: specimen structure/labels, never example prose (S1-S3, S6)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_WIKI = Path(__file__).resolve().parent.parent
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

from guided_character_body import (  # noqa: E402
    ADDITIVE_LABELS,
    current_field,
    field_for,
    field_for_probe,
    incidental_field_value,
    labels_for,
    legacy_settled_fields,
    plan_for,
    questionnaire_fields,
    render_character_body,
)
from guided_character_protocol import CandidateState  # noqa: E402

_REPO = Path(__file__).resolve().parents[5]
_SEEDS = _REPO / "data" / "methodology" / "seeds" / "narrative-character-creation"
_CARRIERS = {
    "1º": "adjunto-nivel-1-principal.md",
    "2º": "adjunto-nivel-2-secundario.md",
    "3º": "adjunto-nivel-3-relleno.md",
}


def _candidate(**proposals):
    return CandidateState(
        accepted_canon={key: {"value": value} for key, value in proposals.items()},
    )


def test_level_one_renders_sectioned_bullets_with_specimen_labels() -> None:
    body = render_character_body(_candidate(
        nombre="Nara Veless",
        apodo="Dos Llaves",
        edad="34 años",
        oficio="Gestora de permisos",
        deseo="Salir del sistema con la posición intacta",
        virtudes=["Precisión", "Templanza"],
        conflicto_interno="Pertenece al orden que empieza a parecerle injusto",
        trasfondo="Nació dentro de la estructura.",
    ))

    # Only sections with data are rendered; the empty ones become pendientes.
    for heading in (
        "## Identidad Base",
        "## Psicología y Carácter",
        "## Motivaciones",
        "## Trasfondo",
    ):
        assert heading in body
    assert "## Aspecto Físico" not in body
    assert "- **Nombre:** Nara Veless" in body
    assert "- **Apodo:** Dos Llaves" in body
    assert "- **Edad:** 34 años" in body
    assert "- **Trabajo:** Gestora de permisos" in body
    assert "- **Deseo:** Salir del sistema con la posición intacta" in body
    assert "- **Virtudes:** Precisión; Templanza" in body
    assert "- **Conflicto interno:** Pertenece al orden que empieza a parecerle injusto" in body
    assert "Nació dentro de la estructura." in body
    # Missing labels are a compact footer, not a wall of _(pendiente)_.
    assert "## Pendientes" in body
    assert "Familia" in body.split("## Pendientes")[1]
    assert "Eneatipo" in body.split("## Pendientes")[1]


def test_level_two_renders_flat_bold_labels() -> None:
    body = render_character_body(CandidateState(proposals={
        "nivel": "2",
        "nombre": {"value": "Denin Vael"},
        "rol_narrativo": {"value": "Secundario"},
        "relacion_protagonista": {"value": "Mentor a regañadientes"},
    }))

    assert body.startswith("Ficha de personaje:")
    assert "**Nombre:** Denin Vael" in body
    assert "**Rol narrativo:** Secundario" in body
    assert "**Relación con el protagonista:** Mentor a regañadientes" in body
    # 2º omits the 1º-only sectioned skeleton.
    assert "## Identidad Base" not in body
    assert "**Edad:**" not in body
    assert "Edad" in body.split("## Pendientes")[1]


def test_level_three_renders_only_its_minimal_card() -> None:
    body = render_character_body(CandidateState(proposals={
        "nivel": "3",
        "nombre": {"value": "Nira"},
        "funcion_escena": {"value": "Vendedora del puesto de galletas"},
        "rasgo_distintivo": {"value": "Guarda la mejor galleta bajo el mostrador"},
    }))

    assert body.startswith("Ficha de personaje:")
    assert "**Nombre:** Nira" in body
    assert "**Función (rol en la escena):** Vendedora del puesto de galletas" in body
    assert "**Rasgo distintivo:** Guarda la mejor galleta bajo el mostrador" in body
    # The filler card must not grow the full sheet.
    assert "**Edad:**" not in body
    assert "## Psicología y Carácter" not in body


def test_unknown_level_still_renders_the_principal_specimen() -> None:
    body = render_character_body(_candidate(nombre="Nara"))
    assert "## Identidad Base" in body
    assert "- **Nombre:** Nara" in body


def test_body_is_markdown_only_and_never_duplicates_the_old_yaml_sections() -> None:
    body = render_character_body(_candidate(nombre="Nara", edad="34 años"))

    assert "```yaml" not in body
    assert "## Identity" not in body
    assert "## Canon Anchors" not in body


def test_accents_survive() -> None:
    body = render_character_body(_candidate(nombre="Ñandú Pérez", religion="Gnóstico"))
    assert "Ñandú Pérez" in body
    assert "Gnóstico" in body
    assert "\\u00d1" not in body


def test_unmapped_fields_fall_back_instead_of_disappearing() -> None:
    body = render_character_body(_candidate(
        nombre="Nara",
        color_favorito="azul profundo",
    ))
    assert "## Otros datos" in body
    assert "- **Color favorito:** azul profundo" in body


def test_observations_fill_canonical_labels_but_are_never_dumped() -> None:
    candidate = CandidateState(
        proposals={"nombre": {"value": "Nara"}},
        observations={
            "lugar_origen": "Ekkor",
            "intencion": "crear un personaje",
            "color_favorito": "verde",
        },
    )
    body = render_character_body(candidate)
    assert "- **Lugar de origen:** Ekkor" in body
    # Observations are internal notes: they never become ficha content.
    assert "crear un personaje" not in body
    assert "verde" not in body
    assert "## Otros datos" not in body


def test_real_provider_keys_land_in_their_canonical_labels() -> None:
    """The real Ganic candidate shape must not dump narrative facts as 'Otros datos'."""
    candidate = CandidateState(
        accepted_canon={
            "identidad": {"value": {"nombre": "Ganic"}},
            "conflicto": {"value": "La deuda que crea quien se queda"},
            "arco propuesto": {"value": "De la tregua al quiebre"},
        },
        proposals={
            "caracter": {"value": "Reservado y funcional"},
            "miedo central": {"value": "Ser una carga"},
            "alineamiento": {"value": "Antihéroe"},
            "vinculos": {"value": "Hesia, su novia"},
            "detonante": {"value": "Colapsa un día entero"},
            "tension a resolver": {"value": "Evitar el dolor o buscar algo"},
        },
    )
    body = render_character_body(candidate)
    assert "- **Conflicto:** La deuda que crea quien se queda" in body
    assert "- **Arco:** De la tregua al quiebre" in body
    assert "**Carácter:** Reservado y funcional" in body
    assert "- **Teme:** Ser una carga" in body
    assert "**Alineamiento:** Antihéroe" in body
    assert "- **Vínculos:** Hesia, su novia" in body
    assert "**Detonante:** Colapsa un día entero" in body
    assert "- **Conflicto interno:** Evitar el dolor o buscar algo" in body
    assert "## Otros datos" not in body


def test_nested_identity_record_does_not_duplicate_the_name() -> None:
    body = render_character_body(CandidateState(
        accepted_canon={
            "identidad": {"value": {"nombre": "Ganic"}},
            "deseo": {"value": "no ser una carga"},
        },
        proposals={"nivel": {"value": "2"}},
    ))
    assert "**Nombre:** Ganic" in body
    assert "**Identidad:**" not in body
    assert "## Otros datos" not in body


def test_conflicts_and_unresolved_references_are_preserved() -> None:
    candidate = CandidateState(
        proposals={"nombre": {"value": "Nara"}},
        conflicts=[{"value": "dos orígenes", "certainty": "conflicted"}],
        unresolved_references=[{"value": "Orden Desconocida", "certainty": "unknown"}],
    )
    body = render_character_body(candidate)
    assert "## Relaciones" in body
    assert "dos orígenes" in body
    assert "## Referencias sin resolver" in body
    assert "Orden Desconocida" in body


def test_mapping_accepts_english_and_spanish_aliases() -> None:
    body = render_character_body(_candidate(name="Aria", age="27", job="Pilot"))
    assert "- **Nombre:** Aria" in body
    assert "- **Edad:** 27" in body
    assert "- **Trabajo:** Pilot" in body


@pytest.mark.parametrize("nivel", ["1º", "2º", "3º"])
def test_every_rendered_label_still_exists_in_the_pinned_carrier(nivel: str) -> None:
    """S6: carrier drift must be caught, not silently tolerated."""
    carrier = (_SEEDS / _CARRIERS[nivel]).read_text(encoding="utf-8")
    for label in labels_for(nivel):
        if label in ADDITIVE_LABELS:  # documented platform additions
            continue
        assert label in carrier, f"{nivel}: label {label!r} is missing from the pinned specimen"


def test_current_field_walks_the_plan_and_respects_skips() -> None:
    """S2/S4: the cursor is the first field neither settled nor skipped, in the
    specimen's order. A value already in the candidate is only a mention."""
    candidate = CandidateState(proposals={"nombre": {"value": "Ganic"}})
    field, progress = current_field(candidate)
    assert field is not None and field.key == "nombre"
    assert progress["index"] == 1
    assert progress["covered"] == []

    field, progress = current_field(candidate, settled=["nombre"])
    assert field is not None and field.key == "apodo"
    assert progress["index"] == 2
    assert progress["total"] == len(questionnaire_fields("1º"))
    assert progress["complete"] is False

    field, progress = current_field(candidate, settled=["nombre"], skipped=["apodo"])
    assert field is not None and field.key == "edad"
    assert progress["index"] == 3

    # A settled field never comes back, even after a skip list is set.
    field, _ = current_field(
        _candidate(nombre="Nara", apodo="Dos Llaves"), settled=["nombre", "apodo"],
    )
    assert field is not None and field.key == "edad"


def test_incidental_mentions_never_advance_the_questionnaire() -> None:
    """S1/S3: every field is asked even when an earlier answer mentioned it."""
    candidate = CandidateState(
        observations={
            "nombre": "Nara",
            "apodo": "Dos Llaves",
            "edad": "treinta y cuatro",
        },
    )
    field, progress = current_field(candidate)
    assert field is not None and field.key == "nombre"
    assert progress["index"] == 1
    assert progress["covered"] == []

    field, progress = current_field(candidate, settled=["nombre", "apodo", "edad"])
    assert field is not None and field.key == "raza"
    assert progress["index"] == 4
    assert progress["covered"] == ["nombre", "apodo", "edad"]


def test_placeholder_mentions_are_neither_answers_nor_prior_notes() -> None:
    """A provider note that says "undefined" is not a fact and not a mention."""
    candidate = CandidateState(
        observations={
            "nombre": "Nara",
            "apodo": "aún sin definir",
            "edad": "sin definir; el autor pide una recomendación",
        },
    )
    field, progress = current_field(candidate)
    assert field is not None and field.key == "nombre"
    assert incidental_field_value(candidate, field_for("1º", "apodo")) == ""
    assert incidental_field_value(candidate, field_for("1º", "nombre")) == "Nara"


def test_legacy_settled_fields_backfills_the_previous_value_coverage() -> None:
    """S6: a pre-change row resumes from where its values had taken it."""
    candidate = CandidateState(
        observations={"nombre": "Nara", "apodo": "Dos Llaves"},
    )
    assert legacy_settled_fields(candidate) == ["nombre", "apodo"]


def test_sheet_body_never_renders_placeholder_observations() -> None:
    body = render_character_body(CandidateState(observations={
        "deseo": "sin definir; el autor pide una recomendación",
    }))
    assert "sin definir" not in body
    # The label is reported as pending instead of rendered as content.
    assert "## Pendientes" in body and "Deseo" in body


def test_current_field_reports_completion_when_everything_is_visited() -> None:
    plan = questionnaire_fields("3º")
    candidate = CandidateState(proposals={
        "nivel": {"value": "3"},
        **{field.key: {"value": f"valor-{field.key}"} for field in plan},
    })
    field, progress = current_field(candidate, settled=[field.key for field in plan])
    assert field is None
    assert progress["complete"] is True
    assert progress["covered"] == [field.key for field in plan]


def test_field_for_probe_maps_aliases_to_the_questionnaire_field() -> None:
    """S3: an extracted key is a questionnaire fact only when a field claims it."""
    assert field_for_probe("2º", "oficio").key == "trabajo"
    assert field_for_probe("1º", "Desire").key == "deseo"
    assert field_for_probe("2º", "deseo").key == "deseo"
    # Off-plan facts (world lore, meta) are not questionnaire coverage.
    assert field_for_probe("2º", "mundo") is None
    assert field_for_probe("2º", "nivel") is None
    assert field_for_probe("2º", "") is None


def test_field_plan_exposes_the_questionnaire_order() -> None:
    plan = plan_for("1º")
    assert plan.fields()[0].key == "nombre"
    assert plan.field("aspecto_fisico") is not None
    assert plan.field("aspecto_fisico").hint
    assert plan.field("aspecto_fisico").examples
    assert plan_for("3º").fields()[1].key == "funcion_escena"
    # The questionnaire asks exactly the specimen labels: renderer-only facts
    # (Carácter, Vínculos, Conflicto, Detonante, Condición, Alineamiento) are not
    # extra questions.
    asked = {field.key for field in questionnaire_fields("1º")}
    assert "caracter" not in asked
    assert "vinculos" not in asked
    assert "conflicto" not in asked
    assert "detonante" not in asked
    assert "condicion" not in asked
    assert "deseo" in asked  # platform minimum, documented additive question


def test_generic_flows_keep_the_yaml_body_unchanged() -> None:
    """S5: only the character body changes; sistema keeps its YAML body."""
    from guided_character_domain import serialize_entity

    candidate = CandidateState(accepted_canon={"identity": {"value": "X"}})
    proposal = serialize_entity(
        candidate, world="w", slug="s", title="T",
        entity_type="sistema", target_section="lore", type_label="Sistema",
    )
    _, body = proposal.content.split("---\n", 2)[1:]
    assert body.startswith("## Identity\n\n```yaml\n")
    assert "## Canon Anchors" in body
    assert "## Identidad Base" not in body


def test_generic_flows_keep_their_escaped_frontmatter_bytes() -> None:
    """S5 / high-risk item 3: accents stay escaped outside the character flow."""
    from guided_character_domain import serialize_entity

    proposal = serialize_entity(
        CandidateState(accepted_canon={"identity": {"value": "X"}}),
        world="w", slug="s", title="Título Ñ", entity_type="sistema",
        target_section="lore", type_label="Sistema",
    )
    frontmatter = proposal.content.split("---\n", 2)[1]
    assert 'title: "T\\xEDtulo \\xD1"' in frontmatter
    assert "title: Título Ñ" not in frontmatter


def test_settled_level_is_not_asked_again_as_rol_narrativo() -> None:
    """S7: level 2º settles "Rol narrativo"; the plan moves to Deseo."""
    candidate = CandidateState(
        accepted_canon={"nivel": {"value": "2º"}},
        observations={"nombre": "Hesia"},
    )
    field, progress = current_field(candidate, settled=["nombre"])
    assert field is not None and field.key == "deseo"
    assert progress["index"] == 3
    assert progress["covered"] == ["nombre", "rol_narrativo"]


# --- Arquetipo 7x7 reference (Owner report, 2026-11-22) -----------------------
#
# The live session reached field 24/36 "Arquetipo" and the assistant answered
# that the methodology only names the field and brings no rules. The Owner's
# legacy skill (skills/crear_personaje.md, Apéndice B) does carry the 7x7
# formula and the 49 canonical names; the questionnaire brief must carry it.

_ARCHETYPE_AXES = (
    "Innovación", "Pasión", "Poder", "Prestigio", "Confianza", "Mística", "Alerta",
)


def test_every_arquetipo_field_carries_the_7x7_reference() -> None:
    for level in ("1º", "2º", "3º"):
        field = field_for(level, "arquetipo")
        assert field is not None, level
        assert field.reference, f"{level} arquetipo has no reference"
        for axis in _ARCHETYPE_AXES:
            assert axis in field.reference, (level, axis)
        # Opposite corners of the canonical table.
        assert "Anarquista" in field.reference
        assert "Controlador" in field.reference
        assert "Busca" in field.reference and "consigue" in field.reference


_REFERENCED_FIELDS = {
    "1º": {
        "teme", "fortalezas", "debilidades", "eneatipo", "subtipo", "arquetipo",
        "alineamiento_inicial", "alineamiento_revelado", "conflicto_interno",
        "conflicto_externo", "arco",
    },
    "2º": {"teme", "arquetipo", "mini_arc"},
    "3º": {"arquetipo"},
}


def test_only_the_fields_with_a_method_rule_carry_a_reference() -> None:
    for level, expected in _REFERENCED_FIELDS.items():
        referenced = {field.key for field in plan_for(level).fields() if field.reference}
        assert referenced == expected, level


def test_every_reference_is_bounded_and_leaks_no_internal_path() -> None:
    for level in ("1º", "2º", "3º"):
        for field in plan_for(level).fields():
            if not field.reference:
                continue
            assert len(field.reference) <= 1200, (level, field.key)
            for needle in ("mundos/", "skills/", "/home", "C:\\"):
                assert needle not in field.reference, (level, field.key, needle)
