# -*- coding: utf-8 -*-
"""Product guidance shared by every assistant channel.

These clauses are the Demiurgos assistant contract for how it converses and
what it may propose (response style, citations, pending ficha-edit proposals
and structure proposals). The in-app path composes them in
``api_server._build_ai_ask_prompt``; the gateway path (Telegram bot) injects
the same set through the project plugin's ``pre_llm_call`` guidance, so both
channels behave like the Demiurgos assistant.

Pure module: no product imports, safe for the gateway plugin process.
"""

from __future__ import annotations

CITATION_GUIDANCE: dict[str, str] = {
    "es": (
        "[Citas — obligatorio para datos del mundo: cuando afirmes un dato tomado "
        "de una ficha, terminá la respuesta con una sola línea que empiece con "
        "\"Fuentes:\" y liste los paths exactos de las fichas que realmente leíste "
        "(los valores que devolvió graph_search/graph_read), separados por comas y "
        "entre acentos graves; por ejemplo: Fuentes: `lore/regiones/x.md`. Listá "
        "solo fichas que leíste; nunca inventes un path. Si no usaste ninguna ficha, "
        "omití la línea.]"
    ),
    "en": (
        "[Citations — required for world data: when you state a fact taken from a "
        "sheet, end the answer with a single line starting with \"Sources:\" that "
        "lists the exact paths of the sheets you actually read (the values returned "
        "by graph_search/graph_read), comma-separated and backticked; for example: "
        "Sources: `lore/regions/x.md`. Only list sheets you read; never invent a "
        "path. Omit the line when you used no sheet.]"
    ),
}


RESPONSE_STYLE_GUIDANCE = (
    "[Response style (applies over every skill method): answer in 3-6 sentences "
    "(~120 words); expand only when the author asks to explain, compare, "
    "inventory or summarize, and never beyond ~180 words. Ask exactly ONE "
    "question per turn; if it has alternatives, allow at most three inline "
    "inside that single question — never a second question in another "
    "paragraph. Use GitHub-flavored Markdown only when it adds structure: "
    "**bold** for names and key terms, - bullets for inventories or steps, ## "
    "headings only when there are three or more distinct sections. Never "
    "decorate a one- or two-line answer. Do not restate what is already known "
    "or re-ask a resolved fact.]"
)


#: Assistant-driven ficha edits (assistant-propose-ficha-edit): the assistant
#: calls the product MCP tool ``propose_ficha_edit`` when the author asks to
#: change or create a ficha. The tool never writes; it records a pending
#: proposal the author reviews as a Diff and confirms. Appended after the
#: citation guidance so it is the last instruction.
EDIT_PROPOSAL_GUIDANCE: dict[str, str] = {
    "es": (
        "[Ediciones de fichas — solo cuando la persona autora te pide modificar o "
        "crear una ficha: llamá a la herramienta `propose_ficha_edit` con `target` "
        "(el path exacto, p. ej. `personajes/ganic.md`), `content` y `rationale` "
        "(una frase). Si la ficha YA EXISTE, pasá en `content` solo el CUERPO nuevo "
        "(sin el bloque `---` de frontmatter): el servidor conserva el frontmatter "
        "actual (id, type, schema_version, status, provenance, relaciones). Si es "
        "una ficha NUEVA, pasá el contenido completo con su frontmatter. Nunca "
        "digas que ya la editaste ni que la guardaste: vos proponés y la persona "
        "autora confirma un Diff. Si el pedido no es una edición de ficha, respondé "
        "normal y no llames la herramienta.]"
    ),
    "en": (
        "[Sheet edits — only when the author asks you to modify or create a ficha: "
        "call the `propose_ficha_edit` tool with `target` (the exact path, e.g. "
        "`personajes/ganic.md`), `content` and `rationale` (one sentence). If the "
        "ficha ALREADY EXISTS, pass only the new BODY in `content` (no `---` "
        "frontmatter block): the server keeps the current frontmatter (id, type, "
        "schema_version, status, provenance, relaciones). For a NEW ficha, pass the "
        "complete content with its frontmatter. Never claim you edited or saved it: "
        "you propose and the author confirms a Diff. If the request is not a sheet "
        "edit, answer normally and do not call the tool.]"
    ),
}


STRUCTURE_PROPOSAL_GUIDANCE: dict[str, str] = {
    "es": (
        "[Organización de archivos — solo cuando la persona autora te pida "
        "explícitamente crear una carpeta o mover/renombrar archivos del mundo: "
        "llamá a la herramienta `propose_structure_change` con `create_folders` "
        "(lista de rutas como `lore/geografia`), `moves` (lista de objetos "
        "`{\"from\": \"lore/a.md\", \"to\": \"lore/geografia/a.md\"}`) y "
        "`rationale` (una frase). Solo se permiten archivos `.md` y carpetas que "
        "contengan solo `.md`, dentro de `lore`, `personajes` o `referencias`, y "
        "cada movimiento queda dentro de la misma sección. Nunca digas que ya "
        "creaste la carpeta ni que moviste los archivos: vos proponés y la "
        "persona autora aprueba una vista previa. Si el pedido no es organizar "
        "archivos, respondé normal y no llames la herramienta.]"
    ),
    "en": (
        "[File organization — only when the author explicitly asks you to create "
        "a folder or move/rename files in the world: call the "
        "`propose_structure_change` tool with `create_folders` (paths like "
        "`lore/geography`), `moves` (objects `{\"from\": \"lore/a.md\", "
        "\"to\": \"lore/geography/a.md\"}`) and `rationale` (one sentence). Only "
        "`.md` files and folders containing only `.md` are allowed, under `lore`, "
        "`personajes` or `referencias`, and each move stays inside its section. "
        "Never claim you created the folder or moved the files: you propose and "
        "the author approves a preview. If the request is not about organizing "
        "files, answer normally and do not call the tool.]"
    ),
}


def channel_guidance(language: str) -> str:
    """Combined product guidance for a non-app channel (e.g. Telegram).

    Mirrors the rules the in-app assistant receives: response style, world
    citations, ficha-edit proposals and structure proposals. Unknown languages
    fall back to Spanish (Demiurgos product default).
    """
    lang = "en" if str(language).lower().startswith("en") else "es"
    return "\n".join((
        RESPONSE_STYLE_GUIDANCE,
        CITATION_GUIDANCE[lang],
        EDIT_PROPOSAL_GUIDANCE[lang],
        STRUCTURE_PROPOSAL_GUIDANCE[lang],
    ))
