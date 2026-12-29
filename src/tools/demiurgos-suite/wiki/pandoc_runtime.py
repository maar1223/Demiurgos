# -*- coding: utf-8 -*-
"""Lazy provisioning of the pinned pandoc binary used by DOCX export.

The official installer stays lean: pandoc (~168 MiB installed on Linux, ~239
MiB on Windows) is NOT shipped in the payload or the per-version tree. The
first time a DOCX export needs it — normally when the import/export hub opens
and asks for background preparation — the pinned binary for the current cell
is downloaded, verified against a fixed SHA-256 and installed into the shared
``<install_root>/tools/pandoc/`` directory, outside the version trees so it
survives updates and is not doubled by version retention.

Resolution order (first hit wins):
  1. ``DEMIURGOS_PANDOC_PATH`` environment override (existing file).
  2. ``<install_root>/tools/pandoc/<pandoc|pandoc.exe>`` (or under the state
     dir when running from a source checkout without an install root).
  3. ``pandoc`` on the system ``PATH`` (preserves the historical behaviour on
     machines that already have pandoc).

State is persisted as JSON (``pandoc-provision.json``) in the machine state
dir so the UI can poll progress; failures are reported honestly and a new
attempt is allowed on the next prepare call.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform as _platform
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

PANDOC_VERSION = "3.15"
STATUS_FILENAME = "pandoc-provision.json"
DOWNLOAD_TIMEOUT_SECONDS = 120
ENV_OVERRIDE = "DEMIURGOS_PANDOC_PATH"

_RELEASE_BASE = (
    f"https://github.com/jgm/pandoc/releases/download/{PANDOC_VERSION}"
)


@dataclass(frozen=True)
class PandocCell:
    """Pinned download description for one platform cell."""

    url: str
    sha256: str
    archive: str  # "tar.gz" | "zip"
    member_suffix: str  # path suffix of the binary inside the archive


#: SHA-256 values measured on the official jgm/pandoc 3.15 release assets.
CELLS: dict[str, PandocCell] = {
    "linux-x86_64": PandocCell(
        url=f"{_RELEASE_BASE}/pandoc-{PANDOC_VERSION}-linux-amd64.tar.gz",
        sha256="b1b952cf00581713d9141f571b1855bc40fc766061ea97e51bba6f48efa0ddac",
        archive="tar.gz",
        member_suffix="bin/pandoc",
    ),
    "linux-aarch64": PandocCell(
        url=f"{_RELEASE_BASE}/pandoc-{PANDOC_VERSION}-linux-arm64.tar.gz",
        sha256="715e5137b7594c243c4f5462ebae6d62d9d3f5bfa826f4ae833ade5e40a07052",
        archive="tar.gz",
        member_suffix="bin/pandoc",
    ),
    "windows-amd64": PandocCell(
        url=f"{_RELEASE_BASE}/pandoc-{PANDOC_VERSION}-windows-x86_64.zip",
        sha256="e2a4ef90759932b574f4e4afcf624b7f8b9b14cbba8744e86266a9096d351247",
        archive="zip",
        member_suffix="pandoc.exe",
    ),
}

Downloader = Callable[[str, Path, int], None]

_active_lock = threading.Lock()
_active_cells: set[str] = set()


def current_cell(
    platform_name: str | None = None, machine: str | None = None
) -> str | None:
    """Return the pinned cell key for the current (or given) platform."""
    plat = (sys.platform if platform_name is None else platform_name).lower()
    arch = (_platform.machine() if machine is None else machine).lower()
    if plat.startswith("linux") and arch in {"x86_64", "amd64"}:
        return "linux-x86_64"
    if plat.startswith("linux") and arch in {"aarch64", "arm64"}:
        return "linux-aarch64"
    if plat == "win32" and arch in {"amd64", "x86_64"}:
        return "windows-amd64"
    return None


def binary_name(cell_key: str | None = None) -> str:
    """Executable name for *cell_key* (defaults to the current platform)."""
    key = cell_key if cell_key is not None else current_cell()
    return "pandoc.exe" if key == "windows-amd64" else "pandoc"


def tools_dir(install_root: Path | None, state_dir: Path | None) -> Path:
    """Shared tool directory outside the version trees."""
    if install_root is not None:
        return Path(install_root) / "tools" / "pandoc"
    if state_dir is not None:
        return Path(state_dir) / "tools" / "pandoc"
    raise ValueError("install_root or state_dir is required")


def status_path(state_dir: Path) -> Path:
    return Path(state_dir) / STATUS_FILENAME


def _iso_now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def read_status(state_dir: Path | None) -> dict[str, Any]:
    """Read the provisioning status; absent/corrupt reads as ``{}``."""
    if state_dir is None:
        return {}
    try:
        loaded = json.loads(status_path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def write_status(state_dir: Path | None, payload: Mapping[str, Any]) -> None:
    """Best-effort atomic status write; never raises."""
    if state_dir is None:
        return
    path = status_path(state_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        record = {**payload, "updated_at": _iso_now()}
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def resolve_pandoc(
    *,
    install_root: Path | None = None,
    state_dir: Path | None = None,
    environ: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] | None = None,
) -> Path | None:
    """Find a usable pandoc binary without downloading anything."""
    env = os.environ if environ is None else environ
    which_fn = shutil.which if which is None else which

    override = env.get(ENV_OVERRIDE, "").strip()
    if override:
        candidate = Path(override)
        if candidate.is_file():
            return candidate

    if install_root is not None or state_dir is not None:
        for root in (install_root, state_dir):
            if root is None:
                continue
            candidate = Path(root) / "tools" / "pandoc" / binary_name()
            if candidate.is_file():
                return candidate

    system = which_fn("pandoc")
    if system:
        return Path(system)
    return None


def _is_active(cell_key: str) -> bool:
    with _active_lock:
        return cell_key in _active_cells


def status_payload(
    *,
    install_root: Path | None = None,
    state_dir: Path | None = None,
    environ: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] | None = None,
) -> dict[str, Any]:
    """Current provisioning status for the UI (never starts a download)."""
    cell = current_cell()
    binary = resolve_pandoc(
        install_root=install_root, state_dir=state_dir, environ=environ, which=which
    )
    if binary is not None:
        return {"state": "ready", "platform": cell, "version": PANDOC_VERSION}
    if cell is not None and _is_active(cell):
        return {"state": "downloading", "platform": cell, "version": PANDOC_VERSION}
    stored = read_status(state_dir)
    if (
        cell is not None
        and stored.get("state") == "failed"
        and stored.get("platform") in (None, cell)
    ):
        return {
            "state": "failed",
            "platform": cell,
            "version": PANDOC_VERSION,
            "error": str(stored.get("error", "")),
        }
    return {"state": "missing", "platform": cell, "version": PANDOC_VERSION}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _extract_binary(archive_path: Path, cell: PandocCell, destination: Path) -> None:
    """Copy the archived pandoc binary to *destination*."""
    suffix = cell.member_suffix
    if cell.archive == "tar.gz":
        with tarfile.open(archive_path, mode="r:gz") as tar:
            for member in tar.getmembers():
                name = member.name.lstrip("./")
                if not member.isfile():
                    continue
                if name != suffix and not name.endswith("/" + suffix):
                    continue
                source = tar.extractfile(member)
                if source is None:
                    continue
                with destination.open("wb") as out:
                    shutil.copyfileobj(source, out, length=1024 * 1024)
                return
        raise RuntimeError("pandoc binary not found in archive")
    if cell.archive == "zip":
        with zipfile.ZipFile(archive_path) as zf:
            for info in zf.infolist():
                name = info.filename.lstrip("./")
                if info.is_dir():
                    continue
                if name != suffix and not name.endswith("/" + suffix):
                    continue
                with zf.open(info) as source, destination.open("wb") as out:
                    shutil.copyfileobj(source, out, length=1024 * 1024)
                return
        raise RuntimeError("pandoc binary not found in archive")
    raise RuntimeError(f"unsupported archive type: {cell.archive}")


def _default_download(url: str, dest: Path, timeout: int) -> None:
    request = urllib.request.Request(
        url, headers={"User-Agent": f"Demiurgos/{PANDOC_VERSION} pandoc-provision"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response, dest.open(
        "wb"
    ) as sink:
        shutil.copyfileobj(response, sink, length=1024 * 1024)


def _provision(
    cell_key: str,
    target: Path,
    state_dir: Path | None,
    timeout: int,
    download: Downloader,
) -> dict[str, Any]:
    """Download, verify and install the pinned pandoc binary. Never raises."""
    write_status(
        state_dir,
        {"state": "downloading", "platform": cell_key, "version": PANDOC_VERSION},
    )
    temp_dir: Path | None = None
    try:
        spec = CELLS.get(cell_key)
        if spec is None:
            raise RuntimeError(f"plataforma no soportada: {cell_key}")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(
            tempfile.mkdtemp(prefix="pandoc-", dir=str(target.parent))
        )
        archive_path = temp_dir / "archive"
        download(spec.url, archive_path, timeout)
        actual = _sha256_file(archive_path)
        if actual.lower() != spec.sha256.lower():
            raise RuntimeError(
                f"pandoc archive SHA-256 mismatch: expected {spec.sha256}, got {actual}"
            )
        extracted = temp_dir / target.name
        _extract_binary(archive_path, spec, extracted)
        try:
            extracted.chmod(0o755)
        except OSError:
            pass
        os.replace(extracted, target)
        status = {
            "state": "ready",
            "platform": cell_key,
            "version": PANDOC_VERSION,
        }
        write_status(state_dir, status)
        return status
    except Exception as exc:  # noqa: BLE001 — every failure is reported as status
        status = {
            "state": "failed",
            "platform": cell_key,
            "version": PANDOC_VERSION,
            "error": str(exc)[:400],
        }
        write_status(state_dir, status)
        return status
    finally:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)


def _background_provision(
    cell_key: str,
    target: Path,
    state_dir: Path | None,
    timeout: int,
    download: Downloader,
) -> None:
    try:
        _provision(cell_key, target, state_dir, timeout, download)
    finally:
        with _active_lock:
            _active_cells.discard(cell_key)


def prepare_pandoc(
    *,
    install_root: Path | None = None,
    state_dir: Path | None = None,
    environ: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] | None = None,
    download: Downloader | None = None,
    background: bool = True,
    timeout: int = DOWNLOAD_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Ensure pandoc is available; start the background download when missing.

    With ``background=False`` the download runs inline and its final status is
    returned (test seam). With ``background=True`` a daemon thread does the
    work and the immediate ``downloading`` status is returned.
    """
    current = resolve_pandoc(
        install_root=install_root, state_dir=state_dir, environ=environ, which=which
    )
    if current is not None:
        return {"state": "ready", "platform": current_cell(), "version": PANDOC_VERSION}

    cell_key = current_cell()
    if cell_key is None:
        status = {
            "state": "failed",
            "platform": None,
            "version": PANDOC_VERSION,
            "error": "plataforma no soportada para el conversor de documentos",
        }
        write_status(state_dir, status)
        return status

    try:
        target = tools_dir(install_root, state_dir) / binary_name(cell_key)
    except ValueError as exc:
        status = {
            "state": "failed",
            "platform": cell_key,
            "version": PANDOC_VERSION,
            "error": str(exc),
        }
        write_status(state_dir, status)
        return status

    downloader = download or _default_download
    if not background:
        return _provision(cell_key, target, state_dir, timeout, downloader)

    with _active_lock:
        if cell_key in _active_cells:
            return {
                "state": "downloading",
                "platform": cell_key,
                "version": PANDOC_VERSION,
            }
        _active_cells.add(cell_key)
    write_status(
        state_dir,
        {"state": "downloading", "platform": cell_key, "version": PANDOC_VERSION},
    )
    thread = threading.Thread(
        target=_background_provision,
        args=(cell_key, target, state_dir, timeout, downloader),
        name=f"pandoc-provision-{cell_key}",
        daemon=True,
    )
    thread.start()
    return {"state": "downloading", "platform": cell_key, "version": PANDOC_VERSION}


def reset_active_for_tests() -> None:
    with _active_lock:
        _active_cells.clear()


__all__ = [
    "CELLS",
    "DOWNLOAD_TIMEOUT_SECONDS",
    "ENV_OVERRIDE",
    "PANDOC_VERSION",
    "STATUS_FILENAME",
    "PandocCell",
    "binary_name",
    "current_cell",
    "prepare_pandoc",
    "read_status",
    "reset_active_for_tests",
    "resolve_pandoc",
    "status_payload",
    "status_path",
    "tools_dir",
    "write_status",
]
