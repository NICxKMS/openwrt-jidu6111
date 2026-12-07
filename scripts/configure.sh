#!/usr/bin/env bash
set -euo pipefail

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
bash "$project/scripts/prepare-feeds.sh" --check
cd "$project/openwrt"

seed_source="$project/config/jidu6111.diffconfig"
resolve_output=
if [[ ${1:-} == --resolve ]]; then
    [[ $# == 3 && $2 == /* && $3 == /* && -f $2 && ! -e $3 && ! -L $3 ]] || {
        echo 'Usage: configure.sh --resolve ABSOLUTE_DIFFCONFIG NEW_ABSOLUTE_OUTPUT' >&2
        exit 2
    }
    seed_source=$2
    resolve_output=$3
elif (( $# )); then
    echo 'Unexpected configure arguments' >&2
    exit 2
fi

optional=${JIDU6111_OPTIONAL_PACKAGES:-1}
case "$optional" in
    0|1) ;;
    *) echo 'OPTIONAL_PACKAGES must be 0 or 1.' >&2; exit 1 ;;
esac
if [[ -n $resolve_output && $optional == 0 ]]; then
    echo 'Canonical configuration resolution requires OPTIONAL_PACKAGES=1.' >&2
    exit 1
fi

radio=${JIDU6111_RADIO:-both}
case "$radio" in
    both) excluded= ;;
    dual-band) excluded=CONFIG_TARGET_DEVICE_qualcommbe_ipq95xx_DEVICE_jiorouter_ax6000-jidu6111-wcss-off ;;
    wcss-off) excluded=CONFIG_TARGET_DEVICE_qualcommbe_ipq95xx_DEVICE_jiorouter_ax6000-jidu6111 ;;
    *) printf 'Unknown radio variant %s\n' "$radio" >&2; exit 2 ;;
esac
# Monitor APKs are released by their own repository, not this firmware.
# Refuse stale local recipe links rather than silently including an older agent.
for package in nicx-telemetry luci-app-nicx-telemetry; do
    for recipe in "package/$package" "package/feeds/nicx_monitor/$package"; do
        if [[ -e "$recipe" || -L "$recipe" ]]; then
            printf 'Remove or move aside the retired monitor recipe %s before configuring.\n' "$recipe" >&2
            exit 1
        fi
    done
done

make scripts/config/conf prepare-tmpinfo

seed=$(mktemp tmp/.config-seed.XXXXXX)
resolved=$(mktemp tmp/.config.XXXXXX)
trap 'rm -f "$seed" "$resolved" "$resolved.old"' EXIT

# Drop explicit feed-only selections, not the native dependency resolver.
awk -F= -v excluded="$excluded" -v root="$PWD" -v optional="$optional" '
    optional == 0 && /^CONFIG_PACKAGE_[^=]+=m$/ { next }
    $1 != excluded || excluded == "" { gsub(/@OPENWRT_DIR@/, root); print }
