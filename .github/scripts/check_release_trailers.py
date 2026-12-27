#!/usr/bin/env python3
"""Guard the bilingual release trailers that the public website renders.

CI runs this on every push to ``master`` and every pull request, and the
release workflow runs it inside the ``publish`` job on the tag range before it
builds the release notes. A failure here is cheap; discovering missing notes
after a tag was already published as a generic line is not.

Rules:

- A commit that carries ``Release-Note-ES`` and/or ``Release-Note-EN`` must
  pair them in the same final trailer block, with non-empty values (the parser
  is ``release_notes.py``'s, so CI, the release and the website agree).
- A commit that touches a user-visible surface (the app, the installers, the
  launcher) must carry at least one pair. Docs, tests, CI and tooling paths
  are not visible surfaces and need no pair.
- A commit that touches a visible surface for an internal reason only (a
  refactor with no user-facing effect) declares
  ``Release-Note-Bypass: <reason>`` in the same final block.
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import release_notes  # noqa: E402

TRAILER_BYPASS = "Release-Note-Bypass"

# User-visible surfaces: the app, the installers and the launcher. Docs,
# tests, CI, skills and internal tooling are intentionally absent.
VISIBLE_PATTERNS = (
    "frontend/src/**",
    "frontend/public/**",
    "frontend/index.html",
    "src/**",
    "install.sh",
    "install.ps1",
    "start-demiurgos.ps1",
    "start-api.ps1",
    "start-gateway.ps1",
    "desktop/**",
    "scripts/install-demiurgos.sh",
    "scripts/install-demiurgos.ps1",
    "scripts/install-local.sh",
    "scripts/install-cli-stack.ps1",
    "scripts/provision-hermes.sh",
    "scripts/provision-hermes.ps1",
    "scripts/start-demiurgos.sh",
    "scripts/demiurgos",
    "scripts/lib/**",
)

_BYPASS_LINE = re.compile(rf"^{re.escape(TRAILER_BYPASS)}:\s*(.*)$")


class CheckError(RuntimeError):
    """The requested commit range cannot be inspected."""


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise CheckError(
            f"git {' '.join(args)} failed: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout


def _resolve(repo: Path, revision: str) -> str:
    return _git(repo, "rev-parse", "--verify", f"{revision}^{{commit}}").strip()


def commit_range(repo: Path, base: str, head: str) -> list[str]:
    """Commits in ``base..head`` (oldest first); just ``head`` without a base."""
    head_sha = _resolve(repo, head)
    if base and set(base) != {"0"}:
        base_sha = _resolve(repo, base)
        return _git(repo, "rev-list", "--reverse", f"{base_sha}..{head_sha}").split()
    return [head_sha]


def is_test_path(path: str) -> bool:
    parts = path.split("/")
    if any(part in ("__tests__", "tests") for part in parts[:-1]):
        return True
    name = parts[-1]
    return name.startswith("test_") or ".test." in name or ".spec." in name


def visible_paths(paths: list[str]) -> list[str]:
    visible = []
    for path in paths:
        if is_test_path(path):
            continue
        if any(fnmatch.fnmatchcase(path, pattern) for pattern in VISIBLE_PATTERNS):
            visible.append(path)
    return visible


def touched_files(repo: Path, sha: str) -> list[str]:
    """Paths a commit changes; for merges, only the conflict-resolution ones.

    A clean merge only joins parent histories, so it needs no notes of its
    own (the constituent commits carry them). ``git merge-tree --write-tree``
    reproduces the conflict-free merge tree; when it matches the merge
    commit, the merge authored nothing. Only a merge whose tree differs from
    the clean merge (a manual conflict resolution or an evil merge) lists its
    ``--cc`` files, so an edited visible file is still caught.
    """
    parents = _git(repo, "rev-list", "--parents", "-n", "1", sha).split()
    args = ["diff-tree", "--no-commit-id", "--name-only", "-r", "--root"]
    if len(parents) > 2:
        if len(parents) == 3:
            try:
                clean_tree = _git(
                    repo, "merge-tree", "--write-tree", parents[1], parents[2]
                ).splitlines()[0].strip()
            except (CheckError, IndexError):
                clean_tree = ""
            merge_tree = _git(repo, "rev-parse", f"{sha}^{{tree}}").strip()
            if clean_tree and clean_tree == merge_tree:
                return []
        args.append("--cc")
    args.extend(["-z", sha])
    out = _git(repo, *args)
    return [entry for entry in out.split("\0") if entry]


def bypass_reason(message: str) -> str | None:
    for line in release_notes.trailer_block(message):
        match = _BYPASS_LINE.match(line)
        if match:
            return match.group(1).strip()
    return None


def inspect_commit(repo: Path, sha: str) -> tuple[str, list[str]]:
    message = _git(repo, "log", "-1", "--format=%B", sha)
    subject = _git(repo, "log", "-1", "--format=%s", sha).strip()
    problems: list[str] = []

    pairs: list[tuple[str, str]] = []
    try:
        pairs = release_notes.parse_trailer_pairs(message)
    except release_notes.ReleaseNotesError as error:
        problems.append(str(error))

    bypass = bypass_reason(message)
    if bypass is not None and not bypass:
        problems.append(f"{TRAILER_BYPASS} cannot be empty")

    if not pairs and bypass is None:
        visible = visible_paths(touched_files(repo, sha))
        if visible:
            shown = ", ".join(visible[:3])
            extra = f" (+{len(visible) - 3} more)" if len(visible) > 3 else ""
            problems.append(
                "user-visible change without the bilingual notes "
                f"(touches {shown}{extra}); add Release-Note-ES and "
                "Release-Note-EN, or declare Release-Note-Bypass: <reason> "
                "for an internal refactor"
            )

    return subject, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="repository checkout")
    parser.add_argument(
        "--base",
        default="",
        help="first excluded revision (all-zero/empty checks --head alone)",
    )
    parser.add_argument("--head", default="HEAD", help="last included revision")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    try:
        shas = commit_range(repo, args.base, args.head)
        inspected = [(sha, *inspect_commit(repo, sha)) for sha in shas]
    except CheckError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    offenders = 0
    for sha, subject, problems in inspected:
        if not problems:
            continue
        offenders += 1
        print(f"{sha[:7]} {subject}")
        for problem in problems:
            print(f"  - {problem}")

    if offenders:
        print(
            f"\nrelease-trailers: {offenders} commit(s) need attention "
            f"out of {len(inspected)} checked"
        )
        return 1
    print(f"release-trailers: {len(inspected)} commit(s) checked, no blockers")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
