#!/usr/bin/env python3
"""Build bilingual GitHub Release notes from commit trailers.

User-facing commits carry two trailers::

    Release-Note-ES: <neutral Spanish summary>
    Release-Note-EN: <English summary>

The release workflow runs this script on the tag push, collects the pairs
between the previous tag and the new one, and publishes one GitHub Release whose
body carries the Spanish and English lists for the website sync.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

TRAILER_ES = "Release-Note-ES"
TRAILER_EN = "Release-Note-EN"

ARTIFACT_NOTICE = (
    "Versioned artifact release for the one-command install flow. The channel "
    "tree lives on the public branch "
    "(raw.githubusercontent.com/maar1223/demiurgos-releases/main); this release "
    "mirrors the same artifacts for traceability. SHA256SUMS is minisign-signed "
    "(SHA256SUMS.minisig) and covers uv-shas.env, the scripts and every payload. "
    "The anonymous post-publish smoke installs from the public branch and gates "
    "the channel pointer (stable: latest; beta: latest-beta; S5-5, S0)."
)

FALLBACK_PAIR = (
    "Nueva versión publicada de Demiurgos.",
    "New Demiurgos release published.",
)

HEADINGS = {
    "es": "Notas de la versión",
    "en": "Release notes",
}

_TRAILER_LINE = re.compile(r"^([A-Za-z0-9-]+):\s*(.*)$")


class ReleaseNotesError(RuntimeError):
    """The release notes cannot be built from the commit history."""


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode != 0:
        raise ReleaseNotesError(
            f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}"
        )
    return result


def previous_tag(repo: Path, tag: str) -> str | None:
    """Return the closest tag reachable from the commit before ``tag``."""
    result = _git(repo, "describe", "--tags", "--abbrev=0", f"{tag}^", check=False)
    if result.returncode != 0:
        return None
    previous = result.stdout.strip()
    return previous if previous and previous != tag else None


def trailer_block(message: str) -> list[str]:
    """Return the final paragraph of a commit message."""
    lines = message.rstrip().splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    block: list[str] = []
    for line in reversed(lines):
        if not line.strip():
            break
        block.append(line)
    block.reverse()
    return block


def parse_trailer_pairs(message: str) -> list[tuple[str, str]]:
    """Extract paired Release-Note-ES/EN values from one commit message."""
    es: list[str] = []
    en: list[str] = []
    for line in trailer_block(message):
        match = _TRAILER_LINE.match(line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if key == TRAILER_ES:
            es.append(value)
        elif key == TRAILER_EN:
            en.append(value)

    if not es and not en:
        return []
    if len(es) != len(en) or not es:
        raise ReleaseNotesError(
            "Release-Note-ES and Release-Note-EN must be paired in the same commit"
        )
    for es_value, en_value in zip(es, en):
        if not es_value or not en_value:
            raise ReleaseNotesError("Release-Note-ES and Release-Note-EN cannot be empty")
    return list(zip(es, en))


def commit_messages(repo: Path, tag: str, previous: str | None) -> list[str]:
    rev_range = f"{previous}..{tag}" if previous else tag
    # %x1e terminates each commit body so messages containing newlines stay intact.
    result = _git(repo, "log", "--reverse", "--format=%B%x1e", rev_range)
    return [message.strip("\n") for message in result.stdout.split("\x1e") if message.strip()]


def collect_pairs(repo: Path, tag: str) -> tuple[list[tuple[str, str]], str | None, bool]:
    """Return (pairs, previous_tag, used_fallback)."""
    previous = previous_tag(repo, tag)
    pairs: list[tuple[str, str]] = []
    for message in commit_messages(repo, tag, previous):
        pairs.extend(parse_trailer_pairs(message))
    if pairs:
        return pairs, previous, False
    return [FALLBACK_PAIR], previous, True


def render_release_notes(pairs: list[tuple[str, str]]) -> str:
    lines = [ARTIFACT_NOTICE, "", f"## {HEADINGS['es']}", ""]
    lines.extend(f"- {es_value}" for es_value, _ in pairs)
    lines.extend(["", f"## {HEADINGS['en']}", ""])
    lines.extend(f"- {en_value}" for _, en_value in pairs)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="repository checkout")
    parser.add_argument("--tag", required=True, help="release tag being published")
    parser.add_argument("--output", required=True, help="markdown file to write")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    try:
        pairs, previous, used_fallback = collect_pairs(repo, args.tag)
    except ReleaseNotesError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    if used_fallback:
        print(
            "WARNING: no paired Release-Note-ES/Release-Note-EN trailers found "
            f"between {previous or 'the initial commit'} and {args.tag}; "
            "using the generic release line.",
            file=sys.stderr,
        )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_release_notes(pairs), encoding="utf-8")
    print(
        f"Release notes: {len(pairs)} bilingual note(s) from "
        f"{previous or 'initial history'}..{args.tag} -> {output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
