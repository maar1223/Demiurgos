# -*- coding: utf-8 -*-
"""demiurgos-skills-directory (WU 0.2) — idempotent installer YAML merge.

``merge_skills_external_dirs`` registers the Demiurgos-owned skills folder
(``data/methodology/skills``) in the dedicated product profile's
``skills.external_dirs`` exactly once, preserving sibling keys
(``creation_nudge_interval``) and every other top-level key (design
Decision 5, spec ``demiurgos-skills-directory``).

Covered scenarios:
- First run creates exactly one skills block.
- Re-run is idempotent (one entry, one block, file untouched).
- skills.creation_nudge_interval and every other top-level key are preserved.
- Existing external_dirs is appended, not replaced.
- Scalar external_dirs is coerced to a list without data loss.
- Missing / empty / non-mapping config produces a valid mapping, never a crash.
- The merge never touches platform_toolsets (skills stays off until Etapa 3).
"""

from __future__ import annotations

import os
import textwrap
from pathlib import Path

import pytest
import yaml

from hermes_profile_config import merge_skills_external_dirs, resolve_skills_dir


def _read_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_first_run_creates_exactly_one_skills_block(tmp_path):
    """Spec 'First run creates exactly one skills block': one `skills:` block
    containing external_dirs with the skills path, and no other top-level key."""
    config = tmp_path / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"

    assert merge_skills_external_dirs(config, skills) is True

    data = _read_yaml(config)
    assert list(data) == ["skills"]
    assert data["skills"]["external_dirs"] == [str(skills.resolve())]


def test_rerun_is_idempotent(tmp_path):
    """Spec 'Re-run is idempotent': one entry, one block, and a no-op run
    reports False without rewriting the file."""
    config = tmp_path / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"

    assert merge_skills_external_dirs(config, skills) is True
    before = config.read_bytes()
    assert merge_skills_external_dirs(config, skills) is False
    assert config.read_bytes() == before

    data = _read_yaml(config)
    assert len(data["skills"]["external_dirs"]) == 1
    assert list(data) == ["skills"]


def test_sibling_key_creation_nudge_interval_preserved(tmp_path):
    """Spec 'Sibling keys are preserved': creation_nudge_interval and every
    other pre-existing top-level key survive the merge."""
    config = tmp_path / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"
    config.write_text(
        textwrap.dedent(
            """\
            model: test-model
            skills:
              creation_nudge_interval: 3
            """
        ),
        encoding="utf-8",
    )

    assert merge_skills_external_dirs(config, skills) is True

    data = _read_yaml(config)
    assert data["skills"]["creation_nudge_interval"] == 3
    assert data["model"] == "test-model"
    assert data["skills"]["external_dirs"] == [str(skills.resolve())]


def test_existing_external_dirs_appended_not_replaced(tmp_path):
    """Spec 'Existing external_dirs is appended, not replaced': the pre-existing
    entry stays and the skills path is added after it."""
    config = tmp_path / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"
    preexisting = str((tmp_path / "other-skills").resolve())
    config.write_text(
        textwrap.dedent(
            f"""\
            skills:
              external_dirs:
                - {preexisting}
            """
        ),
        encoding="utf-8",
    )

    assert merge_skills_external_dirs(config, skills) is True

    data = _read_yaml(config)
    assert data["skills"]["external_dirs"] == [preexisting, str(skills.resolve())]


def test_scalar_external_dirs_coerced_to_list(tmp_path):
    """Spec 'Scalar external_dirs is coerced safely': a lone string becomes a
    list containing the original string plus the skills path — no data loss."""
    config = tmp_path / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"
    scalar = str((tmp_path / "scalar-dir").resolve())
    config.write_text(
        textwrap.dedent(
            f"""\
            skills:
              external_dirs: {scalar}
            """
        ),
        encoding="utf-8",
    )

    assert merge_skills_external_dirs(config, skills) is True

    data = _read_yaml(config)
    assert data["skills"]["external_dirs"] == [scalar, str(skills.resolve())]


def test_missing_config_starts_from_empty_mapping(tmp_path):
    """Spec 'Missing or empty config starts from an empty mapping': the merge
    creates the parent directory and a valid mapping."""
    config = tmp_path / "nested" / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"

    assert merge_skills_external_dirs(config, skills) is True

    data = _read_yaml(config)
    assert data["skills"]["external_dirs"] == [str(skills.resolve())]


def test_empty_config_starts_from_empty_mapping(tmp_path):
    """Spec 'Missing or empty config starts from an empty mapping': an empty
    file is treated as an empty mapping."""
    config = tmp_path / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"
    config.write_text("", encoding="utf-8")

    assert merge_skills_external_dirs(config, skills) is True

    data = _read_yaml(config)
    assert data["skills"]["external_dirs"] == [str(skills.resolve())]


def test_non_mapping_config_does_not_crash(tmp_path):
    """Spec 'Non-mapping config does not crash the install': a YAML list is
    discarded and a valid mapping is written."""
    config = tmp_path / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"
    config.write_text("- just\n- a\n- list\n", encoding="utf-8")

    assert merge_skills_external_dirs(config, skills) is True

    data = _read_yaml(config)
    assert data["skills"]["external_dirs"] == [str(skills.resolve())]


