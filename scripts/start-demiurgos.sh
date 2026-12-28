#!/usr/bin/env bash
# Demiurgos portable POSIX launcher (Linux + macOS).
#
# One start/stop/restart entry point for the web platform, derived entirely
# from its own location and the frozen install layout
# (docs/architecture/INSTALL_LAYOUT.md — S0-C). The same script serves the
# dev checkout and the installed layout (<install_root>/current) because both
# share the same relative structure (<root>/scripts/start-demiurgos.sh).
#
# It manages the FastAPI process (which serves the SPA and /api on one port)
# plus the Hermes gateway; the Vite dev/preview stack is gone. It uses ZERO
# system Python: the interpreter always comes from the layout venv
# (PYTHON_BIN) and the data-root .env is parsed in pure shell.
#
# Actions: start | restart | stop | install
#
# Bounded boot rollback (S6-2/D6): readiness requires a real HTTP 200 on
# GET /health. When the new version fails to boot, the launcher falls back
# ONCE to the previous bootable app/<version> (local scan only; no update or
# download — G9 untouched) and restarts it. Set DEMIURGOS_ROLLBACK_ATTEMPTED=1
# to suppress the fallback.
#
# Headless guard: set DEMIURGOS_NO_BROWSER=1 (or true/yes) to skip the
# automatic browser launch on `start`. Harnesses, system_control restarts and
# CI run headless and MUST set it; without it, `start` opens the default
# browser at the API URL.
#
# Headless notifications: set DEMIURGOS_NO_NOTIFY=1 (or true/yes) to skip the
# desktop failure toast. Test harnesses that deliberately exercise the boot
# failure path MUST set it; without it, a simulated failure posts a real
# notification that looks like a product failure.
set -euo pipefail

# --- OS branch (S2-1/S2-5) -------------------------------------------------
# `uname -s` is the single OS discriminator. Every platform-specific tool
# (ss, lsof, xdg-open, open, /proc) is selected behind this branch; nothing
# is assumed present on the other OS.
OS="$(uname -s)"

# --- Paths derived from this launcher's own location (S0-C rule 1) --------
# APP_ROOT is <launcher_dir>/.. resolved LOGICALLY (not -P) so the installed
# layout keeps the `current` symlink visible: basename(APP_ROOT) == "current"
# means we run from <install_root>/current. One launcher serves both layouts.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# A launcher invoked through the resolved version tree
# (<install_root>/app/<version>/scripts) still belongs to the installed
# layout: normalize APP_ROOT back to <install_root>/current so INSTALL_ROOT,
# the log directory and the runtime version identity stay correct regardless
# of how the launcher was started.
_INSTALLED_PARENT="$(dirname "$APP_ROOT")"
if [ "$(basename "$_INSTALLED_PARENT")" = "app" ] && \
    [ -f "$(dirname "$_INSTALLED_PARENT")/current/scripts/start-demiurgos.sh" ]; then
    APP_ROOT="$(dirname "$_INSTALLED_PARENT")/current"
fi

# Install root: $DEMIURGOS_HOME override -> the parent of `current` in the
# installed layout -> the checkout root in dev.
if [ -n "${DEMIURGOS_HOME:-}" ]; then
    INSTALL_ROOT="$DEMIURGOS_HOME"
elif [ "$(basename "$APP_ROOT")" = "current" ]; then
    INSTALL_ROOT="$(dirname "$APP_ROOT")"
else
    INSTALL_ROOT="$APP_ROOT"
fi

# Dedicated Hermes profile root (hermes-isolated-profile): same resolution
# chain as install.sh — explicit DEMIURGOS_HERMES_HOME -> ${DEMIURGOS_HOME:-$HOME/.demiurgos}/hermes.
# The launcher exports it to the children ONLY when provisioned (see
# export_product_hermes_home); unprovisioned machines keep today's resolution.
PRODUCT_HERMES_HOME="${DEMIURGOS_HERMES_HOME:-${DEMIURGOS_HOME:-$HOME/.demiurgos}/hermes}"
# Product-owned runtime checkout (S5): the pinned fork provisioned next to the
# profile root. The project plugin resolves it through HERMES_AGENT_ROOT.
PRODUCT_HERMES_AGENT_ROOT="${DEMIURGOS_HOME:-$HOME/.demiurgos}/hermes-agent"
PRODUCT_ROOT="${DEMIURGOS_HOME:-$HOME/.demiurgos}"

# Interpreter from the frozen layout (S2-4): the layout venv, never a
# system Python and never a hardcoded path.
PYTHON_BIN="$APP_ROOT/.venv/bin/python"
API_DIR="$APP_ROOT/src/tools/demiurgos-suite/wiki"

# Product-owned runtime first (S5/S7): the checkout's exact-install launcher
# and the installer-published <hermes home>/bin. `command -v hermes` is a dev
# fallback only, so a user-installed Hermes on PATH never shadows the product
# runtime. Candidates are absolute; nothing is resolved from the user's PATH
# until both product locations are absent.
resolve_hermes_bin() {
    local candidate
    for candidate in \
        "$PRODUCT_HERMES_AGENT_ROOT/.hermes/bin/hermes" \
        "$PRODUCT_HERMES_HOME/bin/hermes"; do
        if [ -x "$candidate" ]; then
            printf '%s' "$candidate"
            return 0
        fi
    done
    candidate="$(command -v hermes 2>/dev/null || true)"
    if [ -z "$candidate" ] && [ -x "$HOME/.local/bin/hermes" ]; then
        candidate="$HOME/.local/bin/hermes"
    fi
    printf '%s' "$candidate"
}
HERMES_BIN="$(resolve_hermes_bin)"

# Persistent logs under the install root (S2-6); runtime state (pid files) in
# the per-user runtime dir from the layout contract — never hardcoded temp
# paths that a reboot or a different filesystem would lose. The fallback chain
# matters under `set -u`: Git Bash on Windows and minimal containers export
# neither XDG_RUNTIME_DIR nor TMPDIR, and reading `$TMPDIR` directly aborted
# the whole script with "TMPDIR: unbound variable" before it did anything.
LOG_DIR="$INSTALL_ROOT/logs"
RUNTIME_BASE="${XDG_RUNTIME_DIR:-${TMPDIR:-${XDG_CACHE_HOME:-$HOME/.cache}/demiurgos/runtime}}"
STATE_DIR="$RUNTIME_BASE/demiurgos-launcher"
API_LOG="$LOG_DIR/demiurgos-api.log"
GATEWAY_LOG="$LOG_DIR/demiurgos-gateway.log"
LAUNCHER_LOG="$LOG_DIR/launcher.log"

# Data-root pointer (S2-8): platformdirs user_config_dir("demiurgos") — the
# byte-compatible location owned by data_root.py (POINTER_NAME = data-root.json).
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/demiurgos"
POINTER_FILE="$CONFIG_DIR/data-root.json"

# Ports. Overridable via env (DEMIURGOS_API_PORT / DEMIURGOS_GATEWAY_PORT) so
# parallel instances and the CI test matrix can use distinct ports; the
# defaults are the product ports.
API_PORT="${DEMIURGOS_API_PORT:-8000}"
GATEWAY_PORT="${DEMIURGOS_GATEWAY_PORT:-8642}"

# Health readiness budget (S6-2/D6): the API is "ready" only on a real HTTP
# 200 from GET /health, not merely a listening port. The budget is bounded
# (finite attempts); env overrides exist so harnesses can shorten the wait.
# The defaults are the product behavior (20 polls x 1s, matching the old
# wait_for_port budget so the happy path is equivalent).
HEALTH_POLLS="${DEMIURGOS_HEALTH_POLLS:-120}"
HEALTH_POLL_INTERVAL="${DEMIURGOS_HEALTH_POLL_INTERVAL:-1}"

DESKTOP_SOURCE="$APP_ROOT/desktop/Demiurgos.desktop"

