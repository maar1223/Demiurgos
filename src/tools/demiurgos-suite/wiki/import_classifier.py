"""Importer auto-section — deterministic per-ficha destination classification.

Classifies each imported ficha (heading-tree candidate) into the OKF sections
``lore`` / ``personajes`` / ``referencias`` without asking the author upfront.
The classifier is deterministic, offline and fail-open; the assistant enrichment
``type`` may refine a non-confident auto proposal later. The author can always
override the destination in review.

Priority order:
1. explicit source path/folder section (folder upload / zip layout);
2. existing world entity (same title/id keeps its current section);
3. deterministic signals from title, body and ancestor headings + root
   inheritance;
4. default ``lore`` when there is no signal at all.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

SECTIONS: tuple[str, ...] = ("lore", "personajes", "referencias")

ORIGIN_AUTO = "auto"
ORIGIN_FILE = "file"
ORIGIN_AUTHOR = "author"

CONFIDENCE_HIGH = "high"
CONFIDENCE_MEDIUM = "medium"
CONFIDENCE_LOW = "low"

SECTION_AMBIGUOUS_CODE = "section-ambiguous"

_PATH_ALIASES = {
    "lore": "lore",
    "personajes": "personajes",
    "personaje": "personajes",
    "characters": "personajes",
    "character": "personajes",
    "referencias": "referencias",
    "referencia": "referencias",
    "references": "referencias",
    "reference": "referencias",
}

_HEADING_CUES = {
    "personajes": {
        "personajes",
        "personaje",
        "personas",
        "elenco",
        "reparto",
        "roster",
        "cast",
        "habitantes",
        "protagonistas",
        "antagonistas",
        "secundarios",
        "characters",
        "character",
        "people",
        "cast",
        "figures",
        "protagonists",
        "antagonists",
        "npcs",
    },
    "referencias": {
        "referencias",
        "referencia",
        "bibliografia",
        "fuentes",
        "material de apoyo",
        "investigaciones externas",
        "referencias visuales",
    },
    "lore": {
        "lore",
        "mundo",
        "ambientacion",
        "lugares",
        "historia",
        "cronologia",
        "glosario",
        "indice",
        "cultura",
        "religion",
        "tecnologia",
        "politica",
        "territorios",
        "sistemas",
        "objetos",
        "eventos",
        "facciones",
        "especies",
        "criaturas",
    },
}

_REFERENCE_PATTERNS = (
    r"\breferencias?\b",
    r"\binvestigacion externa\b",
    r"\bfuentes externas\b",
    r"\bfuentes reales\b",
    r"\bmaterial de apoyo\b",
    r"\bno es canon\b",
    r"\bno canon\b",
    r"\bbibliografia\b",
    r"\benlaces externos\b",
    r"\bdominio publico\b",
    r"\bcreditos de las imagenes\b",
    r"\bdocumento de apoyo\b",
    r"\bnota de referencias\b",
    r"\bexternal references?\b", r"\bsupport material\b",
    r"\bnot canon\b", r"\bbibliography\b", r"\bexternal links\b",
    r"\bpublic domain\b",
)

_PERSON_ROLE_WORDS = (
    "partera", "curandera", "curandero", "sanadora", "sanador",
    "herrero", "herrera", "capitan", "capitana", "consejero", "consejera",
    "guardian", "guardiana", "maestro", "maestra", "sabio", "sabia",
    "lider", "jefe", "jefa", "alcalde", "alcaldesa", "sacerdote",
    "sacerdotisa", "mercader", "comerciante", "soldado", "marinero",
    "farero", "farera", "cartografo", "cronista", "escriba", "ladron",
    "asesino", "espia", "explorador", "navegante", "doctor", "doctora",
    "hechicero", "hechicera", "mago", "maga", "guerrera", "guerrero",
    "protagonista", "antagonista", "personaje",
    "warrior", "healer", "leader", "king", "queen", "prince", "princess",
    "captain", "guard", "guardian", "merchant", "smith", "priest",
    "priestess", "mage", "wizard", "witch", "sorcerer", "thief",
    "assassin", "spy", "explorer", "sailor", "doctor", "nurse", "teacher",
    "scholar", "scribe", "cartographer", "character",
)

_PERSON_FIELD_WORDS = (
    "apariencia", "aspecto fisico", "personalidad", "caracter", "psicologia",
    "motivaciones", "habilidades", "trasfondo", "biografia", "relaciones",
    "como habla", "lo que sabe", "lo que cree", "lo que oculta", "tensiones",
    "arquetipo", "eneatipo", "perfil", "el vinculo", "su vinculo",
    "appearance", "personality", "backstory", "biography", "motivations",
    "abilities", "skills", "relationships", "psychology", "profile",
    "traits", "born",
)

_PERSON_PATTERNS = (
    r"\bsu padre\b", r"\bsu madre\b", r"\bsu familia\b", r"\bsus ojos\b",
    r"\bsu voz\b", r"\bsu rostro\b", r"\blleva siempre\b", r"\bhabla despacio\b",
    r"\bnacio en\b", r"\bcrecio\b", r"\brecuerda\b", r"\btiene\b[^.]{0,30}\banos\b",
    r"\b(?:manos|voz|mirada|rostro|pelo|cabello|delantal)\b",
    r"\b(?:was|is|she|he)\s+born\b", r"\bgrew up\b", r"\bhis father\b",
    r"\bher mother\b", r"\bher family\b", r"\bhis family\b",
    r"\byears old\b", r"\b(?:his|her)\s+(?:eyes|voice|face|hair)\b",
)

_LORE_WORDS = (
    "lugar", "region", "ciudad", "aldea", "pueblo", "reino", "imperio",
    "territorio", "montana", "rio", "bosque", "mar", "isla", "valle",
    "desierto", "historia", "evento", "cronologia", "siglo", "sistema",
    "magia", "tecnologia", "objeto", "artefacto", "cultura", "tradicion",
    "religion", "dios", "culto", "faccion", "gremio", "orden", "consejo",
    "especie", "criatura", "leyenda", "mito", "gobierno", "politica",
    "economia", "mercado", "trueque", "puente", "reloj", "terremoto",
    "region", "city", "village", "town", "kingdom", "empire", "island",
    "river", "mountain", "forest", "history", "event", "system", "magic",
    "technology", "culture", "religion", "guild", "order", "council",
    "species", "creature", "legend", "myth", "government", "politics",
)


@dataclass(frozen=True)
class SectionDecision:
    """Result of classifying one ficha."""

    section: str
    confidence: str
    origin: str = ORIGIN_AUTO
    reason: str = ""


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.lower()


def _count_hits(text: str, words: tuple[str, ...]) -> int:
    return sum(
        1 for word in words
        if re.search(rf"\b{re.escape(word)}(?:s|es)?\b", text)
    )


def section_from_path(source_path: str) -> str | None:
    """Explicit section from a source/folder path, if any."""
    if not source_path:
        return None
    parts = source_path.replace("\\", "/").split("/")
    for part in reversed(parts[:-1]):
        mapped = _PATH_ALIASES.get(_plain(part).strip())
        if mapped:
            return mapped
    # A file stem such as ``personajes.docx`` is a weaker but still explicit
    # hint, regardless of upload depth (loose file or folder upload).
    stem = Path(parts[-1]).stem if parts else ""
    mapped = _PATH_ALIASES.get(_plain(stem).strip())
    return mapped


def section_from_type(frontmatter_type: str | None) -> str | None:
    """Map a frontmatter ``type`` to a section, when it is explicit."""
    if not frontmatter_type:
        return None
    key = _plain(str(frontmatter_type)).strip()
    if key in {
        "personaje", "personajes", "persona", "person", "character",
        "characters",
    }:
        return "personajes"
    if key in {"investigacion", "referencia", "referencia_visual", "reference"}:
        return "referencias"
    # Any other recognized OKF type belongs to lore (lugar, evento, sistema,
    # concepto, objeto, criatura, especie, cronologia, ...).
    if key in {
        "lugar", "evento", "sistema", "concepto", "objeto", "criatura",
        "especie", "cronologia", "cultura", "organizacion", "religion",
        "tecnologia", "lore", "faccion", "persona",
    }:
        return "lore"
    return None


def load_existing_entity_paths(
    mundos_dir: Path | None, world: str
) -> dict[str, tuple[str, str]]:
    """Map lowercased title/id/stem → (section, section-relative path)."""
    result: dict[str, tuple[str, str]] = {}
    if not mundos_dir or not world:
        return result
    root = Path(mundos_dir) / world
    for section in SECTIONS:
        section_dir = root / section
        if not section_dir.is_dir():
            continue
        try:
            paths = list(section_dir.rglob("*.md"))
        except OSError:
            continue
        for path in paths:
            keys: list[str] = [path.stem]
            try:
                with path.open("r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read(4096)
            except OSError:
                text = ""
            if text.startswith("---"):
                end = text.find("\n---", 3)
                front = text[3:end if end != -1 else len(text)]
                for line in front.splitlines():
                    if line.lower().startswith(("title:", "id:")):
                        value = line.split(":", 1)[1].strip().strip('"\'')
                        if value:
                            keys.append(value)
            rel = path.relative_to(section_dir).as_posix()
            for key in keys:
                mapped = _plain(key).strip()
                if mapped:
                    result.setdefault(mapped, (section, rel))
    return result


def load_existing_sections(mundos_dir: Path | None, world: str) -> dict[str, str]:
    """Map lowercased title/id/stem → section for the world's existing fichas."""
    return {
        key: section
        for key, (section, _rel) in load_existing_entity_paths(
            mundos_dir, world
        ).items()
    }


