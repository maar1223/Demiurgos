#!/usr/bin/env bash
# Demiurgos portable POSIX uninstaller (Linux + macOS).
#
# Removes every machine footprint owned by the frozen install layout
# (docs/architecture/INSTALL_LAYOUT.md): install root, state root, config
# directory, runtime dir, CLI wrapper, desktop entries, macOS app bundle and
# the systemd keep-alive timer. The author content (data root) is PRESERVED by
# default; `--delete-data` opts into deleting it too, and then the data-root
# pointer is removed as well.
#
# The launcher stages a copy of this script into a temp directory OUTSIDE the
# install root (file locks on Windows / self-deletion on POSIX) and runs it.
# This script never derives its install root from its own location when it is
# staged; the launcher passes `--install-root PATH`.
#
# Safety:
#   - refuses an empty install root, `/`, `$HOME`, an ancestor of `$HOME`, and
#     a development git checkout (a repo with `.git` and no `app/` tree);
#   - refuses an existing directory that holds none of the install markers;
#   - only removes the fixed footprint paths listed below;
#   - idempotent: a already-missing path is not an error.
#
# Actions: `--install-root PATH` [--delete-data] [--yes] [--log PATH]
#          [--self-remove] [--help]
set -euo pipefail

OS="$(uname -s)"
HOME="${HOME:?uninstall-demiurgos: HOME is not set}"

INSTALL_ROOT_ARG=""
DELETE_DATA=0
LOG_FILE=""
SELF_REMOVE=0

usage() {
    cat <<'USAGE'
usage: uninstall-demiurgos.sh --install-root PATH [--delete-data] [--log PATH] [--self-remove]

Removes Demiurgos from this computer. By default the author content folder
(where your worlds live) is kept untouched; --delete-data removes it too.
USAGE
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --install-root)
            [ "$#" -ge 2 ] || { usage >&2; exit 2; }
            INSTALL_ROOT_ARG="$2"
            shift 2
            ;;
        --delete-data) DELETE_DATA=1; shift ;;
        --yes) shift ;;  # accepted for CLI symmetry; confirmation belongs to the caller
        --log)
            [ "$#" -ge 2 ] || { usage >&2; exit 2; }
            LOG_FILE="$2"
            shift 2
            ;;
        --self-remove) SELF_REMOVE=1; shift ;;
        --help|-h) usage; exit 0 ;;
        *) printf 'uninstall-demiurgos: unknown argument: %s\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
done

log() {
    printf '%s\n' "$*"
    if [ -n "$LOG_FILE" ]; then
        printf '%s %s\n' "$(date -Is 2>/dev/null || date)" "$*" >> "$LOG_FILE" 2>/dev/null || true
    fi
}

# --- freedesktop user dirs (same rule as the launcher/installer) -----------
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

desktop_dir() { xdg_user_dir XDG_DESKTOP_DIR "$HOME/Desktop"; }
documents_dir() { xdg_user_dir XDG_DOCUMENTS_DIR "$HOME/Documents"; }

# --- resolve the install root ----------------------------------------------
derive_install_root() {
    local app_root="$1"
    case "$(basename "$app_root")" in
        current) printf '%s\n' "$(dirname "$app_root")" ;;
        *)
            if [ "$(basename "$(dirname "$app_root")")" = "app" ]; then
                printf '%s\n' "$(dirname "$(dirname "$app_root")")"
            else
                # Dev checkout: no installed layout. Never delete it.
                printf '%s\n' ""
            fi
            ;;
    esac
}

if [ -n "$INSTALL_ROOT_ARG" ]; then
    INSTALL_ROOT="$INSTALL_ROOT_ARG"
elif [ -n "${DEMIURGOS_HOME:-}" ]; then
    INSTALL_ROOT="$DEMIURGOS_HOME"
else
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    INSTALL_ROOT="$(derive_install_root "$(cd "$SCRIPT_DIR/.." && pwd)")"
fi