# --- freedesktop user directories -----------------------------------------
# One resolver for every XDG user dir the launcher needs. freedesktop keeps
# the localized path in user-dirs.dirs (~/Documentos, ~/Escritorio, ...), so a
# literal ~/Documents or ~/Desktop would miss the folder the user actually
# sees and create a second, English one next to it. Pure shell — no
# xdg-user-dir binary and no Python. Prints the folder only.
xdg_user_dir() {
    local key="$1" fallback="$2"
    local pattern='^[[:space:]]*'"$key"'[[:space:]]*=[[:space:]]*"\(.*\)"[[:space:]]*$'
    local user_dirs="${XDG_CONFIG_HOME:-$HOME/.config}/user-dirs.dirs" raw=""
    if [ -r "$user_dirs" ]; then
        raw="$(sed -n "s/${pattern}/\1/p" "$user_dirs" 2>/dev/null | sed -n '1p')"
    fi
    case "$raw" in
        '') printf '%s\n' "$fallback" ;;
        '$HOME') printf '%s\n' "$HOME" ;;
        '$HOME/'*) printf '%s\n' "$HOME/${raw#\$HOME/}" ;;
        '${HOME}') printf '%s\n' "$HOME" ;;
        '${HOME}/'*) printf '%s\n' "$HOME/${raw#\$\{HOME\}/}" ;;
        *) printf '%s\n' "$raw" ;;
    esac
}

# Default content root (step 3): author content belongs with the author's
# documents, not inside the install root (where, on Windows, it would land
# inside the state root).
documents_dir() { xdg_user_dir XDG_DOCUMENTS_DIR "$HOME/Documents"; }

# Visible Desktop folder (icon contract, opt-in — see install_desktop).
desktop_dir() { xdg_user_dir XDG_DESKTOP_DIR "$HOME/Desktop"; }

# Applications-menu directory: the freedesktop data home, never a bare
# ~/.local, and the same rule the installer core applies to its own write.
applications_dir() { printf '%s\n' "${XDG_DATA_HOME:-$HOME/.local/share}/applications"; }

# --- Data-root resolution (S2-3) -------------------------------------------
# Order: existing env -> existing pointer (left intact) -> bootstrap-once the
# default <documents>/Demiurgos. An existing pointer is never re-oriented.
resolve_data_root() {
    local pointed=""
    if [ -n "${DEMIURGOS_DATA_ROOT:-}" ]; then
        DATA_ROOT="$DEMIURGOS_DATA_ROOT"
        return 0
    fi
    if [ -r "$POINTER_FILE" ]; then
        pointed="$(sed -n 's/.*"data_root"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$POINTER_FILE" | sed -n '1p')"
        if [ -n "$pointed" ]; then
            DATA_ROOT="$pointed"
            return 0
        fi
        printf 'Data-root pointer %s is unreadable; refusing to guess.\n' "$POINTER_FILE" >&2
        return 1
    fi
    # Bootstrap-once: write the byte-compatible pointer (data_root.py format)
    # so subsequent starts and the backend resolve the same root.
    DATA_ROOT="$(documents_dir)/Demiurgos"
    mkdir -p "$DATA_ROOT" "$CONFIG_DIR"
    printf '{\n  "schema_version": 1,\n  "data_root": "%s",\n  "updated_at": "%s"\n}\n' \
        "$DATA_ROOT" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$POINTER_FILE"
    printf 'Bootstrapped data root at %s\n' "$DATA_ROOT" >&2
}

# Parse the resolved data-root .env in pure shell (S2-4/S0-A) and export every
# DEMIURGOS_* key, the gateway credential and the Telegram bot token. The
# launcher is the bridge between the installer's seed (DEMIURGOS_AUTH_MODE=local-dev,
# DEMIURGOS_LANGUAGE, optional DEMIURGOS_WORLD) and the env-only backend
# (_auth_mode()); no system Python anywhere. HERMES_GATEWAY_KEY is the shared
# secret the API client and the gateway API server must agree on.
# TELEGRAM_BOT_TOKEN is written to the data-root .env by the Profile panel, but
# Hermes only reads HERMES_HOME/.env at boot, so the launcher hands it to the
# gateway child through the environment.
load_data_root_env() {
    local env_file="$DATA_ROOT/.env" key value
    [ -r "$env_file" ] || return 0
    while IFS='=' read -r key value || [ -n "$key" ]; do
        case "$key" in
            ''|'#'*) continue ;;
            DEMIURGOS_*|HERMES_GATEWAY_KEY|TELEGRAM_BOT_TOKEN)
                # Strip the CR first (CRLF .env files), then one layer of
                # surrounding quotes, so the value reaches the app cleanly.
                value="${value%$'\r'}"
                value="${value%\"}"
                value="${value#\"}"
                value="${value%\'}"
                value="${value#\'}"
                export "$key=$value"
                ;;
        esac
    done < "$env_file"
}

# Generate a 32-hex gateway secret with only tools the POSIX launchers already
# assume (openssl, then /dev/urandom; a last-resort timestamp is still > 16
# characters, the runtime's has_usable_secret(min_length=16) guard).
generate_gateway_key() {
    local key=""
    if command -v openssl >/dev/null 2>&1; then
        key="$(openssl rand -hex 16 2>/dev/null || true)"
    fi
    if [ -z "$key" ]; then
        key="$(od -An -N16 -tx1 /dev/urandom 2>/dev/null | tr -d ' \n' || true)"
    fi
    if [ -z "$key" ]; then
        key="$(date +%s%N 2>/dev/null || date +%s)$$"
    fi
    printf '%s' "$key"
}

# Idempotently set KEY=VALUE in an env file, preserving every other line and
# touching nothing when the value already matches. Mode 600 keeps the secret
# private on POSIX.
set_env_value() {
    local file="$1" key="$2" value="$3" tmp line found=0 changed=0 want
    want="$key=$value"
    tmp="$file.tmp.$$"
    if [ -f "$file" ]; then
        while IFS= read -r line || [ -n "$line" ]; do
            case "$line" in
                "$key="*)
                    found=1
                    if [ "$line" = "$want" ]; then
                        printf '%s\n' "$line"
                    else
                        printf '%s\n' "$want"
                        changed=1
                    fi
                    ;;
                *) printf '%s\n' "$line" ;;
            esac
        done < "$file" > "$tmp" || { rm -f "$tmp"; return 1; }
        if [ "$found" = "0" ]; then
            printf '%s\n' "$want" >> "$tmp" || { rm -f "$tmp"; return 1; }
            changed=1
        fi
    else
        printf '%s\n' "$want" > "$tmp" || return 1
        changed=1
    fi
    if [ "$changed" = "0" ]; then
        rm -f "$tmp"
        return 0
    fi
    mv "$tmp" "$file" || { rm -f "$tmp"; return 1; }
    chmod 600 "$file" 2>/dev/null || true
}

# A fresh install seeds the data-root .env without HERMES_GATEWAY_KEY. Create
# it once and persist it, so the API client and the gateway share one secret
# across restarts. An existing usable key (>= 16 chars) is never replaced; a
# present-but-unusable key is regenerated because the runtime refuses it.
ensure_gateway_key() {
    local env_file="$DATA_ROOT/.env"
    if [ -n "${HERMES_GATEWAY_KEY:-}" ]; then
        if [ "${#HERMES_GATEWAY_KEY}" -ge 16 ]; then
            export HERMES_GATEWAY_KEY
            return 0
        fi
        printf 'The existing HERMES_GATEWAY_KEY is shorter than 16 characters; regenerating it.\n' >&2
        unset HERMES_GATEWAY_KEY
    fi
    HERMES_GATEWAY_KEY="$(generate_gateway_key)"
    [ -n "$HERMES_GATEWAY_KEY" ] || {
        printf 'No se pudo generar la clave del gateway de Hermes.\n' >&2
        return 1
    }
    if ! set_env_value "$env_file" HERMES_GATEWAY_KEY "$HERMES_GATEWAY_KEY"; then
        printf 'No se pudo guardar HERMES_GATEWAY_KEY en %s\n' "$env_file" >&2
        return 1
    fi
    export HERMES_GATEWAY_KEY
    printf 'Generated the Hermes gateway key in %s\n' "$env_file" >&2
}