def test_scalar_skills_value_replaced_with_mapping(tmp_path):
    """A non-mapping `skills` value is replaced with a mapping without crashing."""
    config = tmp_path / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"
    config.write_text("skills: legacy-scalar\n", encoding="utf-8")

    assert merge_skills_external_dirs(config, skills) is True

    data = _read_yaml(config)
    assert isinstance(data["skills"], dict)
    assert data["skills"]["external_dirs"] == [str(skills.resolve())]


@pytest.mark.skipif(
    os.name == "nt",
    reason="POSIX ~ expansion via $HOME; Windows expanduser ignores HOME",
)
def test_registered_entry_is_resolved_absolute_path(tmp_path, monkeypatch):
    """Spec 'Folder path is registered in the product profile': the entry is the
    expanded, resolved absolute path even for a ~-containing input."""
    config = tmp_path / "config.yaml"
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    skills = Path("~/data/methodology/skills")

    assert merge_skills_external_dirs(config, skills) is True

    data = _read_yaml(config)
    expected = str((home / "data" / "methodology" / "skills").resolve())
    assert data["skills"]["external_dirs"] == [expected]


def test_merge_never_enables_skills_toolset(tmp_path):
    """Spec 'skills toolset stays disabled until Etapa 3': the merge writes only
    skills.external_dirs and never touches platform_toolsets.api_server."""
    config = tmp_path / "config.yaml"
    skills = tmp_path / "data" / "methodology" / "skills"
    config.write_text(
        textwrap.dedent(
            """\
            platform_toolsets:
              api_server:
                - file
                - terminal
            """
        ),
        encoding="utf-8",
    )

    merge_skills_external_dirs(config, skills)

    data = _read_yaml(config)
    assert data["platform_toolsets"]["api_server"] == ["file", "terminal"]
    assert "skills" not in data["platform_toolsets"]["api_server"]


def test_resolve_skills_dir_points_at_owned_folder(tmp_path):
    """The helper resolves the canonical owned folder under a checkout root."""
    repo_root = tmp_path / "checkout"
    expected = (repo_root / "data" / "methodology" / "skills").resolve()
    assert resolve_skills_dir(repo_root) == expected


# -- ensure_skills_toolset (WU-3.1, REQ-NC-3) ---------------------------------


def test_ensure_skills_toolset_enabled_adds_skills_preserves_siblings(tmp_path):
    """Spec 'Flag ON enables the toolset in the dedicated profile': `skills` is
    appended to platform_toolsets.api_server and every other key/tool survives."""
    from hermes_profile_config import ensure_skills_toolset

    config = tmp_path / "config.yaml"
    config.write_text(
        textwrap.dedent(
            """\
            model: test-model
            platform_toolsets:
              api_server:
                - file
                - terminal
            """
        ),
        encoding="utf-8",
    )

    assert ensure_skills_toolset(config, enabled=True) is True

    data = _read_yaml(config)
    assert data["platform_toolsets"]["api_server"] == ["file", "terminal", "skills"]
    assert data["model"] == "test-model"
    assert not list(config.parent.glob(f".{config.name}.*.tmp"))


def test_ensure_skills_toolset_enabled_creates_missing_keys(tmp_path):
    """A config without platform_toolsets gets the key created, not crashed on."""
    from hermes_profile_config import ensure_skills_toolset

    config = tmp_path / "nested" / "config.yaml"
    assert ensure_skills_toolset(config, enabled=True) is True
    assert _read_yaml(config)["platform_toolsets"]["api_server"] == ["skills"]


def test_ensure_skills_toolset_disabled_removes_only_skills(tmp_path):
    """Spec 'Flag OFF removes only skills': sibling tools and unrelated blocks
    (skills.external_dirs) are preserved byte-for-byte."""
    from hermes_profile_config import ensure_skills_toolset

    config = tmp_path / "config.yaml"
    config.write_text(
        textwrap.dedent(
            """\
            model: test-model
            skills:
              external_dirs:
                - /some/dir
            platform_toolsets:
              api_server:
                - file
                - skills
                - terminal
            """
        ),
        encoding="utf-8",
    )

    assert ensure_skills_toolset(config, enabled=False) is True

    data = _read_yaml(config)
    assert data["platform_toolsets"]["api_server"] == ["file", "terminal"]
    assert data["model"] == "test-model"
    assert data["skills"]["external_dirs"] == ["/some/dir"]


def test_ensure_skills_toolset_desired_state_is_noop_byte_identical(tmp_path):
    """Spec 'Flag OFF leaves the toolset unchanged' (REQ-NC-3 scenario 3): when
    the config is already in the desired state the writer returns False and
    writes nothing — a zero-ON config stays byte-identical."""
    from hermes_profile_config import ensure_skills_toolset

    config = tmp_path / "config.yaml"
    config.write_text(
        "platform_toolsets:\n  api_server:\n    - file\n", encoding="utf-8"
    )
    before = config.read_bytes()
    assert ensure_skills_toolset(config, enabled=False) is False
    assert config.read_bytes() == before

    config_on = tmp_path / "config-on.yaml"
    config_on.write_text(
        "platform_toolsets:\n  api_server:\n    - file\n    - skills\n",
        encoding="utf-8",
    )
    before_on = config_on.read_bytes()
    assert ensure_skills_toolset(config_on, enabled=True) is False
    assert config_on.read_bytes() == before_on


