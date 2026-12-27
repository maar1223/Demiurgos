# -*- coding: utf-8 -*-
"""Hermetic data and state roots for the whole wiki suite (WU-2).

Every migrated module resolves author data (``mundos``, ``ideas``, ``data``,
``config``) through :func:`data_root.resolve_data_root` and machine state (the
SQLite stores, the recycle bin, migration evidence, ``local-state.json``) through
:func:`state_paths.resolve_state_dir`. Without a configured root the data
resolver fails loudly BY DESIGN, so the suite exports ``DEMIURGOS_DATA_ROOT``
before any wiki module is imported: pytest loads this ``conftest.py`` ahead of
the test modules of this directory, so no module is ever collected against the
developer's real data root or against a pointer in the real user config dir.

``DEMIURGOS_STATE_ROOT`` is exported for the same reason: the state resolver
never raises and defaults to the real ``platformdirs`` user data dir, so without
the override a test that opens a store with no explicit ``db_path`` would write
into the developer's real state directory. The state root is exported EMPTY (no
``data/`` inside) so a fresh-install test sees exactly what a new installation
sees.

Both env overrides are exported at IMPORT time rather than inside a fixture
because a few pre-existing module-level bindings resolve their default path
while their module is imported (the durable session stores in ``api_server``).
The autouse session fixtures own the directories' lifetime and restore the
previous environment when the session ends.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

_WIKI = Path(__file__).resolve().parent.parent
if str(_WIKI) not in sys.path:
    sys.path.insert(0, str(_WIKI))

# ``sync_lore`` (the canonical EntityType vocabulary and the media converters)
# is a sibling tool under ``src/tools``. The importer reaches for it lazily, so
# the suite needs that directory on the path explicitly: relying on whichever
# test module happened to insert it first made results order-dependent.
_TOOLS = _WIKI.parent.parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

# The suite root is a package parent (``wiki.world_authority`` is imported by
# absolute name), so it must be importable without depending on the cwd.
_SUITE = _WIKI.parent
if str(_SUITE) not in sys.path:
    sys.path.insert(0, str(_SUITE))

# The shared live-probe helper lives in this tests/ dir (not a package, no
# __init__.py). Insert the dir explicitly so ``import hermes_probe_support`` is
# stable regardless of pytest rootdir/import-mode (WU-2, REQ-LPH-5).
_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

_ENV_VAR = "DEMIURGOS_DATA_ROOT"
_SUBDIRS = ("mundos", "ideas", "data", "config")

_HERMETIC_ROOT = Path(tempfile.mkdtemp(prefix="demiurgos-test-data-root-"))
for _sub in _SUBDIRS:
    (_HERMETIC_ROOT / _sub).mkdir()
_PREVIOUS_ENV = os.environ.get(_ENV_VAR)
os.environ[_ENV_VAR] = str(_HERMETIC_ROOT)

# State root isolation (2b): empty on purpose — no ``data/`` inside, so the
# default state decision is exactly the one a fresh installation makes.
_STATE_ENV_VAR = "DEMIURGOS_STATE_ROOT"
_HERMETIC_STATE_ROOT = Path(tempfile.mkdtemp(prefix="demiurgos-test-state-root-"))
_PREVIOUS_STATE_ENV = os.environ.get(_STATE_ENV_VAR)
os.environ[_STATE_ENV_VAR] = str(_HERMETIC_STATE_ROOT)

# S1 static serving isolation (S1-4): the working tree contains a gitignored
# ``frontend/dist`` that would make the catch-all serve a stale bundle during
# unrelated tests. Point ``DEMIURGOS_FRONTEND_DIST`` at a NONEXISTENT path so
# the catch-all stays inert (503) for the general suite; static-serving tests
# override the env per test with their own ``tmp_path`` fixture.
_DIST_ENV_VAR = "DEMIURGOS_FRONTEND_DIST"
_HERMETIC_DIST = Path(tempfile.mkdtemp(prefix="demiurgos-test-dist-")) / "dist"
_PREVIOUS_DIST_ENV = os.environ.get(_DIST_ENV_VAR)
os.environ[_DIST_ENV_VAR] = str(_HERMETIC_DIST)


@pytest.fixture(scope="session", autouse=True)
def hermetic_data_root() -> Path:
    """The suite's data root: throwaway, never the developer's.

    Asserted rather than merely yielded so a test that mutates the variable
    mid-session fails loudly instead of silently falling back to the real root.
    """
    assert os.environ.get(_ENV_VAR) == str(_HERMETIC_ROOT)
    yield _HERMETIC_ROOT
    shutil.rmtree(_HERMETIC_ROOT, ignore_errors=True)
    if _PREVIOUS_ENV is None:
        os.environ.pop(_ENV_VAR, None)
    else:
        os.environ[_ENV_VAR] = _PREVIOUS_ENV


@pytest.fixture(scope="session", autouse=True)
def hermetic_state_root() -> Path:
    """The suite's state root: throwaway, empty, never the developer's.

    Asserted rather than merely yielded, for the same reason as the data root:
    a test that mutates the variable mid-session must fail loudly instead of
    silently opening the developer's real machine-state directory.
    """
    assert os.environ.get(_STATE_ENV_VAR) == str(_HERMETIC_STATE_ROOT)
    yield _HERMETIC_STATE_ROOT
    shutil.rmtree(_HERMETIC_STATE_ROOT, ignore_errors=True)
    if _PREVIOUS_STATE_ENV is None:
        os.environ.pop(_STATE_ENV_VAR, None)
    else:
        os.environ[_STATE_ENV_VAR] = _PREVIOUS_STATE_ENV


#: Module-level api_server attributes that capture a state path on first use.
_STATE_BOUND_ATTRS = ("_LOCAL_STATE", "_IMPORT_STORE", "_BACKUP_ENGINE")
#: ``api_server._LazyBinding`` singletons that capture a state path on first use.
_STATE_BOUND_BINDINGS = (
    "_IMPORT_SERVICE",
    "_GUIDED_SESSIONS",
    "_GUIDED_REINDEX",
    "_CO_CREATION_SESSIONS",
    "_CO_CREATION_MATERIALIZER",
    "_CONVERSATION_MEMORY",
    "_ASSISTANT_MEMORY",
)


class _NoopMemoryCurator:
    """Keep tests hermetic: memory extraction never reaches the real gateway."""

    async def extract(self, **_kwargs):
        return []


@pytest.fixture(autouse=True)
def quiet_assistant_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the extraction seam before any test can call the gateway."""
    api_server = sys.modules.get("api_server")
    if api_server is not None:
        monkeypatch.setattr(
            api_server, "_MEMORY_CURATOR", _NoopMemoryCurator(), raising=False,
        )


