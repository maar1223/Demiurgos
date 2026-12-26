#!/usr/bin/env bash
# Provision the product-owned Hermes runtime (S5/S7, hermes-core-runtime T3).
#
# The runtime is the pinned Demiurgos fork, installed under the product root so
# it never touches the user's personal ~/.hermes (config, .env, profiles) and
# never resolves `hermes` from the user's PATH:
#
#   <install root>/hermes-agent   pinned pruned source tree + product patches
#                                 (exact-install launcher at
#                                 <checkout>/.hermes/bin/hermes)
#   <install root>/hermes         dedicated HERMES_HOME (skills, tools store)
#   <install root>/hermes/tools   HERMES_RUNTIME_DIR (pm tool store)
#
# The source comes from the signed channel as a pruned, product-built archive
# (`hermes-runtime-<pin12>.tar.gz`) whose SHA-256 is read from the channel
# SHA256SUMS (the installer passes the verified manifest path) and verified
# before extraction. No git and no MinGit are required. The tree carries the
# `.demiurgos-pin` marker with the pinned commit; boot/--check verify it (a
# legacy git checkout at the pin is still accepted).
#
# A pre-existing Hermes on the machine is detected and reported, never
# modified. Provisioning is idempotent: a tree already at the pin with a
# usable launcher returns immediately; a stale tree is replaced only after the
# pinned archive has been fetched and verified.
#
# The patched setup script runs in Demiurgos runtime mode (`--demiurgos-runtime`)
# with a scratch HOME: it installs the tool closure plus the minimal runtime
# extras (web, mcp, telegram, edge-tts) and skips the Hermes test environment,
# the user shell/bin writes and the bundled skill sync. The checkout's own
# exact-install launcher is the product entry point, and the uv download cache
# is removed after provisioning (the runtime never needs it).
#
# Usage:
#   provision-hermes.sh [--install-root PATH]
#   provision-hermes.sh --check [--install-root PATH]
#
# Test seams (documented, never used in normal installs):
#   DEMIURGOS_HERMES_PIN                override the pinned commit
#   DEMIURGOS_HERMES_RUNTIME_URL        override the archive URL (http/file)
#   DEMIURGOS_HERMES_RUNTIME_SHA256     explicit archive sha256 (hermetic tests)
#   DEMIURGOS_URL_BASE                  channel base (default: public raw branch)
#   DEMIURGOS_SUMS_FILE                 verified channel SHA256SUMS path
#   DEMIURGOS_HERMES_SKIP=1             skip provisioning entirely
#   DEMIURGOS_GIT                       git executable for legacy checkouts

set -euo pipefail

# --- fixed product contract ------------------------------------------------
HERMES_PIN="${DEMIURGOS_HERMES_PIN:-d046ff9905b8470c4a0cfd5e9da566986056b438}"
HERMES_CHANNEL_BASE="${DEMIURGOS_URL_BASE:-https://raw.githubusercontent.com/maar1223/demiurgos-releases/main}"
if [ "${#HERMES_PIN}" -eq 40 ]; then
    HERMES_ARCHIVE_NAME="hermes-runtime-${HERMES_PIN:0:12}.tar.gz"
else
    HERMES_ARCHIVE_NAME="hermes-runtime.tar.gz"
fi
HERMES_ARCHIVE_URL="${DEMIURGOS_HERMES_RUNTIME_URL:-$HERMES_CHANNEL_BASE/$HERMES_ARCHIVE_NAME}"
HERMES_RUNTIME_SHA256="${DEMIURGOS_HERMES_RUNTIME_SHA256:-}"
GIT_BIN="${DEMIURGOS_GIT:-git}"

log() { printf 'provision-hermes: %s\n' "$*" >&2; }
warn() { printf 'provision-hermes: warning: %s\n' "$*" >&2; }
fail() {
    printf 'provision-hermes: error: %s\n' "$*" >&2
    exit 1
}