def test_ensure_skills_toolset_scalar_api_server_coerced(tmp_path):
    """A scalar api_server is coerced to a list without data loss."""
    from hermes_profile_config import ensure_skills_toolset

    config = tmp_path / "config.yaml"
    config.write_text(
        "platform_toolsets:\n  api_server: file\n", encoding="utf-8"
    )
    assert ensure_skills_toolset(config, enabled=True) is True
    assert _read_yaml(config)["platform_toolsets"]["api_server"] == ["file", "skills"]


def test_ensure_skills_toolset_missing_config_starts_empty(tmp_path):
    """A missing config produces a valid mapping with the skills tool."""
    from hermes_profile_config import ensure_skills_toolset

    config = tmp_path / "nested" / "config.yaml"
    assert ensure_skills_toolset(config, enabled=True) is True
    data = _read_yaml(config)
    assert data["platform_toolsets"]["api_server"] == ["skills"]


# -- provision_test_profile (WU-3, REQ-TPP-1..5) ------------------------------


def test_provision_writes_plugins_enabled(tmp_path):
    """Spec REQ-TPP-1: the provisioned profile enables `demiurgos-idea-capture`
    in `plugins.enabled`."""
    from hermes_profile_config import PLUGIN_NAME, provision_test_profile

    root = tmp_path / "profile"
    provision_test_profile(root, tmp_path / "repo")

    data = _read_yaml(root / "config.yaml")
    assert PLUGIN_NAME in data["plugins"]["enabled"]
    assert data["plugins"]["enabled"] == [PLUGIN_NAME]


def test_provision_adds_skills_toolset(tmp_path):
    """Spec REQ-TPP-2: `skills` is present in `platform_toolsets.api_server`."""
    from hermes_profile_config import provision_test_profile

    root = tmp_path / "profile"
    provision_test_profile(root, tmp_path / "repo")

    data = _read_yaml(root / "config.yaml")
    assert "skills" in data["platform_toolsets"]["api_server"]


def test_provision_registers_external_skills_dir(tmp_path):
    """Spec REQ-TPP-3: `skills.external_dirs` includes `resolve_skills_dir(repo_root)`."""
    from hermes_profile_config import provision_test_profile, resolve_skills_dir

    root = tmp_path / "profile"
    repo = tmp_path / "repo"
    provision_test_profile(root, repo)

    data = _read_yaml(root / "config.yaml")
    assert str(resolve_skills_dir(repo)) in data["skills"]["external_dirs"]


def test_provision_is_idempotent(tmp_path):
    """Spec REQ-TPP idempotency: a second run writes nothing and the config file
    stays byte-stable across all three merge steps."""
    from hermes_profile_config import provision_test_profile

    root = tmp_path / "profile"
    repo = tmp_path / "repo"
    provision_test_profile(root, repo)

    before = (root / "config.yaml").read_bytes()
    provision_test_profile(root, repo)
    assert (root / "config.yaml").read_bytes() == before

    data = _read_yaml(root / "config.yaml")
    assert data["plugins"]["enabled"] == ["demiurgos-idea-capture"]
    assert data["platform_toolsets"]["api_server"].count("skills") == 1
    assert len(data["skills"]["external_dirs"]) == 1
    assert data["platforms"]["telegram"]["enabled"] is False
    assert data["logging"]["level"] == "DEBUG"


def test_provision_preserves_sibling_keys(tmp_path):
    """An operator-authored sibling key survives every merge step."""
    from hermes_profile_config import provision_test_profile

    root = tmp_path / "profile"
    root.mkdir(parents=True)
    (root / "config.yaml").write_text(
        textwrap.dedent(
            """\
            model: test-model
            plugins:
              enabled:
                - some-other-plugin
            """
        ),
        encoding="utf-8",
    )

    provision_test_profile(root, tmp_path / "repo")

    data = _read_yaml(root / "config.yaml")
    assert data["model"] == "test-model"
    assert data["plugins"]["enabled"] == ["some-other-plugin", "demiurgos-idea-capture"]


def test_provision_refuses_personal_home(tmp_path, monkeypatch):
    """Spec REQ-TPP-4 (P0-8): a root resolving to the personal `~/.hermes`
    raises `ProfileProvisioningError` and creates nothing under it."""
    import hermes_profile_config
    from hermes_profile_config import (
        ProfileProvisioningError,
        provision_test_profile,
    )

    fake_personal = tmp_path / ".hermes"
    fake_personal.mkdir()
    monkeypatch.setattr(hermes_profile_config, "PERSONAL_HERMES_HOME", fake_personal)

    with pytest.raises(ProfileProvisioningError):
        provision_test_profile(fake_personal, tmp_path / "repo")

    assert not (fake_personal / "config.yaml").exists()


