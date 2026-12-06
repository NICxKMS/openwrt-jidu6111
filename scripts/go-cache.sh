#!/usr/bin/env bash
# Use the native Go action cache across workspaces with matching source/config.
set -euo pipefail
project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
tree=$(realpath -e -- "${1:?OpenWrt directory required}")
downloads=$(realpath -e -- "${2:?Download cache required}")
[[ $downloads =~ ^/[A-Za-z0-9_./+-]+$ && -O $downloads ]] || exit 1
# The release launcher already verified its prepared source seal. Local
# checkouts compute the same seal, including any actual downstream edits.
prepared=${3:-}
if [[ -z $prepared ]]; then
    prepared=$(bash "$project/scripts/prepare-feeds.sh" --snapshot-local "$tree")
fi
[[ $prepared =~ ^[a-f0-9]{64}$ ]] || {
    echo 'Cannot identify the native Go cache source inputs.' >&2
    exit 1
}
identity=$(
    {
        printf '%s\n' "$prepared" "$(uname -sm)" "$(getconf GNU_LIBC_VERSION)"
        sha256sum < /etc/os-release
        for tool in gcc ld make; do "$tool" --version; done
        # Normalize only the workspace prefix; preserve every other option.
        python3 - "$tree" <<'PY'
from pathlib import Path
import sys
tree = Path(sys.argv[1])
sys.stdout.write((tree / ".config").read_text().replace(str(tree), "${OPENWRT_DIR}"))
PY
    } | sha256sum | cut -d' ' -f1
)
cache="$downloads/go-build/firmware-$identity"
(umask 077; mkdir -p -- "$cache")
printf '%s\n' "$cache"
