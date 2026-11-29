#!/usr/bin/env bash
# Conservative floors, not measured predictions of an individual package build.
set -euo pipefail
tree=${1:?OpenWrt tree required}
operation=${2:-firmware}
case "$operation" in firmware|prepare) ;; *) exit 2 ;; esac
anchor=$tree
while [[ ! -d $anchor ]]; do anchor=$(dirname -- "$anchor"); done
available=$(df -PB1 -- "$anchor" | awk 'NR==2 { print $4 }')
minimum=25
[[ $operation != prepare ]] || minimum=16
shopt -s nullglob
compilers=("$tree"/staging_dir/toolchain-*/bin/aarch64-openwrt-linux-musl-gcc)
kernels=("$tree"/build_dir/target-*/linux-qualcommbe_ipq95xx/linux-*/vmlinux)
if [[ ${#compilers[@]} == 1 && -x ${compilers[0]} ]]; then
    # A target clean leaves the compiler but still needs room for target objects.
    minimum=16
    if [[ ${#kernels[@]} == 1 && -f ${kernels[0]} ]]; then
        if [[ $operation == prepare || -f $tree/bin/targets/qualcommbe/ipq95xx/profiles.json ]]; then
            minimum=2
        fi
    fi
fi
if (( available < minimum * 1024**3 )); then
    printf 'Only %s GiB free; allow at least %s GiB for this build stage. Run make storage-report.\n' "$((available / 1024**3))" "$minimum" >&2
    exit 1
fi