' "$seed_source" > "$seed"
case ${JIDU6111_CCACHE:-0} in
    1)
        cache=$(realpath -m -- "${JIDU6111_CCACHE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/jidu6111/ccache}")
        build_root=$(realpath -m -- "${JIDU6111_BUILD_ROOT:-${XDG_STATE_HOME:-$HOME/.local/state}/jidu6111/builds}")
        # Avoid embedding unsafe Kconfig strings and caches destroyed by cleanup.
        [[ $cache =~ ^/[A-Za-z0-9_./+-]+$ && $cache != / ]] || {
            echo 'Use a simple absolute compiler-cache path.' >&2; exit 1;
        }
        case "$cache/" in
            "$project/"*|"$build_root/"*)
                echo 'Compiler cache must stay outside the checkout and release build root.' >&2
                exit 1 ;;
        esac
        downloads=$(realpath -m -- "${JIDU6111_DOWNLOAD_CACHE:-${XDG_STATE_HOME:-$HOME/.local/state}/jidu6111/builds/downloads}")
        for other in "$project" "$build_root" "$downloads"; do
            case "$other/" in
                "$cache/"*) echo 'Compiler cache cannot contain the checkout, build root or downloads.' >&2; exit 1 ;;
            esac
            case "$cache/" in
                "$other/"*) echo 'Compiler cache must be separate from the checkout, build root and downloads.' >&2; exit 1 ;;
            esac
        done
        if [[ -z $resolve_output ]]; then
            (umask 077; mkdir -p -- "$cache")
            [[ -d $cache && -O $cache && ! -L $cache ]] || { echo 'Compiler cache must be owned by your account.' >&2; exit 1; }
            mode=$(stat -c %a -- "$cache")
            (( (8#$mode & 8#022) == 0 )) || { echo 'Compiler cache must not be writable by other accounts.' >&2; exit 1; }
        fi
        sed -i -e 's/^# CONFIG_CCACHE is not set$/CONFIG_CCACHE=y/' -e '/^CONFIG_CCACHE_DIR=/d' "$seed"
        printf 'CONFIG_CCACHE_DIR="%s"\n' "$cache" >> "$seed"
        ;;
    0) ;;
    *) echo 'CCACHE must be 0 or 1.' >&2; exit 1 ;;
esac

./scripts/config/conf --defconfig="$seed" -w "$resolved" Config.in
# Compare whole lines in a single pass; preserve the exact seed contract and
# the first missing-setting diagnostic without spawning grep for every option.
awk -v optional="$optional" 'FILENAME == ARGV[1] { selected[$0] = 1; next }
    # The external libatomic file spec is invisible when no selected package
    # needs libatomic. Keep validating it whenever libatomic is selected.
    optional == 0 && /^CONFIG_LIBATOMIC_FILE_SPEC=/ &&
        !("CONFIG_PACKAGE_libatomic=y" in selected) &&
        !("CONFIG_PACKAGE_libatomic=m" in selected) { next }
    /^(CONFIG_.+=.+|# CONFIG_.+ is not set)$/ && !($0 in selected) {
        printf "Could not select %s. Check the source revision and feed dependencies.\n", $0 > "/dev/stderr"
        exit 1
    }' "$resolved" "$seed"

if [[ -n $resolve_output ]]; then
    mv -nT -- "$resolved" "$resolve_output"
    [[ ! -e $resolved ]] || { echo 'Resolved configuration output appeared.' >&2; exit 1; }
    exit 0
fi

if cmp -s -- .config "$resolved"; then
    rm -f -- .git/jidu6111-config-required
    exit 0
fi
if [[ -f .config ]]; then
    # Resolve before touching the existing configuration. Keep native target
    # objects for additive userspace selections only, as in release builds.
    shopt -s nullglob
    # prepare-tmpinfo creates toolchain info.mk even before compiling.
    # Only actual compiler executables or target/build outputs count.
    generated=(build_dir/target-* build_dir/toolchain-* staging_dir/toolchain-*/bin/*-gcc bin/targets/*/* bin/packages/*)
    if (( ${#generated[@]} )); then
        mode=$(python3 -B - "$project/scripts" .config "$resolved" tmp/.packageinfo <<'PYCONFIG'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from release_storage import config_transition, package_config_metadata
packages, kernel = package_config_metadata(Path(sys.argv[4]).read_text())
try:
    print(config_transition(Path(sys.argv[2]).read_text(), Path(sys.argv[3]).read_text(), packages, kernel))
except ValueError:
    print("full")
PYCONFIG
)
        if [[ $mode == full ]]; then
            echo 'Non-package configuration changed. Export needed outputs, run make clean-local FULL=1, then retry configure.' >&2
            exit 1
        elif [[ $mode == clean ]]; then
            echo 'Package selection changed; cleaning obsolete target outputs (host tools and toolchain retained).'
            make clean
        fi
    fi
    cp -p -- .config "$seed"
    mv -fT -- "$seed" .config.old
fi
mv -fT -- "$resolved" .config
rm -f -- .git/jidu6111-config-required