# --- paths (same chain as the launchers/installers) -------------------------
resolve_paths() {
    local root_override="${1:-}"
    if [ -n "$root_override" ]; then
        INSTALL_ROOT="$root_override"
    else
        INSTALL_ROOT="${DEMIURGOS_HOME:-$HOME/.demiurgos}"
    fi
    HERMES_HOME="${DEMIURGOS_HERMES_HOME:-$INSTALL_ROOT/hermes}"
    AGENT_ROOT="${DEMIURGOS_HERMES_AGENT_ROOT:-$INSTALL_ROOT/hermes-agent}"
    RUNTIME_DIR="$HERMES_HOME/tools"
}

# --- helpers ---------------------------------------------------------------
is_valid_pin() {
    case "$1" in
        *[!0-9a-fA-F]*|"") return 1 ;;
    esac
    [ "${#1}" -eq 40 ]
}

checkout_head() {
    "$GIT_BIN" -C "$1" rev-parse HEAD 2>/dev/null || true
}

runtime_marker() {
    printf '%s/.demiurgos-pin' "$AGENT_ROOT"
}

runtime_found_pin() {
    local marker head
    marker="$(runtime_marker)"
    if [ -f "$marker" ]; then
        tr -d '\r\n' < "$marker"
        return 0
    fi
    # Legacy installs: a pinned git checkout from before the pruned archive.
    if [ -d "$AGENT_ROOT/.git" ] && command -v "$GIT_BIN" >/dev/null 2>&1; then
        head="$(checkout_head "$AGENT_ROOT")"
        if [ -n "$head" ]; then
            printf '%s' "$head"
            return 0
        fi
    fi
    printf '%s' "nothing"
}

runtime_marker_matches_pin() {
    local marker
    marker="$(runtime_marker)"
    [ -f "$marker" ] && [ "$(tr -d '\r\n' < "$marker")" = "$HERMES_PIN" ]
}

runtime_matches_pin() {
    [ -d "$AGENT_ROOT" ] || return 1
    [ "$(runtime_found_pin)" = "$HERMES_PIN" ]
}

runtime_launcher() {
    printf '%s' "$AGENT_ROOT/.hermes/bin/hermes"
}

is_provisioned() {
    # Only the pruned archive tree (marker) is the current provisioned shape;
    # a legacy git checkout at the pin is still accepted by --check/boot but
    # gets migrated (replaced) on the next provisioning run.
    runtime_marker_matches_pin && [ -x "$(runtime_launcher)" ]
}

# Detect (never modify) a Hermes the user already has.
report_prior_install() {
    local found=0 on_path
    on_path="$(command -v hermes 2>/dev/null || true)"
    if [ -n "$on_path" ]; then
        printf 'provision-hermes: found an existing Hermes on PATH: %s (left untouched)\n' "$on_path"
        found=1
    fi
    if [ -d "$HOME/.hermes" ]; then
        printf 'provision-hermes: found an existing personal profile: %s (left untouched)\n' "$HOME/.hermes"
        found=1
    fi
    if [ "$found" = "1" ]; then
        printf 'provision-hermes: the product-owned runtime below is used regardless.\n'
    fi
}

# Fail closed with expected-vs-found when the product runtime is not usable.
check_runtime() {
    local found launcher
    if [ ! -d "$AGENT_ROOT" ]; then
        printf 'provision-hermes: expected the product runtime at %s (pin %s), found nothing; re-run the installer or this script.\n' \
            "$AGENT_ROOT" "$HERMES_PIN" >&2
        return 1
    fi
    found="$(runtime_found_pin)"
    if [ "$found" != "$HERMES_PIN" ]; then
        printf 'provision-hermes: expected pin %s at %s, found %s; re-run the installer or this script.\n' \
            "$HERMES_PIN" "$AGENT_ROOT" "${found:-unknown}" >&2
        return 1
    fi
    launcher="$(runtime_launcher)"
    if [ ! -x "$launcher" ]; then
        printf 'provision-hermes: expected the runtime launcher at %s, found none; re-run the installer or this script.\n' \
            "$launcher" >&2
        return 1
    fi
    return 0
}

# --- checksum + download ----------------------------------------------------
file_sha256() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | cut -d' ' -f1
    else
        return 1
    fi
}