# The gateway API server enables itself ONLY when API_SERVER_KEY is usable
# (has_usable_secret(min_length=16)); the API client authenticates with
# HERMES_GATEWAY_KEY. Bridge both to the same value. The gateway loads
# $HERMES_HOME/.env with override=True, so reconcile that file too: a stale
# manual line must never shadow the bridged key.
bridge_gateway_key() {
    [ -n "${HERMES_GATEWAY_KEY:-}" ] || return 0
    export API_SERVER_ENABLED=true
    export API_SERVER_KEY="$HERMES_GATEWAY_KEY"
    if [ -n "${HERMES_HOME:-}" ]; then
        set_env_value "$HERMES_HOME/.env" API_SERVER_ENABLED true \
            || printf 'No se pudo reconciliar API_SERVER_ENABLED en %s/.env\n' "$HERMES_HOME" >&2
        set_env_value "$HERMES_HOME/.env" API_SERVER_KEY "$HERMES_GATEWAY_KEY" \
            || printf 'No se pudo reconciliar API_SERVER_KEY en %s/.env\n' "$HERMES_HOME" >&2
    fi
}

ensure_runtime_dirs() {
    mkdir -p "$STATE_DIR" "$LOG_DIR"
}

log_event() {
    # Desktop launches run with Terminal=false: this file is the ONLY record of
    # what the launcher decided (active version, readiness, rollback). A logging
    # failure must never abort a boot, so every write is best-effort.
    printf '%s %s\n' "$(date -Is)" "$*" >>"$LAUNCHER_LOG" 2>/dev/null || true
}

pid_file() {
    printf '%s/%s.pid\n' "$STATE_DIR" "$1"
}

# Command line of a pid. `ps -ww -o command=` is the portable path — -ww is
# MANDATORY because macOS truncates the command line otherwise and the
# ownership match below would silently fail. /proc/<pid>/cmdline is a Linux
# fast path only, never assumed present on macOS.
command_of_pid() {
    local pid="$1" out
    if [ "$OS" = "Linux" ] && [ -r "/proc/$pid/cmdline" ]; then
        tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true
    else
        # macOS/BSD: `-ww` is mandatory (macOS truncates the command line
        # otherwise and the ownership match below would silently fail). Try the
        # common forms in order; an empty result would make BOTH the pid-file
        # ownership gate and the port-owner gate fail and leak the process.
        out="$(ps -ww -o command= -p "$pid" 2>/dev/null || true)"
        [ -n "$out" ] || out="$(ps -p "$pid" -ww -o command= 2>/dev/null || true)"
        [ -n "$out" ] || out="$(ps -p "$pid" -o args= 2>/dev/null || true)"
        printf '%s' "$out"
    fi
}

# The pinned runtime's launcher execs a Python wrapper whose argv ends with
# `gateway run`; only older direct builds carry the literal `hermes gateway
# run`. Match both shapes, but never an arbitrary foreign `... gateway run`
# (the broad form also requires a Hermes path/module in the command line).
is_gateway_cmdline() {
    case "$1" in
        *"hermes gateway run"*) return 0 ;;
        # Product launch path since S11: the launcher spawns the supervisor in
        # place of the runtime, so the pid-file owner is the supervisor. Match
        # the module invocation, not any stray argument carrying the name.
        *"-m gateway_supervisor"*) return 0 ;;
        *"gateway run"*)
            case "$1" in
                *"hermes_cli"*|*"hermes-agent"*) return 0 ;;
            esac
            ;;
    esac
    return 1
}

owned_pid() {
    local name="$1" pid file cmdline
    file="$(pid_file "$name")"
    [ -r "$file" ] || return 1
    read -r pid < "$file" || return 1
    case "$pid" in
        ''|*[!0-9]*) return 1 ;;
    esac
    cmdline="$(command_of_pid "$pid")"
    [ -n "$cmdline" ] || return 1
    case "$name" in
        api) [[ "$cmdline" == *"uvicorn api_server:app"* ]] ;;
        gateway) is_gateway_cmdline "$cmdline" ;;
        *) return 1 ;;
    esac
}

# Liveness of the component's recorded pid. The readiness loop asks whether
# the tracked process is still alive, not whether its command line already
# matches: a freshly fork+exec'd child keeps the parent's shell command line
# for a few milliseconds, and treating that pre-exec window as "exited"
# aborted a healthy cold boot under load.
component_pid_alive() {
    local name="$1" file pid
    file="$(pid_file "$name")"
    [ -r "$file" ] || return 1
    read -r pid < "$file" || return 1
    case "$pid" in
        ''|*[!0-9]*) return 1 ;;
    esac
    kill -0 "$pid" 2>/dev/null
}

remove_pid_file() {
    rm -f "$(pid_file "$1")"
}

# Listening check via a bash /dev/tcp probe (S2-5) — no `ss` required. The
# connection is opened and closed inside a subshell; nothing leaks.
port_is_listening() {
    local port="$1"
    ( : > "/dev/tcp/127.0.0.1/$port" ) 2>/dev/null
}

# PID owning a listening port (stop/restart only). Linux: `ss -Hlnpt` and its
# pid= marker; Darwin: `lsof -iTCP:<port> -sTCP:LISTEN -t`. A foreign owner is
# reported by the caller and NEVER killed (S2-5, spec "Port already in use").
port_owner_pid() {
    local port="$1" pid=""
    if [ "$OS" = "Darwin" ]; then
        pid="$(lsof -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null | sed -n '1p' || true)"
    else
        pid="$(ss -Hlnpt 2>/dev/null \
            | grep ":$port[[:space:]]" \
            | grep -o 'pid=[0-9]*' \
            | sed -n 's/pid=//p' \
            | sed -n '1p' || true)"
    fi
    if [ -n "$pid" ] && [[ "$pid" =~ ^[0-9]+$ ]]; then
        printf '%s\n' "$pid"
    fi
}

# Verify that pid's cmdline identifies it as the named Demiurgos component.
# Shared by adopt_existing_component and the stop_component port fallback so
# both gate on the exact same matching. The API gate is the Demiurgos app
# module `uvicorn api_server:app` — the SAME discriminator the Windows launcher
# uses. It must NOT also pin the layout venv interpreter path: on macOS the
# venv `python` re-execs as the framework interpreter, so argv[0] is
# `/Library/Frameworks/.../Python` and a venv-path requirement would fail to
# recognise our OWN process and leak it. `api_server:app` is specific enough to
# never match an arbitrary `uvicorn` from another project.
_validate_cmdline_for_name() {
    local name="$1" pid="$2" cmdline
    cmdline="$(command_of_pid "$pid")"
    case "$name" in
        api) [[ "$cmdline" == *"uvicorn api_server:app"* ]] || return 1 ;;
        gateway) is_gateway_cmdline "$cmdline" || return 1 ;;
        *) return 1 ;;
    esac
}

adopt_existing_component() {
    local name="$1" port="$2" pid=""
    pid="$(port_owner_pid "$port")"
    [ -n "$pid" ] || return 1
    _validate_cmdline_for_name "$name" "$pid" || return 1
    printf '%s\n' "$pid" > "$(pid_file "$name")"
    printf 'Adopted existing %s (pid %s)\n' "$name" "$pid"
}

# Wait until a port is listening (bounded). Once `start_component` has either
# launched or adopted the component, "listening" is the readiness signal;
# port-squatting is already rejected by `start_component` before we get here.
wait_for_port() {
    local port="$1" seconds=0
    while [ "$seconds" -lt 20 ]; do
        if port_is_listening "$port"; then return 0; fi
        sleep 1
        seconds=$((seconds + 1))
    done
    return 1
}

# HTTP 200 on GET /health (S6-2/D6). Prefer curl when present; else fall back
# to the layout venv python via urllib — no new hard external dependency, the
# launcher already assumes that interpreter to run the API. Loopback only.
http_health_ok() {
    local port="$1"
    if command -v curl >/dev/null 2>&1; then
        curl -fsS -o /dev/null --max-time 2 "http://127.0.0.1:$port/health" 2>/dev/null
    elif [ -x "$PYTHON_BIN" ]; then
        "$PYTHON_BIN" -c 'import sys, urllib.request
try:
    sys.exit(0 if urllib.request.urlopen(sys.argv[1], timeout=2).status == 200 else 1)
except Exception:
    sys.exit(1)' "http://127.0.0.1:$port/health" >/dev/null 2>&1
    else
        return 1
    fi
}

