# -*- coding: utf-8 -*-
"""Bilingual release notes built from paired commit trailers.

The release workflow turns commits between the previous tag and the pushed tag
into the GitHub Release body. Each user-facing commit pairs
``Release-Note-ES`` with ``Release-Note-EN``; commits without trailers are
ignored, an unpaired or empty note fails the note build, and a range with no
notes falls back to one generic localized line.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
REPO_ROOT = _HERE.parents[4]
SCRIPT = REPO_ROOT / ".github" / "scripts" / "release_notes.py"

_SPEC = importlib.util.spec_from_file_location("release_notes", SCRIPT)
release_notes = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
_SPEC.loader.exec_module(release_notes)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(tmp_path: Path) -> Path:
    if shutil.which("git") is None:
        pytest.skip("git is required")
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Demiurgos Tests")
    _git(repo, "config", "user.email", "tests@example.invalid")
    return repo


def _commit(repo: Path, filename: str, message: str) -> None:
    (repo / filename).write_text(f"{filename}\n", encoding="utf-8")
    _git(repo, "add", filename)
    _git(repo, "commit", "-q", "-m", message)


def _tag(repo: Path, name: str) -> None:
    _git(repo, "tag", "-a", name, "-m", name)


def test_parse_trailer_pairs_reads_only_the_final_trailer_block():
    message = (
        "fix(importer): keep the selected review action\n"
        "\n"
        "Longer body explaining the fix.\n"
        "\n"
        "Release-Note-ES: El importador conserva la acción elegida.\n"
        "Release-Note-EN: The importer keeps the selected action.\n"
    )

    assert release_notes.parse_trailer_pairs(message) == [
        ("El importador conserva la acción elegida.", "The importer keeps the selected action.")
    ]


def test_parse_trailer_pairs_ignores_commits_without_notes():
    assert release_notes.parse_trailer_pairs("docs: update the guide") == []
    assert release_notes.parse_trailer_pairs("chore: refresh generated files\n\nBody only.") == []


def test_parse_trailer_pairs_supports_multiple_pairs_in_order():
    message = (
        "feat(workshop): two user-facing changes\n"
        "\n"
        "Release-Note-ES: Primera nota.\n"
        "Release-Note-EN: First note.\n"
        "Release-Note-ES: Segunda nota.\n"
        "Release-Note-EN: Second note.\n"
    )

    assert release_notes.parse_trailer_pairs(message) == [
        ("Primera nota.", "First note."),
        ("Segunda nota.", "Second note."),
    ]


@pytest.mark.parametrize(
    "message",
    [
        "fix: missing English\n\nRelease-Note-ES: Solo español.",
        "fix: missing Spanish\n\nRelease-Note-EN: English only.",
        "fix: empty value\n\nRelease-Note-ES:\nRelease-Note-EN: Something.",
        "fix: unequal pairs\n\nRelease-Note-ES: Uno.\nRelease-Note-ES: Dos.\nRelease-Note-EN: One.",
    ],
)
def test_parse_trailer_pairs_rejects_unpaired_or_empty_notes(message):
    with pytest.raises(release_notes.ReleaseNotesError):
        release_notes.parse_trailer_pairs(message)


def test_collect_pairs_uses_only_commits_since_the_previous_tag(tmp_path):
    repo = _init_repo(tmp_path)
    _commit(
        repo,
        "one.txt",
        "feat: first\n\nRelease-Note-ES: Primera.\nRelease-Note-EN: First.",
    )
    _tag(repo, "v0.1.0")
    _commit(repo, "notes.txt", "docs: no release note")
    _commit(
        repo,
        "two.txt",
        "fix: second\n\nRelease-Note-ES: Segunda.\nRelease-Note-EN: Second.",
    )
    _tag(repo, "v0.2.0")

    pairs, previous, used_fallback = release_notes.collect_pairs(repo, "v0.2.0")

    assert previous == "v0.1.0"
    assert used_fallback is False
    assert pairs == [("Segunda.", "Second.")]


def test_collect_pairs_falls_back_when_the_range_has_no_trailers(tmp_path):
    repo = _init_repo(tmp_path)
    _commit(repo, "one.txt", "chore: initial")
    _tag(repo, "v0.1.0")
    _commit(repo, "two.txt", "docs: more docs")
    _tag(repo, "v0.2.0")

    pairs, previous, used_fallback = release_notes.collect_pairs(repo, "v0.2.0")

    assert previous == "v0.1.0"
    assert used_fallback is True
    assert pairs == [release_notes.FALLBACK_PAIR]


def test_main_writes_bilingual_markdown_and_fails_closed_on_bad_trailers(tmp_path):
    repo = _init_repo(tmp_path)
    _commit(repo, "one.txt", "chore: initial")
    _tag(repo, "v0.1.0")
    _commit(
        repo,
        "two.txt",
        "feat: two\n\nRelease-Note-ES: Nota dos.\nRelease-Note-EN: Note two.",
    )
    _tag(repo, "v0.2.0")
    output = tmp_path / "release-notes.md"

    assert release_notes.main(["--repo", str(repo), "--tag", "v0.2.0", "--output", str(output)]) == 0

    text = output.read_text(encoding="utf-8")
    assert text.startswith(release_notes.ARTIFACT_NOTICE)
    assert "## Notas de la versión\n\n- Nota dos.\n" in text
    assert "## Release notes\n\n- Note two.\n" in text

    output.unlink()
    _commit(repo, "three.txt", "fix: three\n\nRelease-Note-ES: Falta inglés.")
    _tag(repo, "v0.3.0")

    assert release_notes.main(["--repo", str(repo), "--tag", "v0.3.0", "--output", str(output)]) == 1
    assert not output.exists()