runtime_archive_expected_sha() {
    local sha sums
    if [ -n "$HERMES_RUNTIME_SHA256" ]; then
        printf '%s' "$HERMES_RUNTIME_SHA256" | tr '[:upper:]' '[:lower:]'
        return 0
    fi
    sums="${DEMIURGOS_SUMS_FILE:-}"
    if [ -z "$sums" ] || [ ! -f "$sums" ]; then
        fail "no verified checksum manifest for the runtime archive (expected DEMIURGOS_SUMS_FILE from the installer, or DEMIURGOS_HERMES_RUNTIME_SHA256 for a hermetic run); re-run the Demiurgos installer"
    fi
    sha="$(awk -v name="$HERMES_ARCHIVE_NAME" '$2==name {print $1; exit}' "$sums")"
    if [ -z "$sha" ]; then
        fail "SHA256SUMS has no entry for $HERMES_ARCHIVE_NAME; fix the channel and re-run"
    fi
    printf '%s' "$sha" | tr '[:upper:]' '[:lower:]'
}

download_archive() {
    local dest="$1"
    mkdir -p "$(dirname "$dest")"
    case "$HERMES_ARCHIVE_URL" in
        file://*)
            cp "${HERMES_ARCHIVE_URL#file://}" "$dest" \
                || fail "cannot copy the runtime archive from $HERMES_ARCHIVE_URL; check the path or channel and re-run"
            ;;
        https://*|http://*)
            command -v curl >/dev/null 2>&1 \
                || fail "curl is required to download the runtime archive from $HERMES_ARCHIVE_URL; install curl and re-run"
            curl -fsSL --retry 3 --max-time 600 -o "$dest" "$HERMES_ARCHIVE_URL" \
                || fail "cannot download the runtime archive $HERMES_ARCHIVE_NAME from $HERMES_ARCHIVE_URL; check network access and re-run"
            ;;
        *)
            fail "unsupported runtime archive URL scheme: $HERMES_ARCHIVE_URL (use https://, http:// or file://)"
            ;;
    esac
}

verify_archive_sha256() {
    local file="$1" expected actual
    expected="$(runtime_archive_expected_sha)"
    actual="$(file_sha256 "$file")" \
        || fail "no sha256 tool available (expected sha256sum or shasum); install one and re-run"
    actual="$(printf '%s' "$actual" | tr '[:upper:]' '[:lower:]')"
    if [ -z "$expected" ] || [ "$actual" != "$expected" ]; then
        fail "checksum mismatch for $HERMES_ARCHIVE_NAME (got $actual, expected ${expected:-none}); the download is corrupt or tampered — fix the channel and re-run"
    fi
}

# Verify the extracted pinned tree before it can replace a working runtime.
verify_runtime_tree() {
    local tree="$1" marker pin_marker
    marker="$tree/.demiurgos-pin"
    if [ ! -f "$marker" ]; then
        fail "the runtime archive is missing its .demiurgos-pin marker; fix the pin and the channel archive"
    fi
    pin_marker="$(tr -d '\r\n' < "$marker")"
    if [ "$pin_marker" != "$HERMES_PIN" ]; then
        fail "expected pin $HERMES_PIN in the runtime archive, found ${pin_marker:-nothing}; fix the pin and the channel archive"
    fi
    # S3: the Demiurgos patch (tool_choice "none" -> empty toolset) must be
    # present in the pinned tree, not merely in the fork's history.
    grep -q 'no_tools' "$tree/gateway/platforms/api_server.py" 2>/dev/null \
        || fail "expected the Demiurgos no_tools patch in the tree at $tree, found none; fix the pin and the channel archive"
    [ -f "$tree/setup-hermes.sh" ] \
        || fail "expected the runtime setup script at $tree/setup-hermes.sh, found none; fix the pin and the channel archive"
    [ -f "$tree/pm/lock.json" ] \
        || fail "expected the runtime package lock at $tree/pm/lock.json, found none; fix the pin and the channel archive"
}

