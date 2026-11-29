#!/usr/bin/env bash
# Avoid starting a build on a nearly full Linux filesystem.
set -euo pipefail
tree=${1:?OpenWrt tree required}
available=$(df -PB1 -- "$tree" | awk 'NR==2 {print $4}')
minimum=$((2 * 1024**3))
if [[ ! -d $tree/build_dir ]]; then
    minimum=$((25 * 1024**3))
fi
if (( available < minimum )); then
    printf 'Only %s GiB free; allow at least %s GiB for this build. Run make storage-report.\n' "$((available / 1024**3))" "$((minimum / 1024**3))" >&2
    exit 1
fi
