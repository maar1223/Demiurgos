# -*- coding: utf-8 -*-
"""World package (Paquete de mundo) — export/import complete worlds as .zip.

Covers S3/S4/S5 backend contract:
- full export with manifest, counts, internal state, media and empty dirs;
- inspect native packages and legacy Marescalia-shaped zips;
- import always creates a NEW world, never touches existing/current worlds;
- bounded zip defenses, checksum verification, atomic staging/publish;
- HTTP routes with the same vault/principal gate as world creation.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import stat
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
_SUITE = _WIKI.parent
for _p in (str(_WIKI), str(_SUITE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import api_server  # noqa: E402
import world_package as wp  # noqa: E402


BASE_COUNTS = {
    "lore": 2,
    "personajes": 1,
    "referencias": 1,
    "media": 2,
    "total": 15,
}


def _build_world(mundos: Path, name: str) -> Path:
    """Populated world with every persisted workshop layer + empty dirs."""
    world = mundos / name
    files = {
        "lore/entrada.md": "# Entrada\n\nContenido.\n",
        "lore/sub/otra.md": "# Otra\n",
        "lore/_order.json": json.dumps(["entrada.md", "sub/otra.md"]) + "\n",
        "lore/notas.txt": "nota\n",
        "personajes/heroe.md": "---\ntitle: Heroe\n---\n# Heroe\n",
        "personajes/hoja.txt": "hoja\n",
        "referencias/ref.md": "# Ref\n",
        "wiki/media/mapa.png": b"\x89PNG\r\n\x1a\nfake",
        "wiki/media/sub/foto.jpg": b"\xff\xd8\xff\xe0fake",
        "conflictos/decisiones.json": '{"decisiones": []}\n',
        ".history/h1/snap.json": '{"snap": true}\n',
        ".papelera/lore/id/old.md": "# Old\n",
        ".relations/rejected.json": "[]\n",
        ".edits/proposals.json": "[]\n",
        ".conflicts/state.json": "{}\n",
    }
    for rel, data in files.items():
        path = world / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
    (world / "lore" / "vacia").mkdir(parents=True, exist_ok=True)
    (world / "wiki" / "media" / "vacia").mkdir(parents=True, exist_ok=True)
    return world


def _tree_snapshot(root: Path) -> dict[str, str]:
    """Deterministic byte+shape snapshot of a tree (dirs, files, symlinks)."""
    out: dict[str, str] = {}

    def visit(path: Path, rel: str) -> None:
        if path.is_symlink():
            out[rel] = "link:" + os.readlink(path)
        elif path.is_dir():
            out[rel] = "dir"
            for child in sorted(path.iterdir(), key=lambda p: p.name):
                child_rel = f"{rel}/{child.name}" if rel else child.name
                visit(child, child_rel)
        elif path.is_file():
            out[rel] = "file:" + hashlib.sha256(path.read_bytes()).hexdigest()

    visit(root, "")
    return out


def _pkg_temp_entries(mundos: Path) -> list[str]:
    if not mundos.is_dir():
        return []
    return sorted(p.name for p in mundos.iterdir() if p.name.startswith(".pkg-"))


def _write_zip(
    archive: Path,
    files: dict[str, bytes | str],
    *,
    dirs: tuple[str, ...] = (),
    symlinks: dict[str, str] | None = None,
) -> None:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in dirs:
            zf.writestr(rel.rstrip("/") + "/", b"")
        for name, data in files.items():
            if isinstance(data, str):
                data = data.encode("utf-8")
            if "\\" in name:
                # zipfile._sanitize_filename rewrites ``\`` to ``/`` when
                # os.sep is backslash (Windows), which would turn a raw
                # backslash entry into a safe-looking path before import ever
                # sees it. Build the ZipInfo with a safe placeholder and then
                # restore the raw name so every OS tests the validator alike.
                info = zipfile.ZipInfo("entry")
                info.filename = name
                zf.writestr(info, data)
            else:
                zf.writestr(name, data)
        for name, target in (symlinks or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, target.encode("utf-8"))


def _counts_for_world_files(files: dict[str, bytes]) -> dict[str, int]:
    def md_under(prefix: str) -> int:
        return sum(
            1 for rel in files
            if rel.startswith(prefix) and rel.endswith(".md")
        )
    media = sum(1 for rel in files if rel.startswith("wiki/media/"))
    return {
        "lore": md_under("lore/"),
        "personajes": md_under("personajes/"),
        "referencias": md_under("referencias/"),
        "media": media,
        "total": len(files),
    }


def _native_manifest(
    files: dict[str, bytes],
    *,
    world_name: str = "MundoPrueba",
    app_version: str = "1.2.3",
    created_at: str = "2026-01-02T03:04:05Z",
    layers: list[str] | None = None,
    counts: dict[str, int] | None = None,
    files_override: list[dict] | None = None,
) -> dict:
    manifest_files = files_override
    if manifest_files is None:
        manifest_files = [
            {
                "path": f"world/{rel}",
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
            }
            for rel, data in sorted(files.items())
        ]
    return {
        "format": "demiurgos.world-package",
        "schema_version": 1,
        "app_version": app_version,
        "created_at": created_at,
        "world": {
            "name": world_name,
            "counts": counts if counts is not None else _counts_for_world_files(files),
        },
        "layers": layers if layers is not None else ["world"],
        "files": manifest_files,
    }


def _write_native_zip(
    archive: Path,
    files: dict[str, bytes],
    *,
    world_name: str = "MundoPrueba",
    manifest_extra: dict | None = None,
    manifest_overrides: dict | None = None,
) -> dict:
    manifest = _native_manifest(files, world_name=world_name)
    if manifest_overrides:
        manifest.update(manifest_overrides)
    entries: dict[str, bytes] = {
        "manifest.json": json.dumps(manifest, indent=2).encode("utf-8"),
    }
    for rel, data in files.items():
        entries[f"world/{rel}"] = data
    if manifest_extra:
        entries.update(manifest_extra)
    _write_zip(archive, entries)
    return manifest


def _legacy_zip(archive: Path) -> None:
    _write_zip(archive, {
        "marescalia-ciudad-de-las-mareas/Marescalia/lore/a.md": b"# A\n",
        "marescalia-ciudad-de-las-mareas/Marescalia/lore/b.md": b"# B\n",
        "marescalia-ciudad-de-las-mareas/Marescalia/wiki/media/mapa.png": b"PNG",
        "marescalia-ciudad-de-las-mareas/Marescalia/conflictos/c.json": b"{}\n",
        "marescalia-ciudad-de-las-mareas/LEEME.md": b"leeme\n",
        "CREDITOS.md": b"creditos\n",
    })


def _rewrite_zip_entry(src: Path, dst: Path, name: str, data: bytes) -> None:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(
            dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            payload = data if info.filename == name else zin.read(info)
            zout.writestr(info, payload)


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


class TestExportWorldPackage:
    def test_manifest_full_contents_and_round_trip(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        world = _build_world(mundos, "MundoPrueba")
        before = _tree_snapshot(world)
        archive = tmp_path / "pkg.zip"

        manifest = wp.export_world_package(
            mundos, "MundoPrueba", archive, app_version="1.2.3")

        # World was read-only during export.
        assert _tree_snapshot(world) == before
        assert archive.is_file()

        with zipfile.ZipFile(archive) as zf:
            names = zf.namelist()
            stored = json.loads(zf.read("manifest.json"))
            assert "manifest.json" in names
            assert "world/" in names
            assert "world/lore/vacia/" in names
            assert "world/wiki/media/vacia/" in names
            # No outside entries; only manifest + world tree.
            assert all(
                n == "manifest.json" or n == "world/" or n.startswith("world/")
                for n in names
            )
            # Internal workshop state is preserved.
            for rel in (
                "world/lore/_order.json",
                "world/conflictos/decisiones.json",
                "world/.history/h1/snap.json",
                "world/.papelera/lore/id/old.md",
                "world/.relations/rejected.json",
                "world/.edits/proposals.json",
                "world/.conflicts/state.json",
                "world/wiki/media/mapa.png",
            ):
                assert rel in names, rel
            # Manifest file hashes/sizes match archive content.
            listed = {entry["path"]: entry for entry in stored["files"]}
            assert len(listed) == BASE_COUNTS["total"]
            for path, entry in listed.items():
                data = zf.read(path)
                assert entry["sha256"] == hashlib.sha256(data).hexdigest()
                assert entry["size"] == len(data)

        assert stored == manifest
        assert stored["format"] == "demiurgos.world-package"
        assert stored["schema_version"] == 1
        assert stored["app_version"] == "1.2.3"
        assert stored["created_at"].endswith("Z")
        datetime.fromisoformat(stored["created_at"].replace("Z", "+00:00"))
        assert stored["world"]["name"] == "MundoPrueba"
        assert stored["world"]["counts"] == BASE_COUNTS
        assert stored["layers"] == ["world"]

        # Full round-trip reproduces every file, dir and internal state.
        result = wp.import_world_package(
            archive, mundos, "MundoCopia", app_version="1.2.3")
        assert result == {
            "status": "created",
            "name": "MundoCopia",
            "counts": BASE_COUNTS,
        }
        assert _tree_snapshot(mundos / "MundoCopia") == before

    def test_export_rejects_symlink_inside_world(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        world = _build_world(mundos, "MundoPrueba")
        outside = tmp_path / "secreto.txt"
        outside.write_text("no exportar", encoding="utf-8")
        (world / "lore" / "enlace.md").symlink_to(outside)
        before = _tree_snapshot(world)
        archive = tmp_path / "pkg.zip"

        with pytest.raises(wp.UnsafePackageError):
            wp.export_world_package(
                mundos, "MundoPrueba", archive, app_version="1.2.3")

        assert _tree_snapshot(world) == before
        assert not archive.exists()

    def test_export_missing_world_raises(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        with pytest.raises(wp.WorldNotFoundError):
            wp.export_world_package(
                mundos, "NoExiste", tmp_path / "pkg.zip", app_version="dev")


# ---------------------------------------------------------------------------
# Inspect
# ---------------------------------------------------------------------------


class TestInspectWorldPackage:
    def test_inspect_native_returns_metadata_and_collides(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        _build_world(mundos, "MundoPrueba")
        archive = tmp_path / "pkg.zip"
        wp.export_world_package(
            mundos, "MundoPrueba", archive, app_version="2.0.0")

        result = wp.inspect_world_package(archive, mundos_dir=mundos)
        assert result["source"] == "package"
        assert result["world_name"] == "MundoPrueba"
        assert result["suggested_name"] == "MundoPrueba"
        assert result["app_version"] == "2.0.0"
        assert result["created_at"].endswith("Z")
        assert result["layers"] == ["world"]
        assert result["counts"] == BASE_COUNTS
        assert result["files_count"] == BASE_COUNTS["total"]
        assert result["bytes"] == archive.stat().st_size
        assert result["collides"] is True

        # Case-insensitive collision.
        other = tmp_path / "other-mundos"
        other.mkdir()
        (other / "mundoprueba").mkdir()
        result2 = wp.inspect_world_package(archive, mundos_dir=other)
        assert result2["suggested_name"] == "MundoPrueba"
        assert result2["collides"] is True

    def test_inspect_sanitizes_unsafe_name_and_falls_back_to_zip_stem(
            self, tmp_path: Path):
        archive = tmp_path / "mundo raro.zip"
        files = {"lore/a.md": b"# A\n"}
        _write_native_zip(archive, files, world_name="Mundo raro")
        result = wp.inspect_world_package(archive)
        assert result["world_name"] == "Mundo raro"
        assert wp.normalize_world_name(result["suggested_name"]) is not None
        assert result["suggested_name"]

        reserved = tmp_path / "paquete-limpio.zip"
        _write_native_zip(reserved, files, world_name="Ideas")
        result2 = wp.inspect_world_package(reserved)
        assert result2["world_name"] == "Ideas"
        # Reserved/invalid name falls back to the sanitized zip stem.
        assert result2["suggested_name"] == "paquete-limpio"
        assert wp.normalize_world_name(result2["suggested_name"]) is not None

    def test_inspect_legacy_marescalia_shape(self, tmp_path: Path):
        archive = tmp_path / "marescalia-ciudad-de-las-mareas.zip"
        _legacy_zip(archive)
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        result = wp.inspect_world_package(archive, mundos_dir=mundos)
        assert result["source"] == "legacy"
        assert result["world_name"] == "Marescalia"
        assert result["suggested_name"] == "Marescalia"
        assert result["app_version"] is None
        assert result["created_at"] is None
        assert result["layers"] == ["world"]
        assert result["counts"] == {
            "lore": 2, "personajes": 0, "referencias": 0,
            "media": 1, "total": 4,
        }
        assert result["files_count"] == 4
        assert result["bytes"] == archive.stat().st_size
        assert result["collides"] is False

    def test_inspect_rejects_legacy_zip_without_world_root(self, tmp_path: Path):
        archive = tmp_path / "solo-docs.zip"
        _write_zip(archive, {"LEEME.md": b"no hay mundo\n"})
        with pytest.raises(wp.InvalidPackageError):
            wp.inspect_world_package(archive)

    def test_inspect_rejects_native_missing_world_root(self, tmp_path: Path):
        archive = tmp_path / "vacio.zip"
        manifest = _native_manifest({})
        _write_zip(archive, {"manifest.json": json.dumps(manifest).encode()})
        with pytest.raises(wp.InvalidPackageError):
            wp.inspect_world_package(archive)

    def test_inspect_rejects_native_shaped_zip_without_manifest(
            self, tmp_path: Path):
        archive = tmp_path / "sin-manifiesto.zip"
        _write_zip(archive, {"world/lore/a.md": b"# A\n"})
        with pytest.raises(wp.InvalidPackageError):
            wp.inspect_world_package(archive)


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


class TestImportWorldPackage:
    def test_import_staging_does_not_use_mkdtemp(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        """Windows mkdtemp creates a protected DACL owned by the creating
        token; an elevated first run (installer-launched app) then left the
        renamed world unreadable for the later non-elevated app (WinError 5,
        /health 500). Staging must inherit the parent folder's ACL."""
        mundos = tmp_path / "mundos"
        _build_world(mundos, "Origen")
        archive = tmp_path / "pkg.zip"
        wp.export_world_package(mundos, "Origen", archive, app_version="dev")

        def _fail_mkdtemp(*args, **kwargs):
            raise AssertionError(
                "import staging must not use tempfile.mkdtemp (restricted ACL on Windows)"
            )

        monkeypatch.setattr(wp.tempfile, "mkdtemp", _fail_mkdtemp)
        result = wp.import_world_package(archive, mundos, "Destino")

        assert result["status"] == "created"
        assert (mundos / "Destino" / "lore").is_dir()

    def test_import_retries_transient_publish_rename(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        """A brief sharing violation on the publish rename (antivirus or the
        search indexer holding a freshly extracted file on Windows) must be
        retried instead of failing the import."""
        mundos = tmp_path / "mundos"
        _build_world(mundos, "Origen")
        archive = tmp_path / "pkg.zip"
        wp.export_world_package(mundos, "Origen", archive, app_version="dev")
        real_rename = os.rename
        calls = {"n": 0}

        def flaky_rename(src, dst):
            calls["n"] += 1
            if calls["n"] == 1:
                raise PermissionError("WinError 32: sharing violation")
            return real_rename(src, dst)

        monkeypatch.setattr(wp.os, "rename", flaky_rename)
        monkeypatch.setattr(wp.time, "sleep", lambda _seconds: None)
        result = wp.import_world_package(archive, mundos, "Destino")

        assert result["status"] == "created"
        assert calls["n"] == 2
        assert (mundos / "Destino" / "lore").is_dir()

    @pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits only")
    def test_import_staging_is_private_on_posix(self, tmp_path: Path):
        staging = wp._make_staging_dir(tmp_path)
        assert stat.S_IMODE(staging.stat().st_mode) == 0o700

    def test_collision_rejected_without_mutation(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        _build_world(mundos, "MundoPrueba")
        archive = tmp_path / "pkg.zip"
        wp.export_world_package(
            mundos, "MundoPrueba", archive, app_version="dev")
        before = _tree_snapshot(mundos)

        with pytest.raises(wp.WorldNameCollisionError):
            wp.import_world_package(archive, mundos, "MundoPrueba")

        assert _tree_snapshot(mundos) == before
        assert _pkg_temp_entries(mundos) == []

    @pytest.mark.parametrize("name", ["mundoprueba", "MUNDOPRUEBA"])
    def test_collision_is_case_insensitive(self, tmp_path: Path, name: str):
        mundos = tmp_path / "mundos"
        _build_world(mundos, "MundoPrueba")
        archive = tmp_path / "pkg.zip"
        wp.export_world_package(mundos, "MundoPrueba", archive, app_version="dev")
        before = _tree_snapshot(mundos)
        with pytest.raises(wp.WorldNameCollisionError):
            wp.import_world_package(archive, mundos, name)
        assert _tree_snapshot(mundos) == before

    @pytest.mark.parametrize("existing_kind", ["file", "symlink"])
    def test_collision_with_non_world_entry_rejected_without_mutation(
            self, tmp_path: Path, existing_kind: str):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        if existing_kind == "file":
            (mundos / "Archivo").write_text("no tocar", encoding="utf-8")
        else:
            target = tmp_path / "afuera"
            target.mkdir()
            (mundos / "Archivo").symlink_to(target)
        archive = tmp_path / "pkg.zip"
        _write_native_zip(archive, {"lore/a.md": b"# A\n"})
        before = _tree_snapshot(mundos)
        with pytest.raises(wp.WorldNameCollisionError):
            wp.import_world_package(archive, mundos, "archivo")
        assert _tree_snapshot(mundos) == before
        assert _pkg_temp_entries(mundos) == []

    def test_import_leaves_current_and_existing_worlds_untouched(
            self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        _build_world(mundos, "MundoPrueba")
        actual = _build_world(mundos, "Actual")
        archive = tmp_path / "pkg.zip"
        wp.export_world_package(
            mundos, "MundoPrueba", archive, app_version="dev")
        original_before = _tree_snapshot(mundos / "MundoPrueba")
        actual_before = _tree_snapshot(actual)

        result = wp.import_world_package(
            archive, mundos, "MundoNuevo", app_version="dev")

        assert result["status"] == "created"
        assert result["name"] == "MundoNuevo"
        assert result["counts"] == BASE_COUNTS
        assert _tree_snapshot(mundos / "MundoPrueba") == original_before
        assert _tree_snapshot(actual) == actual_before
        assert _tree_snapshot(mundos / "MundoNuevo") == original_before
        assert _pkg_temp_entries(mundos) == []

    def test_same_package_imported_twice_creates_independent_worlds(
            self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        _build_world(mundos, "MundoPrueba")
        archive = tmp_path / "pkg.zip"
        wp.export_world_package(
            mundos, "MundoPrueba", archive, app_version="dev")
        source_before = _tree_snapshot(mundos / "MundoPrueba")

        wp.import_world_package(archive, mundos, "CopiaUno", app_version="dev")
        wp.import_world_package(archive, mundos, "CopiaDos", app_version="dev")

        one = mundos / "CopiaUno"
        two = mundos / "CopiaDos"
        assert _tree_snapshot(one) == source_before
        assert _tree_snapshot(two) == source_before
        assert _tree_snapshot(mundos / "MundoPrueba") == source_before

        # Mutating one parallel world never leaks to the sibling or source.
        (one / "lore" / "entrada.md").write_text("# Cambiado\n", encoding="utf-8")
        assert (two / "lore" / "entrada.md").read_text(encoding="utf-8") == (
            "# Entrada\n\nContenido.\n")
        assert _tree_snapshot(mundos / "MundoPrueba") == source_before

    def test_import_legacy_marescalia_zip_creates_new_world(
            self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "marescalia.zip"
        _legacy_zip(archive)

        result = wp.import_world_package(
            archive, mundos, "MarescaliaNueva", app_version="dev")

        assert result == {
            "status": "created",
            "name": "MarescaliaNueva",
            "counts": {
                "lore": 2, "personajes": 0, "referencias": 0,
                "media": 1, "total": 4,
            },
        }
        root = mundos / "MarescaliaNueva"
        assert (root / "lore" / "a.md").read_bytes() == b"# A\n"
        assert (root / "lore" / "b.md").read_bytes() == b"# B\n"
        assert (root / "wiki" / "media" / "mapa.png").read_bytes() == b"PNG"
        assert (root / "conflictos" / "c.json").read_bytes() == b"{}\n"
        # Wrapper/outer docs are ignored; they never leak into the new world.
        assert not (root / "LEEME.md").exists()
        assert not (root / "CREDITOS.md").exists()
        assert not (root / "marescalia-ciudad-de-las-mareas").exists()
        assert _pkg_temp_entries(mundos) == []

    @pytest.mark.parametrize(
        "replacement",
        [
            b"# Z\n",           # same size, wrong sha256
            b"# Contenido cambiado\n",  # wrong size and sha256
        ],
    )
    def test_checksum_or_size_mismatch_rejected_before_publish(
            self, tmp_path: Path, replacement: bytes):
        mundos = tmp_path / "mundos"
        actual = _build_world(mundos, "Actual")
        files = {"lore/a.md": b"# A\n"}
        good = tmp_path / "good.zip"
        _write_native_zip(good, files)
        tampered = tmp_path / "tampered.zip"
        _rewrite_zip_entry(good, tampered, "world/lore/a.md", replacement)
        before = _tree_snapshot(mundos)
        actual_before = _tree_snapshot(actual)

        with pytest.raises((wp.ChecksumMismatchError, wp.InvalidPackageError)):
            wp.import_world_package(tampered, mundos, "Nuevo")

        assert not (mundos / "Nuevo").exists()
        assert _tree_snapshot(mundos) == before
        assert _tree_snapshot(actual) == actual_before
        assert _pkg_temp_entries(mundos) == []

    @pytest.mark.parametrize(
        "bad_path",
        [
            "../evil.md",
            "/abs/evil.md",
            "Marescalia\\lore\\evil.md",
            "Marescalia/lore/../../evil.md",
        ],
    )
    def test_traversal_absolute_backslash_rejected(
            self, tmp_path: Path, bad_path: str):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "unsafe.zip"
        _write_zip(archive, {
            "Marescalia/lore/a.md": b"# A\n",
            bad_path: b"evil",
        })
        before = _tree_snapshot(mundos)
        with pytest.raises((wp.UnsafePackageError, wp.InvalidPackageError)):
            wp.import_world_package(archive, mundos, "Nuevo")
        assert _tree_snapshot(mundos) == before
        assert _pkg_temp_entries(mundos) == []

    def test_entry_name_with_nul_rejected(self):
        with pytest.raises(wp.UnsafePackageError):
            wp._normalize_entry_name("Marescalia/lore/bad\x00.md")

    def test_symlink_zip_entry_rejected(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "symlink.zip"
        _write_zip(
            archive,
            {"Marescalia/lore/a.md": b"# A\n"},
            symlinks={"Marescalia/lore/link.md": "/etc/passwd"},
        )
        with pytest.raises(wp.UnsafePackageError):
            wp.import_world_package(archive, mundos, "Nuevo")
        assert not (mundos / "Nuevo").exists()
        assert _pkg_temp_entries(mundos) == []

    def test_zip_bomb_ratio_rejected(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "ratio.zip"
        _write_zip(archive, {
            "Marescalia/lore/bomb.md": b"\x00" * (5 * 1024 * 1024),
        })
        with pytest.raises(wp.PackageTooLargeError):
            wp.import_world_package(archive, mundos, "Nuevo")
        assert not (mundos / "Nuevo").exists()
        assert _pkg_temp_entries(mundos) == []

    def test_zip_entry_count_over_limit_rejected(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "many.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            for i in range(10_001):
                zf.writestr(f"f/{i}.txt", b"")
        with pytest.raises(wp.PackageTooLargeError):
            wp.import_world_package(archive, mundos, "Nuevo")
        assert not (mundos / "Nuevo").exists()

    def test_zip_depth_over_limit_rejected(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "deep.zip"
        deep = "/".join(["d"] * 17) + "/leaf.md"
        _write_zip(archive, {deep: b"x"})
        with pytest.raises(wp.PackageTooLargeError):
            wp.import_world_package(archive, mundos, "Nuevo")
        assert not (mundos / "Nuevo").exists()

    def test_native_entries_outside_manifest_and_world_rejected(
            self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "extra.zip"
        files = {"lore/a.md": b"# A\n"}
        manifest = _native_manifest(files)
        _write_zip(archive, {
            "manifest.json": json.dumps(manifest).encode("utf-8"),
            "world/lore/a.md": b"# A\n",
            "LEEME.md": b"fuera de layout",
        })
        with pytest.raises((wp.InvalidPackageError, wp.UnsafePackageError)):
            wp.import_world_package(archive, mundos, "Nuevo")
        assert not (mundos / "Nuevo").exists()

    @pytest.mark.parametrize(
        "bad_name",
        [
            "", "   ", "../escape", "a/b", "_oculto",
            ".dot", "Ideas", "trash", "***",
        ],
    )
    def test_invalid_destination_name_rejected(
            self, tmp_path: Path, bad_name: str):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "pkg.zip"
        _write_native_zip(archive, {"lore/a.md": b"# A\n"})
        before = _tree_snapshot(mundos)
        with pytest.raises(wp.InvalidWorldNameError):
            wp.import_world_package(archive, mundos, bad_name)
        assert _tree_snapshot(mundos) == before
        assert _pkg_temp_entries(mundos) == []

    def test_friendly_destination_name_is_normalized(self, tmp_path: Path):
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "pkg.zip"
        _write_native_zip(archive, {"lore/a.md": b"# A\n"})
        result = wp.import_world_package(archive, mundos, "Mundo Copia")
        assert result["name"] == "mundo-copia"
        assert (mundos / "mundo-copia" / "lore" / "a.md").is_file()
        assert _pkg_temp_entries(mundos) == []

    def test_staging_cleaned_when_publish_collides_after_extract(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        """A failure during/after extraction must not leave staging behind."""
        mundos = tmp_path / "mundos"
        mundos.mkdir()
        archive = tmp_path / "pkg.zip"
        _write_native_zip(archive, {"lore/a.md": b"# A\n"})

        real_rename = os.rename

        def boom_rename(src, dst):
            raise OSError("rename failed")

        monkeypatch.setattr(wp.os, "rename", boom_rename)
        with pytest.raises(wp.PackageIOError):
            wp.import_world_package(archive, mundos, "Nuevo")
        assert not (mundos / "Nuevo").exists()
        assert _pkg_temp_entries(mundos) == []


# ---------------------------------------------------------------------------
# HTTP routes
# ---------------------------------------------------------------------------


@pytest.fixture()
def route_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Hermetic TestClient with MUNDOS_DIR/PROJECT_ROOT/STATE_DIR seams."""
    mundos = tmp_path / "mundos"
    mundos.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(api_server, "MUNDOS_DIR", mundos)
    monkeypatch.setattr(api_server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(api_server, "STATE_DIR", state)
    monkeypatch.delenv("DEMIURGOS_AUTH_MODE", raising=False)
    api_server._LOCAL_STATE = None
    api_server._graph_indices.clear()
    api_server._relation_plans.clear()
    with api_server._local_session_lock:
        api_server._local_sessions.clear()
    client = TestClient(api_server.app, client=("127.0.0.1", 50000))
    yield client, mundos, state
    api_server._LOCAL_STATE = None


def _set_vault_enabled() -> None:
    registry = api_server._local_state()
    state = registry.snapshot()
    state.setdefault("capabilities", {})["vault"] = {
        "enabled": True, "reauth_interval_d": 14,
    }
    registry.atomic_commit(state)


def _spool_dir(state: Path) -> Path:
    return state / "world-package-spool"


def test_export_route_downloads_zip_with_utc_date_and_cleans_spool(
        route_env, monkeypatch: pytest.MonkeyPatch):
    client, mundos, state = route_env
    world = _build_world(mundos, "MundoPrueba")
    before = _tree_snapshot(world)
    monkeypatch.setenv("DEMIURGOS_APP_VERSION", "9.9.9")

    resp = client.get("/api/worlds/MundoPrueba/package")

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/zip")
    disposition = resp.headers["content-disposition"]
    assert "attachment" in disposition
    match = re.search(r"MundoPrueba-(\d{4}-\d{2}-\d{2})\.zip", disposition)
    assert match, disposition
    assert match.group(1) == datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["format"] == "demiurgos.world-package"
        assert manifest["world"]["name"] == "MundoPrueba"
        assert manifest["world"]["counts"] == BASE_COUNTS
        assert manifest["app_version"] == "9.9.9"
        assert "world/lore/entrada.md" in zf.namelist()
    assert _tree_snapshot(world) == before
    # Background task removed the spooled zip after serving.
    spool = _spool_dir(state)
    assert not spool.exists() or not any(spool.iterdir())


def test_export_route_missing_world_returns_404(route_env):
    client, _, _ = route_env
    resp = client.get("/api/worlds/NoExiste/package")
    assert resp.status_code == 404


def test_inspect_and_import_route_flow(route_env, tmp_path: Path):
    client, mundos, state = route_env
    world = _build_world(mundos, "MundoPrueba")
    source_before = _tree_snapshot(world)
    archive = tmp_path / "Mi Mundo.zip"
    wp.export_world_package(
        mundos, "MundoPrueba", archive, app_version="7.7.7")
    payload = archive.read_bytes()

    inspected = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("Mi Mundo.zip", payload, "application/zip")},
    )
    assert inspected.status_code == 200, inspected.text
    body = inspected.json()
    assert re.fullmatch(r"[0-9a-f]{32}", body["package_id"])
    assert body["source"] == "package"
    assert body["world_name"] == "MundoPrueba"
    assert body["suggested_name"] == "MundoPrueba"
    assert body["collides"] is True
    assert body["app_version"] == "7.7.7"
    assert body["layers"] == ["world"]
    assert body["counts"] == BASE_COUNTS
    assert body["files_count"] == BASE_COUNTS["total"]
    assert body["bytes"] == len(payload)
    spool_file = _spool_dir(state) / f"{body['package_id']}.zip"
    assert spool_file.read_bytes() == payload

    imported = client.post(
        "/api/worlds/package/import",
        json={"package_id": body["package_id"], "name": "MundoCopia"},
    )
    assert imported.status_code == 201, imported.text
    assert imported.json() == {
        "status": "created",
        "name": "MundoCopia",
        "counts": BASE_COUNTS,
    }
    assert not spool_file.exists()
    assert _tree_snapshot(world) == source_before
    assert _tree_snapshot(mundos / "MundoCopia") == source_before
    assert _pkg_temp_entries(mundos) == []


def test_inspect_route_accepts_legacy_zip(route_env, tmp_path: Path):
    client, mundos, state = route_env
    archive = tmp_path / "marescalia.zip"
    _legacy_zip(archive)
    resp = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("marescalia.zip", archive.read_bytes(),
                        "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "legacy"
    assert body["world_name"] == "Marescalia"
    assert body["suggested_name"] == "Marescalia"
    assert body["app_version"] is None
    assert body["counts"] == {
        "lore": 2, "personajes": 0, "referencias": 0,
        "media": 1, "total": 4,
    }
    spool_file = _spool_dir(state) / f"{body['package_id']}.zip"
    assert spool_file.exists()

    imported = client.post(
        "/api/worlds/package/import",
        json={"package_id": body["package_id"], "name": "MarescaliaNueva"},
    )
    assert imported.status_code == 201, imported.text
    assert not spool_file.exists()
    assert (mundos / "MarescaliaNueva" / "lore" / "a.md").is_file()


def test_import_route_collision_returns_409_and_keeps_spool_for_retry(
        route_env, tmp_path: Path):
    client, mundos, state = route_env
    world = _build_world(mundos, "MundoPrueba")
    archive = tmp_path / "pkg.zip"
    wp.export_world_package(mundos, "MundoPrueba", archive, app_version="dev")
    inspected = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("pkg.zip", archive.read_bytes(), "application/zip")},
    ).json()
    before = _tree_snapshot(mundos)
    world_before = _tree_snapshot(world)
    package_id = inspected["package_id"]

    resp = client.post(
        "/api/worlds/package/import",
        json={"package_id": package_id, "name": "MundoPrueba"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == "Ya existe un mundo con ese nombre."
    # A name refusal is retryable with the same spooled upload.
    assert (_spool_dir(state) / f"{package_id}.zip").exists()
    assert _tree_snapshot(mundos) == before
    assert _tree_snapshot(world) == world_before
    assert _pkg_temp_entries(mundos) == []

    retried = client.post(
        "/api/worlds/package/import",
        json={"package_id": package_id, "name": "MundoPruebaCopia"},
    )
    assert retried.status_code == 201, retried.text
    assert not (_spool_dir(state) / f"{package_id}.zip").exists()
    assert (mundos / "MundoPruebaCopia" / "lore" / "entrada.md").is_file()
    assert _tree_snapshot(world) == world_before


def test_import_route_invalid_name_returns_400_and_keeps_spool_for_retry(
        route_env, tmp_path: Path):
    client, mundos, state = route_env
    archive = tmp_path / "pkg.zip"
    _write_native_zip(archive, {"lore/a.md": b"# A\n"})
    inspected = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("pkg.zip", archive.read_bytes(), "application/zip")},
    ).json()
    package_id = inspected["package_id"]
    before = _tree_snapshot(mundos)

    resp = client.post(
        "/api/worlds/package/import",
        json={"package_id": package_id, "name": "Ideas"},
    )
    assert resp.status_code == 400
    assert (_spool_dir(state) / f"{package_id}.zip").exists()
    assert _tree_snapshot(mundos) == before

    retried = client.post(
        "/api/worlds/package/import",
        json={"package_id": package_id, "name": "Nuevo"},
    )
    assert retried.status_code == 201, retried.text
    assert not (_spool_dir(state) / f"{package_id}.zip").exists()
    assert (mundos / "Nuevo" / "lore" / "a.md").is_file()


def test_import_route_transient_io_error_logs_cause_and_keeps_spool(
        route_env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog):
    client, mundos, state = route_env
    archive = tmp_path / "pkg.zip"
    _write_native_zip(archive, {"lore/a.md": b"# A\n"})
    inspected = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("pkg.zip", archive.read_bytes(), "application/zip")},
    ).json()
    package_id = inspected["package_id"]
    real_import = wp.import_world_package
    failures = {"n": 0}

    def flaky_import(*args, **kwargs):
        failures["n"] += 1
        if failures["n"] == 1:
            raise wp.PackageIOError(
                "No se pudo publicar el mundo importado: WinError 32"
            )
        return real_import(*args, **kwargs)

    monkeypatch.setattr(wp, "import_world_package", flaky_import)
    with caplog.at_level(logging.WARNING, logger="demiurgos-api"):
        failed = client.post(
            "/api/worlds/package/import",
            json={"package_id": package_id, "name": "Nuevo"},
        )
    assert failed.status_code == 500
    # The real cause reaches the backend log, not only the generic status copy.
    assert "WinError 32" in caplog.text
    # A transient IO failure is retryable with the same spooled upload.
    assert (_spool_dir(state) / f"{package_id}.zip").exists()
    assert not (mundos / "Nuevo").exists()

    retried = client.post(
        "/api/worlds/package/import",
        json={"package_id": package_id, "name": "Nuevo"},
    )
    assert retried.status_code == 201, retried.text
    assert not (_spool_dir(state) / f"{package_id}.zip").exists()
    assert (mundos / "Nuevo" / "lore" / "a.md").is_file()


@pytest.mark.parametrize("package_id", ["", "abc", "../x", "A" * 32, "g" * 32])
def test_import_route_invalid_package_id_returns_400(route_env, package_id):
    client, _, _ = route_env
    resp = client.post(
        "/api/worlds/package/import",
        json={"package_id": package_id, "name": "Nuevo"},
    )
    assert resp.status_code == 400


def test_import_route_missing_package_id_returns_400(route_env):
    client, _, _ = route_env
    resp = client.post("/api/worlds/package/import", json={"name": "Nuevo"})
    assert resp.status_code == 400


def test_import_route_missing_spool_returns_404(route_env):
    client, _, _ = route_env
    resp = client.post(
        "/api/worlds/package/import",
        json={"package_id": "0" * 32, "name": "Nuevo"},
    )
    assert resp.status_code == 404


def test_inspect_route_rejects_garbage_and_cleans_spool(route_env):
    client, _, state = route_env
    resp = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("bad.zip", b"no es un zip", "application/zip")},
    )
    assert resp.status_code in (400, 422, 413)
    spool = _spool_dir(state)
    assert not spool.exists() or not any(spool.iterdir())


def test_inspect_route_upload_over_limit_returns_413_and_cleans_spool(
        route_env, monkeypatch: pytest.MonkeyPatch):
    client, _, state = route_env
    monkeypatch.setattr(wp, "MAX_PACKAGE_UPLOAD_BYTES", 16)
    resp = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("grande.zip", b"x" * 64, "application/zip")},
    )
    assert resp.status_code == 413
    spool = _spool_dir(state)
    assert not spool.exists() or not any(spool.iterdir())


def test_routes_fail_closed_when_vault_active_without_principal(
        route_env, tmp_path: Path):
    client, mundos, state = route_env
    _build_world(mundos, "MundoPrueba")
    archive = tmp_path / "pkg.zip"
    wp.export_world_package(mundos, "MundoPrueba", archive, app_version="dev")
    _set_vault_enabled()

    inspect = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("pkg.zip", archive.read_bytes(), "application/zip")},
    )
    assert inspect.status_code == 401
    imported = client.post(
        "/api/worlds/package/import",
        json={"package_id": "0" * 32, "name": "Nuevo"},
    )
    assert imported.status_code == 401
    exported = client.get("/api/worlds/MundoPrueba/package")
    assert exported.status_code == 401
    assert not (_spool_dir(state).exists()
                and any(_spool_dir(state).iterdir()))


def test_routes_accept_existing_principal_when_vault_active(
        route_env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client, mundos, state = route_env
    _build_world(mundos, "MundoPrueba")
    archive = tmp_path / "pkg.zip"
    wp.export_world_package(mundos, "MundoPrueba", archive, app_version="dev")
    _set_vault_enabled()
    monkeypatch.setattr(
        api_server, "_resolve_principal",
        lambda request: api_server.EditPrincipal("tester"),
    )

    exported = client.get("/api/worlds/MundoPrueba/package")
    assert exported.status_code == 200, exported.text
    inspected = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("pkg.zip", archive.read_bytes(), "application/zip")},
    )
    assert inspected.status_code == 200, inspected.text
    package_id = inspected.json()["package_id"]
    imported = client.post(
        "/api/worlds/package/import",
        json={"package_id": package_id, "name": "MundoParalelo"},
    )
    assert imported.status_code == 201, imported.text
    assert (mundos / "MundoParalelo" / "lore" / "entrada.md").is_file()


def test_import_route_checksum_mismatch_returns_422_and_cleans(
        route_env, tmp_path: Path):
    client, mundos, state = route_env
    world = _build_world(mundos, "MundoPrueba")
    good = tmp_path / "good.zip"
    _write_native_zip(good, {"lore/a.md": b"# A\n"})
    tampered = tmp_path / "tampered.zip"
    _rewrite_zip_entry(good, tampered, "world/lore/a.md", b"# B\n")
    inspected = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("tampered.zip", tampered.read_bytes(),
                        "application/zip")},
    )
    assert inspected.status_code == 200, inspected.text
    package_id = inspected.json()["package_id"]
    before = _tree_snapshot(mundos)
    world_before = _tree_snapshot(world)

    resp = client.post(
        "/api/worlds/package/import",
        json={"package_id": package_id, "name": "Nuevo"},
    )
    assert resp.status_code == 422, resp.text
    assert not (_spool_dir(state) / f"{package_id}.zip").exists()
    assert _tree_snapshot(mundos) == before
    assert _tree_snapshot(world) == world_before
    assert not (mundos / "Nuevo").exists()
    assert _pkg_temp_entries(mundos) == []


def test_existing_world_listing_route_unchanged(route_env):
    client, mundos, _ = route_env
    _build_world(mundos, "MundoPrueba")
    resp = client.get("/api/worlds")
    assert resp.status_code == 200
    assert [w["name"] for w in resp.json()] == ["MundoPrueba"]


def test_onboarding_status_after_import_matches_create_world(
        route_env, tmp_path: Path):
    client, mundos, state = route_env
    reg = api_server._local_state()
    st = reg.snapshot()
    st.setdefault("onboarding", {})["completed_steps"] = [
        "step0", "account", "content_folder",
    ]
    st["onboarding"]["completed"] = False
    st["onboarding"]["current_step"] = "world"
    reg.atomic_commit(st)
    archive = tmp_path / "onboard.zip"
    _write_native_zip(archive, {"lore/a.md": b"# A\n"})
    inspected = client.post(
        "/api/worlds/package/inspect",
        files={"file": ("onboard.zip", archive.read_bytes(), "application/zip")},
    ).json()
    resp = client.post(
        "/api/worlds/package/import",
        json={"package_id": inspected["package_id"], "name": "OnboardImport"},
    )
    assert resp.status_code == 201, resp.text
    status = client.get("/api/onboarding/status").json()
    assert status["completed"] is True
    assert "world" in status["completed_steps"]
    assert "ready" in status["completed_steps"]
    assert status["blocking_pending"] == []
    assert reg.snapshot()["capabilities"]["world"] == "configured"


def test_legacy_root_sections_ignore_leeme_creditos(tmp_path: Path):
    archive = tmp_path / "rootlegacy.zip"
    _write_zip(archive, {
        "lore/a.md": b"# A\n",
        "personajes/b.md": b"# B\n",
        "LEEME.md": b"leeme",
        "CREDITOS.md": b"creditos",
    })
    mundos = tmp_path / "mundos"
    mundos.mkdir()
    wp.import_world_package(archive, mundos, "RootLegacy")
    assert not (mundos / "RootLegacy" / "LEEME.md").exists()
    assert not (mundos / "RootLegacy" / "CREDITOS.md").exists()
    assert (mundos / "RootLegacy" / "lore" / "a.md").is_file()


@pytest.mark.parametrize("bad_name", ["world/lore/a:b.md", "world/lore/x. ", "world/lore/x./a.md"])
def test_package_rejects_windows_unsafe_segments(tmp_path: Path, bad_name: str):
    archive = tmp_path / "badseg.zip"
    _write_zip(archive, {bad_name: b"# X\n"})
    with pytest.raises(wp.UnsafePackageError):
        wp.inspect_world_package(archive)