# Download and extract the pinned archive, then replace a stale tree only
# after the extracted tree has been verified.
provision_runtime_tree() {
    local staging archive tree backup
    if runtime_marker_matches_pin; then
        log "runtime tree already at the pinned commit $HERMES_PIN"
        return 0
    fi
    mkdir -p "$INSTALL_ROOT"
    staging="$INSTALL_ROOT/.provision-hermes.$$"
    rm -rf "$staging"
    mkdir -p "$staging/tree"
    archive="$staging/runtime.tar.gz"
    tree="$staging/tree"
    if ! download_archive "$archive" || ! verify_archive_sha256 "$archive"; then
        rm -rf "$staging"
        exit 1
    fi
    if ! tar -xzf "$archive" -C "$tree"; then
        rm -rf "$staging"
        fail "cannot extract the runtime archive $HERMES_ARCHIVE_NAME; the download is corrupt — fix the channel and re-run"
    fi
    rm -f "$archive"
    if ! verify_runtime_tree "$tree"; then
        rm -rf "$staging"
        exit 1
    fi
    if [ -e "$AGENT_ROOT" ]; then
        backup="$INSTALL_ROOT/hermes-agent.previous-$(date +%Y%m%d%H%M%S)"
        mv "$AGENT_ROOT" "$backup" \
            || { rm -rf "$staging"; fail "cannot move the previous runtime aside to $backup (expected write access at $INSTALL_ROOT); fix permissions and re-run"; }
        warn "previous runtime tree moved to $backup"
    fi
    mv "$tree" "$AGENT_ROOT" \
        || { rm -rf "$staging"; fail "cannot install the pinned runtime at $AGENT_ROOT (expected write access there); fix permissions and re-run"; }
    rm -rf "$staging"
}

# Run the patched setup in Demiurgos runtime mode with product paths and a
# scratch HOME so the user's ~/.local/bin and shell rc files are never written.
run_setup() {
    local setup="$AGENT_ROOT/setup-hermes.sh" scratch
    [ -f "$setup" ] || fail "the pinned tree at $AGENT_ROOT has no setup-hermes.sh; fix the pin and the channel archive"
    scratch="$INSTALL_ROOT/.provision-hermes-home.$$"
    rm -rf "$scratch"
    mkdir -p "$scratch"
    log "installing the runtime (runtime mode: minimal extras, no test environment)"
    if ! (
        cd "$AGENT_ROOT"
        HOME="$scratch" \
        XDG_CONFIG_HOME="$scratch/.config" \
        XDG_DATA_HOME="$scratch/.local/share" \
        XDG_CACHE_HOME="$scratch/.cache" \
        UV_CACHE_DIR="$scratch/uv-cache" \
        UV_PYTHON_INSTALL_DIR="$scratch/uv-python" \
        HERMES_HOME="$HERMES_HOME" \
        HERMES_RUNTIME_DIR="$RUNTIME_DIR" \
        HERMES_AGENT_ROOT="$AGENT_ROOT" \
        bash "$setup" --demiurgos-runtime
    ); then
        rm -rf "$scratch"
        fail "setup-hermes.sh --demiurgos-runtime failed; expected pin $HERMES_PIN at $AGENT_ROOT — fix the error above and re-run"
    fi
    rm -rf "$scratch"
}

# The uv download cache is sync-only; the provisioned runtime never needs it.
clean_uv_cache() {
    local cache="$HERMES_HOME/cache/uv"
    [ -d "$cache" ] || return 0
    if rm -rf "$cache" 2>/dev/null; then
        log "removed the uv download cache at $cache"
    else
        warn "could not remove the uv download cache at $cache"
    fi
}

# Seed the dedicated profile files a fresh install needs to configure the
# assistant: Hermes loads <root>/config.yaml on boot, and Assistant Settings
# reads/writes the same root. Only missing files/lines are written; an
# existing profile is never overwritten. Runs even when the tree is already
# provisioned (is_provisioned skips run_setup, not this seed).
seed_profile() {
    local config="$HERMES_HOME/config.yaml" env_file="$HERMES_HOME/.env"
    mkdir -p "$HERMES_HOME" \
        || fail "cannot create the dedicated Hermes profile at $HERMES_HOME"
    if [ ! -f "$config" ]; then
        printf 'model: {}\n' > "$config" \
            || fail "cannot seed the dedicated profile config at $config"
        log "seeded the dedicated profile config at $config"
    fi
    if [ ! -f "$env_file" ]; then
        : > "$env_file" || fail "cannot create the dedicated profile env at $env_file"
    fi
    if ! grep -q '^API_SERVER_ENABLED=' "$env_file" 2>/dev/null; then
        # An editor may leave the last line without a newline; appending there
        # would corrupt it and concatenate the new key (S6: preserve lines).
        if [ -s "$env_file" ] && [ -n "$(tail -c 1 "$env_file" 2>/dev/null)" ]; then
            printf '\n' >> "$env_file" || fail "cannot terminate the last line of $env_file"
        fi
        printf 'API_SERVER_ENABLED=true\n' >> "$env_file" \
            || fail "cannot seed API_SERVER_ENABLED in $env_file"
    fi
    chmod 600 "$env_file" 2>/dev/null || true
}

