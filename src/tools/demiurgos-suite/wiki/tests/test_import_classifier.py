"""Unit tests for the importer auto-section classifier."""

from import_classifier import (
    CONFIDENCE_HIGH,
    CONFIDENCE_MEDIUM,
    ORIGIN_AUTO,
    SectionDecision,
    classify_ficha,
    load_existing_sections,
    refine_with_type,
    section_from_path,
    section_from_type,
)


def test_explicit_path_wins():
    assert section_from_path("personajes/Ana.md") == "personajes"
    assert section_from_path("Marescalia/referencias/fuentes.md") == "referencias"
    assert section_from_path("Enciclopedia.md") is None


def test_existing_world_entity_keeps_its_section():
    decision = classify_ficha(
        title="Hermana Mira",
        body="texto neutro",
        existing_sections={"hermana mira": "personajes"},
    )
    assert decision.section == "personajes"
    assert decision.confidence == CONFIDENCE_HIGH
    assert decision.origin == ORIGIN_AUTO


def test_default_without_signals_is_lore_medium():
    decision = classify_ficha(title="Misterio", body="Un texto sin pistas.")
    assert decision.section == "lore"
    assert decision.confidence == CONFIDENCE_MEDIUM
    assert decision.origin == ORIGIN_AUTO


def test_person_signals_route_to_characters():
    decision = classify_ficha(
        title="Hermana Mira",
        body=(
            "Hermana Mira es la partera y curandera de la aldea. Tiene "
            "cincuenta y ocho años, manos anchas y una voz serena; lleva "
            "siempre un delantal oscuro y habla despacio con su padre."
        ),
    )
    assert decision.section == "personajes"


def test_reference_cues_route_to_references():
    decision = classify_ficha(
        title="Fuentes externas",
        body="Material de apoyo. No es canon. Bibliografía y enlaces externos.",
    )
    assert decision.section == "referencias"


def test_type_mapping_and_refinement_conservative():
    assert section_from_type("Personaje") == "personajes"
    assert section_from_type("investigacion") == "referencias"
    assert section_from_type("lugar") == "lore"
    assert section_from_type("desconocido") is None

    medium = SectionDecision("lore", CONFIDENCE_MEDIUM, ORIGIN_AUTO)
    refined = refine_with_type(medium, "personaje")
    assert refined.section == "personajes"
    assert refined.origin == ORIGIN_AUTO

    high = SectionDecision("lore", CONFIDENCE_HIGH, ORIGIN_AUTO)
    assert refine_with_type(high, "personaje").section == "lore"


def test_load_existing_sections_reads_titles(tmp_path):
    world = tmp_path / "Vibrantes"
    (world / "personajes").mkdir(parents=True)
    (world / "lore").mkdir(parents=True)
    (world / "personajes" / "mira.md").write_text(
        "---\ntitle: Hermana Mira\nid: Hermana Mira\n---\n\n# Hermana Mira\n",
        encoding="utf-8",
    )
    (world / "lore" / "vado.md").write_text(
        "---\ntitle: Vado Ceniza\n---\n\n# Vado Ceniza\n", encoding="utf-8"
    )
    sections = load_existing_sections(tmp_path, "Vibrantes")
    assert sections["hermana mira"] == "personajes"
    assert sections["vado ceniza"] == "lore"
