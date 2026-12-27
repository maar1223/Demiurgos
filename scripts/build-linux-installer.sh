#!/usr/bin/env bash
# Build the official Linux installer .run from a core install at a placeholder
# root.
#
# Inputs:
#   --install-root DIR  install root provisioned by the real core installer at
#                       a neutral placeholder path (the release pipeline uses
#                       $RUNNER_TEMP/demiurgos-template).
#   --version VER       the app version installed there (app/<version> exists).
#   --output PATH       where the Demiurgos-Instalador-<version>-linux-<cell>.run lands.
#   --cell CELL         linux-x86_64 or linux-aarch64 (default: from uname -m).
#   --sources DIR       installer sources (default: <repo>/linux-installer).
#   --work-dir DIR      scratch dir for staging (default: $RUNNER_TEMP or /tmp).
#
# Output format (same footer contract as the Windows .exe): the shell stub from
# linux-installer/installer-stub.sh + payload.tar.gz + 8-byte little-endian
# archive length + ASCII "DMGSFX01". The payload carries the prebuilt tree
# plus install-offline.sh and template-meta.json with the placeholder root,
# the Hermes install key, the version and the cell.
set -euo pipefail

INSTALL_ROOT_ARG=""
VERSION_ARG=""
OUTPUT_ARG=""
CELL_ARG=""
SOURCES_ARG=""
WORK_DIR_ARG=""

usage() {
    cat >&2 <<'USAGE'
usage: build-linux-installer.sh --install-root DIR --version VER --output PATH
                                [--cell linux-x86_64|linux-aarch64]
                                [--sources DIR] [--work-dir DIR]
USAGE
}
fail() {
    printf 'build-linux-installer: error: %s\n' "$1" >&2
    exit 1
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --install-root) [ "$#" -ge 2 ] || { usage; exit 1; }; INSTALL_ROOT_ARG="$2"; shift 2 ;;
        --version) [ "$#" -ge 2 ] || { usage; exit 1; }; VERSION_ARG="$2"; shift 2 ;;
        --output) [ "$#" -ge 2 ] || { usage; exit 1; }; OUTPUT_ARG="$2"; shift 2 ;;
        --cell) [ "$#" -ge 2 ] || { usage; exit 1; }; CELL_ARG="$2"; shift 2 ;;
        --sources) [ "$#" -ge 2 ] || { usage; exit 1; }; SOURCES_ARG="$2"; shift 2 ;;
        --work-dir) [ "$#" -ge 2 ] || { usage; exit 1; }; WORK_DIR_ARG="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage; fail "unknown argument: $1" ;;
    esac
done

[ -n "$INSTALL_ROOT_ARG" ] || { usage; fail "--install-root is required"; }
[ -n "$VERSION_ARG" ] || { usage; fail "--version is required"; }
[ -n "$OUTPUT_ARG" ] || { usage; fail "--output is required"; }

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
sources="${SOURCES_ARG:-$repo_root/linux-installer}"
work_dir="${WORK_DIR_ARG:-${RUNNER_TEMP:-${TMPDIR:-/tmp}}}"

case "$(uname -m)" in
    x86_64|amd64) host_cell="linux-x86_64" ;;
    aarch64|arm64) host_cell="linux-aarch64" ;;
    *) fail "unsupported builder architecture: $(uname -m)" ;;
esac
cell="${CELL_ARG:-$host_cell}"
case "$cell" in
    linux-x86_64|linux-aarch64) ;;
    *) fail "unknown cell: $cell (expected linux-x86_64 or linux-aarch64)" ;;
esac
[ "$cell" = "$host_cell" ] \
    || fail "cannot build $cell on $host_cell: the payload must be staged on the matching architecture"

[ -d "$INSTALL_ROOT_ARG" ] || fail "install root does not exist: $INSTALL_ROOT_ARG"
resolved_root="$(cd "$INSTALL_ROOT_ARG" && pwd -P)"
resolved_root="${resolved_root%/}"

app_src="$resolved_root/app/$VERSION_ARG"
for required in "$app_src" "$resolved_root/python" "$resolved_root/hermes-agent" "$resolved_root/hermes/tools"; do
    [ -d "$required" ] \
        || fail "the template root does not contain $required; run the core installer at the placeholder root first"
done

# Hermes install key: sha256(UTF-8(agent root path)) first 16 hex chars, the
# exact formula install-offline.sh recomputes for the real root.
agent_abs="$(cd "$resolved_root/hermes-agent" && pwd -P)"
if command -v sha256sum >/dev/null 2>&1; then
    template_key="$(printf '%s' "$agent_abs" | sha256sum | cut -c1-16)"
else
    template_key="$(printf '%s' "$agent_abs" | shasum -a 256 | cut -c1-16)"
fi
[ -d "$resolved_root/hermes/installs/$template_key" ] \
    || fail "hermes install key $template_key not found under hermes/installs"

