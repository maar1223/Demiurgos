# -*- coding: utf-8 -*-
"""Read per-field method rules from a methodology's own Markdown source (S2-S5).

The methodology OWNS its field rules. The app keeps only the field plan (keys
and order) and this documented convention:

    ## Reglas por campo

    ### <field_key>
    <the rule the assistant must follow while asking that field>

The section heading is matched case-insensitively with collapsed whitespace. A
subsection matches its field key after normalizing both sides: casefold, trim,
and treat ``_``, ``-`` and whitespace as a single space, so
``conflicto_interno`` matches ``### Conflicto interno``.

The parser is strict and bounded: only the ``## Reglas por campo`` section is
considered, a subsection body stops at the next ``##``/``###`` heading, and the
returned text is capped at :data:`MAX_RULE_CHARS` (an ellipsis marks a cut).
Anything missing resolves to ``None``; the function never raises so a malformed
or unreadable source degrades to "no rule" instead of breaking a guided turn.
"""

from __future__ import annotations

import re

#: The documented section that carries per-field rules.
SECTION_HEADING = "Reglas por campo"

#: The field brief never injects more than this many characters.
MAX_RULE_CHARS = 1200

_HEADING = re.compile(r"^(#{2,3})[ \t]+(.+)$")
_SEPARATORS = re.compile(r"[_\-]+")
_WHITESPACE = re.compile(r"\s+")
_NORMALIZED_SECTION = "reglas por campo"


def _normalize(text: str) -> str:
    """Casefold and collapse ``_``/``-``/whitespace into single spaces."""
    folded = _SEPARATORS.sub(" ", str(text).casefold().strip())
    return _WHITESPACE.sub(" ", folded).strip()


def _heading(line: str) -> tuple[int, str] | None:
    """Return ``(level, text)`` for an ATX ``##``/``###`` heading line."""
    match = _HEADING.match(line.strip())
    if match is None:
        return None
    return len(match.group(1)), match.group(2).strip()


def field_rule_from_source(source: str, key: str) -> str | None:
    """The rule for ``key`` inside ``source``'s ``## Reglas por campo``.

    Returns the subsection body without its heading, trimmed and bounded, or
    ``None`` when the section, the key or any body text is missing. Never
    raises: an unusable source or key resolves to ``None``.
    """
    try:
        return _extract(str(source or ""), str(key or ""))
    except Exception:  # noqa: BLE001 — a broken source must never break a turn
        return None


def _extract(source: str, key: str) -> str | None:
    target = _normalize(key)
    if not target:
        return None

    lines = source.splitlines()
    section_start: int | None = None
    for index, line in enumerate(lines):
        heading = _heading(line)
        if heading is None:
            continue
        level, text = heading
        if level == 2 and _normalize(text) == _NORMALIZED_SECTION:
            section_start = index + 1
            break
    if section_start is None:
        return None

    body: list[str] = []
    collecting = False
    for line in lines[section_start:]:
        heading = _heading(line)
        if heading is not None:
            level, text = heading
            if level == 2:
                break
            # A level-3 heading either starts the target subsection or closes it.
            if collecting:
                break
            collecting = _normalize(text) == target
            continue
        if collecting:
            body.append(line)

    if not collecting:
        return None
    text = "\n".join(body).strip()
    if not text:
        return None
    if len(text) > MAX_RULE_CHARS:
        text = text[: MAX_RULE_CHARS - 1] + "…"
    return text