def test_is_personal_hermes_home_predicate(tmp_path, monkeypatch):
    """The shared predicate recognises the personal root and rejects a dedicated one."""
    import hermes_profile_config
    from hermes_profile_config import (
        PERSONAL_HERMES_HOME,
        is_personal_hermes_home,
    )

    assert is_personal_hermes_home(PERSONAL_HERMES_HOME) is True

    fake_personal = tmp_path / ".hermes"
    monkeypatch.setattr(hermes_profile_config, "PERSONAL_HERMES_HOME", fake_personal)
    assert is_personal_hermes_home(fake_personal) is True
    assert is_personal_hermes_home(tmp_path / "dedicated") is False


def test_provision_layout_matches_resolve_profile_paths(tmp_path, monkeypatch):
    """Layout fidelity: `<root>/config.yaml` matches `assistant_settings`
    resolution when `HERMES_HOME=<root>` and no `active_profile` file exists
    (profile name "default")."""
    import assistant_settings
    from hermes_profile_config import provision_test_profile

    root = tmp_path / "profile"
    repo = tmp_path / "repo"
    config = provision_test_profile(root, repo)

    monkeypatch.setenv("HERMES_HOME", str(root))
    paths = assistant_settings._resolve_profile_paths()
    assert paths.name == "default"
    assert paths.config == config
    assert paths.config == root / "config.yaml"


# -- provision telegram-free + DEBUG (WU-4, REQ-TPP-6 / REQ-LPH-8) -----------


def test_provision_disables_telegram(tmp_path):
    """Spec REQ-TPP-6: provisioning writes ``platforms.telegram.enabled: false``
    so the gateway boots without a bot token (avoids the exit-78 fatal conflict)."""
    from hermes_profile_config import provision_test_profile

    root = tmp_path / "profile"
    provision_test_profile(root, tmp_path / "repo")

    data = _read_yaml(root / "config.yaml")
    assert data["platforms"]["telegram"]["enabled"] is False


def test_merge_platform_disabled_is_idempotent(tmp_path):
    """A second platform-disable write is a no-op and leaves the file byte-identical."""
    from hermes_profile_config import merge_platform_disabled

    config = tmp_path / "config.yaml"
    assert merge_platform_disabled(config, "telegram") is True
    before = config.read_bytes()
    assert merge_platform_disabled(config, "telegram") is False
    assert config.read_bytes() == before
    assert _read_yaml(config)["platforms"]["telegram"]["enabled"] is False


def test_merge_platform_disabled_preserves_siblings(tmp_path):
    """An operator-authored sibling key under the platform block (and other
    top-level keys) survive the disable write."""
    from hermes_profile_config import merge_platform_disabled

    config = tmp_path / "config.yaml"
    config.write_text(
        textwrap.dedent(
            """\
            model: test-model
            platforms:
              telegram:
                allowed_chats:
                  - "42"
            """
        ),
        encoding="utf-8",
    )

    assert merge_platform_disabled(config, "telegram") is True

    data = _read_yaml(config)
    assert data["platforms"]["telegram"]["enabled"] is False
    assert data["platforms"]["telegram"]["allowed_chats"] == ["42"]
    assert data["model"] == "test-model"


def test_merge_platform_gateway_restart_notification_disables_and_is_idempotent(tmp_path):
    """The dedicated profile opts out of Hermes' shutdown/online pings once."""
    from hermes_profile_config import merge_platform_gateway_restart_notification

    config = tmp_path / "config.yaml"
    config.write_text(
        textwrap.dedent(
            """\
            model: test-model
            platforms:
              telegram:
                extra:
                  command_menu:
                    max_commands: 4
            """
        ),
        encoding="utf-8",
    )

    assert (
        merge_platform_gateway_restart_notification(
            config, "telegram", enabled=False
        )
        is True
    )
    before = config.read_bytes()
    assert (
        merge_platform_gateway_restart_notification(
            config, "telegram", enabled=False
        )
        is False
    )
    assert config.read_bytes() == before
    data = _read_yaml(config)
    assert data["platforms"]["telegram"]["gateway_restart_notification"] is False
    assert data["platforms"]["telegram"]["extra"]["command_menu"]["max_commands"] == 4
    assert data["model"] == "test-model"


def test_provision_sets_logging_level_debug(tmp_path):
    """Spec REQ-LPH-8: provisioning writes ``logging.level: DEBUG`` so the
    gateway's ``registered hook:`` lines land in the dedicated profile's log."""
    from hermes_profile_config import provision_test_profile

    root = tmp_path / "profile"
    provision_test_profile(root, tmp_path / "repo")

    data = _read_yaml(root / "config.yaml")
    assert data["logging"]["level"] == "DEBUG"


def test_merge_logging_level_is_idempotent(tmp_path):
    """A second logging-level write is a no-op and leaves the file byte-identical."""
    from hermes_profile_config import merge_logging_level

    config = tmp_path / "config.yaml"
    assert merge_logging_level(config, "DEBUG") is True
    before = config.read_bytes()
    assert merge_logging_level(config, "DEBUG") is False
    assert config.read_bytes() == before
    assert _read_yaml(config)["logging"]["level"] == "DEBUG"


def test_merge_logging_level_preserves_siblings(tmp_path):
    """An existing ``logging`` sibling key survives the level write."""
    from hermes_profile_config import merge_logging_level

    config = tmp_path / "config.yaml"
    config.write_text(
        textwrap.dedent(
            """\
            logging:
              max_size_mb: 7
            """
        ),
        encoding="utf-8",
    )

    assert merge_logging_level(config, "DEBUG") is True

    data = _read_yaml(config)
    assert data["logging"]["level"] == "DEBUG"
    assert data["logging"]["max_size_mb"] == 7


