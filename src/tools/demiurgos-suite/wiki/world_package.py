# -*- coding: utf-8 -*-
"""World package (Paquete de mundo) — export/import a complete world as zip.

Format (``demiurgos.world-package`` schema 1):
- ``manifest.json`` — format/schema/app version, UTC ``created_at``, world name
  and counts, ``layers: ["world"]``, and every file's ``path``/``sha256``/``size``.
- ``world/`` — the complete world directory contents, including internal
  workshop state (``.history``, ``.papelera``, ``.relations``, ``.edits``,
  ``.conflicts``), ``conflictos/``, ``_order.json``, media, and empty dirs.

Import ALWAYS creates a NEW world: it never writes, merges or replaces an
existing/current world. Extraction is bounded and staged in a hidden temp
directory under ``mundos/``, verified against the manifest, then published with
a single ``os.rename``. Legacy simple zips (no root ``manifest.json``, e.g. a
Marescalia-shaped export) are also accepted and published as a new world.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from import_intake import (
    ZIP_MAX_DEPTH,
    ZIP_MAX_ENTRIES,
    ZIP_MAX_ENTRY_SIZE,
    ZIP_MAX_RATIO,
    ZIP_MIN_COMPRESSED_ENTRY,
)
from import_models import MAX_FILE_BYTES, MAX_JOB_AGGREGATE_BYTES
from world_authority import RESERVED_NAMES, normalize_world_name

PACKAGE_FORMAT = "demiurgos.world-package"
PACKAGE_SCHEMA_VERSION = 1
PACKAGE_LAYERS = ("world",)
COLLISION_MESSAGE = "Ya existe un mundo con ese nombre."
INVALID_NAME_MESSAGE = "El nombre del mundo no es válido."

# Upload cap for the router's streamed multipart upload (matches the aggregate
# import bound; individual zip entries are additionally bounded per-file).
MAX_PACKAGE_UPLOAD_BYTES = MAX_JOB_AGGREGATE_BYTES
MAX_MANIFEST_BYTES = 16 * 1024 * 1024

_EXTRACT_CHUNK = 64 * 1024
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
_RESERVED_IMPORT_NAMES = frozenset(set(RESERVED_NAMES) | {"trash"})

# Legacy world folders are recognized by canonical section directories.
_LEGACY_SECTION_DIRS = frozenset(
    {"lore", "personajes", "referencias", "sagas", "wiki"}
)
# Outer documentation shipped beside a legacy world folder; never world content.
_LEGACY_ROOT_DOCS = frozenset({"leeme.md", "creditos.md"})


class WorldPackageError(Exception):
    """Base class for world package export/import failures."""


class InvalidPackageError(WorldPackageError):
    """The archive or manifest is malformed / not a supported package."""


class UnsafePackageError(WorldPackageError):
    """Unsafe path, symlink or special entry detected in a package/world."""


class PackageTooLargeError(WorldPackageError):
    """A size, count, depth, ratio or aggregate bound was exceeded."""


class ChecksumMismatchError(WorldPackageError):
    """A manifest file's size or sha256 does not match the archive bytes."""


class InvalidWorldNameError(WorldPackageError):
    """The requested destination world name is not a valid safe name."""


class WorldNameCollisionError(WorldPackageError):
    """A world (or any root entry) with the destination name already exists."""


class WorldNotFoundError(WorldPackageError):
    """The source world for export does not exist."""


class PackageIOError(WorldPackageError):
    """An unexpected filesystem failure while reading/writing the package."""


@dataclass(frozen=True)
class _ZipEntry:
    info: zipfile.ZipInfo
    name: str
    is_dir: bool
    size: int
    compressed: int


@dataclass(frozen=True)
class _ArchiveInfo:
    source: str                    # "package" | "legacy"
    world_name: str
    app_version: str | None
    created_at: str | None
    layers: list[str]
    counts: dict[str, int]
    files_count: int
    bytes: int
    world_root_prefix: str         # "world" for native; legacy prefix or ""
    manifest_files: dict[str, tuple[str, int]] | None = None


# ---------------------------------------------------------------------------
# Counts / naming helpers
# ---------------------------------------------------------------------------


