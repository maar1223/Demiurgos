#!/usr/bin/env bash
# Demiurgos offline Linux installer (payload inside the self-extracting .run).
#
# Mirrors windows-installer/install-offline.ps1: the release pipeline
# provisions the prebuilt tree with the real core installer at a placeholder
# root; this script moves that tree into the user's install root, relocates the
# placeholder paths and the Hermes install key, re-mints the Hermes launchers,
# and finishes through the core installer's idempotent path (desktop entries,
# data-root seeds, graph wiring) with no downloads.
#
# usage: install-offline.sh [--payload DIR] [--install-root DIR] [--data-root PATH]
#   --payload DIR       bundled payload directory (default: this script's dir)
#   --install-root DIR  install root (default: $DEMIURGOS_HOME or ~/.demiurgos)
#   --data-root PATH    where the author's content lives (optional, persisted)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PAYLOAD_ARG=""
INSTALL_ROOT_ARG=""
DATA_ROOT_ARG=""
OFFICIAL_CHANNEL="https://raw.githubusercontent.com/maar1223/demiurgos-releases/main"
GLIBC_MIN="2.28"

usage() {
    cat >&2 <<'USAGE'
usage: install-offline.sh [--payload DIR] [--install-root DIR] [--data-root PATH]

  --payload DIR       bundled payload directory (default: this script's dir)
  --install-root DIR  where Demiurgos is installed (default: $DEMIURGOS_HOME or ~/.demiurgos)
  --data-root PATH    where the author's worlds live (optional, persisted)
USAGE
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --payload)
            [ "$#" -ge 2 ] || { usage; printf 'ERROR: --payload needs a path\n' >&2; exit 1; }
            PAYLOAD_ARG="$2"
            shift 2
            ;;
        --install-root)
            [ "$#" -ge 2 ] || { usage; printf 'ERROR: --install-root needs a path\n' >&2; exit 1; }
            INSTALL_ROOT_ARG="$2"
            shift 2
            ;;
        --data-root)
            [ "$#" -ge 2 ] || { usage; printf 'ERROR: --data-root needs a path\n' >&2; exit 1; }
            DATA_ROOT_ARG="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            usage
            printf 'ERROR: unknown argument: %s\n' "$1" >&2
            exit 1
            ;;
    esac
done

START_TS=$SECONDS
milestone() {
    printf '[Demiurgos] [%ss] %s\n' "$((SECONDS - START_TS))" "$1"
}
step() { printf '[Demiurgos] %s\n' "$1"; }
fail() {
    printf 'ERROR: %s\n' "$1" >&2
    exit 1
}
warn_or_continue() {
    printf 'install-offline: warning: %s\n' "$1" >&2
}

WORK_DIR=""
cleanup() {
    if [ -n "$WORK_DIR" ]; then
        rm -rf "$WORK_DIR" 2>/dev/null || true
    fi
}
trap cleanup EXIT

