#!/usr/bin/env bash
set -euo pipefail

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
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

radio=${JIDU6111_RADIO:-both}
case "$radio" in
    both) excluded= ;;
    dual-band) excluded=CONFIG_TARGET_DEVICE_qualcommbe_ipq95xx_DEVICE_jiorouter_ax6000-jidu6111-wcss-off ;;
    wcss-off) excluded=CONFIG_TARGET_DEVICE_qualcommbe_ipq95xx_DEVICE_jiorouter_ax6000-jidu6111 ;;
    *) printf 'Unknown radio variant %s\n' "$radio" >&2; exit 2 ;;
esac
for package in nicx-telemetry luci-app-nicx-telemetry; do
    source="feeds/nicx_monitor/openwrt/$package"
    destination="package/feeds/nicx_monitor/$package"
    if [[ -e "package/$package" || -L "package/$package" || ! "$source" -ef "$destination" ]]; then
        printf 'Expected %s from the pinned Nicx Monitor feed. Run make feeds in a clean OpenWrt checkout.\n' "$package" >&2
        exit 1
    fi
done

make scripts/config/conf prepare-tmpinfo

seed=$(mktemp tmp/.config-seed.XXXXXX)
resolved=$(mktemp tmp/.config.XXXXXX)
trap 'rm -f "$seed" "$resolved" "$resolved.old"' EXIT

awk -F= -v excluded="$excluded" '$1 != excluded || excluded == ""' "$seed_source" > "$seed"
if [[ ${JIDU6111_CCACHE:-0} == 1 ]]; then
    sed -i 's/^# CONFIG_CCACHE is not set$/CONFIG_CCACHE=y/' "$seed"
fi

./scripts/config/conf --defconfig="$seed" -w "$resolved" Config.in
while IFS= read -r setting; do
    if ! grep -Fqx "$setting" "$resolved"; then
        printf 'Could not select %s. Check the source revision and feed dependencies.\n' "$setting" >&2
        exit 1
    fi
done < <(grep -E '^(CONFIG_.+=.+|# CONFIG_.+ is not set)$' "$seed")

if [[ -n $resolve_output ]]; then
    mv -nT -- "$resolved" "$resolve_output"
    [[ ! -e $resolved ]] || { echo 'Resolved configuration output appeared.' >&2; exit 1; }
    exit 0
fi

if cmp -s -- .config "$resolved"; then
    exit 0
fi
if [[ -f .config ]]; then
    cp -p -- .config "$seed"
    mv -fT -- "$seed" .config.old
fi
mv -fT -- "$resolved" .config