# --- path safety ------------------------------------------------------------
is_unsafe_root() {
    local target="$1"
    [ -n "$target" ] || return 0
    case "$target" in
        "/"|"."|"..") return 0 ;;
        "$HOME"|"$HOME/") return 0 ;;
    esac
    # An ancestor of HOME (e.g. /home, /Users) is never ours to delete.
    case "$HOME/" in
        "$target"/*) return 0 ;;
    esac
    return 1
}

if is_unsafe_root "$INSTALL_ROOT"; then
    printf 'uninstall-demiurgos: refusing unsafe install root: %s\n' "${INSTALL_ROOT:-<empty>}" >&2
    exit 1
fi

case "$INSTALL_ROOT" in
    /*) ;;
    *)
        printf 'uninstall-demiurgos: install root must be an absolute path: %s\n' "$INSTALL_ROOT" >&2
        exit 1
        ;;
esac

if [ -d "$INSTALL_ROOT/.git" ] && [ ! -d "$INSTALL_ROOT/app" ]; then
    printf 'uninstall-demiurgos: refusing to remove a development checkout (%s); run the installed launcher instead\n' \
        "$INSTALL_ROOT" >&2
    exit 1
fi

if [ -d "$INSTALL_ROOT" ]; then
    marker_found=0
    for marker in app current logs bin hermes hermes-agent .staging python channel.json; do
        if [ -e "$INSTALL_ROOT/$marker" ] || [ -L "$INSTALL_ROOT/$marker" ]; then
            marker_found=1
            break
        fi
    done
    if [ "$marker_found" -ne 1 ]; then
        printf 'uninstall-demiurgos: %s does not look like a Demiurgos install root; refusing\n' \
            "$INSTALL_ROOT" >&2
        exit 1
    fi
fi

# --- footprint paths --------------------------------------------------------
RUNTIME_BASE="${XDG_RUNTIME_DIR:-${TMPDIR:-${XDG_CACHE_HOME:-$HOME/.cache}/demiurgos/runtime}}"
STATE_DIR="$RUNTIME_BASE/demiurgos-launcher"
STATE_ROOT="${DEMIURGOS_STATE_ROOT:-${XDG_DATA_HOME:-$HOME/.local/share}/demiurgos}"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/demiurgos"
POINTER_FILE="$CONFIG_DIR/data-root.json"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
MENU_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_DIR="$(desktop_dir)"
BIN_WRAPPER="$HOME/.local/bin/demiurgos"

# Resolve the data root the same way the launcher does, WITHOUT writing a
# pointer (uninstall never bootstraps anything).
resolve_existing_data_root() {
    local pointed=""
    if [ -n "${DEMIURGOS_DATA_ROOT:-}" ]; then
        printf '%s\n' "$DEMIURGOS_DATA_ROOT"
        return 0
    fi
    if [ -r "$POINTER_FILE" ]; then
        pointed="$(sed -n 's/.*"data_root"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$POINTER_FILE" | sed -n '1p')"
        if [ -n "$pointed" ]; then
            printf '%s\n' "$pointed"
            return 0
        fi
    fi
    printf '%s\n' "$(documents_dir)/Demiurgos"
}
DATA_ROOT="$(resolve_existing_data_root)"

if [ "$DELETE_DATA" -eq 1 ] && is_unsafe_root "$DATA_ROOT"; then
    printf 'uninstall-demiurgos: refusing unsafe data root: %s\n' "${DATA_ROOT:-<empty>}" >&2
    exit 1
fi

TMP_BASE="${TMPDIR:-${XDG_CACHE_HOME:-$HOME/.cache}/demiurgos}"
mkdir -p "$TMP_BASE" 2>/dev/null || true
TMP_WORK="$(mktemp -d "$TMP_BASE/demiurgos-uninstall-work-XXXXXX")"
cleanup() { rm -rf -- "$TMP_WORK" 2>/dev/null || true; }
trap cleanup EXIT

FAILED=0

# Remove one path with bounded retries (a dying process may still hold a file
# on some filesystems). A missing path is success (idempotent).
remove_path() {
    local target="$1" tries=0
    if is_unsafe_root "$target"; then
        log "refused unsafe path: $target"
        FAILED=1
        return 1
    fi
    if [ ! -e "$target" ] && [ ! -L "$target" ]; then
        return 0
    fi
    while [ "$tries" -lt 20 ]; do
        rm -rf -- "$target" 2>/dev/null || true
        if [ ! -e "$target" ] && [ ! -L "$target" ]; then
            log "removed $target"
            return 0
        fi
        tries=$((tries + 1))
        sleep 0.25
    done
    if [ -e "$target" ] || [ -L "$target" ]; then
        log "could not remove $target"
        FAILED=1
        return 1
    fi
    return 0
}

log "Demiurgos uninstall starting"
log "install root: $INSTALL_ROOT"
log "state root: $STATE_ROOT"
log "data root: $DATA_ROOT ($( [ "$DELETE_DATA" -eq 1 ] && printf 'DELETE' || printf 'keep' ))"

# --- 1. disable the keep-alive timer FIRST -----------------------------------
# The systemd user timer restarts the stack every 5 minutes; removing the
# install root without disabling it first can bring the app back mid-uninstall.
stop_keepalive() {
    local os="$1"
    [ "$os" = "Linux" ] || return 0
    if [ -f "$UNIT_DIR/demiurgos-keepalive.timer" ] || [ -f "$UNIT_DIR/demiurgos-keepalive.service" ]; then
        if command -v systemctl >/dev/null 2>&1; then
            systemctl --user disable --now demiurgos-keepalive.timer >/dev/null 2>&1 || true
        fi
    fi
    remove_path "$UNIT_DIR/demiurgos-keepalive.timer" || true
    remove_path "$UNIT_DIR/demiurgos-keepalive.service" || true
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user daemon-reload >/dev/null 2>&1 || true
    fi
}
stop_keepalive "$OS"

# --- 2. stop the running stack ----------------------------------------------
pid_alive() {
    local pid="$1"
    [ -n "$pid" ] || return 1
    kill -0 "$pid" 2>/dev/null || return 1
}

command_of_pid() {
    local pid="$1" out
    if [ "$OS" = "Linux" ] && [ -r "/proc/$pid/cmdline" ]; then
        tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true
    else
        out="$(ps -ww -o command= -p "$pid" 2>/dev/null || true)"
        [ -n "$out" ] || out="$(ps -p "$pid" -ww -o command= 2>/dev/null || true)"
        printf '%s' "$out"
    fi
}

# Kill only processes whose command line references the install root/version
# (never an arbitrary pid found in a stale pid file).
kill_owned_leftovers() {
    local file pid cmd
    for file in "$STATE_DIR"/*.pid; do
        [ -f "$file" ] || continue
        pid="$(tr -dc '0-9' < "$file" 2>/dev/null || true)"
        [ -n "$pid" ] || continue
        pid_alive "$pid" || continue
        cmd="$(command_of_pid "$pid")"
        case "$cmd" in
            *"$INSTALL_ROOT"*|*"$APP_ROOT"*)
                kill -TERM "$pid" 2>/dev/null || true
                sleep 0.3
                pid_alive "$pid" && kill -KILL "$pid" 2>/dev/null || true
                ;;
            *) ;;
        esac
    done
}

stop_stack() {
    local launcher="$INSTALL_ROOT/current/scripts/start-demiurgos.sh"
    APP_ROOT="$(cd "$INSTALL_ROOT/current" 2>/dev/null && pwd -P || printf '%s' "$INSTALL_ROOT")"
    if [ -x "$launcher" ]; then
        DEMIURGOS_NO_BROWSER=1 DEMIURGOS_NO_NOTIFY=1 bash "$launcher" stop >/dev/null 2>&1 || true
    fi
    local tries=0
    while [ "$tries" -lt 20 ]; do
        local any_alive=0 file pid
        for file in "$STATE_DIR"/*.pid; do
            [ -f "$file" ] || continue
            pid="$(tr -dc '0-9' < "$file" 2>/dev/null || true)"
            if pid_alive "$pid"; then
                any_alive=1
            fi
        done
        [ "$any_alive" -eq 0 ] && break
        sleep 0.25
        tries=$((tries + 1))
    done
    kill_owned_leftovers
}
stop_stack

# --- 3. desktop integration + wrapper ---------------------------------------
remove_legacy_entry() {
    local dir="$1"
    if [ -f "$dir/demiurgos.desktop" ] \
        && grep -q 'start-demiurgos\|/bin/demiurgos\|scripts/demiurgos' "$dir/demiurgos.desktop" 2>/dev/null; then
        remove_path "$dir/demiurgos.desktop" || true
    fi
}

remove_path "$MENU_DIR/Demiurgos.desktop" || true
remove_legacy_entry "$MENU_DIR"
remove_path "$DESKTOP_DIR/Demiurgos.desktop" || true
remove_legacy_entry "$DESKTOP_DIR"

if [ "$OS" = "Darwin" ]; then
    APPS_DIR="$(xdg_user_dir XDG_DESKTOP_DIR "$HOME/Desktop")"
    remove_path "$HOME/Applications/Demiurgos.app" || true
    if [ -L "$HOME/Desktop/Demiurgos.app" ] || [ -L "$DESKTOP_DIR/Demiurgos.app" ]; then
        rm -f -- "$DESKTOP_DIR/Demiurgos.app" "$HOME/Desktop/Demiurgos.app" 2>/dev/null || true
    fi
fi

if [ -f "$BIN_WRAPPER" ] || [ -L "$BIN_WRAPPER" ]; then
    if [ -f "$BIN_WRAPPER" ] && grep -q 'start-demiurgos' "$BIN_WRAPPER" 2>/dev/null; then
        remove_path "$BIN_WRAPPER" || true
    elif [ -L "$BIN_WRAPPER" ]; then
        rm -f -- "$BIN_WRAPPER" 2>/dev/null || true
    fi
fi

# --- 4. remove the install root (current link first) -------------------------
remove_path "$INSTALL_ROOT/current" || true
remove_path "$INSTALL_ROOT" || true

# --- 5. machine state + runtime ---------------------------------------------
remove_path "$STATE_ROOT" || true
remove_path "$STATE_DIR" || true
# Best-effort cleanup of the runtime fallback parents only when empty.
rmdir "$RUNTIME_BASE" 2>/dev/null || true
case "$RUNTIME_BASE" in
    */demiurgos/runtime) rmdir "$(dirname "$RUNTIME_BASE")" 2>/dev/null || true ;;
