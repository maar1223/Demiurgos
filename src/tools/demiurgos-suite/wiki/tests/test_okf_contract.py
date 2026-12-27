"""
tests/test_okf_contract.py — RED/unit tests for wiki.okf_contract.

Covers the OKF v1 contract: identity, ``[[Name]]``/``relaciones`` relationship
conventions, extensible per-entity minimums (characters first), and surfacing
of missing minimums and ambiguous references.  The contract is read-only:
validation must never write to canon or to the filesystem.

Uses unittest for discovery via ``python -m unittest discover``.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_SRC_DIR = Path(__file__).resolve().parent.parent.parent  # demiurgos-suite/
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from wiki.okf_contract import (  # noqa: E402
    CANON_STATES,
    OKF_VERSION,
    OkfValidation,
    OkfIssue,
    OkfDocument,
    default_canon_state,
    minimums_for,
    normalize_canon_state,
    normalize_type,
    parse_document,
    register_minimums,
    shape_for_type,
    validate,
)
from wiki.world_authority import (  # noqa: E402
    CANONICAL_DIRS,
    OC8_LORE_SKELETON,
    WorldResultKind,
    create_world,
    detect_legacy_layout,
    normalize_world_name,
)


def _personaje_missing_desire() -> str:
    return (
        "---\n"
        "type: Personaje\n"
        "title: Anisa\n"
        "---\n"
        "## Cuerpo\n"
        "Algo de contenido.\n"
    )


def _personaje_complete() -> str:
    return (
        "---\n"
        "type: Personaje\n"
        "name: Anisa\n"
        "desire: completar a Bira\n"
        "relaciones:\n"
        "  - '[[Bira]] (complementa)'\n"
        "---\n"
        "Conoce a [[Bira]] desde siempre.\n"
    )


class TestOkfIdentity(unittest.TestCase):
    """OKF v1 identity detection from frontmatter ``type``."""

    def test_document_with_type_is_okf(self) -> None:
        doc = parse_document(_personaje_complete())
        self.assertIsNotNone(doc)
        if doc is not None:
            self.assertEqual(doc.entity_type, "Personaje")
            self.assertEqual(doc.version, None)

    def test_document_without_frontmatter_is_not_okf(self) -> None:
        self.assertIsNone(parse_document("# Solo cuerpo\n\nSin frontmatter.\n"))

    def test_document_without_type_is_not_okf(self) -> None:
        content = "---\ntitle: X\n---\nCuerpo\n"
        self.assertIsNone(parse_document(content))

    def test_version_mismatch_surfaces_issue(self) -> None:
        content = "---\nokf_version: 2\ntype: Personaje\ntitle: X\n---\n"
        doc = parse_document(content)
        self.assertIsNotNone(doc)
        validation = validate(content)
        self.assertFalse(validation.ok)
        codes = {issue.code for issue in validation.issues}
        self.assertIn("version", codes)


class TestOkfRelationships(unittest.TestCase):
    """Relationship conventions: ``[[Name]]`` body links + ``relaciones`` frontmatter."""

    def test_body_wikilinks_and_relaciones_are_collected(self) -> None:
        doc = parse_document(_personaje_complete())
        self.assertIsNotNone(doc)
        if doc is not None:
            # Body [[Bira]] + relaciones [[Bira]] collapse to one unique link.
            self.assertEqual(doc.forward_links, ("Bira",))

    def test_distinct_body_and_relaciones_links_are_both_kept(self) -> None:
        content = (
            "---\ntype: Personaje\ntitle: X\nrelaciones:\n  - '[[Otro]] (aliado)'\n---\n"
            "Conoce a [[Bira]].\n"
        )
        doc = parse_document(content)
        self.assertIsNotNone(doc)
        if doc is not None:
            self.assertEqual(set(doc.forward_links), {"Bira", "Otro"})

    def test_plain_text_relationship_is_not_a_link(self) -> None:
        content = (
            "---\ntype: Personaje\ntitle: X\n---\n"
            "Su hermano se llama Y sin corchetes.\n"
        )
        doc = parse_document(content)
        self.assertIsNotNone(doc)
        if doc is not None:
            self.assertEqual(doc.forward_links, ())

    def test_alias_wikilink_uses_target_not_label(self) -> None:
        content = (
            "---\ntype: Personaje\ntitle: X\n---\n"
            "Conoce a [[el-muelle-alto|El Muelle Alto]].\n"
        )
        doc = parse_document(content)
        self.assertIsNotNone(doc)
        if doc is not None:
            self.assertEqual(doc.forward_links, ("el-muelle-alto",))

    def test_alias_wikilink_in_relaciones_uses_target(self) -> None:
        content = (
            "---\ntype: Personaje\ntitle: X\n"
            "relaciones:\n  - '[[el-muelle-alto|El Muelle Alto]]'\n---\n"
            "Cuerpo.\n"
        )
        doc = parse_document(content)
        self.assertIsNotNone(doc)
        if doc is not None:
            self.assertEqual(doc.forward_links, ("el-muelle-alto",))


class TestOkfMinimums(unittest.TestCase):
    """Extensible per-entity minimums, characters first."""

    def test_character_minimums_are_defined_first(self) -> None:
        groups = minimums_for("personaje")
        self.assertEqual(len(groups), 2, "characters require identity + desire")

    def test_character_missing_desire_surfaces(self) -> None:
        validation = validate(_personaje_missing_desire())
        self.assertFalse(validation.ok)
        codes = {issue.code for issue in validation.issues}
        self.assertIn("missing-minimum", codes)
        desire_issue = next(
            (i for i in validation.issues if i.code == "missing-minimum"
             and i.field and "desire" in i.field), None
        )
        self.assertIsNotNone(desire_issue, "desire group must be reported missing")

    def test_complete_character_validates_clean(self) -> None:
        validation = validate(_personaje_complete())
        self.assertTrue(validation.ok, validation.issues)

    def test_entity_type_requires_the_class_and_trait(self) -> None:
        """S3: the kernel-owned `entidad` minimum is identity + class + trait.

        The skill never declares it; without `clase` the ficha is incomplete,
        because the persisted type is generic and the class is the only marker
        that says which domain the entity belongs to. The method rail also
        requires the defining trait that makes it this entity and not another.
        """
        groups = minimums_for("entidad")
        self.assertEqual(len(groups), 3, "entity requires identity + class + trait")

        validation = validate("---\ntype: Entidad\ntitle: Ruinas de Vhal\n---\n")
        self.assertFalse(validation.ok)
        fields = {issue.field for issue in validation.issues if issue.code == "missing-minimum"}
        self.assertTrue(any("clase" in f for f in fields), validation.issues)
        self.assertTrue(any("rasgo" in f for f in fields), validation.issues)

    def test_entity_with_class_and_trait_validates_clean(self) -> None:
        validation = validate(
            "---\ntype: Entidad\ntitle: Ruinas de Vhal\nclase: lugar\n"
            "rasgo: Marca el límite del reino\n---\nCuerpo\n"
        )
        self.assertTrue(validation.ok, validation.issues)

    def test_entity_with_class_only_is_incomplete(self) -> None:
        validation = validate(
            "---\ntype: Entidad\ntitle: Ruinas de Vhal\nclase: lugar\n---\n"
            "Cuerpo\n"
        )
        self.assertFalse(validation.ok)

    def test_entity_prompt_groups_are_name_then_class_then_trait(self) -> None:
        from wiki.okf_contract import prompt_minimums_for

        groups = prompt_minimums_for("entidad")
        self.assertEqual(len(groups), 3)
        self.assertIn("title", groups[0])
        self.assertIn("clase", groups[1])
        self.assertIn("rasgo", groups[2])

    def test_minimums_are_extensible_per_type(self) -> None:
        register_minimums("lugar", ("poblacion",))
        try:
            groups = minimums_for("lugar")
            self.assertIn(frozenset({"poblacion"}), groups)
            validation = validate(
                "---\ntype: Lugar\ntitle: Ciudad\n---\nCuerpo\n"
            )
            codes = {issue.code for issue in validation.issues}
            self.assertIn("missing-minimum", codes)
        finally:
            # Restore the registry so other tests stay deterministic.
            from wiki.okf_contract import OKF_MINIMUM_GROUPS_BY_TYPE
            OKF_MINIMUM_GROUPS_BY_TYPE.pop("lugar", None)


class TestOkfReferences(unittest.TestCase):
    """Ambiguous and unresolved references surface instead of failing silently."""

    def _resolver(self, mapping: dict[str, list[str]]):
        return lambda link: mapping.get(link, [])

    def test_ambiguous_reference_surfaces(self) -> None:
        resolver = self._resolver({"Bira": ["personajes/Bira_A.md", "lore/Bira_B.md"]})
        validation = validate(_personaje_complete(), resolve=resolver)
        codes = {issue.code for issue in validation.issues}
        self.assertIn("ambiguous-reference", codes)
        issue = next(i for i in validation.issues if i.code == "ambiguous-reference")
        self.assertEqual(issue.reference, "Bira")

    def test_unresolved_reference_surfaces(self) -> None:
        resolver = self._resolver({})
        validation = validate(_personaje_complete(), resolve=resolver)
        codes = {issue.code for issue in validation.issues}
        self.assertIn("unresolved-reference", codes)

    def test_resolvable_reference_is_clean(self) -> None:
        resolver = self._resolver({"Bira": ["personajes/Bira.md"]})
        validation = validate(_personaje_complete(), resolve=resolver)
        self.assertTrue(validation.ok, validation.issues)

    def test_alias_wikilink_resolves_by_target(self) -> None:
        content = (
            "---\ntype: Personaje\ntitle: X\ndesire: algo\n---\n"
            "Conoce a [[el-muelle-alto|El Muelle Alto]].\n"
        )
        resolver = self._resolver({"el-muelle-alto": ["lore/el-muelle-alto.md"]})
        validation = validate(content, resolve=resolver)
        self.assertTrue(validation.ok, validation.issues)


class TestNoSilentWrite(unittest.TestCase):
    """Validation and identity parsing must never write anywhere."""

    def test_validate_never_writes_to_filesystem(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            probe = Path(tmpdir) / "sentinel.md"
            before = sorted(p.name for p in Path(tmpdir).iterdir())
            validation = validate(_personaje_missing_desire(), resolve=lambda _: [])
            self.assertFalse(validation.ok)
            after = sorted(p.name for p in Path(tmpdir).iterdir())
            self.assertEqual(before, after)
            self.assertFalse(probe.exists(), "validation must not create files")

    def test_validation_result_is_surfaced_not_hidden(self) -> None:
        validation = validate(_personaje_missing_desire())
        self.assertIsInstance(validation, OkfValidation)
        self.assertTrue(all(isinstance(i, OkfIssue) for i in validation.issues))


class TestGraphIndexerIntegration(unittest.TestCase):
    """graph_indexer surfaces OKF diagnostics while keeping tolerant indexing."""

    def _index(self, files: dict[str, str]):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mundos = Path(tmp.name) / "mundos"
        for rel, content in files.items():
            path = mundos / "testmundo" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        from wiki.graph_indexer import EntityGraphIndex
        index = EntityGraphIndex(mundos)
        index.build("testmundo")
        return index

    def test_entity_carries_okf_diagnostics(self) -> None:
        index = self._index({
            "personajes/Anisa.md": (
                "---\ntype: Personaje\ntitle: Anisa\n---\nCuerpo\n"
            ),
        })
        entity = index.get_entity("personajes/Anisa.md")
        self.assertIsNotNone(entity)
        self.assertEqual(entity.type, "personaje")
        # Tolerant: the entity is still indexed despite the missing minimum.
        self.assertEqual(index.entity_count, 1)

    def test_minimum_issues_surface_without_blocking_index(self) -> None:
        index = self._index({
            "personajes/Anisa.md": (
                "---\ntype: Personaje\ntitle: Anisa\n---\nCuerpo\n"
            ),
        })
        validation = index.okf_validation("personajes/Anisa.md")
        self.assertIsNotNone(validation)
        if validation is not None:
            codes = {issue.code for issue in validation.issues}
            self.assertIn("missing-minimum", codes)
            self.assertFalse(validation.ok)

    def test_ambiguous_reference_surfaces_via_index(self) -> None:
        index = self._index({
            "personajes/Bira_A.md": (
                "---\ntype: Personaje\ntitle: Bira\n---\nCuerpo\n"
            ),
            "lore/Bira_B.md": (
                "---\ntype: Concepto\ntitle: Bira\n---\nCuerpo\n"
            ),
            "personajes/Anisa.md": (
                "---\ntype: Personaje\ntitle: Anisa\n---\n"
                "Conoce a [[Bira]].\n"
            ),
        })
        validation = index.okf_validation("personajes/Anisa.md")
        self.assertIsNotNone(validation)
        if validation is not None:
            codes = {issue.code for issue in validation.issues}
            self.assertIn("ambiguous-reference", codes)


class TestWorldNameValidation(unittest.TestCase):
    """ONB-1.2 — safe world names; unsafe names explain without mutation."""

    def _mundos(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name) / "mundos"

    def test_valid_names_normalize(self) -> None:
        self.assertEqual(normalize_world_name("  mi-mundo  "), "mi-mundo")
        self.assertEqual(normalize_world_name("a1_b2"), "a1_b2")
        # Existing valid names keep their identity (case/underscore preserved).
        self.assertEqual(normalize_world_name("Vibrantes"), "Vibrantes")

    def test_friendly_names_are_slugified_automatically(self) -> None:
        self.assertEqual(normalize_world_name("Mi Mundo"), "mi-mundo")
        self.assertEqual(normalize_world_name("Mi\tMundo"), "mi-mundo")
        self.assertEqual(normalize_world_name("Café"), "cafe")
        self.assertEqual(normalize_world_name("Café del Sur"), "cafe-del-sur")
        self.assertEqual(
            normalize_world_name("¡Mundo, de Prueba!"), "mundo-de-prueba"
        )

    def test_unsafe_names_are_rejected(self) -> None:
        for raw in ["", "  ", "..", ".", "...", "a/b", "a\\b", "a b/c",
                    "/abs", "sub/../../x", ".hidden", "_privado", "Ideas",
                    "ideas", "Ideas!", "C:/mundo", "***", "???"]:
            self.assertIsNone(normalize_world_name(raw), raw)

    def test_non_string_name_is_rejected(self) -> None:
        self.assertIsNone(normalize_world_name(None))
        self.assertIsNone(normalize_world_name(42))

    def test_invalid_name_returns_result_without_mutation(self) -> None:
        mundos = self._mundos()
        result = create_world(mundos, "../escape")
        self.assertEqual(result.kind, WorldResultKind.INVALID_NAME)
        self.assertFalse(mundos.exists())

    def test_create_world_normalizes_friendly_name(self) -> None:
        mundos = self._mundos()
        result = create_world(mundos, "Mi Mundo")
        self.assertEqual(result.kind, WorldResultKind.CREATED)
        self.assertEqual(result.name, "mi-mundo")
        self.assertEqual(result.path, (mundos / "mi-mundo").resolve())
        self.assertTrue((mundos / "mi-mundo" / "lore").is_dir())


class TestWorldCreateIdempotencyCollision(unittest.TestCase):
    """ONB-1.2 — repeats are harmless; differing collisions rejected."""

    def _mundos(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name) / "mundos"

    def test_create_produces_canonical_tree(self) -> None:
        mundos = self._mundos()
        result = create_world(mundos, "tierra-media")
        self.assertEqual(result.kind, WorldResultKind.CREATED)
        root = result.path
        self.assertIsNotNone(root)
        for sub in CANONICAL_DIRS:
            self.assertTrue((root / sub).is_dir(), sub)
        self.assertEqual(sorted(p.name for p in root.iterdir()), sorted(CANONICAL_DIRS))

    def test_repeat_same_request_is_idempotent(self) -> None:
        mundos = self._mundos()
        first = create_world(mundos, "tierra-media", lore_skeleton=True)
        self.assertEqual(first.kind, WorldResultKind.CREATED)
        second = create_world(mundos, "tierra-media", lore_skeleton=True)
        self.assertEqual(second.kind, WorldResultKind.ALREADY_EXISTS)
        # No extra mutation on the repeat.
        self.assertEqual(sorted(p.name for p in first.path.iterdir()), sorted(CANONICAL_DIRS))

    def test_collision_with_author_tree_rejected_without_mutation(self) -> None:
        mundos = self._mundos()
        existing = mundos / "autor"
        existing.mkdir(parents=True)
        (existing / "lore").mkdir()
        (existing / "lore" / "mi_canon.md").write_text("# X\n", encoding="utf-8")
        result = create_world(mundos, "autor")
        self.assertEqual(result.kind, WorldResultKind.COLLISION)
        self.assertTrue((existing / "lore" / "mi_canon.md").exists(),
                        "Author-owned tree must never be mutated")

    def test_collision_with_legacy_uppercase_folders_rejected(self) -> None:
        mundos = self._mundos()
        legacy = mundos / "legacy"
        legacy.mkdir(parents=True)
        (legacy / "Lore").mkdir()
        result = create_world(mundos, "legacy")
        self.assertEqual(result.kind, WorldResultKind.COLLISION)
        self.assertTrue((legacy / "Lore").is_dir(), "legacy folders never auto-renamed")

    def test_collision_with_plain_file_rejected(self) -> None:
        mundos = self._mundos()
        mundos.mkdir(parents=True)
        (mundos / "archivo").write_text("x", encoding="utf-8")
        result = create_world(mundos, "archivo")
        self.assertEqual(result.kind, WorldResultKind.COLLISION)


class TestWorldCanonicalFolderSet(unittest.TestCase):
    """ONB-1.5 — OC8 skeleton exactly; never system/transversal folders."""

    def _mundos(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name) / "mundos"

    def test_optional_skeleton_creates_exactly_oc8_folders(self) -> None:
        mundos = self._mundos()
        result = create_world(mundos, "nuevo", lore_skeleton=True)
        self.assertEqual(result.kind, WorldResultKind.CREATED)
        lore = result.path / "lore"
        self.assertEqual(
            sorted(p.name for p in lore.iterdir()),
            sorted(OC8_LORE_SKELETON),
        )
        # Folders must be EMPTY — no invented content.
        for sub in OC8_LORE_SKELETON:
            self.assertEqual(list((lore / sub).iterdir()), [], sub)

    def test_system_and_transversal_folders_never_created(self) -> None:
        mundos = self._mundos()
        result = create_world(mundos, "limpio", lore_skeleton=True)
        self.assertEqual(result.kind, WorldResultKind.CREATED)
        for forbidden in ("_context", ".history", ".papelera",
                          "relaciones", "canon", "conflictos", "propuestas"):
            self.assertFalse((result.path / forbidden).exists(), forbidden)

    def test_no_skeleton_means_only_canonical_dirs(self) -> None:
        mundos = self._mundos()
        result = create_world(mundos, "basico")
        self.assertEqual(result.kind, WorldResultKind.CREATED)
        lore = result.path / "lore"
        self.assertEqual(list(lore.iterdir()), [])


class TestWorldTraversalSymlink(unittest.TestCase):
    """ONB-1.5 — traversal/symlink escapes are rejected without mutation."""

    def _mundos(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name) / "mundos"

    def test_symlink_world_escape_rejected(self) -> None:
        mundos = self._mundos()
        mundos.mkdir(parents=True)
        outside = Path(mundos).parent / "outside"
        outside.mkdir()
        (mundos / "link").symlink_to(outside, target_is_directory=True)
        result = create_world(mundos, "link")
        self.assertEqual(result.kind, WorldResultKind.COLLISION)
        self.assertEqual(sorted(p.name for p in outside.iterdir()), [],
                         "symlink target must not be mutated")


class TestLegacyLayoutDetection(unittest.TestCase):
    """ONB-4.2 — read-only uppercase ``Lore``/``Personajes`` detection.

    Detection is strictly read-only (no rename/move/delete/write); migration is
    a separate, explicitly-approved step (ONB-4.3) and never automatic.
    """

    def _mundos(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name) / "mundos"

    def test_detects_uppercase_legacy_folders(self) -> None:
        mundos = self._mundos()
        legacy = mundos / "legacy-x"
        (legacy / "Lore").mkdir(parents=True)
        (legacy / "Personajes").mkdir()
        findings = detect_legacy_layout(mundos)
        # Detection is scandir-name-based (ONB-4.2): a top-level dir literally
        # named `Lore`/`Personajes` is uppercase intent on EVERY filesystem
        # and is always reported. No filesystem case-sensitivity probe is
        # consulted — the Windows CI runner proved `(dir / "lore").exists()`
        # disagrees with the detection loop's own probe (the test took the
        # case-insensitive branch while detection still fired), so the
        # contract is deterministic by scandir name, not by filesystem.
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["world"], "legacy-x")
        self.assertEqual(set(findings[0]["folders"]), {"Lore", "Personajes"})

    def test_canonical_lowercase_worlds_are_not_reported(self) -> None:
        mundos = self._mundos()
        result = create_world(mundos, "canonico")
        self.assertEqual(result.kind, WorldResultKind.CREATED)
        self.assertEqual(detect_legacy_layout(mundos), [])

    def test_detection_is_strictly_read_only(self) -> None:
        mundos = self._mundos()
        legacy = mundos / "legacy-y"
        (legacy / "Lore").mkdir(parents=True)
        (legacy / "Lore" / "reglas.md").write_text("# R\n", encoding="utf-8")
        before = sorted(p.name for p in legacy.iterdir())
        detect_legacy_layout(mundos)
        self.assertEqual(sorted(p.name for p in legacy.iterdir()), before,
                         "detection must never rename/move/delete folders")
        self.assertTrue((legacy / "Lore").is_dir())
        self.assertTrue((legacy / "Lore" / "reglas.md").exists())

    def test_missing_mundos_dir_returns_empty(self) -> None:
        self.assertEqual(detect_legacy_layout(self._mundos()), [])


class TestCanonicalIdentity(unittest.TestCase):
    """IM — canonical ``id`` (``::``-qualified) recognition and safe slugs."""

    def test_canonical_id_with_segments_is_recognized(self) -> None:
        from wiki.okf_contract import is_canonical_id
        self.assertTrue(is_canonical_id(
            "Ayagares::Descripción Física::Forma Base"))
        self.assertTrue(is_canonical_id("Ayagares"))
        self.assertTrue(is_canonical_id("Ayagares::Descripción Física#2"))

    def test_non_canonical_ids_are_rejected(self) -> None:
        from wiki.okf_contract import is_canonical_id
        for bad in ("", "  ", "A::", "::A", "A:: B", "A  B",
                    "e\u0301"):  # decomposed accent -> not NFC
            self.assertFalse(is_canonical_id(bad), bad)

    def test_safe_slug_from_id(self) -> None:
        from wiki.okf_contract import safe_slug_from_id
        # Project-wide ASCII slug alphabet: accented characters drop out and
        # any run of non-alphanumerics collapses to a single ``-``.
        self.assertEqual(
            safe_slug_from_id("Ayagares::Descripción Física#2"),
            "ayagares-descripci-n-f-sica-2")
        self.assertEqual(safe_slug_from_id("Ayagares"), "ayagares")
        self.assertEqual(safe_slug_from_id("A::B::C"), "a-b-c")
        self.assertEqual(safe_slug_from_id("Vibrantes::Río Secreto"),
                         "vibrantes-r-o-secreto")

    def test_id_field_satisfies_identity_minimum(self) -> None:
        content = (
            "---\ntype: Personaje\n"
            "id: Ayagares::Descripción Física\n"
            "desire: completar algo\n---\nCuerpo.\n"
        )
        validation = validate(content)
        self.assertTrue(validation.ok, validation.issues)


class TestTypeNormalization(unittest.TestCase):
    """World-owned ``type`` labels normalize tolerantly (casing/variants)."""

    def test_lowercase_and_strip_collapse_casing(self) -> None:
        self.assertEqual(normalize_type("  Criatura "), "criatura")
        self.assertEqual(normalize_type("PERSONAJE"), "personaje")

    def test_alias_map_is_identity_for_known_labels(self) -> None:
        for label in ("criatura", "personaje", "lugar", "faccion",
                      "artefacto", "cultura", "objeto", "especie",
                      "concepto", "sistema", "evento", "historia"):
            self.assertEqual(normalize_type(label), label)

    def test_empty_and_none_normalize_to_empty(self) -> None:
        self.assertEqual(normalize_type(""), "")
        self.assertEqual(normalize_type("   "), "")
        self.assertEqual(normalize_type(None), "")


class TestShapeMapping(unittest.TestCase):
    """Kernel shape derivation from a world-owned type label."""

    def test_entity_types_map_to_entidad(self) -> None:
        for label in ("personaje", "lugar", "criatura", "faccion",
                      "artefacto", "cultura", "objeto", "especie",
                      "concepto", "ficha", "referencia_visual"):
            self.assertEqual(shape_for_type(label), "entidad", label)

    def test_system_types_map_to_sistema(self) -> None:
        for label in ("sistema", "magia", "tecnologia", "economia",
                      "ley", "religion"):
            self.assertEqual(shape_for_type(label), "sistema", label)

    def test_history_types_map_to_cronologia(self) -> None:
        for label in ("cronologia", "historia", "evento", "era"):
            self.assertEqual(shape_for_type(label), "cronologia", label)

    def test_unknown_and_empty_default_to_entidad(self) -> None:
        self.assertEqual(shape_for_type("desconocido"), "entidad")
        self.assertEqual(shape_for_type(""), "entidad")
        self.assertEqual(shape_for_type(None), "entidad")


class TestCanonState(unittest.TestCase):
    """Canon state derivation and normalization (7 world-truth states)."""

    def test_default_from_status(self) -> None:
        self.assertEqual(default_canon_state("stable"), "canon")
        self.assertEqual(default_canon_state("draft"), "propuesta")
        self.assertEqual(default_canon_state(None), "canon")

    def test_all_seven_states_are_accepted(self) -> None:
        self.assertEqual(len(CANON_STATES), 7)
        for state in CANON_STATES:
            self.assertEqual(normalize_canon_state(state), state)
            self.assertEqual(
                normalize_canon_state(f"  {state.upper()}  "), state
            )

    def test_invalid_states_are_rejected(self) -> None:
        for raw in ("stable", "draft", "", "  ", "canonico", None, 42):
            self.assertIsNone(normalize_canon_state(raw), raw)


class TestEnvelopeDerivation(unittest.TestCase):
    """parse_document derives shape/canon_state; explicit values win."""

    def test_legacy_ficha_derives_shape_and_canon_state(self) -> None:
        content = (
            "---\ntype: Criatura\nstatus: stable\ntitle: Grifo\n---\nCuerpo\n"
        )
        doc = parse_document(content)
        self.assertIsNotNone(doc)
        if doc is not None:
            self.assertEqual(doc.entity_type, "Criatura")  # raw label kept
            self.assertEqual(doc.shape, "entidad")
            self.assertEqual(doc.canon_state, "canon")
        self.assertTrue(validate(content).ok)

    def test_explicit_canon_state_wins_over_status(self) -> None:
        content = (
            "---\ntype: Lugar\nstatus: draft\ncanon_state: leyenda\n---\nCuerpo\n"
        )
        doc = parse_document(content)
        self.assertIsNotNone(doc)
        if doc is not None:
            self.assertEqual(doc.canon_state, "leyenda")

    def test_invalid_canon_state_falls_back_to_status_default(self) -> None:
        content = (
            "---\ntype: Lugar\nstatus: draft\ncanon_state: bogus\n---\nCuerpo\n"
        )
        doc = parse_document(content)
        self.assertIsNotNone(doc)
        if doc is not None:
            self.assertEqual(doc.canon_state, "propuesta")


class TestShapeMinimums(unittest.TestCase):
    """Shape base minimums compose with type-specific extras."""

    def test_sistema_requires_identity_origin_and_limit(self) -> None:
        missing = validate("---\ntype: sistema\ntitle: Magia\n---\nCuerpo\n")
        codes = {issue.code for issue in missing.issues}
        self.assertIn("missing-minimum", codes)
        self.assertFalse(missing.ok)

        complete = validate(
            "---\ntype: sistema\nid: magia\ntitle: Magia\n"
            "origen: los dioses\nexigencia: una ofrenda\n"
            "limite: no crea materia\n---\nCuerpo\n"
        )
        self.assertTrue(complete.ok, complete.issues)

    def test_sistema_without_demand_is_incomplete(self) -> None:
        partial = validate(
            "---\ntype: sistema\nid: magia\ntitle: Magia\n"
            "origen: los dioses\nlimite: no crea materia\n---\nCuerpo\n"
        )
        self.assertFalse(partial.ok)
        self.assertIn(
            "coste, costo, demanda, exige, exigencia, justificacion, requiere, restringe",
            {issue.field for issue in partial.issues},
        )

    def test_sistema_without_limit_is_incomplete(self) -> None:
        # Locked rail: "el límite no se evade" — origin alone is not enough.
        partial = validate(
            "---\ntype: sistema\nid: magia\ntitle: Magia\n"
            "origen: los dioses\nexigencia: una ofrenda\n---\nCuerpo\n"
        )
        self.assertFalse(partial.ok)
        self.assertIn(
            "limit, limitacion, limitaciones, limite, limites, limits",
            {issue.field for issue in partial.issues},
        )

    def test_sistema_without_origin_is_incomplete(self) -> None:
        partial = validate(
            "---\ntype: sistema\nid: magia\ntitle: Magia\n"
            "exigencia: una ofrenda\nlimite: no crea materia\n---\nCuerpo\n"
        )
        self.assertFalse(partial.ok)
        self.assertIn(
            "fuente, origen, premisa, principio, source",
            {issue.field for issue in partial.issues},
        )

    def test_cronologia_requires_event_field(self) -> None:
        missing = validate("---\ntype: cronologia\ntitle: Era\n---\nCuerpo\n")
        codes = {issue.code for issue in missing.issues}
        self.assertIn("missing-minimum", codes)

        complete = validate(
            "---\ntype: cronologia\nfecha: año 1\nevento: fundacion\n---\n"
        )
        self.assertTrue(complete.ok, complete.issues)

    def test_cronologia_requires_both_temporal_and_change(self) -> None:
        date_only = validate("---\ntype: cronologia\nfecha: año 1\n---\n")
        self.assertFalse(date_only.ok)
        event_only = validate("---\ntype: cronologia\nevento: fundacion\n---\n")
        self.assertFalse(event_only.ok)

    def test_shape_base_does_not_duplicate_type_identity_group(self) -> None:
        groups = minimums_for("personaje")
        self.assertEqual(len(groups), 2, "identity must appear once, plus desire")


if __name__ == "__main__":
    unittest.main()
