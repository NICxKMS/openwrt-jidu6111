#!/usr/bin/env bash
set -euo pipefail

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$project/openwrt"
shopt -s nullglob
if [[ -e feeds.conf || -L feeds.conf ]]; then
    cmp -s ../sources/feeds.conf feeds.conf || {
        echo 'openwrt/feeds.conf differs from sources/feeds.conf. Preserve your changes and move it aside before preparing pinned feeds.' >&2
        exit 1
    }
else
    cp ../sources/feeds.conf feeds.conf
fi
missing=()
while read -r kind name location; do
    [[ -z $kind || $kind == \#* ]] && continue
    pin=${location##*^}
    [[ $kind == src-git && $name =~ ^[a-zA-Z0-9_]+$ && $pin =~ ^[a-f0-9]{40}$ ]] || {
        echo "Invalid source pin for $name" >&2; exit 1
    }
    checkout="feeds/$name"
    if [[ ! -e $checkout && ! -L $checkout ]]; then
        missing+=("$name")
    elif [[ ! -d $checkout/.git || -L $checkout || $(git -C "$checkout" rev-parse HEAD) != "$pin" ]]; then
        echo "Feed $name differs from its pin. Preserve local edits and move $checkout aside." >&2
        exit 1
    fi
done < feeds.conf
if (( ${#missing[@]} )); then ./scripts/feeds update "${missing[@]}"; fi

while read -r kind name location; do
    [[ -z $kind || $kind == \#* ]] && continue
    [[ $(git -C "feeds/$name" rev-parse HEAD) == "${location##*^}" ]] || {
        echo "Failed to obtain pinned feed $name" >&2; exit 1
    }
done < feeds.conf

if [[ -n $(git -C feeds/nicx_monitor status --porcelain --untracked-files=all) ]]; then
    echo 'Preserve local monitoring recipe edits and use a clean pinned feed.' >&2
    exit 1
fi

for patch in "$project"/sources/feeds/*.patch; do
    feed=$(basename -- "$patch" .patch)
    checkout="$project/openwrt/feeds/$feed"

    if [[ ! -d "$checkout" ]]; then
        printf 'Feed %s is missing. Run make feeds first.\n' "$feed" >&2
        exit 1
    fi
    pin=$(awk -v feed="$feed" '$2 == feed { sub(/^.*\^/, "", $3); print $3 }' "$project/sources/feeds.conf")
    if [[ ! $pin =~ ^[0-9a-f]{40}$ || $(git -C "$checkout" rev-parse HEAD) != "$pin" ]]; then
        printf 'Feed %s differs from its source pin. Preserve local changes and rerun make feeds.\n' "$feed" >&2
        exit 1
    fi

    if git -C "$checkout" apply --check "$patch" 2>/dev/null; then
        git -C "$checkout" apply --whitespace=nowarn "$patch"
        printf 'Applied local patches to feed %s.\n' "$feed"
    elif git -C "$checkout" apply --reverse --check "$patch" 2>/dev/null; then
        if git -C "$checkout" diff --quiet HEAD; then
            printf 'Feed %s already contains this patch at its pin. Review %s for retirement.\n' "$feed" "$patch" >&2
        fi
    else
        printf 'Local patch conflicts with feed %s. Review %s before building.\n' "$feed" "$patch" >&2
        exit 1
    fi

done
./scripts/feeds update -ai
./scripts/feeds install -a
./scripts/feeds uninstall qt5base qt6base fwknop luci-app-fwknopd
