# -*- coding: utf-8 -*-
"""Lazy provisioning of the pinned pandoc binary (world DOCX export S7)."""

from __future__ import annotations

import hashlib
import io
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
_SUITE = _WIKI.parent
for _p in (str(_WIKI), str(_SUITE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pandoc_runtime  # noqa: E402


def _tar_gz_with_pandoc(payload: bytes, member: str = "pandoc-3.15/bin/pandoc") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo(member)
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    return buf.getvalue()


def _zip_with_pandoc_exe(payload: bytes, member: str = "pandoc-3.15/pandoc.exe") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member, payload)
    return buf.getvalue()


def _cell(url_member: str, archive_bytes: bytes, *, archive: str) -> pandoc_runtime.PandocCell:
    return pandoc_runtime.PandocCell(
        url=f"https://example.test/{url_member}",
        sha256=hashlib.sha256(archive_bytes).hexdigest(),
        archive=archive,
        member_suffix="pandoc.exe" if archive == "zip" else "bin/pandoc",
    )


def _fake_env() -> dict[str, str]:
    return {"PATH": "/usr/bin"}


class _NoWhich:
    def __init__(self, result: str | None = None) -> None:
        self.result = result

    def __call__(self, _name: str) -> str | None:
        return self.result


# ---------------------------------------------------------------------------
# Platform cell detection
# ---------------------------------------------------------------------------


def test_current_cell_maps_supported_platforms() -> None:
    assert pandoc_runtime.current_cell("linux", "x86_64") == "linux-x86_64"
    assert pandoc_runtime.current_cell("linux", "amd64") == "linux-x86_64"
    assert pandoc_runtime.current_cell("linux", "aarch64") == "linux-aarch64"
    assert pandoc_runtime.current_cell("linux", "arm64") == "linux-aarch64"
    assert pandoc_runtime.current_cell("win32", "AMD64") == "windows-amd64"
    assert pandoc_runtime.current_cell("darwin", "arm64") is None
    assert pandoc_runtime.current_cell("linux", "riscv64") is None


# ---------------------------------------------------------------------------
# Resolution order: env override -> tools dir -> system PATH
# ---------------------------------------------------------------------------


def test_resolve_pandoc_prefers_env_then_tools_then_system(tmp_path: Path) -> None:
    install_root = tmp_path / "root"
    state_dir = tmp_path / "state"
    tools = pandoc_runtime.tools_dir(install_root, state_dir)
    tools.mkdir(parents=True)
    tools_bin = tools / "pandoc"
    tools_bin.write_bytes(b"tools-binary")
    env_bin = tmp_path / "custom-pandoc"
    env_bin.write_bytes(b"env-binary")

    # env override wins over tools and system
    resolved = pandoc_runtime.resolve_pandoc(
        install_root=install_root,
        state_dir=state_dir,
        environ={"DEMIURGOS_PANDOC_PATH": str(env_bin)},
        which=_NoWhich("/usr/bin/pandoc"),
    )
    assert resolved == env_bin

    # tools dir wins over system
    resolved = pandoc_runtime.resolve_pandoc(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich("/usr/bin/pandoc"),
    )
    assert resolved == tools_bin

    # system fallback when neither env nor tools has a binary
    tools_bin.unlink()
    resolved = pandoc_runtime.resolve_pandoc(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich("/usr/bin/pandoc"),
    )
    assert resolved == Path("/usr/bin/pandoc")

    # nothing available
    assert (
        pandoc_runtime.resolve_pandoc(
            install_root=install_root,
            state_dir=state_dir,
            environ={},
            which=_NoWhich(None),
        )
        is None
    )


def test_tools_dir_prefers_install_root_and_falls_back_to_state_dir(tmp_path: Path) -> None:
    assert pandoc_runtime.tools_dir(tmp_path / "root", tmp_path / "state") == (
        tmp_path / "root" / "tools" / "pandoc"
    )
    assert pandoc_runtime.tools_dir(None, tmp_path / "state") == (
        tmp_path / "state" / "tools" / "pandoc"
    )


# ---------------------------------------------------------------------------
# prepare_pandoc: download, verify, extract, install, status
# ---------------------------------------------------------------------------


def test_prepare_downloads_verifies_and_installs_linux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_root = tmp_path / "root"
    state_dir = tmp_path / "state"
    archive = _tar_gz_with_pandoc(b"#!fake-pandoc-binary")
    monkeypatch.setattr(pandoc_runtime, "current_cell", lambda *a, **k: "linux-x86_64")
    monkeypatch.setitem(
        pandoc_runtime.CELLS,
        "linux-x86_64",
        _cell("pandoc-3.15-linux-amd64.tar.gz", archive, archive="tar.gz"),
    )
    calls: list[str] = []

    def fake_download(url: str, dest: Path, timeout: int) -> None:
        calls.append(url)
        dest.write_bytes(archive)

    status = pandoc_runtime.prepare_pandoc(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich(None),
        download=fake_download,
        background=False,
    )
    assert status["state"] == "ready"
    target = pandoc_runtime.tools_dir(install_root, state_dir) / "pandoc"
    assert target.is_file()
    assert target.read_bytes() == b"#!fake-pandoc-binary"
    assert target.stat().st_mode & 0o111  # executable
    assert calls == ["https://example.test/pandoc-3.15-linux-amd64.tar.gz"]
    stored = pandoc_runtime.read_status(state_dir)
    assert stored["state"] == "ready"
    assert pandoc_runtime.resolve_pandoc(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich(None),
    ) == target


def test_prepare_extracts_windows_zip_to_exe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_root = tmp_path / "root"
    state_dir = tmp_path / "state"
    archive = _zip_with_pandoc_exe(b"MZ-fake-pandoc")
    monkeypatch.setattr(pandoc_runtime, "current_cell", lambda *a, **k: "windows-amd64")
    monkeypatch.setitem(
        pandoc_runtime.CELLS,
        "windows-amd64",
        _cell("pandoc-3.15-windows-x86_64.zip", archive, archive="zip"),
    )

    def fake_download(_url: str, dest: Path, _timeout: int) -> None:
        dest.write_bytes(archive)

    status = pandoc_runtime.prepare_pandoc(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich(None),
        download=fake_download,
        background=False,
    )
    assert status["state"] == "ready"
    target = pandoc_runtime.tools_dir(install_root, state_dir) / "pandoc.exe"
    assert target.is_file()
    assert target.read_bytes() == b"MZ-fake-pandoc"


def test_prepare_rejects_checksum_mismatch_without_installing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_root = tmp_path / "root"
    state_dir = tmp_path / "state"
    archive = _tar_gz_with_pandoc(b"tampered")
    monkeypatch.setattr(pandoc_runtime, "current_cell", lambda *a, **k: "linux-x86_64")
    monkeypatch.setitem(
        pandoc_runtime.CELLS,
        "linux-x86_64",
        pandoc_runtime.PandocCell(
            url="https://example.test/pandoc.tar.gz",
            sha256="0" * 64,
            archive="tar.gz",
            member_suffix="bin/pandoc",
        ),
    )

    def fake_download(_url: str, dest: Path, _timeout: int) -> None:
        dest.write_bytes(archive)

    status = pandoc_runtime.prepare_pandoc(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich(None),
        download=fake_download,
        background=False,
    )
    assert status["state"] == "failed"
    assert "SHA-256" in str(status.get("error", "")) or "sha" in str(status.get("error", "")).lower()
    target = pandoc_runtime.tools_dir(install_root, state_dir) / "pandoc"
    assert not target.exists()
    assert pandoc_runtime.read_status(state_dir)["state"] == "failed"


def test_prepare_download_failure_reports_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_root = tmp_path / "root"
    state_dir = tmp_path / "state"
    archive = _tar_gz_with_pandoc(b"x")
    monkeypatch.setattr(pandoc_runtime, "current_cell", lambda *a, **k: "linux-x86_64")
    monkeypatch.setitem(
        pandoc_runtime.CELLS,
        "linux-x86_64",
        _cell("pandoc.tar.gz", archive, archive="tar.gz"),
    )

    def fake_download(_url: str, _dest: Path, _timeout: int) -> None:
        raise RuntimeError("network down")

    status = pandoc_runtime.prepare_pandoc(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich(None),
        download=fake_download,
        background=False,
    )
    assert status["state"] == "failed"
    assert "network down" in status.get("error", "")


def test_prepare_ready_when_binary_already_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_root = tmp_path / "root"
    state_dir = tmp_path / "state"
    tools = pandoc_runtime.tools_dir(install_root, state_dir)
    tools.mkdir(parents=True)
    (tools / "pandoc").write_bytes(b"already-here")

    def failing_download(*_args, **_kwargs) -> None:
        raise AssertionError("download must not run when the binary exists")

    status = pandoc_runtime.prepare_pandoc(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich(None),
        download=failing_download,
        background=False,
    )
    assert status["state"] == "ready"


def test_prepare_unsupported_platform_fails(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(pandoc_runtime, "current_cell", lambda *a, **k: None)
    status = pandoc_runtime.prepare_pandoc(
        install_root=tmp_path / "root",
        state_dir=tmp_path / "state",
        environ={},
        which=_NoWhich(None),
        background=False,
    )
    assert status["state"] == "failed"


def test_status_payload_reports_missing_failed_and_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_root = tmp_path / "root"
    state_dir = tmp_path / "state"
    monkeypatch.setattr(pandoc_runtime, "current_cell", lambda *a, **k: "linux-x86_64")
    assert pandoc_runtime.status_payload(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich(None),
    )["state"] == "missing"

    pandoc_runtime.write_status(state_dir, {"state": "failed", "error": "boom"})
    failed = pandoc_runtime.status_payload(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich(None),
    )
    assert failed["state"] == "failed"
    assert failed["error"] == "boom"

    tools = pandoc_runtime.tools_dir(install_root, state_dir)
    tools.mkdir(parents=True)
    (tools / "pandoc").write_bytes(b"bin")
    ready = pandoc_runtime.status_payload(
        install_root=install_root,
        state_dir=state_dir,
        environ={},
        which=_NoWhich(None),
    )
    assert ready["state"] == "ready"