@pytest.fixture(autouse=True)
def quiet_skill_router(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests hermetic: the skill router's LLM classifier must never reach
    the operator's running gateway.

    Live incident 2026-11-22: a full suite run added 23 ``POST /v1/runs`` with a
    fixture key to the real gateway (stack: ``_route_skill`` →
    ``skill_router._classify_llm``). Routing is a side effect; tests that
    exercise it wire their own router explicitly.
    """
    api_server = sys.modules.get("api_server")
    if api_server is not None:
        monkeypatch.setattr(api_server, "_SKILL_ROUTER", None, raising=False)


@pytest.fixture(autouse=True)
def quiet_assistant_convergence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests hermetic: a pending assistant status read must not spawn the
    background acceptance convergence, because that runs a real ``/v1/runs``
    probe against the operator's running gateway. Tests that exercise the
    trigger replace the seam explicitly."""
    api_server = sys.modules.get("api_server")
    if api_server is not None:
        monkeypatch.setattr(
            api_server,
            "_schedule_assistant_convergence",
            lambda: None,
            raising=False,
        )
        monkeypatch.setattr(
            api_server,
            "_ASSISTANT_CONVERGENCE_NEXT_REQUEST_AT",
            0.0,
            raising=False,
        )


@pytest.fixture(autouse=True)
def quiet_direct_oneshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep one-shot calls on the gateway seam in tests (Phase 4, T4.2).

    The production enrichment path prefers the configured provider directly,
    resolving the operator's real profile from ``HERMES_HOME``. A test must
    never read that profile or spend the operator's provider quota, so the
    direct path is off unless a test opts in through the module flags.
    """
    api_server = sys.modules.get("api_server")
    if api_server is not None:
        monkeypatch.setattr(api_server, "DIRECT_ONESHOT_ENABLED", False, raising=False)
        monkeypatch.setattr(api_server, "DIRECT_ONESHOT_SEAM", None, raising=False)


def _reset_state_bound_caches() -> None:
    """Drop every cached object that captured the PREVIOUS test's state path.

    The stores and the local-state registry are process-wide singletons built on
    first use. Before the split they all pointed at one session-wide data root,
    so a stale singleton was harmless; now each test resolves its own state
    directory, and a singleton built by an earlier test would answer from that
    test's throwaway tree. Modules are looked up in ``sys.modules`` so this
    fixture never forces an import of the app while the suite is collecting.
    """
    api_server = sys.modules.get("api_server")
    if api_server is not None:
        for name in _STATE_BOUND_ATTRS:
            if hasattr(api_server, name):
                setattr(api_server, name, None)
        for name in _STATE_BOUND_BINDINGS:
            binding = getattr(api_server, name, None)
            if getattr(binding, "_value", None) is not None:
                binding._value = None
    idea_capture_ui = sys.modules.get("idea_capture_ui")
    if idea_capture_ui is not None:
        idea_capture_ui._pending_runtimes.clear()


@pytest.fixture(autouse=True)
def isolated_state_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """One throwaway state root PER TEST, overriding the session-wide one.

    Machine state is no longer derived from the data root, so a test that
    sandboxes ``PROJECT_ROOT`` to ``tmp_path`` would still share one state
    directory with the whole session — and therefore leak accounts, sessions and
    stores into its neighbours. Deriving the state root from ``tmp_path`` keeps
    the isolation every one of those fixtures expects, without each test having
    to know where state lives.
    """
    root = tmp_path / "state-root"
    monkeypatch.setenv(_STATE_ENV_VAR, str(root))
    _reset_state_bound_caches()
    return root


@pytest.fixture(scope="session", autouse=True)
def hermetic_frontend_dist() -> Path:
    """The suite's frontend dist pointer: nonexistent, never the working tree's.

    ``api_server._frontend_dist()`` reads the env at request time, so this
    single session-scoped pointer keeps the S1 catch-all inert for every test
    that does not opt into a real dist fixture.
    """
    assert os.environ.get(_DIST_ENV_VAR) == str(_HERMETIC_DIST)
    yield _HERMETIC_DIST
    shutil.rmtree(_HERMETIC_DIST.parent, ignore_errors=True)
    if _PREVIOUS_DIST_ENV is None:
        os.environ.pop(_DIST_ENV_VAR, None)
    else:
        os.environ[_DIST_ENV_VAR] = _PREVIOUS_DIST_ENV