# --- optional default packages (Phase 3 T3.2) ------------------------------
# The Demiurgos assistant only researches and reads pages, so the product
# declines Hermes' optional default packages: Chromium (browser automation) and
# cua-driver (desktop control). PM records the decline per installation and
# honors it on the tool install and on every later update, so the binaries are
# neither downloaded nor re-added. Research is unaffected: web_search/web_extract
# are part of the separate `web` toolset and need no binary. An existing record
# is the user's explicit choice and is never overwritten.
sha256_hex() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 | cut -d' ' -f1
    else
        return 1
    fi
}

seed_declined_packages() {
    local agent_abs key state record
    agent_abs="$(cd "$AGENT_ROOT" 2>/dev/null && pwd -P)" || {
        warn "cannot resolve the runtime tree; optional-package declines not recorded"
        return 0
    }
    key="$(printf '%s' "$agent_abs" | sha256_hex | cut -c1-16)" || {
        warn "no sha256 tool available (expected sha256sum or shasum); browser and cua-driver will install"
        return 0
    }
    # pipefail makes the pipeline fail when no hash tool exists, but the empty
    # hash must never become a key: an empty key would write the record beside
    # the installs directory and report a success that PM ignores (review
    # R3-001).
    [ -n "$key" ] || {
        warn "no sha256 tool available (expected sha256sum or shasum); browser and cua-driver will install"
        return 0
    }
    state="$HERMES_HOME/installs/$key"
    record="$state/declined-packages.json"
    if [ -f "$record" ]; then
        log "optional-package declines already recorded at $record (left untouched)"
        return 0
    fi
    mkdir -p "$state" \
        || { warn "cannot create $state; browser and cua-driver will install"; return 0; }
    printf '{\n  "schema": 1,\n  "declined": [\n    "chromium",\n    "cua-driver"\n  ]\n}\n' > "$record" \
        || { warn "cannot write $record; browser and cua-driver will install"; return 0; }
    log "declined optional packages: chromium (browser automation), cua-driver (desktop control)"
}

provision() {
    report_prior_install
    if is_provisioned; then
        # Tree exists: record the declines even on the fast path so a later
        # update of an existing install never re-adds the packages.
        seed_declined_packages
        log "runtime already provisioned at $AGENT_ROOT (pin $HERMES_PIN)"
        seed_profile
        return 0
    fi
    is_valid_pin "$HERMES_PIN" \
        || fail "invalid pinned commit '$HERMES_PIN' (expected 40 hexadecimal characters)"
    provision_runtime_tree
    # The tree now exists (PM keys its state by its path), so the decline
    # lands before the tool closure install that setup runs.
    seed_declined_packages
    run_setup
    clean_uv_cache
    check_runtime \
        || fail "post-install verification failed; the assistant runtime is not usable"
    seed_profile
    log "runtime ready at $AGENT_ROOT (pin $HERMES_PIN)"
}

usage() {
    printf 'usage: provision-hermes.sh [--install-root PATH] | --check [--install-root PATH]\n' >&2
}

main() {
    local mode="install" root_override=""
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --check) mode="check" ;;
            --install-root)
                shift
                [ "$#" -gt 0 ] || { usage; exit 2; }
                root_override="$1"
                ;;
            --help|-h) usage; exit 0 ;;
            *) usage; fail "unknown argument: $1" ;;
        esac
        shift
    done
    resolve_paths "$root_override"
    if [ "${DEMIURGOS_HERMES_SKIP:-0}" = "1" ]; then
        log "provisioning skipped (DEMIURGOS_HERMES_SKIP=1)"
        return 0
    fi
    if [ "$mode" = "check" ]; then
        check_runtime
        return $?
    fi
    provision
}

# Source-safe: tests source this file to exercise the helpers hermetically.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
