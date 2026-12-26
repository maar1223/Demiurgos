# Install budget — measured

> Phase 3 / T3.1 of `odd/tasks/assistant-runtime-evolution.md` (S4). These are
> observations from a real install, not promises: re-measure before publishing
> the cuts (T3.4) and again on every platform cell that changes shape.

Measured on **2026-11-25**, Linux x86_64 (glibc), published channel version
**0.13.1**, warm network, using the public one-command path.

## What is installed, and in how many steps

Prerequisites are the ones `ONE_SCREEN_GUIDE.md` already names: **`git` and
`minisign`, once**. No administrator rights, no compiler, no pre-installed
Python or Node.

| # | Step | What it produces |
|---|---|---|
| 1 | Bootstrap `install.sh` | fetches the versioned core (download → verify → execute) |
| 2 | Floors preflight | refuses unsupported platform/disk before any write |
| 3 | Version resolve | `latest` → `0.13.1` (or a pinned version) |
| 4 | Download + verify | payload archive against signed `SHA256SUMS` (minisign) |
| 5 | uv provisioning | pinned `uv 0.5.24`, verified against the signed `uv-shas.env` |
| 6 | Runtime | `uv python install 3.12`, venv, `uv pip install --require-hashes --only-binary` (mandatory closure) plus best-effort optional extras |
| 7 | Atomic staging | staged tree → `app/<version>` → `current` symlink; then prune old version trees |
| 8 | Assistant runtime | pinned Hermes checkout (`hermes-agent`) + its `pm` tool/dependency install |
| 9 | Graph MCP profile | merges the MCP server into the dedicated Hermes profile |
| 10 | Data root | `.env` seed, foundational methodology seeds, desktop entry |

## Application only (`DEMIURGOS_HERMES_SKIP=1`)

| Component | Download | Installed | Notes |
|---|---|---|---|
| Payload archive | 2.30 MiB | 7.5 MiB | 223 files; frontend `dist` 3.2 MiB, `src` 3.6 MiB |
| uv binary | 15.44 MiB | 38 MiB | `uv` 39.2 MB + `uvx` 0.4 MB, pinned 0.5.24 |
| Python 3.12 runtime | — | 76 MiB | uv-managed CPython 3.12.14 |
| Wheel closure (mandatory) | ~54 MiB¹ | 179 MiB | `requirements.lock`, wheels-only |
| Wheel closure (+ optional) | included¹ | 310 MiB | markitdown/magika/onnxruntime, pdfplumber, watchdog |
| Version tree `app/0.13.1` | — | 317 MiB | payload + `.venv` (310 MiB) |
| Data root | — | 135 KiB | seeds + `.env` |
| **Install root total** | **~74 MiB¹** | **430 MiB** | 8,302 files |
| Wall time | — | **14.5 s** | this machine, warm network |

¹ The installer's own uv cache after the run was 54 MiB; that is the compressed
closure plus metadata, a good proxy for the mandatory download. The optional
extras are fetched in the same pass.

**Retention:** the installer keeps `current` plus the newest other bootable
version tree, so the on-disk app budget is **2 × 317 MiB ≈ 634 MiB** once a
second version exists.

## Default (with the assistant runtime) — baseline before T3.2

| Component | Installed | Notes |
|---|---|---|
| Application root (above) | 430 MiB | |
| `hermes-agent` checkout at the pin | 388 MiB | shallow, 22,187 files; `.git` 112 MiB, `tests` 82 MiB, `apps` 60 MiB, `website` 30 MiB, `optional-skills` 13 MiB |
| `hermes/` dedicated profile | **2.0 GiB** | skills, config, `pm` tool store |
| ├ `hermes/tools/` | 1.4 GiB | prebuilt binaries: ffmpeg 438 MiB, chromium 363 MiB, python 3.14 253 MiB, node 225 MiB, cua-driver 87 MiB, uv 37 MiB, npm 16 MiB, ripgrep 5.6 MiB |
| ├ `hermes/installs/` | 587 MiB | `pm` dependency installs |
| └ `hermes/cache/` | 386 MiB | download cache |
| **Total default install** | **2.8 GiB** | |
| Assistant provisioning wall time | **4 min 10 s** | checkout + `pm install` |
| **Total wall time** | **~4 min 25 s** | 14.5 s app + assistant |