stub="$sources/installer-stub.sh"
offline="$sources/install-offline.sh"
for f in "$stub" "$offline"; do
    [ -f "$f" ] || fail "installer source missing: $f"
done

stage_root="$work_dir/demiurgos-run-stage"
rm -rf "$stage_root"
payload="$stage_root/payload"
mkdir -p "$payload"

copy_tree() { # src dst
    local src="$1" dst="$2"
    [ -d "$src" ] || fail "missing input directory: $src"
    mkdir -p "$dst"
    (cd "$src" && tar --exclude='__pycache__' --exclude='.pytest_cache' --exclude='*.pyc' -cf - .) \
        | tar -xf - -C "$dst"
}

printf 'build-linux-installer: staging payload from %s (version %s, key %s, cell %s)\n' \
    "$resolved_root" "$VERSION_ARG" "$template_key" "$cell"
copy_tree "$app_src" "$payload/app/$VERSION_ARG"
copy_tree "$resolved_root/python" "$payload/python"
copy_tree "$resolved_root/hermes-agent" "$payload/hermes-agent"
copy_tree "$resolved_root/hermes/tools" "$payload/hermes/tools"
copy_tree "$resolved_root/hermes/installs/$template_key" "$payload/hermes/installs/$template_key"

if [ -f "$resolved_root/hermes/config.yaml" ]; then
    mkdir -p "$payload/hermes"
    cp "$resolved_root/hermes/config.yaml" "$payload/hermes/config.yaml"
fi
if [ -f "$resolved_root/channel.json" ]; then
    cp "$resolved_root/channel.json" "$payload/channel.json"
fi
cp "$offline" "$payload/install-offline.sh"
chmod +x "$payload/install-offline.sh"

# The .hermes/bin launchers embed the placeholder agent root and the store
# Python; install-offline.sh re-mints them for the real install root. Dropping
# the template copies guarantees a fresh mint even if the placeholder survives.
rm -rf "$payload/hermes-agent/.hermes/bin"

# Generated console-script wrappers embed the placeholder interpreter in their
# shebang and break after relocation; the app is launched through the venv
# python directly (same rule as the Windows .exe builder).
venv_bin="$payload/app/$VERSION_ARG/.venv/bin"
if [ -d "$venv_bin" ]; then
    removed=0
    for f in "$venv_bin"/*; do
        [ -e "$f" ] || [ -L "$f" ] || continue
        base="${f##*/}"
        case "$base" in
            python|python3|python3.*|activate*) ;;
            *) rm -f "$f" && removed=$((removed + 1)) ;;
        esac
    done
    printf 'build-linux-installer: removed %s console wrappers from .venv/bin\n' "$removed"
fi

file_count="$(find "$payload" -type f | wc -l | tr -d '[:space:]')"
payload_kb="$(du -sk "$payload" | awk '{print $1}')"
printf 'build-linux-installer: payload %s MB / %s files\n' \
    "$(awk -v kb="$payload_kb" 'BEGIN { printf "%.1f", kb / 1024 }')" "$file_count"

command -v python3 >/dev/null 2>&1 \
    || fail "python3 is required to write template-meta.json and the payload footer"
python3 - "$payload/template-meta.json" "$resolved_root" "$template_key" "$VERSION_ARG" "$cell" <<'PY'
import json
import sys

path, root, key, version, cell = sys.argv[1:6]
with open(path, "w", encoding="utf-8") as fh:
    json.dump(
        {
            "template_root": root,
            "template_key": key,
            "version": version,
            "cell": cell,
        },
        fh,
        indent=2,
        sort_keys=True,
    )
    fh.write("\n")
PY

archive="$stage_root/payload.tar.gz"
tar -czf "$archive" -C "$payload" .

out_dir="$(dirname "$OUTPUT_ARG")"
[ -n "$out_dir" ] && mkdir -p "$out_dir"
rm -f "$OUTPUT_ARG"
cat "$stub" "$archive" > "$OUTPUT_ARG"

# 8-byte little-endian length + ASCII magic footer (read back by the stub).
python3 - "$OUTPUT_ARG" "$archive" <<'PY'
import os
import struct
import sys

output, archive = sys.argv[1], sys.argv[2]
length = os.path.getsize(archive)
with open(output, "ab") as fh:
    fh.write(struct.pack("<Q", length))
    fh.write(b"DMGSFX01")
PY
chmod +x "$OUTPUT_ARG"

size="$(wc -c < "$OUTPUT_ARG" | tr -d '[:space:]')"
if command -v sha256sum >/dev/null 2>&1; then
    sha="$(sha256sum "$OUTPUT_ARG" | awk '{print $1}')"
else
    sha="$(shasum -a 256 "$OUTPUT_ARG" | awk '{print $1}')"
fi
printf 'build-linux-installer: OUTPUT=%s BYTES=%s SHA256=%s\n' "$OUTPUT_ARG" "$size" "$sha"