# API readiness = a real HTTP 200 on /health, bounded (S6-2/D6). This replaces
# the plain port-listen gate for the API: a process can hold the port while
# serving nothing, and the rollback needs the health signal. The happy-path
# outcome is equivalent to the old wait_for_port budget.
wait_for_health() {
    local port="$1" name="${2:-}" polls=0
    while [ "$polls" -lt "$HEALTH_POLLS" ]; do
        if http_health_ok "$port"; then return 0; fi
        # "Slow" and "dead" are different failures. A cold start may need a
        # minute (worlds, graph, warmup), so the budget is generous; but once
        # the tracked process is gone, waiting the whole budget only delays the
        # notification and hides the real reason. Liveness (not the cmdline
        # match) decides "gone": a just-spawned child is still pre-exec.
        if [ -n "$name" ] && [ -r "$(pid_file "$name")" ] && ! component_pid_alive "$name"; then
            log_event "component $name exited before port $port became healthy"
            return 1
        fi
        sleep "$HEALTH_POLL_INTERVAL"
        polls=$((polls + 1))
    done
    return 1
}

# Rollback target scan (S6-2/D6): local $INSTALL_ROOT/app/<version>
# directories ONLY, never the network. The previous version is the newest
# OTHER version directory (by directory mtime) that is bootable (contains the
# launcher and the layout venv). Rollback only: no update/download logic
# (G9 untouched).
find_previous_version() {
    local current_dir current_name dir mtime
    local newest="" newest_mtime=""
    # Resolve the ACTIVE version: in the installed layout APP_ROOT is the
    # `current` symlink itself, so pwd -P yields app/<version>; in dev the
    # checkout name is used and no app/ siblings exist, so none is found.
    current_dir="$(cd "$APP_ROOT" 2>/dev/null && pwd -P || printf '%s' "$APP_ROOT")"
    current_name="$(basename "$current_dir")"
    for dir in "$INSTALL_ROOT"/app/*/; do
        [ -d "$dir" ] || continue
        [ "$(basename "$dir")" = "$current_name" ] && continue
        # Bootable: the launcher and the layout venv must both exist.
        [ -f "$dir/scripts/start-demiurgos.sh" ] || continue
        [ -d "$dir/.venv" ] || continue
        # Directory mtime: GNU stat -c %Y, BSD/macOS stat -f %m.
        mtime="$(stat -c %Y "$dir" 2>/dev/null || stat -f %m "$dir" 2>/dev/null || true)"
        [ -n "$mtime" ] || continue
        if [ -z "$newest_mtime" ] || [ "$mtime" -gt "$newest_mtime" ]; then
            newest="$dir"
            newest_mtime="$mtime"
        fi
    done
    if [ -n "$newest" ]; then
        basename "$newest"
    fi
}

# Bounded boot rollback (S6-2/D6): at most ONE fallback to the previous
# bootable version when the new version fails to boot. Guarded by an exported
# env marker so a broken previous version cannot loop. On success the process
# is replaced (exec) by the launcher from the flipped `current`; on failure an
# actionable message is printed and a non-zero status returned.
rollback_if_boot_failed() {
    if [ "${DEMIURGOS_ROLLBACK_ATTEMPTED:-}" = "1" ]; then
        printf 'Boot failed again after the rollback; no further fallback.\n' >&2
        printf 'Check the API log: %s\n' "$API_LOG" >&2
        return 1
    fi
    local prev
    prev="$(find_previous_version)"
    if [ -z "$prev" ]; then
        printf 'No bootable previous version found under %s/app; cannot roll back.\n' "$INSTALL_ROOT" >&2
        printf 'Check the API log: %s\n' "$API_LOG" >&2
        return 1
    fi
    # Best-effort: stop the broken API (pid file or port owner) so the
    # previous version can bind the port. Failure must not abort the flip.
    stop_component api || true
    log_event "rollback current -> app/$prev"
    printf 'API failed to become ready; rolling back current -> app/%s\n' "$prev" >&2
    ln -sfn "app/$prev" "$INSTALL_ROOT/current"
    export DEMIURGOS_ROLLBACK_ATTEMPTED=1
    # Re-exec the launcher from the flipped `current` so every derived path
    # resolves against the previous version (S0-C rule 1).
    exec "$INSTALL_ROOT/current/scripts/start-demiurgos.sh" restart
}

# Wait until a port is no longer listening (bounded). `restart` starts right
# after `stop_all`; without this, `start_component` can `adopt` a process that
# is still inside its SIGTERM->exit window, record its (dying) pid, and leave
# the component down.
wait_for_port_free() {
    local port="$1" tries=0
    while [ "$tries" -lt 40 ]; do
        port_is_listening "$port" || return 0
        sleep 0.25
        tries=$((tries + 1))
    done
    return 1
}

# Send TERM, wait up to ~6s (30 x 0.2s), escalate to KILL — the standard
# shutdown sequence for launcher-managed processes. Children are killed
# BEFORE their parent so a process wrapper cannot leave its server child
# orphaned (reparented to init) when the wrapper dies first.
#
# Self-kill guard: the launcher must never TERM its own PID. When the API
# dispatches this script (``/api/system`` restart/shutdown), the launcher is
# spawned as a CHILD of the API process, so ``pgrep -P <api_pid>`` lists the
# launcher itself. Without this guard the launcher TERMs itself before it
# reaches ``kill -TERM <api_pid>`` — the API survives (stale process running
# old code), which is why "Reiniciar"/"Apagar Demiurgos" from the web UI
# never actually restarted the backend. Skip ``$$`` (and its subtree) so the
# kill reaches the API and the launcher keeps running to finish the sequence.
_kill_descendants() {
    local parent="$1" child
    for child in $(pgrep -P "$parent" 2>/dev/null || true); do
        [ "$child" = "$$" ] && continue
        _kill_descendants "$child"
    done
    kill -TERM "$parent" 2>/dev/null || true
}

_kill_process() {
    local pid="$1" child
    _kill_descendants "$pid"
    for _ in {1..30}; do
        kill -0 "$pid" 2>/dev/null || return 0
        sleep 0.2
    done
    if kill -0 "$pid" 2>/dev/null; then
        kill -KILL "$pid" 2>/dev/null || true
    fi
    # Clean up any descendant that survived the TERM phase.
    for child in $(pgrep -P "$pid" 2>/dev/null || true); do
        kill -KILL "$child" 2>/dev/null || true
    done
}

# The gateway pid file holds the SUPERVISOR (S11). A child that ignores TERM
# outlives the launcher's stop window once the supervisor is gone, so read the
# recorded child pid and kill it too — only when its cmdline is still ours.
_kill_supervised_gateway_child() {
    local supervisor_pid="$1" status_file child
    # The wrapper may already be a zombie (its /proc entry has no cmdline), so
    # ownership was established by the caller's pid-file gate; the CHILD cmdline
    # below is what protects a reused pid.
    status_file="$STATE_DIR/gateway-supervisor.json"
    [ -r "$status_file" ] || return 0
    child="$(sed -n 's/.*"gateway_pid": *\([0-9][0-9]*\).*/\1/p' "$status_file" 2>/dev/null | sed -n '1p')"
    [ -n "$child" ] || return 0
    [ "$child" = "$supervisor_pid" ] && return 0
    kill -0 "$child" 2>/dev/null || return 0
    _validate_cmdline_for_name gateway "$child" || return 0
    _kill_process "$child"
}

# Is *pid* a gateway supervisor wrapper (not the Hermes runtime directly)?
is_gateway_supervisor_pid() {
    case "$(command_of_pid "$1")" in
        *"-m gateway_supervisor"*) return 0 ;;
        *) return 1 ;;
    esac
}