# -- model-turn provisioning (WU-1, REQ-TPP-7) --------------------------------


def _write_carrier_skill(repo_root: Path, source_text: str = "---\nname: narrative-design\n") -> Path:
    """Create a temp tracked carrier ``<repo>/src/skills/narrative-design/SKILL.md``."""
    carrier = repo_root / "src" / "skills" / "narrative-design"
    carrier.mkdir(parents=True)
    (carrier / "SKILL.md").write_text(source_text, encoding="utf-8")
    return carrier


def test_merge_model_provider_writes_block(tmp_path):
    """Spec REQ-TPP-7 'Model block provisioned': a fresh config gets the
    canonical ``model:`` block with provider, default (model id) and base_url."""
    from hermes_profile_config import merge_model_provider

    config = tmp_path / "config.yaml"
    assert (
        merge_model_provider(
            config, "opencode-go", "deepseek-v4.1-flash", "https://opencode.ai/zen/go/v1"
        )
        is True
    )

    data = _read_yaml(config)
    assert data["model"]["provider"] == "opencode-go"
    assert data["model"]["default"] == "deepseek-v4.1-flash"
    assert data["model"]["base_url"] == "https://opencode.ai/zen/go/v1"


def test_merge_model_provider_preserves_sibling_model_keys(tmp_path):
    """Spec REQ-TPP-7 'Model block provisioned': sibling keys under an existing
    ``model:`` block (e.g. ``context_length``, ``options``) survive the write."""
    from hermes_profile_config import merge_model_provider

    config = tmp_path / "config.yaml"
    config.write_text(
        textwrap.dedent(
            """\
            model:
              context_length: 8192
              options:
                temperature: 0.7
            """
        ),
        encoding="utf-8",
    )

    assert (
        merge_model_provider(config, "opencode-go", "deepseek-v4.1-flash", "https://opencode.ai/zen/go/v1")
        is True
    )

    data = _read_yaml(config)
    assert data["model"]["provider"] == "opencode-go"
    assert data["model"]["default"] == "deepseek-v4.1-flash"
    assert data["model"]["base_url"] == "https://opencode.ai/zen/go/v1"
    assert data["model"]["context_length"] == 8192
    assert data["model"]["options"] == {"temperature": 0.7}


def test_merge_model_provider_idempotent_byte_stable(tmp_path):
    """Spec REQ-TPP-7 'Idempotent and sibling-preserving': a second write of the
    same block is a no-op and leaves the file byte-identical."""
    from hermes_profile_config import merge_model_provider

    config = tmp_path / "config.yaml"
    assert (
        merge_model_provider(config, "opencode-go", "deepseek-v4.1-flash", "https://opencode.ai/zen/go/v1")
        is True
    )
    before = config.read_bytes()
    assert (
        merge_model_provider(config, "opencode-go", "deepseek-v4.1-flash", "https://opencode.ai/zen/go/v1")
        is False
    )
    assert config.read_bytes() == before


def test_seed_skill_copies_real_carrier_content(tmp_path):
    """Spec REQ-TPP-7 'REAL tracked skill seeded': the seed copies the tracked
    carrier's real content (not a stub) into the seed dir."""
    from hermes_profile_config import _seed_skill

    repo = tmp_path / "repo"
    carrier = _write_carrier_skill(repo, "---\nname: narrative-design\ndescription: real content\n")
    seed = tmp_path / "seed" / "narrative-design"

    assert _seed_skill(seed, carrier) is True
    assert (seed / "SKILL.md").read_text(encoding="utf-8") == (
        "---\nname: narrative-design\ndescription: real content\n"
    )


def test_seed_skill_is_byte_preserving_on_rerun(tmp_path):
    """Spec REQ-TPP-7: a second seed of identical content rewrites nothing."""
    from hermes_profile_config import _seed_skill

    repo = tmp_path / "repo"
    carrier = _write_carrier_skill(repo)
    seed = tmp_path / "seed" / "narrative-design"

    assert _seed_skill(seed, carrier) is True
    seeded = seed / "SKILL.md"
    before = seeded.read_bytes()
    assert _seed_skill(seed, carrier) is False
    assert seeded.read_bytes() == before


def test_seed_skill_missing_carrier_raises(tmp_path):
    """Spec REQ-TPP-7 'Empty-external-dir gotcha is closed': a missing tracked
    carrier is a loud provisioning error, never a silent empty seed."""
    from hermes_profile_config import ProfileProvisioningError, _seed_skill

    seed = tmp_path / "seed" / "narrative-design"
    missing = tmp_path / "src" / "skills" / "narrative-design"

    with pytest.raises(ProfileProvisioningError):
        _seed_skill(seed, missing)


