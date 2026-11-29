#!/usr/bin/env bash
set -euo pipefail

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
if [[ ${1:-} == --snapshot ]]; then
    # Ignore generated files but capture downstream patches, recipe edits and untracked source.
    cd "${2:?Select a prepared OpenWrt tree}"
    shopt -s nullglob
    {
        for tree in . feeds/*/.git; do
            tree=${tree%/.git}
            if git -C "$tree" show-ref --verify --quiet refs/stash; then
                echo "Preserve stashed changes in $tree before sealing the workspace." >&2
                exit 1
            fi
            printf '%s\n' "$tree"
            git -C "$tree" rev-parse HEAD
            git -C "$tree" for-each-ref --format="%(refname) %(objectname)" refs/heads refs/tags
            git -C "$tree" diff --cached --no-ext-diff --binary HEAD
            git -C "$tree" diff --no-ext-diff --binary HEAD
            (cd "$tree"; git ls-files -z --others --exclude-standard |
                tar --null --no-recursion --mtime=@0 --owner=0 --group=0 -cf - -T -)
        done
        sha256sum feeds.conf
        unexpected=$(find package/feeds ! -type d ! -type l -print -quit)
        [[ -z $unexpected ]] || { echo "Unexpected local recipe in generated feed link tree: $unexpected" >&2; exit 1; }
        find package/feeds -type l -printf '%P %l\n' | LC_ALL=C sort
    } | sha256sum | cut -d' ' -f1
    exit
fi
if [[ ${1:-} == --exclude-conflicts ]]; then
    cd "${2:?Select a prepared OpenWrt tree}"
    conflicts=(fwknop luci-app-fwknopd)
    # Older release SDKs may still contain the video feed.
    if [[ -d package/feeds/video ]]; then
        conflicts+=(qt5base qt6base)
    fi
    exec ./scripts/feeds uninstall "${conflicts[@]}"
fi
reference=${JIDU6111_OPENWRT_REFERENCE:-}
if [[ -n $reference ]]; then
    reference=$(cd "$project"; realpath -e -- "$reference")
fi
cd "$project/openwrt"
shopt -s nullglob
check_only=${1:-}
[[ -z $check_only || $check_only == --check ]] || exit 2
if [[ -e feeds.conf || -L feeds.conf ]]; then
    cmp -s ../sources/feeds.conf feeds.conf || {
        echo 'openwrt/feeds.conf differs from sources/feeds.conf. Preserve your changes and move it aside before preparing pinned feeds.' >&2
        exit 1
    }
else
    if [[ $check_only ]]; then
        echo 'Run make feeds to prepare pinned feeds.' >&2
        exit 1
    fi
    cp ../sources/feeds.conf feeds.conf
fi
declare -A pins=()
missing=()
while read -r kind name location; do
    [[ -z $kind || $kind == \#* ]] && continue
    pin=${location##*^}
    [[ $kind == src-git && $name =~ ^[a-zA-Z0-9_]+$ && $location == https://*\^* &&
        $pin =~ ^[a-f0-9]{40}$ && -z ${pins[$name]:-} ]] || {
        echo "Invalid source pin for $name" >&2; exit 1
    }
    pins[$name]=$pin
    checkout="feeds/$name"
    if [[ ! -e $checkout && ! -L $checkout ]]; then
        if [[ $check_only ]]; then
            echo "Feed $name is missing. Run make feeds." >&2
            exit 1
        fi
        if [[ -n $reference && -d $reference/feeds/$name/.git ]] &&
           git -C "$reference/feeds/$name" cat-file -e "$pin^{commit}" 2>/dev/null; then
            mkdir -p feeds
            temporary=$(mktemp -d "feeds/.jidu-feed.XXXXXXXX")
            clone_options=(--no-checkout --no-tags --dissociate)
            if [[ $(stat -c %d -- "$reference/feeds/$name/.git/objects") != "$(stat -c %d -- "$temporary")" ]]; then
                clone_options+=(--no-hardlinks)
            fi
            if git clone --quiet "${clone_options[@]}" "$reference/feeds/$name" "$temporary" &&
               git -C "$temporary" switch --quiet --detach "$pin" &&
               git -C "$temporary" remote set-url origin "${location%^*}" &&
               mv -nT -- "$temporary" "$checkout" && [[ ! -d $temporary ]]; then
                printf 'Reused pinned local feed %s.\n' "$name"
            else
                # Temporary clone is ours, and never replaces an existing feed.
                rm -rf -- "$temporary"
                [[ ! -e $checkout && ! -L $checkout ]] || exit 1
                missing+=("$name")
            fi
        else
            missing+=("$name")
        fi
    elif [[ ! -d $checkout/.git || -L $checkout || $(git -C "$checkout" rev-parse HEAD) != "$pin" ]]; then
        echo "Feed $name differs from its pin. Preserve local edits and move $checkout aside." >&2
        exit 1
    fi
done < feeds.conf
if (( ${#missing[@]} )); then
    ./scripts/feeds update "${missing[@]}"
fi
for name in "${missing[@]}"; do
    if [[ $(git -C "feeds/$name" rev-parse HEAD) != "${pins[$name]}" ]]; then
        echo "Failed to obtain pinned feed $name." >&2
        exit 1
    fi
done

monitor_status=$(git -C feeds/nicx_monitor status --porcelain --untracked-files=all)
if [[ -n $monitor_status ]]; then
    echo 'Preserve local monitoring recipe edits and use a clean pinned feed.' >&2
    exit 1
fi

for patch in "$project"/sources/feeds/*.patch; do
    feed=$(basename -- "$patch" .patch)
    checkout="$project/openwrt/feeds/$feed"
    if [[ -z ${pins[$feed]:-} ]]; then
        printf 'No pinned feed for %s.\n' "$patch" >&2
        exit 1
    fi

    if [[ $check_only ]]; then
        if ! git -C "$checkout" apply --reverse --check "$patch" 2>/dev/null; then
            printf 'Feed %s is missing its expected patch. Run make feeds.\n' "$feed" >&2
            exit 1
        fi
        continue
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
if [[ $check_only ]]; then exit 0; fi
./scripts/feeds update -ai
./scripts/feeds install -a
bash "$project/scripts/prepare-feeds.sh" --exclude-conflicts "$PWD"
