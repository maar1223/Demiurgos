# Linux self-extracting .run installer

Feature: add the official Linux single-file installer (`.run`) modeled on the
Windows single-block `.exe`, name installer assets with the version, and point
the default download links at the versioned asset. Branch:
`feat/linux-run-installer` from `master`. Delivery: next release after the
Ubuntu VM verification. Test runners: backend
`pytest src/tools/demiurgos-suite/wiki/tests/`, shellcheck for the new shell
sources, release workflow YAML contract tests.

## Specs

- S1 (Owner, verbatim): "ok, hagamos un .run. Luego probaremos en una VM pero con Ubuntu y cerraremos la VM de windows que al menos esta version ya funciona perfecto"
- S2 (Owner, verbatim, earlier queued request): "por cierto, considero fundamental que en las versiones de los instaladores vaya el nombre de la version tambien asi en caso de que el usuario tenga varios instaladores de distintas versiones los pueda diferenciar de 1 solo vistazo"
- S3 (Owner, verbatim): "me interesa que sea lo mas comodo y facil que se pueda" — Linux install must be one file with no prerequisites: no git, minisign, curl, system Python or internet during install.
- S4: The `.run` is a self-extracting shell stub + tar.gz payload + 8-byte length + `DMGSFX01` footer, assembled from a template root provisioned by the real core installer at a placeholder path, mirroring the Windows `.exe` payload layout: `app/<version>`, `python`, `hermes-agent`, `hermes/tools`, `hermes/installs/<key>`, `hermes/config.yaml`, `channel.json`, `install-offline.sh`, `template-meta.json`; production sources live in `linux-installer/` and the builder in `scripts/build-linux-installer.sh`.
- S5: `install-offline.sh` installs into `$DEMIURGOS_HOME` (default `~/.demiurgos`), flips `current`, relocates the placeholder paths and the Hermes install key, re-mints the Hermes launchers, then runs the core installer's idempotent path (`DEMIURGOS_SEED_ONLY=1` then the full fast path with `DEMIURGOS_HERMES_SKIP=1`) so desktop entries, seeds and graph wiring match the network install with no downloads.
- S6: Release workflow builds the installer per cell (`linux-x86_64` on `ubuntu-latest`, `linux-aarch64` on `ubuntu-24.04-arm`) from this release's own artifacts (packaged app payload + Hermes runtime + pinned uv, hermetic channel, real core install to a placeholder root), verifies an arch/format/floor guard and publishes versioned assets `Demiurgos-Instalador-<version>-linux-<cell>.run` + `.sha256` as release assets (not the channel repo; >100 MB), plus a stable alias per cell for compatibility.
- S7 (from S2): asset names carry the version (`Demiurgos-Instalador-<version>.exe`, `Demiurgos-Instalador-<version>-linux-<cell>.run`) and the default download links in docs and the website resolve to the versioned file, so a user can tell two installers apart at a glance.
- S8: Docs (`README.md`, `README.en.md`, `docs/install/ONE_SCREEN_GUIDE.md`, `docs/install/SUPPORT_MATRIX.md`) present the Linux `.run` as the official Linux install and keep the channel bootstrap as the advanced/fallback path.
- S9: Verification: contract + hermetic end-to-end tests locally; real clean-install verification in an Ubuntu VM (Owner) before release. macOS support changes are out of scope.

## Tasks

- [x] T1 / S4-S5 — `linux-installer/` sources (stub + offline installer), `scripts/build-linux-installer.sh`, focused tests. Route: inline. Commit: 3b3da41.
- [x] T2 / S6-S7 — release workflow job `linux-installer-run` (matrix cells), publish versioned `.run` assets + `.sha256`, keep stable aliases; workflow contract tests. Route: inline. Commit: 3b3da41.
- [ ] T3 / S7-S8 — docs updated for the `.run` installer and versioned asset names; the website companion update stays pending until a release actually publishes the `.run` asset (the site button must point at an existing versioned asset). Route: inline. Docs: commit 3b3da41.
- [x] T4 / S9 — hermetic local verification: build a `.run` from a fixture template, extract/install into a temp root, assert relocation + boot wiring. Route: inline. Commit: 3b3da41.
- [ ] T5 / S9 — Clean install in an Ubuntu VM (Owner); blocked on the VM being available. Route: inline.

## Log

- L1 (Owner, verbatim): "ok, hagamos un .run. Luego probaremos en una VM pero con Ubuntu y cerraremos la VM de windows que al menos esta version ya funciona perfecto"
- L2 (Owner, verbatim, queued earlier this session): "por cierto, considero fundamental que en las versiones de los instaladores vaya el nombre de la version tambien asi en caso de que el usuario tenga varios instaladores de distintas versiones los pueda diferenciar de 1 solo vistazo"
- L3 (Owner VM close): windows VM `demiurgos-win` shut down with `virsh destroy` after ACPI shutdown did not respond; state is `shut off`, clean snapshot `lab-clean` untouched.
- L4 (design, from exploration): the Windows builder/offline pattern (install-offline.ps1 relocation rewrite, template-meta.json, key = sha256(abs hermes-agent)[:16], launcher re-mint, core fast path) maps 1:1 onto POSIX; Linux layout matches (`~/.demiurgos/{app,current,python,hermes-agent,hermes/{tools,installs,config.yaml}}`); the launchers in `hermes-agent/.hermes/bin` embed the install root too; the venv scripts in `.venv/bin` embed the old root in shebangs.
- L5 (notes on the v0.23.0 release): the tag run failed only because the macOS package job (`macos-15`) sat queued 15 min with no runner and was cancelled, skipping publish/pointer. The earlier master dry-run failed because the new version-resource guard rejects the non-numeric dry-run version `master` (harmless for tags, deserves a dry-run exemption later).
- L6 (implementation): `linux-installer/installer-stub.sh` (self-extracting stub, DMGSFX01 footer, `--data-root`, `DEMIURGOS_HOME`), `linux-installer/install-offline.sh` (mirror of install-offline.ps1: move payload trees, `current` symlink, relocate placeholder root + Hermes key by literal byte replacement in the bounded file set plus symlink targets, re-mint Hermes launchers via `ensure_install_launchers`, then core fast path seed-only + setup with `DEMIURGOS_HERMES_SKIP=1`), `scripts/build-linux-installer.sh` (stages from a placeholder install root, drops `__pycache__`/`*.pyc`, console wrappers in `.venv/bin` except python*/activate*, `.hermes/bin`, writes `template-meta.json`, tar.gz + stub + 8-byte length + `DMGSFX01`). Linux sysext notes: `.venv/bin/python` is a symlink into the old root and launchers are shell scripts embedding the root, both relocated.
- L7 (verification): `test_linux_run_installer.py` 8 tests (sources, builder contract, bash -n, relocation contract, workflow job/publish, docs, hermetic build+install e2e, corrupt-file rejection) + `test_official_exe_installer.py` updated docs contract; 82 related tests pass. Docs updated: README.md, README.en.md, ONE_SCREEN_GUIDE.md, SUPPORT_MATRIX.md (Linux `.run` primary, channel bootstrap advanced/macOS, versioned asset names, `demiurgos.app/instalar/` link).
- L8 (deferred): website companion update (versioned download links + Linux `.run` panel) waits until the next release publishes the `.run`; the site button must point at an existing asset.
- L9 (delegation note): the explorer subagent could not run (OpenCode Go weekly usage limit reached); mapping was done inline.