def lookup_existing_entity_path(
    existing_paths: dict[str, tuple[str, str]],
    *,
    title: str = "",
    canonical_id: str = "",
) -> tuple[str, str] | None:
    keys = [title]
    if canonical_id:
        keys.append(canonical_id.split("::")[-1])
    for key in keys:
        mapped = _plain(key).strip()
        if mapped and mapped in existing_paths:
            return existing_paths[mapped]
    return None


def classify_ficha(
    *,
    source_path: str = "",
    title: str = "",
    body: str = "",
    canonical_id: str = "",
    ancestor_titles: tuple[str, ...] | list[str] = (),
    inherited_section: str | None = None,
    existing_sections: dict[str, str] | None = None,
    frontmatter_type: str | None = None,
) -> SectionDecision:
    """Classify one ficha into lore/personajes/referencias (deterministic)."""
    path_section = section_from_path(source_path)
    if path_section:
        return SectionDecision(
            path_section, CONFIDENCE_HIGH, ORIGIN_AUTO, "path")

    existing = existing_sections or {}
    candidate_keys = [title]
    if canonical_id:
        candidate_keys.append(canonical_id.split("::")[-1])
    for key in candidate_keys:
        mapped = _plain(key).strip()
        if mapped and mapped in existing:
            return SectionDecision(
                existing[mapped], CONFIDENCE_HIGH, ORIGIN_AUTO, "existing")

    type_section = section_from_type(frontmatter_type)
    if type_section:
        return SectionDecision(
            type_section, CONFIDENCE_HIGH, ORIGIN_AUTO, "type")

    title_text = _plain(title)
    body_head = _plain((body or "")[:12000])
    ancestors = " ".join(_plain(a) for a in ancestor_titles)
    haystack = f"{title_text}\n{ancestors}\n{body_head}"

    scores = {"lore": 0.0, "personajes": 0.0, "referencias": 0.0}

    # Explicit section-heading inheritance (strongest auto signal).
    inherited_heading: str | None = None
    for section, cues in _HEADING_CUES.items():
        if any(re.search(rf"\b{re.escape(cue)}\b", title_text) for cue in cues):
            inherited_heading = section
            break
    if inherited_heading is None:
        for section, cues in _HEADING_CUES.items():
            if any(re.search(rf"\b{re.escape(cue)}\b", ancestors) for cue in cues):
                inherited_heading = section
                break
    if inherited_heading:
        scores[inherited_heading] += 6.0
    if inherited_section in scores:
        scores[inherited_section] += 5.0

    # Person cues.
    role_hits = _count_hits(body_head, _PERSON_ROLE_WORDS)
    field_hits = _count_hits(body_head, _PERSON_FIELD_WORDS)
    pattern_hits = sum(
        1 for pat in _PERSON_PATTERNS if re.search(pat, body_head))
    if role_hits:
        scores["personajes"] += min(role_hits, 4) * 2.0
    if field_hits:
        scores["personajes"] += min(field_hits, 4) * 2.0
    title_person_cue = bool(re.search(
        r"\b(perfil|biografia|quien es|aspecto|caracter|profile)\b",
        title_text,
    ))
    if pattern_hits and (role_hits or field_hits or title_person_cue):
        scores["personajes"] += min(pattern_hits, 5) * 1.5
    if title_person_cue:
        scores["personajes"] += 1.5

    # Reference cues.
    ref_hits = sum(1 for pat in _REFERENCE_PATTERNS if re.search(pat, haystack))
    if ref_hits:
        scores["referencias"] += min(ref_hits, 4) * 2.5
    if re.search(r"\b(referencia|referencias|bibliografia|fuentes)\b", title_text):
        scores["referencias"] += 2.5

    # Lore cues (neutral default).
    lore_hits = _count_hits(body_head, _LORE_WORDS)
    if lore_hits:
        scores["lore"] += min(lore_hits, 8) * 0.75
    if re.search(
        r"\b(lugar|historia|evento|cronologia|sistema|cultura|religion|"
        r"objeto|territorio|ciudad|reino|region|fundacion|batalla|tratado|"
        r"siglo|era|historia|city|kingdom|event|history)\b",
        title_text,
    ):
        scores["lore"] += 1.5

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top_section, top_score = ranked[0]
    second_score = ranked[1][1]
    if top_score <= 0:
        return SectionDecision("lore", CONFIDENCE_MEDIUM, ORIGIN_AUTO, "default")
    margin = top_score - second_score
    if margin >= 2.0:
        confidence = CONFIDENCE_HIGH
    elif margin >= 0.75:
        confidence = CONFIDENCE_MEDIUM
    else:
        confidence = CONFIDENCE_LOW
    return SectionDecision(top_section, confidence, ORIGIN_AUTO, "score")


def refine_with_type(decision: SectionDecision, frontmatter_type: str | None) -> SectionDecision:
    """Refine a non-confident auto decision with the assistant's frontmatter type."""
    if decision.origin != ORIGIN_AUTO or decision.confidence == CONFIDENCE_HIGH:
        return decision
    mapped = section_from_type(frontmatter_type)
    if not mapped:
        return decision
    if decision.confidence == CONFIDENCE_LOW:
        # Ambiguous deterministic tie: the assistant type may pick the section,
        # but the ambiguity stays visible (advisory issue) for author review.
        return SectionDecision(mapped, CONFIDENCE_LOW, ORIGIN_AUTO, "type-refine")
    if mapped == decision.section:
        return SectionDecision(mapped, CONFIDENCE_HIGH, ORIGIN_AUTO, "type-confirm")
    return SectionDecision(mapped, CONFIDENCE_MEDIUM, ORIGIN_AUTO, "type-refine")


def section_ambiguous_issue() -> dict:
    return {
        "code": SECTION_AMBIGUOUS_CODE,
        "message": (
            "Destination section is ambiguous; confirm or change it in review."
        ),
        "field": "section",
        "reference": "",
    }