if [ -n "$DATA_ROOT_ARG" ]; then
    case "$DATA_ROOT_ARG" in
        /*) ;;
        *) DATA_ROOT_ARG="$PWD/$DATA_ROOT_ARG" ;;
    esac
fi

# --- platform floor (decision #3579: Linux glibc >= 2.28, x86_64/aarch64) ----
[ "$(uname -s)" = "Linux" ] || fail "this installer is for Linux (found $(uname -s))"

cell_arch() {
    case "$1" in
        x86_64|amd64) printf 'x86_64' ;;
        aarch64|arm64) printf 'aarch64' ;;
        *) return 1 ;;
    esac
}

host_arch="$(cell_arch "$(uname -m)")" \
    || fail "unsupported architecture: expected x86_64 or aarch64, found $(uname -m)"

version_lt() { # a b -> exit 0 when a < b
    [ "$1" = "$2" ] && return 1
    [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n 1)" = "$1" ]
}

glibc_version() {
    local ver=""
    if command -v getconf >/dev/null 2>&1; then
        ver="$(getconf GNU_LIBC_VERSION 2>/dev/null | awk '{print $2}' || true)"
    fi
    if [ -z "$ver" ] && command -v ldd >/dev/null 2>&1; then
        ver="$(ldd --version 2>&1 | head -n 1 | sed -n 's/.* \([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' || true)"
    fi
    printf '%s\n' "$ver"
}

if command -v ldd >/dev/null 2>&1 && ldd --version 2>&1 | head -n 1 | grep -qi musl; then
    fail "musl/Alpine is not supported: the wheels-only install cannot satisfy the dependency closure on musl. Use a glibc-based Linux distribution instead"
fi
glibc_ver="$(glibc_version)"
if [ -z "$glibc_ver" ]; then
    fail "cannot determine the glibc version; glibc ${GLIBC_MIN} or newer is required"
fi
if version_lt "$glibc_ver" "$GLIBC_MIN"; then
    fail "glibc ${GLIBC_MIN} or newer is required (found ${glibc_ver})"
fi

# --- payload + metadata ------------------------------------------------------
PAYLOAD_DIR="${PAYLOAD_ARG:-$SCRIPT_DIR}"
[ -d "$PAYLOAD_DIR" ] || fail "the payload directory is missing: $PAYLOAD_DIR"
PAYLOAD_DIR="$(cd "$PAYLOAD_DIR" && pwd -P)"
META_FILE="$PAYLOAD_DIR/template-meta.json"

meta_value() { # key -> first string value in template-meta.json
    sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$META_FILE" | head -n 1
}

[ -f "$META_FILE" ] || fail "the installer payload metadata is missing (template-meta.json)"
template_root="$(meta_value template_root)"
template_key="$(meta_value template_key)"
version="$(meta_value version)"
cell="$(meta_value cell)"
[ -n "$template_root" ] && [ -n "$template_key" ] && [ -n "$version" ] \
    || fail "the installer payload metadata is incomplete; download the installer again"
expected_arch="${cell#linux-}"
if [ -n "$cell" ]; then
    [ "$host_arch" = "$expected_arch" ] \
        || fail "this installer is for Linux ${expected_arch}; this machine is ${host_arch} — download the matching .run"
fi

for req in "app/$version" "python" "hermes-agent" "hermes/tools" "hermes/installs/$template_key"; do
    [ -d "$PAYLOAD_DIR/$req" ] || fail "the installer payload is incomplete (missing $req); download the installer again"
done

# --- install root ------------------------------------------------------------
install_root="${INSTALL_ROOT_ARG:-${DEMIURGOS_HOME:-$HOME/.demiurgos}}"
case "$install_root" in
    /*) ;;
    *) install_root="$PWD/$install_root" ;;
esac
mkdir -p "$install_root" 2>/dev/null \
    || fail "cannot create the install root $install_root; fix permissions and re-run"
install_root="$(cd "$install_root" && pwd -P)"

WORK_DIR="$install_root/.offline-installer.$$"
mkdir -p "$WORK_DIR" 2>/dev/null || fail "cannot write inside the install root $install_root"

# --- move the prebuilt tree into the install root ----------------------------
milestone "Placing the application files..."
rm -rf "$install_root/app/$version" 2>/dev/null || true
mkdir -p "$install_root/app"
mv "$PAYLOAD_DIR/app/$version" "$install_root/app/$version" \
    || fail "cannot move the application files into $install_root; retry the install"

rm -rf "$install_root/python" 2>/dev/null || true
mv "$PAYLOAD_DIR/python" "$install_root/python" \
    || fail "cannot move the bundled Python into $install_root; retry the install"

rm -rf "$install_root/hermes-agent" 2>/dev/null || true
mv "$PAYLOAD_DIR/hermes-agent" "$install_root/hermes-agent" \
    || fail "cannot move the assistant runtime into $install_root; retry the install"

mkdir -p "$install_root/hermes"
for sub in tools installs; do
    rm -rf "$install_root/hermes/$sub" 2>/dev/null || true
    mv "$PAYLOAD_DIR/hermes/$sub" "$install_root/hermes/$sub" \
        || fail "cannot move the assistant state ($sub) into $install_root; retry the install"
done

if [ ! -f "$install_root/hermes/config.yaml" ]; then
    if [ -f "$PAYLOAD_DIR/hermes/config.yaml" ]; then
        cp "$PAYLOAD_DIR/hermes/config.yaml" "$install_root/hermes/config.yaml" \
            || fail "cannot write the assistant profile; retry the install"
    else
        printf 'model: {}\n' > "$install_root/hermes/config.yaml" \
            || fail "cannot write the assistant profile; retry the install"
    fi
fi
env_file="$install_root/hermes/.env"
if [ ! -f "$env_file" ]; then
    : > "$env_file" || fail "cannot create the assistant profile env; retry the install"
fi
if ! grep -q '^API_SERVER_ENABLED=' "$env_file" 2>/dev/null; then
    if [ -s "$env_file" ] && [ -n "$(tail -c 1 "$env_file" 2>/dev/null)" ]; then
        printf '\n' >> "$env_file" || fail "cannot update the assistant profile env; retry the install"
    fi
    printf 'API_SERVER_ENABLED=true\n' >> "$env_file" \
        || fail "cannot update the assistant profile env; retry the install"
fi
chmod 600 "$env_file" 2>/dev/null || true

# The template was provisioned from the build machine's hermetic file://
# channel, which does not exist on the user's machine; the updater resolves
# the channel from this file, so persist the official public channel.
printf '{\n  "schema_version": 1,\n  "url_base": "%s"\n}\n' "$OFFICIAL_CHANNEL" \
    > "$install_root/channel.json" \
    || fail "cannot write the channel config; retry the install"

# --- current symlink (same layout as the network installer) ------------------
current="$install_root/current"
if [ -L "$current" ]; then
    rm -f "$current" || fail "cannot replace $current; fix permissions and re-run"
elif [ -e "$current" ]; then
    fail "cannot complete the install: $current exists and is not a symlink; remove it and re-run"
fi
ln -sfn "app/$version" "$current" \
    || fail "cannot point $current at app/$version; retry the install"

# --- bundled Python (relocation + launcher regen) ----------------------------
PY_TOOLS=""
for cand in "$install_root/hermes/tools"/python-*/bin/python3; do
    if [ -x "$cand" ]; then
        PY_TOOLS="$cand"
        break
    fi
