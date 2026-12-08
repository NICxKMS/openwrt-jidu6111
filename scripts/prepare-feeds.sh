#!/usr/bin/env bash
set -euo pipefail

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
if [[ ${1:-} == --snapshot || ${1:-} == --snapshot-local || ${1:-} == --snapshot-native-base ]]; then
    snapshot_mode=$1
    # Ignore generated files but capture downstream patches, recipe edits and untracked source.
    cd "${2:?Select a prepared OpenWrt tree}"
    shopt -s nullglob
    {
        for tree in . feeds/*/.git; do
            tree=${tree%/.git}
            if [[ $snapshot_mode != --snapshot-local ]] && git -C "$tree" show-ref --verify --quiet refs/stash; then
                echo "Preserve stashed changes in $tree before sealing the workspace." >&2
                exit 1
            fi
            printf '%s\n' "$tree"
            git -C "$tree" rev-parse HEAD
            git -C "$tree" for-each-ref --format="%(refname) %(objectname)" refs/heads refs/tags
            git -C "$tree" diff --cached --no-ext-diff --binary HEAD
            if [[ $snapshot_mode == --snapshot-native-base && $tree == feeds/packages ]]; then
                # The sole allowed unstaged Go change is verified separately by
                # prebuilt_go_recipe against its exact reviewed original pin.
                git -C "$tree" diff --no-ext-diff --binary HEAD -- . ':(exclude)lang/golang/golang1.27/Makefile'
            else
                git -C "$tree" diff --no-ext-diff --binary HEAD
            fi
            (cd "$tree"; git ls-files -z --others --exclude-standard |
                tar --null --no-recursion --mtime=@0 --owner=0 --group=0 -cf - -T -)
        done
        if [[ $snapshot_mode == --snapshot-native-base ]]; then exit 0; fi
        sha256sum feeds.conf
        if [[ -e feeds/jidu || -L feeds/jidu ]]; then
            [[ -d feeds/jidu && ! -L feeds/jidu ]] || exit 1
            [[ -z $(find feeds/jidu ! -type f ! -type d -print -quit) ]] || exit 1
            tar --sort=name --mtime=@0 --owner=0 --group=0 -cf - feeds/jidu
        fi
        unexpected=$(find package/feeds ! -type d ! -type l -print -quit)
        [[ -z $unexpected ]] || { echo "Unexpected local recipe in generated feed link tree: $unexpected" >&2; exit 1; }
        find package/feeds -type l -printf '%P %l\n' | LC_ALL=C sort
    } | sha256sum | cut -d' ' -f1
    exit
fi
# Native feeds can report a successful uninstall despite a failed internal
# metadata/prerequisite check. Verify the actual generated recipe links.
verify_exclusions() {
    local name path
    for name in fwknop luci-app-fwknopd qt5base qt6base; do
        for path in package/feeds/*/"$name"; do
            if [[ -e $path || -L $path ]]; then
                printf 'Conflicting feed recipe remains: %s. Run make feeds with umask 022.\n' "$path" >&2
                return 1
            fi
        done
    done
}
if [[ ${1:-} == --exclude-conflicts ]]; then
    cd "${2:?Select a prepared OpenWrt tree}"
    conflicts=(fwknop luci-app-fwknopd)
    # Older release SDKs may still contain the video feed.
    if [[ -d package/feeds/video ]]; then
        conflicts+=(qt5base qt6base)
    fi
    ./scripts/feeds uninstall "${conflicts[@]}"
    verify_exclusions
    exit
fi
reference=${JIDU6111_OPENWRT_REFERENCE:-}
if [[ -n $reference ]]; then
    reference=$(cd "$project"; realpath -e -- "$reference")
fi
cd "$project/openwrt"
shopt -s nullglob
check_only=${1:-}
[[ -z $check_only || $check_only == --check ]] || exit 2
if [[ -z $check_only && $(umask) != 0022 ]]; then
    echo 'Native feed preparation requires umask 022; no feed changes made.' >&2
    exit 1
fi
if [[ -e feeds.conf || -L feeds.conf ]]; then
    if [[ $check_only == --check && -n ${JIDU6111_NATIVE_FEED:-} ]]; then
        { printf 'src-cpy jidu %s/feed\n' "$JIDU6111_NATIVE_FEED"; cat ../sources/feeds.conf; } |
            cmp -s - feeds.conf || { echo 'Native feed configuration differs from its frozen snapshot.' >&2; exit 1; }
        [[ -d feeds/jidu && ! -L feeds/jidu ]] || exit 1
    else
        cmp -s ../sources/feeds.conf feeds.conf || {
            echo 'openwrt/feeds.conf differs from sources/feeds.conf. Preserve your changes and move it aside before preparing pinned feeds.' >&2
            exit 1
        }
    fi
else
    if [[ $check_only ]]; then
        echo 'Run make feeds to prepare pinned feeds.' >&2
        exit 1
    fi
    cp ../sources/feeds.conf feeds.conf
fi
declare -A pins=() locations=()
missing=()
while read -r kind name location; do
    [[ -z $kind || $kind == \#* ]] && continue
    pin=${location##*^}
    [[ $kind == src-git && $name =~ ^[a-zA-Z0-9_]+$ && $location == https://*\^* &&
        $pin =~ ^[a-f0-9]{40}$ && -z ${pins[$name]:-} ]] || {
        echo "Invalid source pin for $name" >&2; exit 1
    }
    pins[$name]=$pin
    locations[$name]=${location%^*}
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
done < ../sources/feeds.conf
# Acquire exact missing Git pins independently. OpenWrt's update command
# clones the default branch and indexes the unpatched feed before we can
# apply overlays. Only index once, after every checkout and patch is ready.
fetch_feed() (
    set -euo pipefail
    local name=$1 temporary checkout
    checkout="feeds/$name"
    temporary=$(mktemp -d "feeds/.jidu-feed.XXXXXXXX")
    trap 'rm -rf -- "$temporary"' EXIT
    git -C "$temporary" init --quiet
    git -C "$temporary" remote add origin "${locations[$name]}"
    git -C "$temporary" -c core.autocrlf=false fetch --quiet --depth=1 --no-tags origin "${pins[$name]}"
    git -C "$temporary" -c core.autocrlf=false switch --quiet --detach "${pins[$name]}"
    git -C "$temporary" submodule update --init --recursive --depth 1
    [[ $(git -C "$temporary" rev-parse HEAD) == "${pins[$name]}" ]]
    mv -nT -- "$temporary" "$checkout"
    [[ ! -d $temporary ]]
)
if (( ${#missing[@]} )); then
    mkdir -p feeds
    pids=()
    for name in "${missing[@]}"; do
        fetch_feed "$name" &
        pids+=("$!")
    done
    failed=0
    for pid in "${pids[@]}"; do
        wait "$pid" || failed=1
    done
    (( failed == 0 )) || { echo 'Failed to acquire pinned feeds.' >&2; exit 1; }
fi
for name in "${missing[@]}"; do
    if [[ $(git -C "feeds/$name" rev-parse HEAD) != "${pins[$name]}" ]]; then
        echo "Failed to obtain pinned feed $name." >&2
        exit 1
    fi
done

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
if [[ $check_only ]]; then verify_exclusions; exit; fi
./scripts/feeds update -ai
./scripts/feeds install -a
bash "$project/scripts/prepare-feeds.sh" --exclude-conflicts "$PWD"
