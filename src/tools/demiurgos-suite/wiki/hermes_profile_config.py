# -*- coding: utf-8 -*-
"""Idempotent YAML merge for the Demiurgos-owned skills folder (WU 0.2).

The installer (``install.sh``) owns the dedicated product profile
(``$HERMES_CONFIG``) and registers the checkout's skills folder through
``skills.external_dirs``. The legacy ``cat >> ... skills:`` append could
duplicate the block on re-runs; this module replaces it with a single,
idempotent merge that preserves sibling keys (``creation_nudge_interval``)
and every other top-level key.

Contract (design Decision 5)::

    merge_skills_external_dirs(config_path, skills_dir) -> bool
        True  when the config was written,
        False when the entry was already present.

The merge never crashes on missing/empty/non-mapping configs: it starts from
``{}`` and always produces a valid mapping. ``resolve_skills_dir`` is the
canonical resolver of the owned folder under a checkout root, used by the
installer so the registered path is a single source of truth.

``provision_test_profile`` (WU-3, REQ-TPP-1..5) reuses the same idempotent
writers to build a dedicated ``HERMES_HOME``-layout test profile for the live
probe: it enables the ``demiurgos-idea-capture`` plugin, adds the ``skills``
toolset, registers the owned skills folder, disables the telegram platform
(REQ-TPP-6, WU-4), and raises ``logging.level`` to ``DEBUG`` (REQ-LPH-8, WU-4).
It refuses the personal ``~/.hermes`` profile (P0-8) and never writes outside
the requested root.
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

#: Canonical location of the Demiurgos-owned skills folder under a checkout root.
SKILLS_DIR_REL = Path("data") / "methodology" / "skills"

#: MCP server that gives the assistant its world-reading tools. This is the
#: product's differentiator: without it the assistant answers like a generic
#: chat. See ``docs/architecture/ASSISTANT_WORLD_READING.md``.
GRAPH_MCP_SERVER_NAME = "demiurgos-graph"

#: Entry point the product registers. It resolves the data root at runtime
#: (``data_root.resolve_data_root``) and derives ``--mundo``; registering
#: ``graph_mcp_server.py`` directly would force a hardcoded ``--mundos-path``,
#: which is how the assistant went blind on 2026-11-18.
GRAPH_MCP_LAUNCHER_REL = Path("src") / "tools" / "demiurgos-suite" / "wiki" / "mcp_launcher.py"

#: Legacy MCP server the product used to register for cross-session memory.
#: Engram is no longer part of the product (its own assistant memory replaced
#: it), so provisioning removes this entry from profiles that still carry it.
ENGRAM_MCP_SERVER_NAME = "engram"

#: The launcher-exported app-root variable (code tree), used only as the
#: profile's ``cwd`` and as the prefix of an app-relative entry point.
GRAPH_MCP_APP_ROOT_EXPR = "${env:DEMIURGOS_ROOT}"

#: The gateway plugin a provisioned test profile must opt into (REQ-TPP-1).
PLUGIN_NAME = "demiurgos-idea-capture"

#: The personal Hermes profile provisioning must never touch (P0-8, REQ-TPP-4).
PERSONAL_HERMES_HOME = Path.home() / ".hermes"

#: Tracked native-skill carrier copied into the model-turn profile seed. Valid
#: ``name:``/``description:`` frontmatter (verified src/skills/narrative-design/SKILL.md).
SEED_SKILL_NAME = "narrative-design"

#: Checkout-relative location of the tracked carrier skills (REQ-TPP-7).
CARRIER_SKILLS_REL = Path("src") / "skills"

#: Scratch dir (scoped to the dedicated profile root) holding the seeded skill.
SEED_DIR_NAME = "skills-seed"


class ProfileProvisioningError(RuntimeError):
    """Refused to provision a profile (P0-8 personal home, or a bad root)."""


def is_personal_hermes_home(root: Path) -> bool:
    """True when ``root`` resolves to the personal ``~/.hermes`` profile (P0-8)."""
    return Path(root).expanduser().resolve() == PERSONAL_HERMES_HOME.resolve()


def resolve_skills_dir(repo_root: Path) -> Path:
    """Resolve the owned skills folder under a checkout root.

    Returns the absolute, symlink-free path of
    ``<repo_root>/data/methodology/skills``.
    """
    return (Path(repo_root) / SKILLS_DIR_REL).expanduser().resolve()


def merge_skills_external_dirs(config_path: Path, skills_dir: Path) -> bool:
    """Ensure ``config_path`` has ONE ``skills.external_dirs`` list containing ``skills_dir``.

    Idempotent; preserves ``creation_nudge_interval`` and every other key.
    Returns True when written, False when the entry was already present.
    """
    import yaml

    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    skills = data.get("skills")
    if not isinstance(skills, dict):
        skills = {}
        data["skills"] = skills
    dirs = skills.get("external_dirs")
    if not isinstance(dirs, list):
        dirs = [dirs] if isinstance(dirs, str) else []
        skills["external_dirs"] = dirs
    entry = str(Path(skills_dir).expanduser().resolve())
    if entry in dirs:
        return False
    dirs.append(entry)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return True


def merge_graph_mcp_server(config_path: Path) -> bool:
    """Ensure ``mcp_servers.demiurgos-graph`` launches ``mcp_launcher.py``.

    The server is the assistant's only structured way to read the author's
    world, so its registration is a product invariant, not a local tweak:

    - the entry point is ``mcp_launcher.py``, which resolves ``<data root>/mundos``
      through ``data_root.resolve_data_root()`` and derives ``--mundo``;
    - no ``--mundos-path`` and no world name are ever written, because a
      hardcoded author-data path is exactly the 2026-11-18 incident (the profile
      pointed at the code tree, where ``mundos/`` does not exist);
    - the merge is idempotent AND corrective: a stale entry is rewritten, since
      ``config.yaml`` survives upgrades and nothing else would heal it.

    Sibling servers and every other top-level key are preserved. Returns True
    when the config was written, False when the entry was already canonical.
    """
    import yaml

    data: dict = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    servers = data.get("mcp_servers")
    if not isinstance(servers, dict):
        servers = {}
        data["mcp_servers"] = servers

    canonical = {
        # The interpreter that runs provisioning is the app venv, the only one
        # that has the wiki dependencies. A bare "python3" does not exist on
        # Windows (2026-12-09), so the server never launched and the assistant
        # lost world reading silently. ``sys.executable`` is the venv the
        # installer invoked, and the "${env:DEMIURGOS_ROOT}" cwd keeps the entry
        # point portable across installs.
        "command": sys.executable or "python3",
        "cwd": GRAPH_MCP_APP_ROOT_EXPR,
        "args": [f"{GRAPH_MCP_APP_ROOT_EXPR}/{GRAPH_MCP_LAUNCHER_REL.as_posix()}"],
    }
    current = servers.get(GRAPH_MCP_SERVER_NAME)
    merged = {**current, **canonical} if isinstance(current, dict) else canonical
    if merged == current:
        return False

    servers[GRAPH_MCP_SERVER_NAME] = merged
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return True


def remove_engram_mcp_server(config_path: Path) -> bool:
    """Drop the legacy ``mcp_servers.engram`` entry from the product profile.

    The product keeps its own assistant memory, so the Engram MCP server is no
    longer provisioned. A profile written by an older installer still carries
    the entry, and nothing else would heal it — so this runs next to
    :func:`merge_graph_mcp_server` on every install and re-run.

    It is corrective and idempotent: every other MCP server and every other
    top-level key is preserved, a missing or malformed config is left untouched,
    and a profile without the entry is not rewritten. Returns True when the
    config was written, False when there was nothing to remove.
    """
    import yaml

    if not config_path.is_file():
        return False
    try:
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return False
    if not isinstance(loaded, dict):
        return False
    servers = loaded.get("mcp_servers")
    if not isinstance(servers, dict) or ENGRAM_MCP_SERVER_NAME not in servers:
        return False

    del servers[ENGRAM_MCP_SERVER_NAME]
    config_path.write_text(
        yaml.safe_dump(loaded, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return True


def merge_plugins_enabled(config_path: Path, plugin_name: str) -> bool:
    """Ensure ``config_path`` has ONE ``plugins.enabled`` list containing ``plugin_name``.

    Same idempotent-YAML shape as :func:`merge_skills_external_dirs`: idempotent,
    preserves every sibling key, coerces a scalar/missing list, and never crashes
    on a missing/empty/non-mapping config. Returns True when written, False when
    the entry was already present.
    """
    import yaml

    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    plugins = data.get("plugins")
    if not isinstance(plugins, dict):
        plugins = {}
        data["plugins"] = plugins
    enabled = plugins.get("enabled")
    if not isinstance(enabled, list):
        enabled = [enabled] if isinstance(enabled, str) else []
        plugins["enabled"] = enabled
    if plugin_name in enabled:
        return False
    enabled.append(plugin_name)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return True


def ensure_skills_toolset(config_path: Path, *, enabled: bool) -> bool:
    """Add or remove ONLY ``skills`` in ``platform_toolsets.api_server``.

    Runtime reconcile writer (design Q2, spec REQ-NC-3): loading the YAML,
    ensuring ``platform_toolsets.api_server`` is a list, appending ``"skills"``
    when ``enabled`` or removing only ``"skills"`` when not — every other key,
    tool, and block is preserved. The write is atomic (temp sibling +
    ``os.replace``) and the whole operation never crashes on missing/empty/
    non-mapping configs.

    Returns True when the file was written, False when it already was in the
    desired state (so a zero-world-OFF config without ``skills`` is a no-op
    that leaves the dedicated profile byte-identical).
    """
    import yaml

    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    toolsets = data.get("platform_toolsets")
    if not isinstance(toolsets, dict):
        toolsets = {}
        data["platform_toolsets"] = toolsets
    tools = toolsets.get("api_server")
    if not isinstance(tools, list):
        tools = [tools] if isinstance(tools, str) else []
        toolsets["api_server"] = tools
    if enabled:
        if "skills" in tools:
            return False
        tools.append("skills")
    else:
        if "skills" not in tools:
            return False
        tools = [tool for tool in tools if tool != "skills"]
        toolsets["api_server"] = tools
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = config_path.with_name(f".{config_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        os.replace(str(tmp), str(config_path))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return True


#: Toolsets the product never exposes to the assistant.
#:
#: The Demiurgos assistant reads the world through the product MCP server
#: (``demiurgos-graph``), captures ideas and proposes ficha edits through the
#: product plugin, researches with ``web`` and reads native skills. Every
#: capability that gives the model host access or unattended automation is
#: removed here: shell/processes (``terminal``), filesystem read/write/search
#: (``file``), arbitrary Python (``code_execution``), subagents
#: (``delegation``), persistent jobs (``cronjob``), remote connectors
#: (``connections``), plus browser automation, desktop control and the side
#: capabilities with no Demiurgos feature attached. A live incident on the
#: Windows VM showed the Telegram bot running shell commands and Python over
#: ``%LOCALAPPDATA%`` because only browser/computer_use were disabled.
PRODUCT_DISABLED_TOOLSETS = (
    "terminal",
    "file",
    "code_execution",
    "browser",
    "computer_use",
    "delegation",
    "cronjob",
    "kanban",
    "connections",
    "session_search",
    "memory",
    "todo",
    "tts",
    "image_gen",
    "video",
    "video_gen",
    "x_search",
)

#: Default-deny allowlist of BUILT-IN toolsets per gateway platform the product
#: serves. Hermes adds the product MCP server (``demiurgos-graph``) and plugin
#: tools (``demiurgos``: ``capture_idea``) outside this built-in list; an
#: explicit ``platform_toolsets.<platform>`` list replaces the platform's
#: default full bundle (``hermes-telegram`` / ``hermes-api-server``), so a
#: future Hermes default or a manual ``hermes tools`` edit cannot re-expose
#: host tools without changing this allowlist. ``skills`` is NOT written here:
#: the installer never enables it; the runtime writer
#: (``ensure_skills_toolset``) appends it to ``api_server`` when the native
#: channel decides.
PRODUCT_PLATFORM_TOOLSETS = ("web", "clarify")
PRODUCT_TOOLSET_PLATFORMS = ("api_server", "telegram")


def merge_platform_tool_allowlist(
    config_path: Path,
    platforms: tuple[str, ...] = PRODUCT_TOOLSET_PLATFORMS,
    toolsets: tuple[str, ...] = PRODUCT_PLATFORM_TOOLSETS,
) -> bool:
    """Pin each product platform's toolset list to *toolsets* (idempotent).

    Sees the same contract as the other merges in this module: preserve every
    sibling key and every other platform entry, coerce a scalar list, write
    through a temp sibling with ``os.replace``, never crash on a
    missing/empty/non-mapping config. Returns True when the file was written,
    False when every platform already had the exact list.
    """
    import yaml

    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    block = data.get("platform_toolsets")
    if not isinstance(block, dict):
        block = {}
        data["platform_toolsets"] = block
    desired = list(toolsets)
    changed = False
    for platform in platforms:
        current = block.get(platform)
        if not isinstance(current, list):
            current = [current] if isinstance(current, str) else []
        if current != desired:
            block[platform] = list(desired)
            changed = True
    if not changed:
        return False
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = config_path.with_name(f".{config_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        os.replace(str(tmp), str(config_path))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return True


def merge_disabled_toolsets(
    config_path: Path, toolset_names: tuple[str, ...] = PRODUCT_DISABLED_TOOLSETS
) -> bool:
    """Ensure ``agent.disabled_toolsets`` contains every name (idempotent).

    The gateway reads the list per turn (``gateway/run_turn.py``), so the
    assistant never offers a tool whose binary the installer declined. Like the
    other merges in this module: preserve sibling entries and every top-level
    key, coerce a scalar list, write through a temp sibling with
    ``os.replace``, and never crash on a missing/empty/non-mapping config.

    Returns True when the file was written, False when every name was already
    disabled (so a repeated install leaves the profile byte-identical).
    """
    import yaml

    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    agent = data.get("agent")
    if not isinstance(agent, dict):
        agent = {}
        data["agent"] = agent
    disabled = agent.get("disabled_toolsets")
    if not isinstance(disabled, list):
        disabled = [disabled] if isinstance(disabled, str) else []
    missing = [name for name in toolset_names if name not in disabled]
    if not missing:
        return False
    disabled = [*disabled, *missing]
    agent["disabled_toolsets"] = disabled
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = config_path.with_name(f".{config_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        os.replace(str(tmp), str(config_path))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return True


def merge_platform_disabled(config_path: Path, platform_name: str) -> bool:
    """Ensure ``platforms.<platform_name>.enabled`` is ``False`` (idempotent).

    Sets the explicit-disable marker the gateway's env pass honors
    (``gateway/config_loader.py:142-143`` -> ``gateway/config_env.py:184-190`` /
    ``:385-386``), so no environment credential can start that adapter — for
    telegram this avoids the non-retryable startup conflict that exits the
    gateway ``78`` (REQ-TPP-6). Same idempotent-YAML shape as
    :func:`merge_plugins_enabled`: preserves every sibling key, coerces a
    non-mapping platform block, and returns True when written, False when the
    platform was already disabled.
    """
    import yaml

    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    platforms = data.get("platforms")
    if not isinstance(platforms, dict):
        platforms = {}
        data["platforms"] = platforms
    block = platforms.get(platform_name)
    if not isinstance(block, dict):
        block = {}
        platforms[platform_name] = block
    if block.get("enabled") is False:
        return False
    block["enabled"] = False
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return True


def merge_platform_gateway_restart_notification(
    config_path: Path, platform_name: str, *, enabled: bool = False
) -> bool:
    """Ensure ``platforms.<platform_name>.gateway_restart_notification`` is ``enabled``.

    Hermes pings that platform with "⚠️ Hermes is shutting down …" on every
    gateway stop and "♻️ Gateway online" on start unless this key is false
    (``gateway/config.py`` ``PlatformConfig.gateway_restart_notification``,
    documented there as noise on end-user platforms). Demiurgos restarts its
    own gateway as part of normal launcher work, so the dedicated profile opts
    out of those pings. Same idempotent-YAML shape as
    :func:`merge_plugins_enabled`: preserves every sibling key, coerces a
    non-mapping platform block, and returns True when written, False when the
    platform already carried the value.
    """
    import yaml

    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    platforms = data.get("platforms")
    if not isinstance(platforms, dict):
        platforms = {}
        data["platforms"] = platforms
    block = platforms.get(platform_name)
    if not isinstance(block, dict):
        block = {}
        platforms[platform_name] = block
    if block.get("gateway_restart_notification") is enabled:
        return False
    block["gateway_restart_notification"] = enabled
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return True


#: Platform hint written into the Demiurgos-owned Hermes profile for the
#: ``api_server`` surface. The stock Hermes hint assumes a plain-text renderer
#: and explicitly forbids markdown, but the Demiurgos chat bubble renders GFM
#: (``AIAssistantSidebar`` -> ``MarkdownBody``). A ``replace`` spec is required:
#: an ``append`` would leave the prohibition in place. The text keeps the file
#: and media delivery contract the stock hint also carries.
API_SERVER_PLATFORM_HINT = (
    "You're responding through the Demiurgos API server. The rendering layer "
    "supports GitHub-flavored Markdown: **bold**, - bullets, ## headings, "
    "tables and code fences all render. Use Markdown only when it adds "
    "structure; never decorate a one- or two-line answer. Treat this like a "
    "conversation, not a document: keep responses brief and natural, and ask "
    "at most one question per turn. File/media delivery: images referenced as "
    "MEDIA:/absolute/path tags (.png, .jpg, .jpeg, .gif, .webp, .bmp, up to "
    "5MB) are inlined as base64 data URLs in responses on the chat, "
    "completions, and responses endpoints. Non-image files are NOT intercepted "
    "anywhere, and the runs endpoint intercepts nothing — a MEDIA: tag there "
    "renders as literal text exposing a raw host filesystem path. For those "
    "cases, state the plain file path in your response text instead of a "
    "MEDIA: tag."
)


def merge_platform_hints(
    config_path: Path,
    platform_name: str,
    *,
    replace: str | None = None,
    append: str | None = None,
) -> bool:
    """Ensure ``platform_hints.<platform_name>`` carries the given spec.

    Hermes resolves this top-level key through
    ``agent/system_prompt.py:_resolve_platform_hint``: ``replace`` substitutes
    the built-in platform hint and ``append`` adds text to it. The Demiurgos
    owner writes a full ``replace`` for ``api_server`` because the stock hint
    forbids markdown and an append cannot remove that prohibition.

    Same idempotent-YAML shape as :func:`merge_plugins_enabled`: preserves every
    sibling key and every other platform hint, coerces a non-mapping
    ``platform_hints`` block, returns True when written and False when the spec
    already matched (byte-preserving no-op). Raises ``ValueError`` when neither
    ``replace`` nor ``append`` is supplied.
    """
    if replace is None and append is None:
        raise ValueError("merge_platform_hints requires replace or append")
    import yaml

    spec: dict[str, str] = {}
    if replace is not None:
        spec["replace"] = replace
    if append is not None:
        spec["append"] = append
    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    hints = data.get("platform_hints")
    if not isinstance(hints, dict):
        hints = {}
        data["platform_hints"] = hints
    if hints.get(platform_name) == spec:
        return False
    hints[platform_name] = spec
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = config_path.with_name(f".{config_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        os.replace(str(tmp), str(config_path))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return True


def merge_logging_level(config_path: Path, level: str) -> bool:
    """Ensure ``logging.level`` equals ``level`` (idempotent; REQ-LPH-8).

    Raises the dedicated profile's ``agent.log`` to ``DEBUG`` so the gateway's
    hook-registration lines (``hermes_cli/plugins.py:914``, DEBUG-only) become
    observable. Same idempotent-YAML shape as :func:`merge_plugins_enabled`:
    preserves every sibling key, coerces a non-mapping ``logging`` block, and
    returns True when written, False when the level already matched.
    """
    import yaml

    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    logging_block = data.get("logging")
    if not isinstance(logging_block, dict):
        logging_block = {}
        data["logging"] = logging_block
    if logging_block.get("level") == level:
        return False
    logging_block["level"] = level
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return True


def provision_test_profile(root: Path, repo_root: Path) -> Path:
    """Provision a dedicated ``HERMES_HOME``-layout test profile under ``root``.

    Writes ``<root>/config.yaml`` with the contract required by the live
    probe's config-level evidence: the ``demiurgos-idea-capture`` plugin opt-in
    (REQ-TPP-1), the ``skills`` toolset in ``platform_toolsets.api_server``
    (REQ-TPP-2), the owned ``skills.external_dirs`` (REQ-TPP-3), the product's
    disabled toolsets (browser/computer_use, matching the installer), a telegram-free
    platform block (REQ-TPP-6), the ``api_server`` platform hint that permits
    GFM markdown (assistant response style), and ``logging.level: DEBUG``
    (REQ-LPH-8) so the gateway's hook-registration lines become observable in
    ``agent.log``.

    Refuses the personal ``~/.hermes`` profile and writes nothing under it
    (REQ-TPP-4, P0-8). Re-running is a no-op for all five writers. Returns the
    path of the written ``config.yaml``.
    """
    root = Path(root).expanduser().resolve()
    if is_personal_hermes_home(root):
        raise ProfileProvisioningError(
            f"refused to provision the personal profile {PERSONAL_HERMES_HOME} "
            "(P0-8); target a dedicated test profile root instead"
        )
    root.mkdir(parents=True, exist_ok=True)
    config = root / "config.yaml"
    merge_plugins_enabled(config, PLUGIN_NAME)
    merge_disabled_toolsets(config)
    merge_platform_tool_allowlist(config)
    ensure_skills_toolset(config, enabled=True)
    merge_skills_external_dirs(config, resolve_skills_dir(repo_root))
    merge_platform_disabled(config, "telegram")
    merge_platform_hints(config, "api_server", replace=API_SERVER_PLATFORM_HINT)
    merge_logging_level(config, "DEBUG")
    return config


def merge_model_provider(
    config_path: Path, provider: str, model: str, base_url: str
) -> bool:
    """Ensure ``config_path`` has ``model:{provider,default,base_url}``. Idempotent.

    Writes the canonical reader keys the installed runtime resolves: ``model.provider``,
    ``model.default`` (the model id) and ``model.base_url``. Preserves sibling keys
    under an existing ``model:`` block (e.g. ``context_length``, ``options``).
    Same idempotent-YAML shape as :func:`merge_plugins_enabled`: returns True when
    written, False when already matching (byte-preserving no-op).
    """
    import yaml

    data = {}
    if config_path.is_file():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    model_block = data.get("model")
    if not isinstance(model_block, dict):
        model_block = {}
        data["model"] = model_block
    if (
        model_block.get("provider") == provider
        and model_block.get("default") == model
        and model_block.get("base_url") == base_url
    ):
        return False
    model_block["provider"] = provider
    model_block["default"] = model
    model_block["base_url"] = base_url
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return True


def _seed_skill(seed_dir: Path, carrier_dir: Path) -> bool:
    """Copy ``carrier_dir`` (recursively) into ``seed_dir`` when bytes differ.

    Byte-preserving on re-run: a target file whose content already matches is not
    rewritten. Raises ``ProfileProvisioningError`` when ``carrier_dir/SKILL.md`` is
    absent — a missing tracked carrier is a loud provisioning error, never a
    silent empty seed. Returns True when at least one file was written.
    """
    carrier_dir = Path(carrier_dir).expanduser().resolve()
    carrier_skill = carrier_dir / "SKILL.md"
    if not carrier_skill.is_file():
        raise ProfileProvisioningError(
            f"cannot seed skill: no SKILL.md in tracked carrier {carrier_dir} "
            "(a missing tracked carrier is a loud provisioning error, "
            "never a silent empty seed)"
        )
    seed_dir = Path(seed_dir).expanduser().resolve()
    written = False
    for source in sorted(carrier_dir.rglob("*")):
        if not source.is_file():
            continue
        target = seed_dir / source.relative_to(carrier_dir)
        if target.is_file() and target.read_bytes() == source.read_bytes():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        written = True
    return written


def provision_model_turn_profile(
    root: Path, repo_root: Path, *, provider: str, model: str, base_url: str
) -> Path:
    """Provision a dedicated model-turn profile (REQ-TPP-7). Reuses provision_test_profile.

    Order: (1) ``root`` resolve -> ``is_personal_hermes_home`` -> ``ProfileProvisioningError``
    (P0-8, no write); (2) ``provision_test_profile(root, repo_root)`` (five existing
    writers); (3) ``merge_model_provider`` writes the ``model:`` block; (4) seed the
    REAL tracked carrier ``<repo_root>/src/skills/<SEED_SKILL_NAME>/`` into
    ``<root>/skills-seed/<SEED_SKILL_NAME>/``; (5) register ``<root>/skills-seed`` via
    ``merge_skills_external_dirs``. Idempotent; does NOT write any credential
    (operator supplies it via export or ``<root>/.env``). Returns ``<root>/config.yaml``.
    """
    root = Path(root).expanduser().resolve()
    if is_personal_hermes_home(root):
        raise ProfileProvisioningError(
            f"refused to provision the personal profile {PERSONAL_HERMES_HOME} "
            "(P0-8); target a dedicated test profile root instead"
        )
    config = provision_test_profile(root, repo_root)
    merge_model_provider(config, provider, model, base_url)
    repo_root = Path(repo_root).expanduser().resolve()
    _seed_skill(
        root / SEED_DIR_NAME / SEED_SKILL_NAME,
        repo_root / CARRIER_SKILLS_REL / SEED_SKILL_NAME,
    )
    merge_skills_external_dirs(config, root / SEED_DIR_NAME)
    return config