# Stop a gateway supervisor without pre-signalling its child. Sending TERM to
# the whole tree (_kill_descendants) delivers a raw SIGTERM to Hermes BEFORE
# the supervisor writes the planned-stop marker, so Hermes treats the stop as
# an unexpected crash and its clean teardown is cut off. The supervisor owns
# the handshake (marker → SIGTERM child → bounded grace); the launcher waits
# its window (20 s, above the supervisor's 10 s grace) before escalating.
_stop_gateway_supervisor() {
    local supervisor_pid="$1" waited=0
    kill -TERM "$supervisor_pid" 2>/dev/null || true
    for _ in {1..100}; do
        case "$(ps -o stat= -p "$supervisor_pid" 2>/dev/null | tr -d ' ')" in
            ''|Z*) waited=1; break ;;
        esac
        sleep 0.2
    done
    if [ "$waited" -eq 0 ]; then
        kill -KILL "$supervisor_pid" 2>/dev/null || true
    fi
    # Defense in depth: a supervisor that died without tearing its child down
    # (or ignored TERM past the window) must not leave the gateway orphaned.
    _kill_supervised_gateway_child "$supervisor_pid"
}

# Parent of *pid* when it is a gateway supervisor wrapper (port-fallback path).
_gateway_supervisor_of() {
    local pid="$1" parent
    parent="$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')"
    case "$parent" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "$parent" = "1" ] && return 1
    case "$(command_of_pid "$parent")" in
        *"-m gateway_supervisor"*) printf '%s' "$parent" ;;
        *) return 1 ;;
    esac
}

stop_component() {
    local name="$1" pid file port supervisor_pid
    file="$(pid_file "$name")"
    if owned_pid "$name"; then
        read -r pid < "$file"
        if [ "$name" = "gateway" ] && is_gateway_supervisor_pid "$pid"; then
            _stop_gateway_supervisor "$pid"
            printf 'Stopped %s (supervisor pid %s)\n' "$name" "$pid"
            remove_pid_file "$name"
            return 0
        fi
        _kill_process "$pid"
        if [ "$name" = "gateway" ]; then
            _kill_supervised_gateway_child "$pid"
        fi
        printf 'Stopped %s (pid %s)\n' "$name" "$pid"
        remove_pid_file "$name"
        return 0
    fi

    # Port-based fallback: stop Demiurgos processes started outside the
    # launcher (no pid file). Never kill an arbitrary process squatting on
    # the port — the cmdline check below is the safety gate (2.10).
    case "$name" in
        api) port="$API_PORT" ;;
        gateway) port="$GATEWAY_PORT" ;;
        *) remove_pid_file "$name"; return 1 ;;
    esac

    pid="$(port_owner_pid "$port")"
    if [ -z "$pid" ]; then
        remove_pid_file "$name"
        return 0
    fi
    if ! _validate_cmdline_for_name "$name" "$pid"; then
        printf 'Skipped %s: port %s owner is not a Demiurgos process (pid %s, cmd: %s)\n' \
            "$name" "$port" "$pid" "$(command_of_pid "$pid")" >&2
        remove_pid_file "$name"
        return 1
    fi
    # Without a pid file the port owner may be the supervised child; stop its
    # wrapper instead so it cannot respawn what we just killed.
    supervisor_pid=""
    if [ "$name" = "gateway" ]; then
        supervisor_pid="$(_gateway_supervisor_of "$pid" || true)"
    fi
    if [ -n "$supervisor_pid" ]; then
        _stop_gateway_supervisor "$supervisor_pid"
        printf 'Stopped %s (pid %s via supervisor %s)\n' "$name" "$pid" "$supervisor_pid"
    else
        _kill_process "$pid"
        printf 'Stopped %s (pid %s)\n' "$name" "$pid"
    fi
    remove_pid_file "$name"
}

stop_all() {
    # `|| true`: a component whose port is held by a non-Demiurgos process
    # must not abort the shutdown of the rest of the stack under `set -e`.
    stop_component gateway || true
    stop_component api || true
    # Wait until every managed port is actually free so `start_component`
    # never adopts a process that is still shutting down.
    local port
    for port in "$GATEWAY_PORT" "$API_PORT"; do
        if ! wait_for_port_free "$port"; then
            printf 'Port %s still busy after stop; continuing anyway\n' "$port" >&2
        fi
    done
}

restart_assistant() {
    # Gateway-only recovery (S11b): the API and the user's in-flight work are
    # never touched. start_services re-exports the runtime environment, verifies
    # the pin and re-seeds the gateway key before starting the component; the
    # API component is already owned, so it is reported and left alone.
    stop_component gateway || true
    if ! wait_for_port_free "$GATEWAY_PORT"; then
        printf 'Gateway port %s still busy; starting anyway\n' "$GATEWAY_PORT" >&2
    fi
    start_services
    show_status
}

start_component() {
    local name="$1" pid port
    if owned_pid "$name"; then
        read -r pid < "$(pid_file "$name")"
        log_event "component $name already running (pid $pid)"
        printf 'Already running %s (pid %s)\n' "$name" "$pid"
        return 0
    fi

    case "$name" in
        api) port="$API_PORT" ;;
        gateway) port="$GATEWAY_PORT" ;;
        *) printf 'Unknown component: %s\n' "$name" >&2; return 1 ;;
    esac
    if port_is_listening "$port"; then
        if adopt_existing_component "$name" "$port"; then
            return 0
        fi
        log_event "component $name failed: port $port held by an untracked process"
        printf 'Cannot start %s: port %s is already in use by an untracked process\n' "$name" "$port" >&2
        return 1
    fi

    case "$name" in
        api)
            (cd "$API_DIR" && exec nohup "$PYTHON_BIN" -m uvicorn api_server:app \
                --host 127.0.0.1 --port "$API_PORT" >>"$API_LOG" 2>&1) & ;;
        gateway)
            # The gateway is spawned through the product supervisor (S11): it
            # owns the child, restarts it with a bounded backoff when it exits
            # on its own, and writes the status file the API reads. The
            # supervisor runs from the wiki dir so `-m gateway_supervisor`
            # resolves, and it spawns the runtime with CWD = app root so
            # Path.cwd()/.hermes/plugins resolves to the project plugins;
            # HERMES_ENABLE_PROJECT_PLUGINS=1 opts them in (plugins.enabled in
            # the Hermes profile gates which load). DEMIURGOS_GATEWAY_SUPERVISOR=0
            # rolls back to the plain single spawn. The current runtime reads
            # API_SERVER_HOST/PORT; the legacy HERMES_GATEWAY_* names stay for
            # older builds on the same port.
            (cd "$API_DIR" && exec nohup env \
                DEMIURGOS_ROOT="$APP_ROOT" \
                HERMES_ENABLE_PROJECT_PLUGINS=1 \
                API_SERVER_HOST=127.0.0.1 API_SERVER_PORT="$GATEWAY_PORT" \
                API_SERVER_ENABLED="${API_SERVER_ENABLED:-}" \
                API_SERVER_KEY="${API_SERVER_KEY:-}" \
                HERMES_GATEWAY_HOST=127.0.0.1 HERMES_GATEWAY_PORT="$GATEWAY_PORT" \
                "$PYTHON_BIN" -m gateway_supervisor \
                    --state-dir "$STATE_DIR" \
                    --child-cwd "$APP_ROOT" \
                    -- "$HERMES_BIN" gateway run >>"$GATEWAY_LOG" 2>&1) & ;;
        *) return 1 ;;
    esac
    pid=$!
    printf '%s\n' "$pid" > "$(pid_file "$name")"
}

# Dedicated Hermes profile export (hermes-isolated-profile): HERMES_HOME is
# exported to the gateway and API children ONLY when the dedicated root is
# provisioned (<root>/config.yaml exists; the installer is the sole
# provisioner). Otherwise an advisory is printed and HERMES_HOME stays unset:
# the product falls back to today's personal-profile resolution — absence of
# the dedicated profile is NOT an error condition.
export_product_hermes_home() {
    # The dedicated root is provisioned when the product runtime checkout
    # exists, even before Assistant Settings writes config.yaml: using the
    # personal profile as a fallback would silently break S5 isolation.
    if [ -f "$PRODUCT_HERMES_HOME/config.yaml" ] || [ -f "$PRODUCT_HERMES_AGENT_ROOT/.demiurgos-pin" ] || [ -d "$PRODUCT_HERMES_AGENT_ROOT/.git" ]; then
        export HERMES_HOME="$PRODUCT_HERMES_HOME"
    else
        printf 'Hermes dedicated profile not provisioned: %s/config.yaml missing.\n' "$PRODUCT_HERMES_HOME" >&2
        printf 'Falling back to the personal Hermes profile (the assistant may need configuration).\n' >&2
    fi
    # Product-owned checkout (S5): only when its plugins package is present, so
    # the plugin fallback imports the bundled adapter from the pinned runtime
    # instead of guessing HERMES_HOME + "hermes-agent".
    if [ -d "$PRODUCT_HERMES_AGENT_ROOT/plugins" ]; then
        export HERMES_AGENT_ROOT="$PRODUCT_HERMES_AGENT_ROOT"
    fi
}