def _counts_from_paths(relpaths: Iterable[str]) -> dict[str, int]:
    """World counts from paths relative to the world root."""
    lore = personajes = referencias = media = total = 0
    for rel in relpaths:
        total += 1
        if rel.endswith(".md"):
            if rel.startswith("lore/"):
                lore += 1
            elif rel.startswith("personajes/"):
                personajes += 1
            elif rel.startswith("referencias/"):
                referencias += 1
        if rel.startswith("wiki/media/"):
            media += 1
    return {
        "lore": lore,
        "personajes": personajes,
        "referencias": referencias,
        "media": media,
        "total": total,
    }


def _sanitize_name(raw: str | None) -> str:
    """Return a safe world name derived from *raw*, or '' when impossible."""
    if not isinstance(raw, str):
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", raw.strip())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    cleaned = cleaned.lstrip("_")
    if not cleaned:
        return ""
    if cleaned in _RESERVED_IMPORT_NAMES:
        return ""
    if normalize_world_name(cleaned) is None:
        return ""
    return cleaned


def _suggested_name(
    raw_world_name: str,
    archive: Path,
    source_name: str | None = None,
) -> str:
    candidate = _sanitize_name(raw_world_name)
    if candidate:
        return candidate
    # Fall back to the archive/source filename stem sanitized, or "".
    source = source_name if source_name is not None else archive.name
    try:
        if isinstance(source, str) and source:
            leaf = re.split(r"[\\/]", source)[-1]
            stem = Path(leaf).stem
        else:
            stem = ""
    except (TypeError, ValueError):
        stem = ""
    return _sanitize_name(stem)


def _collides(mundos_dir: Path | None, name: str) -> bool:
    """Case-insensitive collision against ANY root entry (dir/file/symlink)."""
    if not name or mundos_dir is None:
        return False
    root = Path(mundos_dir)
    try:
        if not root.is_dir():
            return False
        wanted = name.casefold()
        return any(entry.name.casefold() == wanted for entry in root.iterdir())
    except OSError:
        return False


def _resolve_world_dir(mundos_dir: Path, world_name: str) -> Path:
    if not isinstance(world_name, str) or not world_name:
        raise WorldNotFoundError("Mundo no encontrado")
    if world_name in {".", ".."} or "\\" in world_name or "/" in world_name:
        raise WorldNotFoundError("Mundo no encontrado")
    if "\x00" in world_name:
        raise WorldNotFoundError("Mundo no encontrado")
    if world_name.startswith((".", "_")) or world_name in _RESERVED_IMPORT_NAMES:
        raise WorldNotFoundError("Mundo no encontrado")
    root = Path(mundos_dir).resolve()
    raw = root / world_name
    if raw.is_symlink() or not raw.is_dir():
        raise WorldNotFoundError("Mundo no encontrado")
    target = raw.resolve()
    if target.parent != root:
        raise WorldNotFoundError("Mundo no encontrado")
    return target


# ---------------------------------------------------------------------------
# Bounded zip header validation
# ---------------------------------------------------------------------------


def _normalize_entry_name(name: str) -> tuple[str, bool]:
    """Validate a zip entry name and return (normalized POSIX path, is_dir)."""
    if not isinstance(name, str) or not name:
        raise UnsafePackageError("entrada zip vacía")
    if "\x00" in name or "\\" in name or ":" in name or name.startswith("/"):
        raise UnsafePackageError(f"ruta zip no segura: {name!r}")
    if _DRIVE_PREFIX_RE.match(name) or Path(name).is_absolute():
        raise UnsafePackageError(f"ruta zip absoluta no permitida: {name!r}")
    is_dir = name.endswith("/")
    stripped = name[:-1] if is_dir else name
    if not stripped:
        raise UnsafePackageError(f"ruta zip no segura: {name!r}")
    parts = stripped.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise UnsafePackageError(f"ruta zip con traversal o segmento vacío: {name!r}")
    if any(part.endswith((".", " ")) for part in parts):
        raise UnsafePackageError(
            f"ruta zip con segmento terminado en punto o espacio: {name!r}"
        )
    return "/".join(parts), is_dir


def _is_symlink_info(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_IFMT(mode) == stat.S_IFLNK


def _validate_archive_entries(
    zf: zipfile.ZipFile,
) -> tuple[list[_ZipEntry], set[str], set[str], dict[str, _ZipEntry]]:
    """Validate zip entry headers BEFORE any extraction.

    Returns (entries, all_dirs, file_names, files_by_name).
    """
    infos = zf.infolist()
    if len(infos) > ZIP_MAX_ENTRIES:
        raise PackageTooLargeError(
            f"el paquete tiene {len(infos)} entradas y supera el máximo de "
            f"{ZIP_MAX_ENTRIES}"
        )

    entries: list[_ZipEntry] = []
    seen: set[str] = set()
    total_uncompressed = 0
    for info in infos:
        # Validate the raw central-directory name: on Windows ZipInfo
        # rewrites ``\`` to ``/`` in ``filename`` (``_sanitize_filename``), so
        # a raw backslash entry would look like a safe nested path before the
        # validator ever sees it. ``orig_filename`` keeps the bytes as stored.
        norm, is_dir = _normalize_entry_name(info.orig_filename)
        if norm in seen:
            raise InvalidPackageError(f"entrada zip duplicada: {norm!r}")
        seen.add(norm)

        depth = norm.count("/") + 1
        if depth > ZIP_MAX_DEPTH:
            raise PackageTooLargeError(
                f"la ruta {norm!r} supera la profundidad máxima de {ZIP_MAX_DEPTH}"
            )

        mode = (info.external_attr >> 16) & 0xFFFF
        fmt = stat.S_IFMT(mode)
        if fmt == stat.S_IFLNK:
            raise UnsafePackageError(
                f"el paquete contiene un enlace simbólico: {norm!r}"
            )
        if fmt not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise UnsafePackageError(
                f"el paquete contiene una entrada especial: {norm!r}"
            )
        if info.flag_bits & 0x1:
            raise InvalidPackageError("paquetes zip cifrados no soportados")

        if info.file_size > ZIP_MAX_ENTRY_SIZE:
            raise PackageTooLargeError(
                f"la entrada {norm!r} supera el límite de 500 MB por archivo"
            )
        if (
            info.compress_size >= ZIP_MIN_COMPRESSED_ENTRY
            and info.file_size > info.compress_size * ZIP_MAX_RATIO
        ):
            raise PackageTooLargeError(
                f"la entrada {norm!r} tiene una ratio de compresión sospechosa"
            )
        total_uncompressed += info.file_size
        if total_uncompressed > MAX_JOB_AGGREGATE_BYTES:
            raise PackageTooLargeError(
                "el paquete supera el límite agregado de 5 GB"
            )
        entries.append(_ZipEntry(
            info=info,
            name=norm,
            is_dir=is_dir,
            size=info.file_size,
            compressed=info.compress_size,
        ))

    all_dirs: set[str] = {""}
    file_names: set[str] = set()
    files_by_name: dict[str, _ZipEntry] = {}
    for entry in entries:
        parts = entry.name.split("/")
        for idx in range(1, len(parts)):
            all_dirs.add("/".join(parts[:idx]))
        if entry.is_dir:
            all_dirs.add(entry.name)
        else:
            file_names.add(entry.name)
            files_by_name[entry.name] = entry

    conflict = file_names & all_dirs
    if conflict:
        raise InvalidPackageError(
            f"el paquete usa la misma ruta como archivo y directorio: "
            f"{sorted(conflict)[0]!r}"
        )
    return entries, all_dirs, file_names, files_by_name


def _dir_entries_from(entries: list[_ZipEntry]) -> set[str]:
    return {entry.name for entry in entries if entry.is_dir}


def _read_manifest_bytes(
    zf: zipfile.ZipFile, entry: _ZipEntry
) -> bytes:
    if entry.size > MAX_MANIFEST_BYTES:
        raise PackageTooLargeError("manifest.json supera el límite permitido")
    chunks: list[bytes] = []
    total = 0
    with zf.open(entry.info) as src:
        while True:
            chunk = src.read(_EXTRACT_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_MANIFEST_BYTES:
                raise PackageTooLargeError(
                    "manifest.json supera el límite permitido"
                )
            chunks.append(chunk)
    return b"".join(chunks)


# ---------------------------------------------------------------------------
# Manifest validation / archive classification
# ---------------------------------------------------------------------------


def _validate_manifest(manifest: Any) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise InvalidPackageError("manifest.json debe ser un objeto JSON")
    if manifest.get("format") != PACKAGE_FORMAT:
        raise InvalidPackageError("manifest.json: format inválido")
    schema = manifest.get("schema_version")
    if isinstance(schema, bool) or not isinstance(schema, int) or schema != 1:
        raise InvalidPackageError("manifest.json: schema_version no soportado")
    app_version = manifest.get("app_version")
    if not isinstance(app_version, str):
        raise InvalidPackageError("manifest.json: app_version inválido")
    created_at = manifest.get("created_at")
    if not isinstance(created_at, str):
        raise InvalidPackageError("manifest.json: created_at inválido")

    world = manifest.get("world")
    if not isinstance(world, dict):
        raise InvalidPackageError("manifest.json: world inválido")
    world_name = world.get("name")
    if not isinstance(world_name, str):
        raise InvalidPackageError("manifest.json: world.name inválido")
    manifest_counts = world.get("counts")
    if not isinstance(manifest_counts, dict):
        raise InvalidPackageError("manifest.json: world.counts inválido")
    for key in ("lore", "personajes", "referencias", "media", "total"):
        value = manifest_counts.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise InvalidPackageError(
                f"manifest.json: world.counts.{key} inválido"
            )

    layers = manifest.get("layers")
    if layers != ["world"]:
        raise InvalidPackageError("manifest.json: capas no soportadas")

    raw_files = manifest.get("files")
    if not isinstance(raw_files, list):
        raise InvalidPackageError("manifest.json: files inválido")
    files_map: dict[str, tuple[str, int]] = {}
    for raw_entry in raw_files:
        if not isinstance(raw_entry, dict):
            raise InvalidPackageError("manifest.json: entrada de files inválida")
        path = raw_entry.get("path")
        sha = raw_entry.get("sha256")
        size = raw_entry.get("size")
        if not isinstance(path, str):
            raise InvalidPackageError("manifest.json: files.path inválido")
        norm, is_dir = _normalize_entry_name(path)
        if is_dir or norm != path or not path.startswith("world/"):
            raise InvalidPackageError(
                f"manifest.json: ruta de archivo inválida: {path!r}"
            )
        if not isinstance(sha, str) or _SHA256_RE.fullmatch(sha) is None:
            raise InvalidPackageError(
                f"manifest.json: sha256 inválido para {path!r}"
            )
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise InvalidPackageError(
                f"manifest.json: size inválido para {path!r}"
            )
        if path in files_map:
            raise InvalidPackageError(
                f"manifest.json: archivo duplicado en files: {path!r}"
            )
        files_map[path] = (sha.lower(), size)

    return {
        "app_version": app_version,
        "created_at": created_at,
        "world_name": world_name,
        "layers": list(layers),
        "files": files_map,
    }


def _classify_native(
    zf: zipfile.ZipFile,
    entries: list[_ZipEntry],
    all_dirs: set[str],
    files_by_name: dict[str, _ZipEntry],
    archive_bytes: int,
) -> _ArchiveInfo:
    manifest_entry = files_by_name["manifest.json"]
    if manifest_entry.is_dir:
        raise InvalidPackageError("manifest.json no puede ser un directorio")
    raw = _read_manifest_bytes(zf, manifest_entry)
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise InvalidPackageError("manifest.json no es JSON válido") from exc
    parsed = _validate_manifest(manifest)
    manifest_files: dict[str, tuple[str, int]] = parsed["files"]

    # Native packages carry ONLY manifest.json + world/**.
    for entry in entries:
        if entry.name == "manifest.json":
            if entry.is_dir:
                raise InvalidPackageError(
                    "manifest.json no puede ser un directorio"
                )
            continue
        if entry.name == "world":
            if not entry.is_dir:
                raise InvalidPackageError("world debe ser un directorio")
            continue
        if entry.name.startswith("world/"):
            continue
        raise InvalidPackageError(
            f"entrada fuera del layout del paquete: {entry.name!r}"
        )

    if "world" not in all_dirs:
        raise InvalidPackageError("el paquete no contiene la carpeta world/")

    actual_world_files = {
        entry.name
        for entry in entries
        if not entry.is_dir and entry.name.startswith("world/")
    }
    expected_world_files = set(manifest_files)
    if actual_world_files != expected_world_files:
        missing = sorted(expected_world_files - actual_world_files)
        extra = sorted(actual_world_files - expected_world_files)
        if missing:
            raise InvalidPackageError(
                f"faltan archivos listados en manifest.json: {missing[0]!r}"
            )
        raise InvalidPackageError(
            f"hay archivos no declarados en manifest.json: {extra[0]!r}"
        )

    relpaths = [path[len("world/"):] for path in manifest_files]
    counts = _counts_from_paths(relpaths)
    return _ArchiveInfo(
        source="package",
        world_name=parsed["world_name"],
        app_version=parsed["app_version"],
        created_at=parsed["created_at"],
        layers=parsed["layers"],
        counts=counts,
        files_count=len(relpaths),
        bytes=archive_bytes,
        world_root_prefix="world",
        manifest_files=manifest_files,
    )


def _classify_legacy(
    entries: list[_ZipEntry],
    all_dirs: set[str],
    archive: Path,
    archive_bytes: int,
    source_name: str | None,
) -> _ArchiveInfo:
    # Legacy layout: locate the single world directory containing canonical
    # section directories (e.g. ``wrapper/Marescalia/lore/...``).
    dir_children: dict[str, set[str]] = {}
    for dir_path in all_dirs:
        if not dir_path:
            continue
        parent, _, child = dir_path.rpartition("/")
        dir_children.setdefault(parent, set()).add(child)

    candidates = [
        prefix
        for prefix, children in dir_children.items()
        if children & _LEGACY_SECTION_DIRS
    ]
    if not candidates:
        raise InvalidPackageError(
            "no se encontró una carpeta de mundo con secciones canónicas"
        )
    depths = {
        prefix: (0 if prefix == "" else prefix.count("/") + 1)
        for prefix in candidates
    }
    min_depth = min(depths.values())
    shallow = [prefix for prefix in candidates if depths[prefix] == min_depth]
    if len(shallow) != 1:
        raise InvalidPackageError(
            "el paquete contiene varias carpetas de mundo ambiguas"
        )
    prefix = shallow[0]

    world_file_names = [
        entry.name
        for entry in entries
        if not entry.is_dir
        and (prefix == "" or entry.name.startswith(prefix + "/"))
        and not (
            prefix == ""
            and "/" not in entry.name
            and entry.name.lower() in _LEGACY_ROOT_DOCS
        )
    ]
    relpaths = [
        name[len(prefix) + 1:] if prefix else name
        for name in world_file_names
    ]
    counts = _counts_from_paths(relpaths)

    if prefix:
        world_name = prefix.rsplit("/", 1)[-1]
    else:
        source = source_name if source_name is not None else archive.name
        try:
            world_name = Path(source).stem if source else ""
        except (TypeError, ValueError):
            world_name = ""

    return _ArchiveInfo(
        source="legacy",
        world_name=world_name,
        app_version=None,
        created_at=None,
        layers=["world"],
        counts=counts,
        files_count=len(relpaths),
        bytes=archive_bytes,
        world_root_prefix=prefix,
        manifest_files=None,
    )


def _inspect_archive(
    archive: Path, source_name: str | None = None
) -> _ArchiveInfo:
    path = Path(archive)
    try:
        archive_bytes = path.stat().st_size
    except OSError as exc:
        raise PackageIOError(f"No se pudo leer el paquete: {exc}") from exc
    if archive_bytes > MAX_PACKAGE_UPLOAD_BYTES:
        raise PackageTooLargeError(
            "el paquete supera el límite de tamaño permitido"
        )
    try:
        with zipfile.ZipFile(path) as zf:
            entries, all_dirs, _file_names, files_by_name = (
                _validate_archive_entries(zf)
            )
            dir_entries = _dir_entries_from(entries)
            if "manifest.json" in dir_entries:
                raise InvalidPackageError(
                    "manifest.json no puede ser un directorio"
                )
            if "manifest.json" in files_by_name:
                return _classify_native(
                    zf, entries, all_dirs, files_by_name, archive_bytes
                )
            # A native-shaped archive (only root ``world/``) without the
            # required manifest is malformed, not a legacy simple zip.
            if all_dirs and "world" in all_dirs and all(
                entry.name == "world" or entry.name.startswith("world/")
                for entry in entries
            ):
                raise InvalidPackageError("falta manifest.json")
            return _classify_legacy(
                entries, all_dirs, path, archive_bytes, source_name
            )
    except WorldPackageError:
        raise
    except zipfile.BadZipFile as exc:
        raise InvalidPackageError("el archivo no es un zip válido") from exc
    except (zipfile.LargeZipFile, RuntimeError, EOFError) as exc:
        raise InvalidPackageError("zip inválido o no soportado") from exc
    except OSError as exc:
        raise PackageIOError(f"No se pudo leer el paquete: {exc}") from exc


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


def _iter_world_tree(
    world_dir: Path,
) -> tuple[list[str], list[tuple[str, Path]]]:
    """Walk *world_dir* without following symlinks.

    Returns (dirs relative to world root excluding root, files (rel, path)).
    Raises UnsafePackageError on symlinks or special entries.
    """
    dirs: list[str] = []
    files: list[tuple[str, Path]] = []

    def visit(path: Path, rel: str) -> None:
        try:
            st = path.lstat()
        except OSError as exc:
            raise PackageIOError(f"No se pudo leer el mundo: {exc}") from exc
        if stat.S_ISLNK(st.st_mode):
            raise UnsafePackageError(
                f"el mundo contiene un enlace simbólico: {rel or path.name!r}"
            )
        if stat.S_ISDIR(st.st_mode):
            if rel:
                dirs.append(rel)
            try:
                children = sorted(path.iterdir(), key=lambda item: item.name)
            except OSError as exc:
                raise PackageIOError(
                    f"No se pudo leer el mundo: {exc}"
                ) from exc
            for child in children:
                child_rel = f"{rel}/{child.name}" if rel else child.name
                visit(child, child_rel)
            return
        if stat.S_ISREG(st.st_mode):
            files.append((rel, path))
            return
        raise UnsafePackageError(
            f"el mundo contiene una entrada especial: {rel or path.name!r}"
        )

    visit(world_dir, "")
    return dirs, files


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as src:
            while True:
                chunk = src.read(_EXTRACT_CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
                size += len(chunk)
    except OSError as exc:
        raise PackageIOError(f"No se pudo leer un archivo del mundo: {exc}") from exc
    return digest.hexdigest(), size


def export_world_package(
    mundos_dir: Path,
    world_name: str,
    destination_zip: Path,
    *,
    app_version: str,
) -> dict:
    """Export the complete world to *destination_zip*; return its manifest."""
    world_dir = _resolve_world_dir(Path(mundos_dir), world_name)
    dest = Path(destination_zip)
    try:
        dest_inside = dest.resolve().relative_to(world_dir.resolve())
    except ValueError:
        dest_inside = None
    if dest_inside is not None:
        raise UnsafePackageError(
            "el paquete no puede escribirse dentro del mundo exportado"
        )

    dirs, files = _iter_world_tree(world_dir)
    relpaths = [rel for rel, _ in files]
    counts = _counts_from_paths(relpaths)
    version = app_version if isinstance(app_version, str) and app_version else "dev"
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    sorted_dirs = sorted(dirs)
    sorted_files = sorted(files, key=lambda pair: pair[0])
    manifest_files: list[dict[str, Any]] = []
    for rel, abs_path in sorted_files:
        digest, size = _hash_file(abs_path)
        manifest_files.append({
            "path": f"world/{rel}",
            "sha256": digest,
            "size": size,
        })

    manifest = {
        "format": PACKAGE_FORMAT,
        "schema_version": PACKAGE_SCHEMA_VERSION,
        "app_version": version,
        "created_at": created_at,
        "world": {"name": world_dir.name, "counts": counts},
        "layers": list(PACKAGE_LAYERS),
        "files": manifest_files,
    }

    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PackageIOError(
            f"No se pudo preparar el destino del paquete: {exc}"
        ) from exc

    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=".world-package-", suffix=".zip.tmp", dir=str(dest.parent)
        )
        os.close(fd)
        tmp_path = Path(tmp_name)
        with zipfile.ZipFile(
            tmp_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True
        ) as zf:
            zf.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            )
            for rel in [""] + sorted_dirs:
                dir_name = "world/" + (rel + "/" if rel else "")
                zf.writestr(zipfile.ZipInfo(dir_name), b"")
            for rel, abs_path in sorted_files:
                arcname = f"world/{rel}"
                try:
                    with abs_path.open("rb") as src, zf.open(
                        arcname, "w"
                    ) as dst:
                        while True:
                            chunk = src.read(_EXTRACT_CHUNK)
                            if not chunk:
                                break
                            dst.write(chunk)
                except OSError as exc:
                    raise PackageIOError(
                        f"No se pudo leer un archivo del mundo: {exc}"
                    ) from exc
        os.replace(tmp_path, dest)
        tmp_path = None
    except WorldPackageError:
        raise
    except OSError as exc:
        raise PackageIOError(
            f"No se pudo escribir el paquete: {exc}"
        ) from exc
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return manifest


# ---------------------------------------------------------------------------
# Inspect
# ---------------------------------------------------------------------------


def inspect_world_package(
    archive: Path,
    *,
    mundos_dir: Path | None = None,
    source_name: str | None = None,
) -> dict:
    """Read-only package inspection (metadata + manifest structure)."""
    path = Path(archive)
    info = _inspect_archive(path, source_name=source_name)
    suggested = _suggested_name(info.world_name, path, source_name=source_name)
    return {
        "source": info.source,
        "world_name": info.world_name,
        "suggested_name": suggested,
        "app_version": info.app_version,
        "created_at": info.created_at,
        "layers": info.layers,
        "counts": info.counts,
        "files_count": info.files_count,
        "bytes": info.bytes,
        "collides": _collides(mundos_dir, suggested),
    }


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def _extract_archive(
    archive: Path,
    info: _ArchiveInfo,
    tree_root: Path,
) -> None:
    """Bounded streaming extraction to *tree_root* (never extractall)."""
    tree_resolved = tree_root.resolve()
    tree_root.mkdir(parents=True, exist_ok=True)
    prefix = info.world_root_prefix

    def relevant(entry: _ZipEntry) -> bool:
        if info.source == "package":
            return entry.name == "world" or entry.name.startswith("world/")
        if prefix == "":
            if "/" not in entry.name and entry.name.lower() in _LEGACY_ROOT_DOCS:
                return False
            return True
        return entry.name == prefix or entry.name.startswith(prefix + "/")

    verified: set[str] = set()
    total_written = 0
    try:
        with zipfile.ZipFile(archive) as zf:
            entries, _all_dirs, _file_names, _files_by_name = (
                _validate_archive_entries(zf)
            )
            for entry in entries:
                if not relevant(entry):
                    continue
                target = (tree_resolved / entry.name).resolve()
                if target != tree_resolved and tree_resolved not in target.parents:
                    raise UnsafePackageError(
                        f"la entrada escapa del destino: {entry.name!r}"
                    )
                if entry.is_dir:
                    try:
                        target.mkdir(parents=True, exist_ok=True)
                    except OSError as exc:
                        raise PackageIOError(
                            f"No se pudo crear un directorio de staging: {exc}"
                        ) from exc
                    continue
                digest = hashlib.sha256()
                written = 0
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(entry.info) as src, target.open("xb") as dst:
                        while True:
                            chunk = src.read(_EXTRACT_CHUNK)
                            if not chunk:
                                break
                            written += len(chunk)
                            total_written += len(chunk)
                            if (
                                written > entry.size
                                or written > ZIP_MAX_ENTRY_SIZE
                                or written > MAX_FILE_BYTES
                            ):
                                raise PackageTooLargeError(
                                    f"la entrada {entry.name!r} excede el "
                                    "tamaño declarado o el límite por archivo"
                                )
                            if total_written > MAX_JOB_AGGREGATE_BYTES:
                                raise PackageTooLargeError(
                                    "el paquete supera el límite agregado de 5 GB"
                                )
                            digest.update(chunk)
                            dst.write(chunk)
                except FileExistsError as exc:
                    raise InvalidPackageError(
                        f"entrada repetida o conflictiva: {entry.name!r}"
                    ) from exc
                except WorldPackageError:
                    raise
                except OSError as exc:
                    raise PackageIOError(
                        f"No se pudo extraer la entrada {entry.name!r}: {exc}"
                    ) from exc
                if written != entry.size:
                    raise InvalidPackageError(
                        f"tamaño extraído no coincide para {entry.name!r}"
                    )
                if info.manifest_files is not None:
                    expected = info.manifest_files.get(entry.name)
                    if expected is None:
                        raise InvalidPackageError(
                            f"archivo no declarado en manifest.json: {entry.name!r}"
                        )
                    expected_sha, expected_size = expected
                    if written != expected_size or digest.hexdigest() != expected_sha:
                        raise ChecksumMismatchError(
                            f"checksum o tamaño no coincide para {entry.name!r}"
                        )
                    verified.add(entry.name)
    except WorldPackageError:
        raise
    except zipfile.BadZipFile as exc:
        raise InvalidPackageError("el archivo no es un zip válido") from exc
    except (zipfile.LargeZipFile, RuntimeError, EOFError) as exc:
        raise InvalidPackageError("zip inválido o no soportado") from exc
    except OSError as exc:
        raise PackageIOError(f"No se pudo leer el paquete: {exc}") from exc

    if info.manifest_files is not None and verified != set(info.manifest_files):
        missing = sorted(set(info.manifest_files) - verified)
        raise ChecksumMismatchError(
            f"no se verificaron archivos del manifiesto: {missing[0]!r}"
        )


def _make_staging_dir(root: Path) -> Path:
    """Create a unique staging directory inside *root*.

    ``tempfile.mkdtemp`` on Windows creates the directory with a protected
    DACL owned by the creating token (SYSTEM / Administrators / OWNER RIGHTS).
    A world imported while the app runs elevated (the installer launches it
    elevated on first run) kept that ACL after ``os.rename``, so the later
    non-elevated app hit WinError 5 reading the world and ``/health`` answered
    500. ``mkdir`` inherits the parent folder's ACL on Windows; on POSIX the
    staging keeps mkdtemp's private 0700 mode.
    """
    for _ in range(100):
        candidate = root / f".pkg-{secrets.token_hex(8)}"
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        if os.name != "nt":
            try:
                os.chmod(candidate, 0o700)
            except OSError:
                pass
        return candidate
    raise OSError("no se pudo crear un directorio de staging único")


_PUBLISH_RENAME_ATTEMPTS = 10
_PUBLISH_RENAME_DELAY_S = 0.3


def _publish_rename(src: Path, dst: Path) -> None:
    """Rename the staged world into place, retrying transient Windows locks.

    On Windows an antivirus or the search indexer can hold a handle on a file
    just written during extraction, so ``os.rename`` of the directory fails
    with a sharing violation (``PermissionError``) for a moment. Retry briefly
    before failing the import.
    """
    for attempt in range(1, _PUBLISH_RENAME_ATTEMPTS + 1):
        try:
            os.rename(src, dst)
            return
        except PermissionError:
            if attempt == _PUBLISH_RENAME_ATTEMPTS:
                raise
            time.sleep(_PUBLISH_RENAME_DELAY_S)


def import_world_package(
    archive: Path,
    mundos_dir: Path,
    name: str,
    *,
    app_version: str = "dev",
) -> dict:
    """Import *archive* as a NEW world named *name*; never overwrite."""
    del app_version  # reserved for future manifest provenance; import is pure
    normalized = normalize_world_name(name)
    if normalized is None or normalized in _RESERVED_IMPORT_NAMES:
        raise InvalidWorldNameError(INVALID_NAME_MESSAGE)

    mundos = Path(mundos_dir)
    if _collides(mundos, normalized):
        raise WorldNameCollisionError(COLLISION_MESSAGE)

    info = _inspect_archive(Path(archive))

    try:
        mundos.mkdir(parents=True, exist_ok=True)
        root = mundos.resolve()
    except OSError as exc:
        raise PackageIOError(
            f"No se pudo preparar el directorio de mundos: {exc}"
        ) from exc

    # Re-check after resolving (root may have been created) and before staging.
    if _collides(root, normalized):
        raise WorldNameCollisionError(COLLISION_MESSAGE)

    staging: Path | None = None
    try:
        try:
            staging = _make_staging_dir(root)
            tree = staging / "tree"
            tree.mkdir()
        except OSError as exc:
            raise PackageIOError(
                f"No se pudo crear el directorio de staging: {exc}"
            ) from exc

        _extract_archive(Path(archive), info, tree)

        if info.world_root_prefix:
            world_root = tree / info.world_root_prefix
        else:
            world_root = tree
        if not world_root.is_dir() or world_root.is_symlink():
            raise InvalidPackageError("no se encontró la carpeta del mundo")

        target = root / normalized
        if (
            target.exists()
            or target.is_symlink()
            or _collides(root, normalized)
        ):
            raise WorldNameCollisionError(COLLISION_MESSAGE)

        try:
            _publish_rename(world_root, target)
        except OSError as exc:
            raise PackageIOError(
                f"No se pudo publicar el mundo importado: {exc}"
            ) from exc

        return {
            "status": "created",
            "name": normalized,
            "counts": dict(info.counts),
        }
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
