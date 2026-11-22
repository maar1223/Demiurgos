"""Field-rule parser + shipped-seed coverage (S2-S5, S8).

The methodology owns its per-field rules under a documented ``## Reglas por
campo`` section. These tests pin the parser (section/key scope, heading
normalization, subsection boundaries, the 1200-char cap, absent data) and the
shipped seed that carries a rule for every field the character plan asks.
"""

from __future__ import annotations

from pathlib import Path
import sys

_WIKI = Path(__file__).resolve().parents[1]
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

from field_rules import MAX_RULE_CHARS, field_rule_from_source  # noqa: E402

_REPO = Path(__file__).resolve().parents[5]
_SEED = (
    _REPO / "data" / "methodology" / "seeds"
    / "narrative-character-creation" / "source.md"
)

_ARCHETYPE_AXES = (
    "Innovación", "Pasión", "Poder", "Prestigio", "Confianza", "Mística", "Alerta",
)

#: Every field key the character plan expects a method rule for (T1/S5).
_EXPECTED_KEYS = (
    "arquetipo",
    "eneatipo",
    "subtipo",
    "alineamiento_inicial",
    "alineamiento_revelado",
    "teme",
    "fortalezas",
    "debilidades",
    "conflicto_interno",
    "conflicto_externo",
    "arco",
    "mini_arc",
)


def _seed_source() -> str:
    return _SEED.read_text(encoding="utf-8")


def test_seed_arquetipo_rule_carries_the_7x7_table() -> None:
    rule = field_rule_from_source(_seed_source(), "arquetipo")
    assert rule is not None
    for axis in _ARCHETYPE_AXES:
        assert axis in rule, axis
    # Opposite corners of the canonical table.
    assert "Anarquista" in rule
    assert "Controlador" in rule
    assert "Busca" in rule and "consigue" in rule


def test_seed_extracts_a_second_field_rule() -> None:
    rule = field_rule_from_source(_seed_source(), "eneatipo")
    assert rule is not None
    assert "Observador–Avaricia" in rule
    assert "Anarquista" not in rule


def test_a_subsection_body_does_not_bleed_into_the_next() -> None:
    source = (
        "## Reglas por campo\n\n"
        "### alfa\n"
        "regla alfa\n"
        "\n"
        "### beta\n"
        "regla beta\n"
    )
    assert field_rule_from_source(source, "alfa") == "regla alfa"
    assert field_rule_from_source(source, "beta") == "regla beta"


def test_heading_matches_the_key_case_and_separator_insensitively() -> None:
    source = (
        "## Reglas por campo\n\n"
        "### Conflicto interno\n"
        "regla interna\n"
    )
    assert field_rule_from_source(source, "conflicto_interno") == "regla interna"
    assert field_rule_from_source(source, "CONFLICTO-INTERNO") == "regla interna"


def test_only_the_rules_section_is_considered() -> None:
    source = "## Otra sección\n\n### arquetipo\nregla fuera de lugar\n"
    assert field_rule_from_source(source, "arquetipo") is None


def test_absent_key_returns_none() -> None:
    source = "## Reglas por campo\n\n### otro\nregla\n"
    assert field_rule_from_source(source, "arquetipo") is None


def test_empty_or_missing_source_never_raises() -> None:
    assert field_rule_from_source("", "arquetipo") is None
    assert field_rule_from_source("## Reglas por campo\n", "arquetipo") is None


def test_result_is_bounded_at_the_rule_cap() -> None:
    source = "## Reglas por campo\n\n### arquetipo\n" + ("x" * 5000) + "\n"
    rule = field_rule_from_source(source, "arquetipo")
    assert rule is not None
    assert len(rule) <= MAX_RULE_CHARS == 1200
    assert rule.endswith("…")


def test_shipped_seed_carries_a_rule_for_every_expected_key() -> None:
    source = _seed_source()
    missing = [
        key for key in _EXPECTED_KEYS
        if field_rule_from_source(source, key) is None
    ]
    assert not missing, missing
