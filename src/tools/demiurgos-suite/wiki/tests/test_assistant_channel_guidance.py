# -*- coding: utf-8 -*-
"""Product guidance shared by every assistant channel (Telegram included).

The in-app assistant path composes the Demiurgos response style, citation,
ficha-edit proposal and structure proposal rules into its prompt. The gateway
channel (Telegram bot) must receive the same product rules; without them the
model sent full files instead of bodies and omitted the ``Fuentes:`` line.
"""

from __future__ import annotations

from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
_WIKI = _HERE.parent
_SUITE = _WIKI.parent
for _path in (str(_WIKI), str(_SUITE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

_REPO_ROOT = Path(__file__).resolve().parents[1].parents[3]
_PLUGIN = (
    _REPO_ROOT / ".hermes" / "plugins" / "demiurgos-idea-capture" / "__init__.py"
)


def test_channel_guidance_carries_the_product_rules_for_every_language():
    from assistant_guidance import channel_guidance

    for language in ("es", "en"):
        text = channel_guidance(language)
        assert "Fuentes:" in text or "Sources:" in text
        assert "propose_ficha_edit" in text
        assert "propose_structure_change" in text
        assert "sheet edit" in text.lower() or "ediciones de fichas" in text.lower()


def test_channel_guidance_defaults_unknown_languages_to_spanish():
    from assistant_guidance import channel_guidance

    assert channel_guidance("fr") == channel_guidance("es")
    assert channel_guidance("en") != channel_guidance("es")


def test_plugin_guidance_context_injects_the_product_channel_guidance():
    text = _PLUGIN.read_text(encoding="utf-8")
    assert "channel_guidance" in text
