# -*- coding: utf-8 -*-
"""Release trailer guard: bilingual notes must cover user-visible commits.

``.github/scripts/check_release_trailers.py`` runs in CI (push to master and
pull requests) and again inside the release ``publish`` job on the tag range.
It fails when a commit leaves a malformed trailer pair, or when a commit that
touches a user-visible surface (app, installers, launcher) ships without the
``Release-Note-ES`` / ``Release-Note-EN`` pair. Docs/tests/CI-only commits need
no pair, and an internal refactor over a visible surface declares
``Release-Note-Bypass: <reason>`` in the same final block.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

_HERE = Path(__file__).resolve().parent
REPO_ROOT = _HERE.parents[4]
SCRIPT = REPO_ROOT / ".github" / "scripts" / "check_release_trailers.py"

_SPEC = importlib.util.spec_from_file_location("check_release_trailers", SCRIPT)
check_release_trailers = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
_SPEC.loader.exec_module(check_release_trailers)


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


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
    target = repo / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    previous = target.read_text(encoding="utf-8") if target.exists() else ""
    target.write_text(f"{previous}{filename}\n", encoding="utf-8")
    _git(repo, "add", filename)
    _git(repo, "commit", "-q", "-m", message)


def _run(repo: Path, *extra: str) -> int:
    return check_release_trailers.main(
        ["--repo", str(repo), "--head", "HEAD", *extra]
    )


def test_visible_commit_without_pair_fails_and_with_pair_passes(tmp_path, capsys):  # noqa: PLR0913
    repo = _init_repo(tmp_path)
    _commit(repo, "frontend/src/pages/Home.tsx", "feat: new workshop home")

    assert _run(repo) == 1
    out = capsys.readouterr()
    assert "feat: new workshop home" in out.out
    assert "frontend/src/pages/Home.tsx" in out.out
    assert "Release-Note-ES" in out.out

    _commit(
        repo,
        "frontend/src/pages/Home.tsx",
        "feat: new workshop home\n\n"
        "Release-Note-ES: La portada del taller muestra el estado real.\n"
        "Release-Note-EN: The workshop home shows the real state.",
    )
    assert _run(repo) == 0
    assert "no blockers" in capsys.readouterr().out


def test_installer_and_launcher_paths_are_visible_surfaces(tmp_path):
    repo = _init_repo(tmp_path)
    for path in (
        "install.sh",
        "scripts/install-demiurgos.sh",
        "start-demiurgos.ps1",
        "desktop/Demiurgos.desktop",
        "src/tools/demiurgos-suite/wiki/api_server.py",
    ):
        _commit(repo, path, f"fix: touch {path}")
        assert _run(repo) == 1, path


def test_docs_tests_and_ci_only_commits_need_no_pair(tmp_path):
    repo = _init_repo(tmp_path)
    for path in (
        "docs/RELEASING.md",
        "README.md",
        "frontend/src/__tests__/Home.test.tsx",
        "src/tools/demiurgos-suite/wiki/tests/test_home.py",
        ".github/workflows/ci.yml",
        "skills/release-protocol/SKILL.md",
        "odd/tasks/release-trailer-guard.md",
    ):
        _commit(repo, path, f"docs: touch {path}")
        assert _run(repo) == 0, path


def test_unpaired_or_empty_trailer_fails_even_for_docs_only(tmp_path):
    repo = _init_repo(tmp_path)
    _commit(
        repo,
        "docs/GUIDE.md",
        "docs: missing English\n\nRelease-Note-ES: Solo español.",
    )
    assert _run(repo) == 1

    _commit(
        repo,
        "docs/GUIDE.md",
        "docs: empty value\n\nRelease-Note-ES:\nRelease-Note-EN: Something.",
    )
    assert _run(repo, "--base", "HEAD~1") == 1


def test_bypass_trailer_suppresses_missing_pair_for_internal_refactor(tmp_path):
    repo = _init_repo(tmp_path)
    _commit(
        repo,
        "frontend/src/lib/notes.ts",
        "refactor: split notes helper\n\n"
        "Release-Note-Bypass: refactor interno sin cambio visible",
    )
    assert _run(repo) == 0

    _commit(
        repo,
        "frontend/src/lib/notes.ts",
        "refactor: split notes helper\n\nRelease-Note-Bypass:",
    )
    assert _run(repo, "--base", "HEAD~1") == 1

    _commit(
        repo,
        "frontend/src/lib/notes.ts",
        "refactor: split notes helper\n\n"
        "Release-Note-Bypass: refactor interno\n"
        "Release-Note-ES: Falta inglés.",
    )
    assert _run(repo, "--base", "HEAD~1") == 1


def test_merge_commit_without_visible_diff_needs_no_pair(tmp_path):
    repo = _init_repo(tmp_path)
    _commit(repo, "docs/GUIDE.md", "docs: base")
    _git(repo, "checkout", "-q", "-b", "topic")
    _commit(repo, "docs/GUIDE.md", "docs: topic")
    _git(repo, "checkout", "-q", "-")
    _commit(repo, "docs/OTHER.md", "docs: main")
    _git(repo, "merge", "--no-ff", "-q", "topic", "-m", "Merge branch 'topic'")

    assert _run(repo, "--base", "HEAD~2") == 0


def test_clean_merge_combining_both_sides_in_one_visible_file_needs_no_pair(
    tmp_path,
):
    """A 3-way merge that unions edits from both branches changes the file
    relative to each parent without authoring anything; the branch commits
    carry the notes, so the merge itself must not be flagged."""
    repo = _init_repo(tmp_path)
    _commit_content(
        repo,
        "frontend/src/App.tsx",
        "one\ntwo\nthree\n",
        "feat: base\n\nRelease-Note-ES: Base.\nRelease-Note-EN: Base.",
    )
    _git(repo, "checkout", "-q", "-b", "topic")
    _commit_content(
        repo,
        "frontend/src/App.tsx",
        "one\ntwo\nthree-topic\n",
        "feat: topic\n\nRelease-Note-ES: Tema.\nRelease-Note-EN: Topic.",
    )
    _git(repo, "checkout", "-q", "-")
    _commit_content(
        repo,
        "frontend/src/App.tsx",
        "one-main\ntwo\nthree\n",
        "feat: main\n\nRelease-Note-ES: Principal.\nRelease-Note-EN: Main.",
    )
    _git(repo, "merge", "--no-ff", "-q", "topic", "-m", "Merge branch 'topic'")

    assert _run(repo, "--base", "HEAD~2") == 0


def _commit_content(repo: Path, filename: str, content: str, message: str) -> None:
    target = repo / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(repo, "add", filename)
    _git(repo, "commit", "-q", "-m", message)


def _conflicting_merge(repo: Path, merge_message: str) -> None:
    base = "docs: base\n\nRelease-Note-ES: Base.\nRelease-Note-EN: Base."
    _commit_content(repo, "frontend/src/App.tsx", "base\n", base)
    _git(repo, "checkout", "-q", "-b", "topic")
    _commit_content(
        repo,
        "frontend/src/App.tsx",
        "topic\n",
        "feat: topic\n\nRelease-Note-ES: Tema.\nRelease-Note-EN: Topic.",
    )
    _git(repo, "checkout", "-q", "-")
    _commit_content(
        repo,
        "frontend/src/App.tsx",
        "main\n",
        "feat: main\n\nRelease-Note-ES: Principal.\nRelease-Note-EN: Main.",
    )
    conflicted = subprocess.run(
        ["git", "-C", str(repo), "merge", "--no-ff", "topic", "-m", merge_message],
        capture_output=True,
        text=True,
    )
    assert conflicted.returncode != 0, "the fixture must produce a conflicted merge"
    _commit_content(repo, "frontend/src/App.tsx", "resolved\n", merge_message)


def test_merge_commit_resolving_visible_conflict_needs_pair(tmp_path, capsys):
    repo = _init_repo(tmp_path)
    _conflicting_merge(repo, "Merge branch 'topic'")

    assert _run(repo) == 1
    assert "frontend/src/App.tsx" in capsys.readouterr().out


def test_merge_commit_resolving_visible_conflict_accepts_pair(tmp_path):
    repo = _init_repo(tmp_path)
    _conflicting_merge(
        repo,
        "Merge branch 'topic'\n\n"
        "Release-Note-ES: La resolución del conflicto conserva ambos cambios.\n"
        "Release-Note-EN: The conflict resolution keeps both changes.",
    )

    assert _run(repo) == 0


def test_range_reports_only_offending_commits(tmp_path, capsys):
    repo = _init_repo(tmp_path)
    _commit(
        repo,
        "frontend/src/pages/Home.tsx",
        "feat: alpha covered\n\nRelease-Note-ES: Cubierto.\nRelease-Note-EN: Covered.",
    )
    _commit(repo, "frontend/src/pages/Other.tsx", "fix: gamma uncovered")
    _commit(
        repo,
        "frontend/src/pages/Home.tsx",
        "feat: beta covered\n\nRelease-Note-ES: Cubierto.\nRelease-Note-EN: Covered.",
    )

    assert _run(repo, "--base", "HEAD~2") == 1
    out = capsys.readouterr().out
    assert "gamma uncovered" in out
    assert "alpha covered" not in out
    assert "beta covered" not in out
    assert "1 commit(s)" in out


def test_resolve_range_fails_cleanly_on_unknown_revision(tmp_path, capsys):
    repo = _init_repo(tmp_path)
    _commit(repo, "docs/GUIDE.md", "docs: base")

    code = check_release_trailers.main(
        ["--repo", str(repo), "--base", "does-not-exist", "--head", "HEAD"]
    )
    assert code == 2
    assert "does-not-exist" in capsys.readouterr().err


def test_ci_and_release_workflows_run_the_trailer_guard():
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    ci_doc = yaml.safe_load(ci)
    job = ci_doc["jobs"]["release-trailers"]
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    assert "check_release_trailers.py" in runs
    checkouts = [step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@")]
    assert checkouts and checkouts[0]["with"]["fetch-depth"] == 0

    release = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    release_doc = yaml.safe_load(release)
    publish_runs = "\n".join(
        step.get("run", "") for step in release_doc["jobs"]["publish"]["steps"]
    )
    assert "check_release_trailers.py" in publish_runs
    assert publish_runs.index("check_release_trailers.py") < publish_runs.index("release_notes.py")