def test_provision_model_turn_writes_model_block(tmp_path):
    """Spec REQ-TPP-7 'Model block provisioned': provision_model_turn_profile
    writes the ``model:`` block with the given provider/default/base_url."""
    from hermes_profile_config import provision_model_turn_profile

    root = tmp_path / "profile"
    repo = tmp_path / "repo"
    _write_carrier_skill(repo)

    config = provision_model_turn_profile(
        root, repo, provider="opencode-go", model="deepseek-v4.1-flash", base_url="https://opencode.ai/zen/go/v1"
    )

    data = _read_yaml(config)
    assert data["model"]["provider"] == "opencode-go"
    assert data["model"]["default"] == "deepseek-v4.1-flash"
    assert data["model"]["base_url"] == "https://opencode.ai/zen/go/v1"


def test_provision_model_turn_seeds_real_carrier_content(tmp_path):
    """Spec REQ-TPP-7 'REAL tracked skill seeded': the seeded SKILL.md matches
    the tracked carrier — real content, not a stub."""
    from hermes_profile_config import SEED_DIR_NAME, SEED_SKILL_NAME, provision_model_turn_profile

    root = tmp_path / "profile"
    repo = tmp_path / "repo"
    carrier_text = (
        "---\nname: narrative-design\ndescription: Design narrative structure\n---\n# Narrative Design\n"
    )
    _write_carrier_skill(repo, carrier_text)

    provision_model_turn_profile(
        root, repo, provider="opencode-go", model="deepseek-v4.1-flash", base_url="https://opencode.ai/zen/go/v1"
    )

    seeded = root / SEED_DIR_NAME / SEED_SKILL_NAME / "SKILL.md"
    assert seeded.read_text(encoding="utf-8") == carrier_text


def test_provision_model_turn_registers_scratch_dir(tmp_path):
    """Spec REQ-TPP-7 'REAL tracked skill seeded': the scratch dir scoped to the
    dedicated profile root is registered in ``skills.external_dirs``."""
    from hermes_profile_config import SEED_DIR_NAME, provision_model_turn_profile

    root = tmp_path / "profile"
    repo = tmp_path / "repo"
    _write_carrier_skill(repo)

    provision_model_turn_profile(
        root, repo, provider="opencode-go", model="deepseek-v4.1-flash", base_url="https://opencode.ai/zen/go/v1"
    )

    data = _read_yaml(root / "config.yaml")
    assert str((root / SEED_DIR_NAME).resolve()) in data["skills"]["external_dirs"]


def test_provision_model_turn_idempotent_byte_stable(tmp_path):
    """Spec REQ-TPP-7 'Idempotent and sibling-preserving': a second provision is
    a byte-stable no-op across the model block, the seed, and external_dirs."""
    from hermes_profile_config import provision_model_turn_profile

    root = tmp_path / "profile"
    repo = tmp_path / "repo"
    _write_carrier_skill(repo)

    provision_model_turn_profile(
        root, repo, provider="opencode-go", model="deepseek-v4.1-flash", base_url="https://opencode.ai/zen/go/v1"
    )
    before = (root / "config.yaml").read_bytes()
    seeded_before = (root / "skills-seed" / "narrative-design" / "SKILL.md").read_bytes()

    provision_model_turn_profile(
        root, repo, provider="opencode-go", model="deepseek-v4.1-flash", base_url="https://opencode.ai/zen/go/v1"
    )

    assert (root / "config.yaml").read_bytes() == before
    assert (root / "skills-seed" / "narrative-design" / "SKILL.md").read_bytes() == seeded_before
    data = _read_yaml(root / "config.yaml")
    assert len(data["skills"]["external_dirs"]) == 2


def test_provision_model_turn_preserves_siblings(tmp_path):
    """Spec REQ-TPP-7: operator-authored sibling keys survive every write."""
    from hermes_profile_config import provision_model_turn_profile

    root = tmp_path / "profile"
    root.mkdir(parents=True)
    (root / "config.yaml").write_text(
        textwrap.dedent(
            """\
            model:
              context_length: 8192
            plugins:
              enabled:
                - some-other-plugin
            """
        ),
        encoding="utf-8",
    )
    repo = tmp_path / "repo"
    _write_carrier_skill(repo)

    provision_model_turn_profile(
        root, repo, provider="opencode-go", model="deepseek-v4.1-flash", base_url="https://opencode.ai/zen/go/v1"
    )

    data = _read_yaml(root / "config.yaml")
    assert data["model"]["context_length"] == 8192
    assert data["model"]["provider"] == "opencode-go"
    assert data["plugins"]["enabled"] == ["some-other-plugin", "demiurgos-idea-capture"]


def test_provision_model_turn_refuses_personal_home(tmp_path, monkeypatch):
    """Spec REQ-TPP-7 'P0-8 refusal preserved': a root resolving to the personal
    ``~/.hermes`` raises and creates nothing under it."""
    import hermes_profile_config
    from hermes_profile_config import ProfileProvisioningError, provision_model_turn_profile

    fake_personal = tmp_path / ".hermes"
    fake_personal.mkdir()
    monkeypatch.setattr(hermes_profile_config, "PERSONAL_HERMES_HOME", fake_personal)

    with pytest.raises(ProfileProvisioningError):
        provision_model_turn_profile(
            fake_personal,
            tmp_path / "repo",
            provider="opencode-go",
            model="deepseek-v4.1-flash",
            base_url="https://opencode.ai/zen/go/v1",
        )

    assert not (fake_personal / "config.yaml").exists()
    assert not (fake_personal / "skills-seed").exists()


