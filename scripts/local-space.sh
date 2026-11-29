#!/usr/bin/env bash
# Estimates are advisory. Only the live reserve is a hard floor.
set -euo pipefail
tree=${1:?OpenWrt tree required}
operation=${2:-firmware}
case "$operation" in firmware|prepare) ;; *) exit 2 ;; esac
anchor=$tree
while [[ ! -d $anchor ]]; do anchor=$(dirname -- "$anchor"); done
available=$(df -PB1 -- "$anchor" | awk 'NR==2 { print $4 }')
estimate=25
[[ $operation != prepare ]] || estimate=16
shopt -s nullglob
if grep -Fqx CONFIG_EXTERNAL_TOOLCHAIN=y "$tree/.config" 2>/dev/null; then
    estimate=10
    [[ $operation != prepare ]] || estimate=6
    compilers=("$tree"/staging_dir/jidu6111-external-toolchain/bin/aarch64-openwrt-linux-musl-gcc)
else
    compilers=("$tree"/staging_dir/toolchain-*/bin/aarch64-openwrt-linux-musl-gcc)
fi
kernels=("$tree"/build_dir/target-*/linux-qualcommbe_ipq95xx/linux-*/vmlinux)
if [[ ${#compilers[@]} == 1 && -x ${compilers[0]} ]]; then
    (( estimate <= 16 )) || estimate=16
    if [[ ${#kernels[@]} == 1 && -f ${kernels[0]} ]] &&
       [[ $operation == prepare || -f $tree/bin/targets/qualcommbe/ipq95xx/profiles.json ]]; then
        estimate=2
    fi
fi
if (( available < estimate * 1024**3 )); then
    printf 'Space advisory: %s GiB free; previous planning estimate %s GiB. Live reserve protection remains active.\n' "$((available / 1024**3))" "$estimate" >&2
fi
exec python3 -B "$(dirname -- "${BASH_SOURCE[0]}")/build-space.py" --path "$anchor" --check