esac

# --- 6. config dir (preserve the data-root pointer when data is kept) --------
if [ -d "$CONFIG_DIR" ]; then
    if [ "$DELETE_DATA" -eq 0 ] && [ -f "$POINTER_FILE" ]; then
        cp -- "$POINTER_FILE" "$TMP_WORK/data-root.json" 2>/dev/null || true
        remove_path "$CONFIG_DIR" || true
        if [ -f "$TMP_WORK/data-root.json" ]; then
            mkdir -p -- "$CONFIG_DIR" 2>/dev/null || true
            cp -- "$TMP_WORK/data-root.json" "$POINTER_FILE" 2>/dev/null || true
            log "kept the data-root pointer at $POINTER_FILE"
        fi
    else
        remove_path "$CONFIG_DIR" || true
    fi
fi

# --- 7. data root only with explicit opt-in ---------------------------------
if [ "$DELETE_DATA" -eq 1 ]; then
    remove_path "$DATA_ROOT" || true
else
    log "kept the author content at $DATA_ROOT"
fi

# --- 8. self-remove the staged script (the log lives beside it) --------------
if [ "$SELF_REMOVE" -eq 1 ]; then
    case "$0" in
        */demiurgos-uninstall-*/*.sh) rm -f -- "$0" 2>/dev/null || true ;;
    esac
fi

if [ "$FAILED" -ne 0 ]; then
    log "Demiurgos uninstall finished with errors — see the lines above"
    exit 1
fi
log "Demiurgos was uninstalled from this computer"
exit 0