done
[ -n "$PY_TOOLS" ] || fail "the bundled assistant Python is missing; download the installer again"

agent_abs="$(cd "$install_root/hermes-agent" && pwd -P)"
new_key="$(env -u PYTHONHOME -u PYTHONPATH "$PY_TOOLS" -c \
    'import hashlib, sys; print(hashlib.sha256(sys.argv[1].encode("utf-8")).hexdigest()[:16])' \
    "$agent_abs")" \
    || fail "cannot compute the assistant install key; retry the install"
[ "${#new_key}" -eq 16 ] || fail "cannot compute the assistant install key; retry the install"

old_inst="$install_root/hermes/installs/$template_key"
[ -d "$old_inst" ] || fail "the assistant state (${template_key}) is missing; download the installer again"

# --- collect the files and links that embed the placeholder paths ------------
list_file="$WORK_DIR/relocate-files.txt"
: > "$list_file"
add_entry() { # kind path -- records only existing files/links
    if [ -L "$2" ] || [ -f "$2" ] || [ -e "$2" ]; then
        printf '%s\t%s\n' "$1" "$2" >> "$list_file"
    fi
}
add_tree_entries() { # dir -- regular files and symlinks (bounded trees)
    local dir="$1" f
    [ -d "$dir" ] || return 0
    if [ -d "$dir/.venv/bin" ]; then
        for f in "$dir/.venv/bin"/*; do
            if [ -L "$f" ]; then
                add_entry L "$f"
            else
                add_entry F "$f"
            fi
        done
    fi
    for f in "$dir"/.venv/bin/activate*; do
        add_entry F "$f"
    done
    add_entry F "$dir/.venv/pyvenv.cfg"
}
add_tree_entries "$install_root/app/$version"
add_entry F "$install_root/hermes/config.yaml"
add_entry F "$old_inst/facts.json"
add_entry F "$old_inst/inputs/.project-root"

while IFS= read -r -d '' f; do
    add_entry F "$f"
done < <(find "$old_inst" -type f \( -name 'pyvenv.cfg' -o -name 'facts.json' \
    -o -name '.project-root' -o -name '__editable__*finder.py' \
    -o -name 'direct_url.json' \) -print0 2>/dev/null || true)
while IFS= read -r -d '' l; do
    add_entry L "$l"
done < <(find "$old_inst" -type l -print0 2>/dev/null || true)

total="$(wc -l < "$list_file" | tr -d '[:space:]')"
milestone "Adjusting the installation (${total} paths)..."

env -u PYTHONHOME -u PYTHONPATH "$PY_TOOLS" - \
    "$template_root" "$install_root" "$template_key" "$new_key" "$list_file" <<'PY' \
    || fail "cannot relocate the installation; retry the install"
import os
import sys

old_root, new_root, old_key, new_key, list_path = sys.argv[1:6]
old_root_b = old_root.encode("utf-8")
new_root_b = new_root.encode("utf-8")
old_key_b = old_key.encode("utf-8")
new_key_b = new_key.encode("utf-8")
changed = 0
failed = 0
entries = []
with open(list_path, "r", encoding="utf-8", errors="surrogateescape") as fh:
    for raw in fh:
        line = raw.rstrip("\n")
        if not line:
            continue
        kind, _, path = line.partition("\t")
        entries.append((kind, path))
for kind, path in entries:
    try:
        if kind == "L":
            if not os.path.islink(path):
                continue
            target = os.readlink(path)
            updated = target.replace(old_root, new_root)
            if old_key != new_key and old_key in updated:
                updated = updated.replace(old_key, new_key)
            if updated != target:
                tmp = path + ".relink"
                os.symlink(updated, tmp)
                os.replace(tmp, path)
                changed += 1
            continue
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        with open(path, "rb") as fh:
            data = fh.read()
        if old_root_b not in data and old_key_b not in data:
            continue
        updated = data.replace(old_root_b, new_root_b)
        if old_key_b != new_key_b:
            updated = updated.replace(old_key_b, new_key_b)
        if updated != data:
            with open(path, "wb") as fh:
                fh.write(updated)
            changed += 1
    except OSError as exc:
        failed += 1
        sys.stderr.write("relocate failed for %s: %s\n" % (path, exc))
print("RELOCATED %d (failed %d)" % (changed, failed))
if failed:
    sys.exit(1)
PY

active_inst="$install_root/hermes/installs/$new_key"
if [ "$old_inst" != "$active_inst" ]; then
    rm -rf "$active_inst" 2>/dev/null || true
    mv "$old_inst" "$active_inst" \
        || fail "cannot switch the assistant install key; retry the install"
fi
[ -d "$active_inst" ] || fail "cannot prepare the assistant; retry the install"

# Keep the assistant package-manager inputs in sync with the relocated tree,
# exactly like the Windows offline installer.
if [ -d "$active_inst/environments" ] && [ -f "$install_root/hermes-agent/uv.lock" ]; then
    for envdir in "$active_inst/environments"/*; do
        [ -d "$envdir/workspace" ] || continue
        cp "$install_root/hermes-agent/uv.lock" "$envdir/workspace/uv.lock" 2>/dev/null \
            || warn_or_continue "could not refresh workspace uv.lock in $envdir"
    done
fi
for rel in uv.lock pyproject.toml pm/lock.json; do
    src="$install_root/hermes-agent/$rel"
    dst="$active_inst/inputs/$rel"
    [ -f "$src" ] || continue
    mkdir -p "$(dirname "$dst")" 2>/dev/null || continue
    [ -e "$dst" ] || : > "$dst" 2>/dev/null || continue
    touch -r "$src" "$dst" 2>/dev/null || true
done

# --- re-mint the Hermes launchers for the real install path ------------------
milestone "Preparing the assistant..."
regen_script="$WORK_DIR/regen-launchers.py"
regen_log="$WORK_DIR/regen.log"
cat > "$regen_script" <<'PY'
import os
import sys
from pathlib import Path

root = Path(os.environ["HERMES_AGENT_ROOT"])
sys.path.insert(0, str(root))
from hermes_cli._launchers import ensure_install_launchers

written = ensure_install_launchers(root, root / ".hermes" / "bin")
print("LAUNCHERS", len(written))
PY
regen_rc=0
if env -u PYTHONPATH -u PYTHONHOME \
    "HERMES_HOME=$install_root/hermes" \
    "HERMES_RUNTIME_DIR=$install_root/hermes/tools" \
    "HERMES_AGENT_ROOT=$install_root/hermes-agent" \
    "$PY_TOOLS" "$regen_script" > "$regen_log" 2>&1; then
    regen_rc=0
else
    regen_rc=$?
fi
if [ "$regen_rc" -ne 0 ]; then
    tail -n 30 "$regen_log" >&2 || true
    fail "cannot prepare the assistant; retry the install"
fi

milestone "Files prepared."

# --- finish with the core installer's idempotent path ------------------------
core="$install_root/current/scripts/install-demiurgos.sh"
[ -f "$core" ] || fail "the core installer is missing from the payload; download the installer again"

core_env=(
    env
    "DEMIURGOS_HOME=$install_root"
    "DEMIURGOS_VERSION=$version"
    "DEMIURGOS_URL_BASE=$OFFICIAL_CHANNEL"
    "DEMIURGOS_NO_BROWSER=1"
    "DEMIURGOS_HERMES_SKIP=1"
)
run_core() { # logfile, extra env assignments...
    local logfile="$1"
    shift
    local rc=0
    if [ -n "$DATA_ROOT_ARG" ]; then
        if "$@" bash "$core" --data-root "$DATA_ROOT_ARG" > "$logfile" 2>&1; then
            rc=0
        else
            rc=$?
        fi
    else
        if "$@" bash "$core" > "$logfile" 2>&1; then
            rc=0
        else
            rc=$?
        fi
    fi
    if [ "$rc" -ne 0 ]; then
        tail -n 30 "$logfile" >&2 || true
        fail "cannot complete the installation (core installer exit $rc); retry"
    fi
}

milestone "Preparing the space for your worlds..."
run_core "$WORK_DIR/seed.log" "${core_env[@]}" DEMIURGOS_SEED_ONLY=1
milestone "Space for your worlds is ready."

milestone "Creating shortcuts and configuration..."
run_core "$WORK_DIR/setup.log" "${core_env[@]}"
milestone "Configuration ready."

# --- verify ------------------------------------------------------------------
[ -e "$install_root/current/.venv/bin/python" ] \
    || fail "cannot complete the installation (missing the app Python); retry"
[ -x "$install_root/hermes-agent/.hermes/bin/hermes" ] \
    || fail "cannot complete the installation (missing the assistant launcher); retry"

milestone "Verifying the installation..."
milestone "Done! The installation finished successfully."
step "Ready: Demiurgos is installed in $install_root"
step "Open Demiurgos from the applications menu or the desktop icon."
exit 0