The three `hermes/` subdirectories overlap through hardlinks (the `pm` install
links from its cache), so they do not add up to the 2.0 GiB profile total.

## After T3.2 — research-only assistant

Owner decision (2026-11-25, verbatim): *"no, solo que pueda investigar y leer
paginas, no quiero nada de eso otro"*. The assistant keeps `web_search` /
`web_extract` (HTTP research, no browser binary) and loses browser automation
and desktop control.

`scripts/provision-hermes.{sh,ps1}` now decline Hermes' optional default
packages through PM's own per-installation record
(`<HERMES_HOME>/installs/<key>/declined-packages.json`, the same file PM writes
from `install.sh --skip-browser` / `--skip-computer-use`). The bare
`pm install` that the setup runs honors it, and so does every later update.
The profile also disables the `browser` and `computer_use` toolsets
(`agent.disabled_toolsets`), so no tool is offered whose binary is absent.

| Component | Before | After | Delta |
|---|---|---|---|
| `hermes/tools` | 1,4 GiB | **973 MiB** | −450 MiB (chromium 363 + cua-driver 87) |
| `hermes/` profile | 2,0 GiB | **1,6 GiB** | |
| Assistant install root (`hermes-agent` + profile) | 2,4 GiB | **2,0 GiB** | |
| Projected default total (app 430 MiB + above) | 2,8 GiB | **~2,4 GiB** | |
| Assistant provisioning wall time | 4 min 10 s | 4 min 16 s | — (network-bound) |

Measured on the same machine with a fresh install root (`provision-hermes.sh`
→ PM install → runtime check pass; `chromium-*` and `cua-driver-*` absent from
the tool store). Existing installs keep the two packages until the next fresh
install: PM records the decline but does not prune binaries already staged.

**Still installed, and why it is not cut here:** `ffmpeg` (438 MiB), `node`
(225 MiB), `npm` (16 MiB), the pm CPython 3.14 (253 MiB) and `ripgrep` are
*required* PM packages, not optional defaults; `hermes pm install --without`
refuses them. Cutting them needs a change in the pinned Hermes fork, which S8
forbids without a Demiurgos feature that requires it — recorded as a
fork-level follow-up, not a build step. The checkout's `tests`/`website`/`apps`
(185 MiB) and `hermes/cache` remain candidates pending their own proof.

## After slim-hermes-runtime — pruned archive + minimal extras

Feature `odd/tasks/slim-hermes-runtime.md`. The runtime is no longer a git
checkout installed by `setup-hermes`: it is the pruned, product-built archive
`hermes-runtime-<pin12>.tar.gz` (~23 MiB) published in the signed channel and
built from the pin by `scripts/build_hermes_runtime.py`. No git/MinGit, no
`.git`, no test environment, no `[all]` extras, no node/npm.

Measured on **2026-12-26**, Windows 10 x64 VM (`demiurgos-win`), fresh root
`DemiurgosSlimTest` provisioned with `scripts/provision-hermes.ps1` against a
local channel (download time not comparable to the public channel):

| Component | Installed | Notes |
|---|---|---|
| `hermes-agent/` | **68.6 MiB** | pruned tree + `.demiurgos-pin`; no `.git` |
| `hermes/` profile total | **624.2 MiB** | |
| ├ `tools/ffmpeg-*` | 160.1 MiB | BtbN `gpl-shared`, ffplay/docs/dev pruned |
| ├ `tools/python-*` | 149.4 MiB | CPython 3.14 runtime |
| ├ `tools/uv-*` + `ripgrep-*` | 35.5 MiB | |
| ├ `installs/environments` | 276.2 MiB | minimal extras `web`, `mcp`, `telegram`, `edge-tts` |
| └ `installs/pm-runtime` | 2.9 MiB | |
| `hermes/cache/uv` | 0 | removed after provisioning |
| `hermes/installs/*/test-environment` | absent | never built |
| `tools/node-*`, `tools/npm-*` | absent | `pm` optional packages |
| **Runtime total** | **692.8 MiB** | vs **2,420 MiB** before (≈ −71 %) |