def test_provision_model_turn_does_not_require_owned_dir(tmp_path):
    """Spec REQ-TPP-7 'Empty-external-dir gotcha is closed': with the owned dir
    empty (only ``.gitkeep``), provisioning still seeds real carrier content —
    no promotion, no world-flag dependency."""
    from hermes_profile_config import SEED_DIR_NAME, SEED_SKILL_NAME, provision_model_turn_profile

    root = tmp_path / "profile"
    repo = tmp_path / "repo"
    owned = repo / "data" / "methodology" / "skills"
    owned.mkdir(parents=True)
    (owned / ".gitkeep").write_text("", encoding="utf-8")
    _write_carrier_skill(repo)

    provision_model_turn_profile(
        root, repo, provider="opencode-go", model="deepseek-v4.1-flash", base_url="https://opencode.ai/zen/go/v1"
    )

    seeded = root / SEED_DIR_NAME / SEED_SKILL_NAME / "SKILL.md"
    assert seeded.is_file()
    assert "narrative-design" in seeded.read_text(encoding="utf-8")

def test_merge_platform_hints_writes_replace_block(tmp_path):
    """The Demiurgos-owned profile can replace a platform hint (S4).

    The Hermes ``api_server`` default forbids markdown, so the fix must be a
    ``replace`` spec, not an ``append`` that leaves the prohibition in place.
    """
    from hermes_profile_config import merge_platform_hints

    config = tmp_path / "config.yaml"
    written = merge_platform_hints(config, "api_server", replace="MARKDOWN_RENDERS")

    assert written is True
    assert _read_yaml(config)["platform_hints"]["api_server"] == {"replace": "MARKDOWN_RENDERS"}


def test_merge_platform_hints_is_idempotent_byte_identical(tmp_path):
    from hermes_profile_config import merge_platform_hints

    config = tmp_path / "config.yaml"
    assert merge_platform_hints(config, "api_server", replace="MD") is True
    before = config.read_bytes()
    assert merge_platform_hints(config, "api_server", replace="MD") is False
    assert config.read_bytes() == before


def test_merge_platform_hints_preserves_sibling_hints_and_keys(tmp_path):
    from hermes_profile_config import merge_platform_hints

    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "model": {"default": "keep-me"},
                "platform_hints": {"telegram": {"append": "keep-telegram"}},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    merge_platform_hints(config, "api_server", replace="MD")

    data = _read_yaml(config)
    assert data["platform_hints"]["telegram"] == {"append": "keep-telegram"}
    assert data["platform_hints"]["api_server"] == {"replace": "MD"}
    assert data["model"] == {"default": "keep-me"}


def test_merge_platform_hints_coerces_non_mapping_block(tmp_path):
    from hermes_profile_config import merge_platform_hints

    config = tmp_path / "config.yaml"
    config.write_text("platform_hints: nope\n", encoding="utf-8")

    merge_platform_hints(config, "api_server", replace="MD")

    assert _read_yaml(config)["platform_hints"]["api_server"] == {"replace": "MD"}


def test_merge_platform_hints_requires_a_spec(tmp_path):
    from hermes_profile_config import merge_platform_hints

    with pytest.raises(ValueError):
        merge_platform_hints(tmp_path / "config.yaml", "api_server")


def test_provision_writes_api_server_markdown_hint(tmp_path):
    """S4: the provisioned profile replaces the plain-text api_server hint."""
    from hermes_profile_config import API_SERVER_PLATFORM_HINT, provision_test_profile

    root = tmp_path / "profile"
    provision_test_profile(root, tmp_path / "repo")

    data = _read_yaml(root / "config.yaml")
    assert data["platform_hints"]["api_server"] == {
        "replace": API_SERVER_PLATFORM_HINT
    }
    assert "Markdown" in API_SERVER_PLATFORM_HINT
    assert "No markdown formatting" not in API_SERVER_PLATFORM_HINT


# -- merge_disabled_toolsets (Phase 3 T3.2: research-only assistant) ---------


def test_merge_disabled_toolsets_adds_the_names_and_preserves_siblings(tmp_path):
    """Spec 'research only, no browser automation/desktop control': the browser
    and computer_use toolsets are appended to agent.disabled_toolsets; every
    prior entry and every other key survives, and a re-run is a no-op."""
    from hermes_profile_config import merge_disabled_toolsets

    config = tmp_path / "config.yaml"
    config.write_text(
        textwrap.dedent(
            """\
            model: test-model
            agent:
              disabled_toolsets:
                - kanban
            """
        ),
        encoding="utf-8",
    )

    assert merge_disabled_toolsets(config, ("browser", "computer_use")) is True

    data = _read_yaml(config)
    assert data["agent"]["disabled_toolsets"] == ["kanban", "browser", "computer_use"]
    assert data["model"] == "test-model"
    assert not list(config.parent.glob(f".{config.name}.*.tmp"))

    assert merge_disabled_toolsets(config, ("browser", "computer_use")) is False
    assert _read_yaml(config)["agent"]["disabled_toolsets"] == [
        "kanban",
        "browser",
        "computer_use",
    ]


