#!/usr/bin/env bash
# Demiurgos self-extracting Linux installer stub.
#
# The official .run file is this script followed by the payload archive, an
# 8-byte little-endian archive length and the ASCII footer "DMGSFX01" (same
# footer contract as the Windows .exe stub). Installing needs no network, no
# git, no minisign, no system Python and no root: the payload carries the app,
# the pinned Python runtime, the assistant runtime and the prebuilt venv.
#
# usage: Demiurgos-Instalador-<version>-linux-<cell>.run [--data-root PATH]
#   --data-root PATH   where the author's worlds live (optional, persisted)
# Environment:
#   DEMIURGOS_HOME     install root (default: ~/.demiurgos)
set -euo pipefail

MAGIC="DMGSFX01"
DATA_ROOT_ARG=""
START_TS=$SECONDS

milestone() {
    printf '[Demiurgos] [%ss] %s\n' "$((SECONDS - START_TS))" "$1"
}
fail() {
    printf 'ERROR: %s\n' "$1" >&2
    exit 1
}
usage() {
    cat >&2 <<'USAGE'
usage: Demiurgos-Instalador-<version>-linux-<cell>.run [--data-root PATH]

  --data-root PATH   where the author's worlds live (optional, persisted)

Set DEMIURGOS_HOME to choose a different install root (default: ~/.demiurgos).
USAGE
}

while [ "$#" -gt 0 ]; do
    case "$1" in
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

SELF="$0"
case "$SELF" in
    /*) ;;
    *) SELF="$PWD/$SELF" ;;
esac
[ -f "$SELF" ] || fail "cannot locate the installer file itself"

file_size="$(wc -c < "$SELF" | tr -d '[:space:]')"
[ "$file_size" -gt 16 ] || fail "the installer is corrupt (file too small); download it again"
magic="$(tail -c 8 "$SELF" | tr -d '\r\n')"
[ "$magic" = "$MAGIC" ] \
    || fail "the installer is corrupt (missing ${MAGIC} footer); download it again"
payload_len="$(tail -c 16 "$SELF" | head -c 8 | od -An -tu8 | tr -d '[:space:]')"
case "$payload_len" in
    ''|*[!0-9]*) fail "the installer is corrupt (invalid payload length); download it again" ;;
esac
payload_offset=$((file_size - 16 - payload_len))
[ "$payload_offset" -ge 0 ] \
    || fail "the installer is corrupt (payload length out of range); download it again"

install_root="${DEMIURGOS_HOME:-$HOME/.demiurgos}"
case "$install_root" in
    /*) ;;
    *) install_root="$PWD/$install_root" ;;
esac
mkdir -p "$install_root" 2>/dev/null \
    || fail "cannot create the install root $install_root; fix permissions and re-run"
install_root="$(cd "$install_root" && pwd -P)"

STAGE="$install_root/.installer-payload.$$"
cleanup() {
    rm -rf "$STAGE" 2>/dev/null || true
}
trap cleanup EXIT
mkdir -p "$STAGE" 2>/dev/null \
    || fail "cannot write inside the install root $install_root"

milestone "Extracting the installer payload..."
rc=0
set +o pipefail
if tail -c +"$((payload_offset + 1))" "$SELF" | head -c "$payload_len" | tar -xzf - -C "$STAGE"; then
    rc=0
else
    rc=$?
fi
set -o pipefail
if [ "$rc" -ne 0 ] || [ ! -f "$STAGE/install-offline.sh" ]; then
    fail "cannot extract the installer payload; the file may be corrupt — download it again"
fi

milestone "Installing Demiurgos in $install_root..."
installer_args=(--payload "$STAGE" --install-root "$install_root")
if [ -n "$DATA_ROOT_ARG" ]; then
    installer_args+=(--data-root "$DATA_ROOT_ARG")
fi
if bash "$STAGE/install-offline.sh" "${installer_args[@]}"; then
    :
else
    fail "the installation failed; see the messages above"
fi

milestone "Done. Demiurgos is installed in $install_root."
printf 'Open Demiurgos from the applications menu or the desktop icon.\n'
exit 0

# --- end of stub: the payload archive follows this line ---