Download reduction for the same Windows target: MinGit 52.7 MiB + git pack
(~109 MiB) → ~23 MiB archive; ffmpeg static 169.2 MiB → 72.9 MiB; node+npm
44 MiB dropped; test-environment and `[all]` dev wheels dropped. On the VM the
provisioner completed in 406 s over local HTTP (uv/python bootstrap + tool
unpack + env sync); the previous fresh install measured 17 min 06 s for Hermes
over the public link. Verified on the VM: ffmpeg gpl-shared runs and transcodes
mp3 → libopus; `provision-hermes.ps1 -Check` exits 0; the gateway boots and
answers `/health` 200.

Still installed on purpose: python 3.14, uv, ffmpeg+ffprobe (STT/TTS/voice and
media duration), ripgrep (`search_files`), and the `mcp`/`telegram`/`edge-tts`
extras the assistant product features depend on. `stt-whisper` (Telegram voice
inbound, ~417 MiB) remains a lazy extra installed on first audio use.

## What the budget says

1. **The assistant runtime is 85 % of the default install** (2.4 of 2.8 GiB).
   That is the gap S4 complains about, and it lands after the app is already
   installed, so a failure there costs four minutes of provisioning.
2. **The application itself is modest**: 430 MiB installed, ~74 MiB downloaded,
   14.5 s. The weight is not the web app.
3. **Retention doubles the app tree** (317 MiB per version).
4. **The big subtrees are candidates, not conclusions.** `hermes/tools`,
   `hermes/installs`, `hermes/cache`, and the checkout's `tests`/`website`/`apps`
   can only be cut after proving the product's assistant path does not consume
   them — the assistant is the product's differentiator (T3.2).

## Hand-off to T3.2 (audit before cutting)

| Candidate | Size | Must prove first |
|---|---|---|
| `hermes/tools/{ffmpeg,chromium,python-3.14,node,cua-driver}` | 1.37 GiB | no Demiurgos feature and no used Hermes skill needs them (browser/computer-use/audio) |
| `hermes/{installs,cache}` | 973 MiB | the pinned Hermes can start without a pre-installed tool store, or the store can be provisioned lazily on first use |
| `hermes-agent/{tests,website,apps,optional-skills}` | 185 MiB | nothing at runtime imports them |
| `hermes-agent/.git` | 112 MiB | pin verification needs it today (`rev-parse HEAD`); a stamp file would change that contract |
| Optional extras (markitdown/magika/onnxruntime) | 131 MiB | PDF/DOCX import is promised on every supported target, so it cannot simply be dropped |

## Reproduce

```bash
export UV_CACHE_DIR=/tmp/uv-cache DEMIURGOS_HOME=/tmp/demiurbudget/root \
       DEMIURGOS_DATA_ROOT=/tmp/demiurbudget/data XDG_CONFIG_HOME=/tmp/demiurbudget/cfg \
       DEMIURGOS_HERMES_SKIP=1 DEMIURGOS_NO_BROWSER=1
time bash install.sh   # the channel's install.sh, default one-command path
du -sh "$DEMIURGOS_HOME" "$DEMIURGOS_HOME"/*
time bash "$DEMIURGOS_HOME/current/scripts/provision-hermes.sh" --install-root "$DEMIURGOS_HOME"
du -sh "$DEMIURGOS_HOME"/hermes "$DEMIURGOS_HOME"/hermes-agent
```

Delete the scratch root afterwards; the measured install is disposable. A real
install also writes a desktop entry under the user's applications directory and
seeds the chosen data root — inspect both before measuring on a live machine.