def test_merge_disabled_toolsets_creates_missing_blocks(tmp_path):
    """A config without agent/disabled_toolsets gets them created, never a crash."""
    from hermes_profile_config import merge_disabled_toolsets

    config = tmp_path / "nested" / "config.yaml"
    assert merge_disabled_toolsets(config, ("browser",)) is True
    assert _read_yaml(config)["agent"]["disabled_toolsets"] == ["browser"]


def test_merge_disabled_toolsets_coerces_a_scalar_and_ignores_non_mappings(tmp_path):
    """A scalar disabled_toolsets is coerced to a list; a non-mapping document
    becomes a valid mapping instead of raising."""
    from hermes_profile_config import merge_disabled_toolsets

    scalar = tmp_path / "scalar.yaml"
    scalar.write_text("agent:\n  disabled_toolsets: kanban\n", encoding="utf-8")
    assert merge_disabled_toolsets(scalar, ("browser",)) is True
    assert _read_yaml(scalar)["agent"]["disabled_toolsets"] == ["kanban", "browser"]

    broken = tmp_path / "list.yaml"
    broken.write_text("- just\n- a list\n", encoding="utf-8")
    assert merge_disabled_toolsets(broken, ("browser",)) is True
    assert _read_yaml(broken)["agent"]["disabled_toolsets"] == ["browser"]


# -- product tool surface cut (security: no host access from the assistant) ---


def test_product_disabled_toolsets_removes_host_and_automation_capabilities():
    """The product profile must never expose shell, code execution, filesystem
    access, background automation/fan-out or connector tools to the assistant."""
    from hermes_profile_config import PRODUCT_DISABLED_TOOLSETS

    required = {
        "terminal",
        "file",
        "code_execution",
        "browser",
        "computer_use",
        "delegation",
        "cronjob",
        "connections",
        "session_search",
        "memory",
        "tts",
        "image_gen",
        "todo",
    }
    assert required <= set(PRODUCT_DISABLED_TOOLSETS)


def test_merge_platform_tool_allowlist_sets_default_deny_lists(tmp_path):
    """api_server and telegram keep ONLY the designed built-in toolsets (web,
    skills, clarify); MCP/plugin tools are added by Hermes outside this list."""
    from hermes_profile_config import (
        PRODUCT_PLATFORM_TOOLSETS,
        merge_platform_tool_allowlist,
    )

    config = tmp_path / "config.yaml"
    config.write_text(
        textwrap.dedent(
            """\
            model: test-model
            platform_toolsets:
              api_server:
                - terminal
                - file
                - skills
              cli:
                - terminal
            platform_hints:
              api_server:
                replace: keep me
            """
        ),
        encoding="utf-8",
    )

    assert merge_platform_tool_allowlist(config) is True
    data = _read_yaml(config)
    assert data["platform_toolsets"]["api_server"] == list(PRODUCT_PLATFORM_TOOLSETS)
    assert data["platform_toolsets"]["telegram"] == list(PRODUCT_PLATFORM_TOOLSETS)
    # Other platforms and every sibling key stay untouched.
    assert data["platform_toolsets"]["cli"] == ["terminal"]
    assert data["platform_hints"]["api_server"] == {"replace": "keep me"}
    assert data["model"] == "test-model"

    # Idempotent: a second run is a byte-preserving no-op.
    assert merge_platform_tool_allowlist(config) is False


def test_merge_platform_tool_allowlist_creates_missing_blocks(tmp_path):
    from hermes_profile_config import merge_platform_tool_allowlist

    config = tmp_path / "nested" / "config.yaml"
    assert merge_platform_tool_allowlist(config) is True
    data = _read_yaml(config)
    assert data["platform_toolsets"]["api_server"] == ["web", "clarify"]
    assert data["platform_toolsets"]["telegram"] == ["web", "clarify"]


def test_merge_platform_tool_allowlist_tolerates_scalar_and_non_mapping(
    tmp_path,
):
    from hermes_profile_config import merge_platform_tool_allowlist

    scalar = tmp_path / "scalar.yaml"
    scalar.write_text("platform_toolsets:\n  telegram: terminal\n", encoding="utf-8")
    assert merge_platform_tool_allowlist(scalar) is True
    assert _read_yaml(scalar)["platform_toolsets"]["telegram"] == [
        "web",
        "clarify",
    ]

    broken = tmp_path / "list.yaml"
    broken.write_text("- just\n- a list\n", encoding="utf-8")
    assert merge_platform_tool_allowlist(broken) is True
    assert _read_yaml(broken)["platform_toolsets"]["api_server"] == [
        "web",
        "clarify",
    ]


def test_provision_applies_the_platform_toolset_allowlist(tmp_path):
    from hermes_profile_config import (
        PRODUCT_PLATFORM_TOOLSETS,
        provision_test_profile,
    )

    root = tmp_path / "profile"
    provision_test_profile(root, tmp_path / "repo")
    data = _read_yaml(root / "config.yaml")
    assert data["platform_toolsets"]["api_server"] == [
        *PRODUCT_PLATFORM_TOOLSETS,
        "skills",
    ]
    assert data["platform_toolsets"]["telegram"] == list(PRODUCT_PLATFORM_TOOLSETS)