# Boot verification (S7): a product-owned binary must belong to a checkout at
# the pinned commit. A user-installed dev fallback has no product pin to check.
verify_product_runtime() {
    case "$HERMES_BIN" in
        "$PRODUCT_HERMES_AGENT_ROOT"/*|"$PRODUCT_HERMES_HOME"/*) ;;
        *) return 0 ;;
    esac
    local checker="$SCRIPT_DIR/provision-hermes.sh"
    [ -f "$checker" ] || return 0
    if ! bash "$checker" --check --install-root "$PRODUCT_ROOT"; then
        printf 'Hermes runtime rejected: the product checkout is not at the expected pin (S7); re-run the Demiurgos installer to repair it, or point HERMES_BIN at a usable runtime.\n' >&2
        HERMES_BIN=""
    fi
}

# --- Stale frontend bundle guard (plan B) ----------------------------------
# The API serves the prebuilt `frontend/dist`, which is gitignored: `vitest`
# and `tsc` can be green while the served bundle lags behind `frontend/src`,
# so a "look at the UI" check may target an older build. Compare mtimes and
# warn before boot; `--build-if-stale` rebuilds instead of only warning.
#
# Portable by design: plain `find -newer` (GNU and BSD), no `-quit`, no GNU
# `date -d`; the predicate takes explicit paths so it stays testable.
frontend_dist_is_stale() {
    local root="$1" dist="${2:-}" newer
    [ -n "$dist" ] || dist="$root/frontend/dist"
    [ -d "$root/frontend/src" ] || return 1
    [ -f "$dist/index.html" ] || return 1
    newer="$(find "$root/frontend/src" -type f -newer "$dist/index.html" -print 2>/dev/null || true)"
    [ -n "$newer" ]
}

warn_if_frontend_dist_stale() {
    frontend_dist_is_stale "$APP_ROOT" || return 0
    printf 'WARNING: the served frontend is older than its source.\n' >&2
    printf '  bundle: %s/frontend/dist\n' "$APP_ROOT" >&2
    printf '  The UI does not include the latest frontend changes. Rebuild with\n' >&2
    printf '  (cd "%s/frontend" && npm run build), or start with --build-if-stale.\n' "$APP_ROOT" >&2
}

build_frontend() {
    if ! command -v npm >/dev/null 2>&1; then
        printf 'npm not found; cannot rebuild the frontend.\n' >&2
        return 1
    fi
    printf 'Rebuilding the frontend: dist was older than its source.\n' >&2
    ( cd "$APP_ROOT/frontend" && npm run build )
}

maybe_build_frontend() {
    [ "${BUILD_IF_STALE:-0}" = "1" ] || return 0
    frontend_dist_is_stale "$APP_ROOT" || return 0
    build_frontend
}

start_services() {
    ensure_runtime_dirs
    resolve_data_root
    load_data_root_env
    # Stale-bundle guard (plan B): the API serves the prebuilt, gitignored
    # frontend/dist, so a lagging bundle silently hides recent UI changes.
    # --build-if-stale rebuilds first; a failed build aborts the boot.
    maybe_build_frontend || return 1
    warn_if_frontend_dist_stale
    # Layout-contract exports: the launcher is the SOLE exporter of
    # DEMIURGOS_FRONTEND_DIST (S1-6) and the bridge for the data-root .env
    # auth mode (S0-A); DEMIURGOS_ROOT stays for legacy Hermes reads (S2-3).
    # Both children are subshells of this shell, so a single export reaches
    # the API and the Hermes gateway alike.
    export DEMIURGOS_DATA_ROOT="$DATA_ROOT"
    export DEMIURGOS_FRONTEND_DIST="$APP_ROOT/frontend/dist"
    export DEMIURGOS_ROOT="$APP_ROOT"
    # Log location for the API's bounded rotation (Phase 1, S5): the launcher
    # stays the sole owner of WHERE the logs live; the API only maintains them.
    export DEMIURGOS_LOG_DIR="$LOG_DIR"
    # Runtime version identity (install layout): <install_root>/current -> app/<version>.
    # The launcher is the SOLE exporter, set only when the `current` layout
    # exists; a dev checkout has no layout and must never export an empty value.
    if [ "$(basename "$APP_ROOT")" = "current" ] && [ -n "$(readlink "$INSTALL_ROOT/current" 2>/dev/null)" ]; then
        export DEMIURGOS_APP_VERSION="$(basename "$(readlink "$INSTALL_ROOT/current")")"
    fi
    # Hermes dedicated profile (additive isolation): export HERMES_HOME to both
    # children before they start, only when the profile is provisioned.
    export_product_hermes_home
    # Gateway credential bridge (fresh-install assistant setup): create the
    # data-root secret when a fresh install has none, then hand the same value
    # to the gateway API server and to the API client. The assistant is
    # optional (S2-2): a key failure must never abort the whole boot.
    ensure_gateway_key \
        || printf 'Continuing without a gateway key; the assistant stays unavailable.\n' >&2
    bridge_gateway_key || true
    # Fail closed on a product runtime that is not at the pinned commit (S7).
    verify_product_runtime

    # Hermes is OPTIONAL (S2-2): the app boots without the provider and the
    # assistant degrades. The gateway is started only when the CLI is found;
    # otherwise an advisory is printed and the boot continues.
    log_event "boot app=$APP_ROOT version=${DEMIURGOS_APP_VERSION:-dev} api_port=$API_PORT gateway_port=$GATEWAY_PORT health_polls=$HEALTH_POLLS"
    if [ -z "$HERMES_BIN" ] || [ ! -x "$HERMES_BIN" ]; then
        printf 'Hermes CLI not found; the assistant will be unavailable.\n' >&2
        printf 'Install or enable Hermes later to use the assistant.\n' >&2
    else
        start_component gateway
    fi
    start_component api

    # Required readiness covers the API ONLY (S2-2). The gateway is best-effort:
    # when present it is reported, but its absence never aborts the boot.
    if wait_for_health "$API_PORT" api; then
        log_event "api ready on 127.0.0.1:$API_PORT"
        printf 'API ready on 127.0.0.1:%s\n' "$API_PORT"
    else
        log_event "api NOT ready after $HEALTH_POLLS polls on port $API_PORT"
        printf 'API did not become ready; check its log\n' >&2
        # S6-2/D6: bounded boot rollback — fall back to the previous bootable
        # version when the new one fails to boot. `exec` replaces this process
        # on success, so a successful rollback never returns here.
        rollback_if_boot_failed || {
            notify_failure "Demiurgos no pudo arrancar. Revisa $API_LOG"
            return 1
        }
    fi
}

# Desktop launches have no terminal (desktop entries are Terminal=false), so a
# boot failure must not be silent. Best-effort: a missing notification daemon
# never changes the exit code.
notify_failure() {
    # Headless suppression switch: a harness that exercises the failure path
    # must not post a real desktop notification for a simulated failure.
    case "${DEMIURGOS_NO_NOTIFY:-}" in
        1|true|yes|TRUE|YES|True) return 0 ;;
    esac
    log_event "notify: $1"
    command -v notify-send >/dev/null 2>&1 || return 0
    notify-send "Demiurgos" "$1" >/dev/null 2>&1 || true
}

open_browser() {
    local url="$1" opener=""
    # Headless suppression switch (S2b incident fix): a truthy
    # DEMIURGOS_NO_BROWSER (1|true|yes) skips the browser launch entirely.
    # Harnesses and CI set it; system_control restarts never open a tab.
    case "${DEMIURGOS_NO_BROWSER:-}" in
        1|true|yes|TRUE|YES|True)
            printf 'DEMIURGOS_NO_BROWSER is set; not opening %s\n' "$url" >&2
            return 0
            ;;
    esac
    case "$OS" in
        Darwin) opener="open" ;;
        *) opener="xdg-open" ;;
    esac
    if command -v "$opener" >/dev/null 2>&1; then
        nohup "$opener" "$url" >/dev/null 2>&1 &
    else
        printf 'Default browser opener not found; open %s manually\n' "$url" >&2
        notify_failure "No se pudo abrir el navegador. Entra a $url"
    fi
}

show_status() {
    printf '\nDemiurgos is running\n'
    printf 'API:      http://127.0.0.1:%s\n' "$API_PORT"
    if [ -n "$HERMES_BIN" ] && [ -x "$HERMES_BIN" ]; then
        # No readiness claim: the gateway warms in the background (and the
        # current runtime may serve through its own socket). Waiting for a TCP
        # port here was a guaranteed 20 s stall on every start.
        printf 'Hermes:   starting in the background (see %s)\n' "$GATEWAY_LOG"
    else
        printf 'Hermes:   not installed (assistant unavailable)\n'
    fi
    printf 'Data root: %s\n' "$DATA_ROOT"
    printf 'Logs: %s, %s\n' "$API_LOG" "$GATEWAY_LOG"
    printf '\nServices continue running in the background.\n'
    # Only block for Enter when there is a real interactive terminal (the
    # script was launched from a terminal by hand). When launched "as a
    # program" (file manager, no TTY), never block — that left a zombie
    # waiting forever for input nobody would send.
    if [ -t 0 ]; then
        printf 'Press Enter to close this window.\n'
        read -r || true
    fi
}

# --- desktop integration (freedesktop menu + Desktop icon) ----------------
# Both entries are written by `install` (owner rule, 2026-12-10): a fresh
# device must be enterable from the menu and from the Desktop. The installer
# core writes its own copies at install time.
# A copied-down .desktop shows up as an "Untrusted application launcher" on
# GNOME/Nautilus until it is marked metadata::trusted, so the icon write marks
# it when gio is available.
resolve_entrypoint() {
    # Installed layout: the entry point must live OUTSIDE `current` so a flip or
    # a dangling link cannot take the shortcut down. Dev checkout: the wrapper
    # ships in scripts/ and needs no copy.
    if [ "$(basename "$APP_ROOT")" = "current" ]; then
        local bin="$INSTALL_ROOT/bin"
        mkdir -p "$bin" 2>/dev/null || true
        if cp "$APP_ROOT/scripts/demiurgos" "$bin/demiurgos" 2>/dev/null; then
            chmod 0755 "$bin/demiurgos" 2>/dev/null || true
            printf '%s\n' "$bin/demiurgos"
            return 0
        fi
        printf '%s\n' "$APP_ROOT/scripts/start-demiurgos.sh"
        return 0
    fi
    printf '%s\n' "$APP_ROOT/scripts/demiurgos"
}

# Legacy pre-2026-12-10 installs left a lowercase `demiurgos.desktop` next to
# the new `Demiurgos.desktop`. On case-sensitive filesystems that is a second
# icon; remove ONLY that exact legacy product entry (never an unrelated file
# whose name merely matches on a case-insensitive filesystem).
remove_legacy_desktop_entry() {
    local dir="$1" entry base
    [ -d "$dir" ] || return 0
    for entry in "$dir"/*; do
        [ -e "$entry" ] || continue
        base="$(basename "$entry")"
        [ "$base" = "demiurgos.desktop" ] || continue
        if grep -q '^Name=Demiurgos$' "$entry" 2>/dev/null \
            && grep -q 'start-demiurgos\|/bin/demiurgos\|scripts/demiurgos' "$entry" 2>/dev/null; then
            rm -f "$entry" 2>/dev/null || true
        fi
    done
}

# macOS does not read freedesktop .desktop entries. The equivalent is a
# minimal .app bundle in ~/Applications plus a Finder symlink on ~/Desktop.
# macOS has no applications menu of its own; ~/Applications is indexed by
# Launchpad/Spotlight and the Desktop symlink is the visible shortcut.
# Both writers (`install-demiurgos.sh` and `start-demiurgos.sh install`) emit
# the same bundle and alias.
macos_app_bundle_dir() {
    printf '%s\n' "$HOME/Applications/Demiurgos.app"
}

install_macos_app_bundle() {
    local entry="$1" bundle contents macos version entry_q
    bundle="$(macos_app_bundle_dir)"
    contents="$bundle/Contents"
    macos="$contents/MacOS"
    mkdir -p "$macos" 2>/dev/null || return 1
    version="$(printf '%s' "${DEMIURGOS_APP_VERSION:-1.0}" | tr -cd 'A-Za-z0-9._-')"
    [ -n "$version" ] || version="1.0"
    cat > "$contents/Info.plist" <<EOF || return 1
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key><string>Demiurgos</string>
    <key>CFBundleDisplayName</key><string>Demiurgos</string>
    <key>CFBundleIdentifier</key><string>dev.demiurgos.launcher</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleExecutable</key><string>Demiurgos</string>
    <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>CFBundleShortVersionString</key><string>${version}</string>
    <key>LSMinimumSystemVersion</key><string>13.0</string>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF
    entry_q="$(printf '%q' "$entry")"
    {
        printf '%s\n' '#!/bin/bash'
        printf 'exec %s start\n' "$entry_q"
    } > "$macos/Demiurgos" || return 1
    chmod 0755 "$macos/Demiurgos" 2>/dev/null || true
    return 0
}

install_macos_desktop_link() {
    local bundle desktop link
    bundle="$(macos_app_bundle_dir)"
    desktop="$HOME/Desktop"
    [ -d "$desktop" ] || return 1
    link="$desktop/Demiurgos.app"
    if [ -L "$link" ] || [ -f "$link" ]; then
        rm -f "$link" 2>/dev/null || true
    fi
    if [ -e "$link" ] || [ -L "$link" ]; then
        return 1
    fi
    ln -s "$bundle" "$link" 2>/dev/null || return 1
    return 0
}

install_desktop() {
    local with_icon="$1" menu_dir="" icon_dir="" entry=""
    if [ "$OS" = "Darwin" ]; then
        entry="$(resolve_entrypoint)"
        if ! install_macos_app_bundle "$entry"; then
            printf 'Cannot write %s; skipped the macOS app bundle.\n' "$(macos_app_bundle_dir)" >&2
            return 0
        fi
        printf 'Installed: %s\n' "$(macos_app_bundle_dir)"
        [ "$with_icon" = "1" ] || return 0
        if [ ! -d "$HOME/Desktop" ]; then
            printf 'Desktop folder not found (%s/Desktop); skipped the desktop icon.\n' "$HOME" >&2
            return 0
        fi
        if install_macos_desktop_link; then
            printf 'Installed: %s/Desktop/Demiurgos.app\n' "$HOME"
        else
            printf 'Cannot write %s/Desktop/Demiurgos.app; skipped the desktop icon.\n' "$HOME" >&2
        fi
        return 0
    fi
    [ -f "$DESKTOP_SOURCE" ] || { printf 'Desktop file missing: %s\n' "$DESKTOP_SOURCE" >&2; return 1; }
    menu_dir="$(applications_dir)"
    mkdir -p "$menu_dir"
    # Substitute the app-root placeholder so the entry survives moves and
    # upgrades: APP_ROOT is the logical `current` path, not a version dir.
    # Remove the legacy lowercase entry BEFORE writing the new one: on a
    # case-insensitive filesystem the redirect would otherwise overwrite that
    # same file (keeping the lowercase name) and the cleanup would delete the
    # fresh entry.
    remove_legacy_desktop_entry "$menu_dir"
    entry="$(resolve_entrypoint)"
    sed -e "s|@PROJECT_ROOT@|$APP_ROOT|g" -e "s|@LAUNCHER_ENTRY@|$entry|g" \
        "$DESKTOP_SOURCE" > "$menu_dir/Demiurgos.desktop"
    chmod 0644 "$menu_dir/Demiurgos.desktop"
    printf 'Installed: %s/Demiurgos.desktop\n' "$menu_dir"
    [ "$with_icon" = "1" ] || return 0
    icon_dir="$(desktop_dir)"
    if [ ! -d "$icon_dir" ]; then
        printf 'Desktop folder not found (%s); skipped the desktop icon.\n' "$icon_dir" >&2
        return 0
    fi
    # A read-only or otherwise unwritable Desktop must not fail `install`: the
    # menu entry is already written and the icon was never a requirement.
    remove_legacy_desktop_entry "$icon_dir"
    sed -e "s|@PROJECT_ROOT@|$APP_ROOT|g" -e "s|@LAUNCHER_ENTRY@|$entry|g" \
        "$DESKTOP_SOURCE" 2>/dev/null > "$icon_dir/Demiurgos.desktop" \
        || { printf 'Cannot write %s/Demiurgos.desktop; skipped the desktop icon.\n' "$icon_dir" >&2; return 0; }
    chmod 0755 "$icon_dir/Demiurgos.desktop"
    # Best effort: without the trust flag GNOME/Nautilus shows the entry as an
    # untrusted launcher that the user must allow once.
    if command -v gio >/dev/null 2>&1; then
        gio set "$icon_dir/Demiurgos.desktop" metadata::trusted true 2>/dev/null \
            || printf 'Could not mark the desktop icon trusted; the file manager may ask once.\n' >&2
    else
        printf 'gio not found; GNOME may ask you to allow launching the desktop icon once.\n' >&2
    fi
    printf 'Installed: %s/Demiurgos.desktop\n' "$icon_dir"
}

# --- uninstall action (S1-S3, S5) ------------------------------------------
# The launcher owns path derivation and the confirmation gate; the actual
# deletion runs from a copy staged in a temp directory OUTSIDE the install root
# (a running script cannot safely delete the tree it lives in). `--detach` is
# the API/UI path: it stages and spawns the uninstaller detached, then returns
# before the stack stops and kills the caller.
uninstall_demiurgos() {
    local delete_data="$1" detach="$2" yes="$3"
    if [ "$(basename "$APP_ROOT")" != "current" ]; then
        printf 'uninstall: refusing to uninstall from %s; run the installed launcher (%s/current)\n' \
            "$APP_ROOT" "$INSTALL_ROOT" >&2
        return 1
    fi
    case "$INSTALL_ROOT" in
        ""|"/"|"$HOME"|"$HOME/")
            printf 'uninstall: refusing unsafe install root: %s\n' "${INSTALL_ROOT:-<empty>}" >&2
            return 1
            ;;
    esac

    local data_hint=""
    if [ -n "${DEMIURGOS_DATA_ROOT:-}" ]; then
        data_hint="$DEMIURGOS_DATA_ROOT"
    elif [ -r "$POINTER_FILE" ]; then
        data_hint="$(sed -n 's/.*"data_root"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$POINTER_FILE" | sed -n '1p')"
    fi
    [ -n "$data_hint" ] || data_hint="$(documents_dir)/Demiurgos"

    if [ "$detach" -ne 1 ] && [ "$yes" -ne 1 ]; then
        if [ ! -t 0 ]; then
            printf 'uninstall: stdin is not a terminal; pass --yes to confirm\n' >&2
            return 2
        fi
        printf 'This will uninstall Demiurgos from:\n  %s\n' "$INSTALL_ROOT"
        if [ "$delete_data" -eq 1 ]; then
            printf 'It will ALSO DELETE your worlds and data at:\n  %s\n' "$data_hint"
        else
            printf 'Your worlds and data at %s will be KEPT.\n' "$data_hint"
        fi
        printf "Type 'yes' to continue: "
        local answer=""
        read -r answer || answer=""
        case "$answer" in
            yes|YES|si|sí|s|y|Y) ;;
            *) printf 'Uninstall cancelled.\n'; return 1 ;;
        esac
    fi

    local src="$APP_ROOT/scripts/uninstall-demiurgos.sh"
    if [ ! -f "$src" ]; then
        printf 'uninstall: missing uninstaller script at %s\n' "$src" >&2
        return 1
    fi
    local tmp_base tmp
    tmp_base="${TMPDIR:-${XDG_CACHE_HOME:-$HOME/.cache}/demiurgos}"
    mkdir -p "$tmp_base" 2>/dev/null || true
    tmp="$(mktemp -d "$tmp_base/demiurgos-uninstall-XXXXXX")" || {
        printf 'uninstall: could not create a temp directory\n' >&2
        return 1
    }
    local staged="$tmp/uninstall-demiurgos.sh"
    local log="$tmp/uninstall.log"
    if ! cp "$src" "$staged" || ! chmod 0755 "$staged" 2>/dev/null; then
        rm -rf -- "$tmp" 2>/dev/null || true
        printf 'uninstall: could not stage the uninstaller in %s\n' "$tmp" >&2
        return 1
    fi

    local -a args=("--install-root" "$INSTALL_ROOT" "--yes" "--log" "$log" "--self-remove")
    if [ "$delete_data" -eq 1 ]; then
        args+=("--delete-data")
    fi

    if [ "$detach" -eq 1 ]; then
        nohup bash "$staged" "${args[@]}" >/dev/null 2>&1 </dev/null &
        disown 2>/dev/null || true
        return 0
    fi
    bash "$staged" "${args[@]}"
}

usage() {
    printf 'Usage: %s [--build-if-stale] {start|restart|stop|restart-assistant|install|uninstall}\n' "$0"
    printf '       %s uninstall [--yes] [--delete-data]\n' "$0"
}

BUILD_IF_STALE=0
# Both entries are written by `install` (owner rule, 2026-12-10); `--desktop`
# is still accepted and is a no-op.
WITH_DESKTOP_ICON=1
UNINSTALL_YES=0
UNINSTALL_DELETE_DATA=0
UNINSTALL_DETACH=0

main() {
    local action="" arg
    for arg in "$@"; do
        case "$arg" in
            --build-if-stale) BUILD_IF_STALE=1 ;;
            --desktop) WITH_DESKTOP_ICON=1 ;;
            --yes) UNINSTALL_YES=1 ;;
            --delete-data) UNINSTALL_DELETE_DATA=1 ;;
            --detach) UNINSTALL_DETACH=1 ;;
            start|restart|stop|install|restart-assistant|uninstall) action="$arg" ;;
            *) usage >&2; return 2 ;;
        esac
    done
    action="${action:-restart}"
    case "$action" in
        # Browser FIRST: open the tab as soon as the API is healthy. The
        # gateway is optional and warms in the background; waiting for it (a
        # 20 s TCP timeout on a runtime that serves through a socket) made
        # every start feel like a slow cold boot.
        # Explicit `start` (desktop shortcut / manual run) is the user's
        # "open the app" action: it must open the browser even when the stack
        # is already running (2026-12-23 desktop report: closing the tab while
        # services stayed up turned the shortcut into a silent no-op). The
        # keep-alive timer sets DEMIURGOS_NO_BROWSER=1 so periodic starts stay
        # headless, and `restart` never opens a tab (the open tab reloads).
        start)
            start_services
            open_browser "http://127.0.0.1:$API_PORT"
            show_status ;;
        # Restart does NOT reopen the browser: the already-open tab detects the
        # backend is back and reloads itself (auto-reload in the Navbar), so
        # opening a new tab would double-enter the app.
        restart) stop_all; start_services; show_status ;;
        stop) stop_all ;;
        # Assistant-only restart: the UI recovery action and the supervisor's
        # manual escape hatch. Never stops the API (S11b).
        restart-assistant) restart_assistant ;;
        install) install_desktop "$WITH_DESKTOP_ICON" ;;
        uninstall) uninstall_demiurgos "$UNINSTALL_DELETE_DATA" "$UNINSTALL_DETACH" "$UNINSTALL_YES" ;;
    esac
}

# Execute the entry point only when this file is RUN, not when it is SOURCED.
# The hermetic layout probe sources this script to read the derived APP_ROOT /
# PYTHON_BIN; running `main` there would treat the probe's argument as an action
# (usage + non-zero), and under `set -e` that aborts the probing shell on bash
# 3.2 (macOS) and git-bash (Windows) before it can read the paths. `BASH_SOURCE`
# is an array whose [0] is the sourced-or-run file; it equals `$0` only for the
# executed script (bash 3.2+), which is exactly the run-vs-source discriminator.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi