#!/usr/bin/env bash
set -euo pipefail

project=$(cd -- "${JIDU6111_OPENWRT_PROJECT:-$(dirname -- "${BASH_SOURCE[0]}")/..}" && pwd)
destination="$project/openwrt"
sources="$project/sources"

expected_commit=$(git hash-object -t commit --stdin <"$sources/openwrt.commit")
input_digest=$(
    cd "$sources"
    tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner --mode='u+rwX,go+rX,go-w' \
        -cf - openwrt.commit openwrt.patch openwrt | sha256sum | cut -d' ' -f1
)
# Seal only actual source files, not generated OpenWrt state or feed checkouts.
source_seal() {
    (
        cd "$1"
        git diff --cached --no-ext-diff --binary HEAD || exit 1
        git diff --no-ext-diff --binary HEAD || exit 1
        git ls-files -z --others --exclude-standard |
            tar --null --no-recursion --mtime=@0 --owner=0 --group=0 -cf - -T -
    ) | sha256sum | cut -d' ' -f1
}

record_source() {
    local tree=$1 status
    if git -C "$project" rev-parse --verify HEAD >/dev/null 2>&1; then
        status=$(git -C "$project" status --porcelain --untracked-files=all -- sources/openwrt.commit sources/openwrt.patch sources/openwrt) || return 1
        [[ -z $status ]] || return 0
        git -C "$project" rev-parse HEAD > "$tree/.git/jidu6111-source-commit" || return 1
        source_seal "$tree" > "$tree/.git/jidu6111-source-seal" || return 1
    fi
}

refresh_overlay() {
    local tree=$1 new=$2 check_only=${3:-0} old relative patch status seal
    [[ -f $tree/.git/jidu6111-source-commit && -f $tree/.git/jidu6111-source-seal &&
       ! -e $tree/.git/jidu6111-refreshing ]] || return 1
    old=$(<"$tree/.git/jidu6111-source-commit")
    [[ $old =~ ^[0-9a-f]{40}$ && $new =~ ^[0-9a-f]{40}$ && $new != "$old" ]] || return 1
    git -C "$project" merge-base --is-ancestor "$old" "$new" || return 1
    status=$(git -C "$project" status --porcelain --untracked-files=all -- sources/openwrt.commit sources/openwrt.patch sources/openwrt) || return 1
    [[ -z $status ]] || return 1
    git -C "$project" diff --quiet "$old" "$new" -- sources/openwrt.commit sources/openwrt.patch sources/feeds.conf sources/feeds || return 1
    seal=$(source_seal "$tree") || return 1
    [[ $seal == "$(<"$tree/.git/jidu6111-source-seal")" ]] || return 1

    # Only known target patch/DTS overlays qualify. Unknown source/recipe,
    # compiler and core build-system changes still require a fresh workspace.
    local changed mode=clean revision paths add remove affected
    changed=$(git -C "$project" diff --name-only --no-renames "$old" "$new" -- sources/openwrt) || return 1
    [[ -n $changed ]] || return 1
    while IFS= read -r relative; do
        case "$relative" in
            sources/openwrt/package/kernel/mac80211/patches/*.patch|\
            sources/openwrt/package/network/services/hostapd/patches/*.patch|\
            sources/openwrt/package/network/utils/iw/patches/*.patch|\
            sources/openwrt/package/network/utils/iwinfo/patches/*.patch|\
            sources/openwrt/target/linux/generic/hack-*/?*.patch|\
            sources/openwrt/target/linux/qualcommbe/patches-*/?*.patch|\
            sources/openwrt/target/linux/qualcommbe/dts/*.dts|\
            sources/openwrt/target/linux/qualcommbe/dts/*.dtsi) ;;
            *) return 1 ;;
        esac
        # Generic Linux patches are also applied by the toolchain's
        # kernel-headers recipe. Preserve GCC only for ordinary driver/network
        # C implementation changes; other kernel changes need fresh headers.
        case "$relative" in
            sources/openwrt/target/linux/generic/*/*.patch)
                for revision in "$old" "$new"; do
                    if git -C "$project" cat-file -e "$revision:$relative" 2>/dev/null; then
                        paths=$(git -C "$project" show "$revision:$relative" | git apply --numstat -) || return 1
                        [[ -n $paths ]] || return 1
                        while IFS=$'\t' read -r add remove affected; do
                            case "$affected" in drivers/*.c|net/*.c) ;; *) mode=targetclean ;; esac
                        done <<<"$paths"
                    fi
                done
                ;;
        esac
    done <<<"$changed"

    patch=$(mktemp "$tree/.git/jidu-overlay.XXXXXX") || return 1
    git -C "$project" diff --binary --no-renames --relative=sources/openwrt "$old" "$new" -- sources/openwrt > "$patch" || { rm -f -- "$patch"; return 1; }
    if ! git -C "$tree" apply --check "$patch"; then
        rm -f -- "$patch"
        return 1
    fi
    if [[ $check_only == 1 ]]; then
        rm -f -- "$patch"
        return 0
    fi
    # An interrupted transition must never silently accept partially updated
    # sources. The marker is intentionally retained on failure.
    : > "$tree/.git/jidu6111-refreshing" || return 1
    if [[ -d $tree/build_dir ]]; then
        if [[ ! -f $tree/.config ]] || ! make -C "$tree" "$mode"; then
            rm -f -- "$patch"
            return 1
        fi
    fi
    if ! git -C "$tree" apply --whitespace=nowarn "$patch"; then
        rm -f -- "$patch"
        return 1
    fi
    rm -f -- "$patch"
    record_source "$tree" || return 1
    [[ $(<"$tree/.git/jidu6111-source-commit") == "$new" ]] || return 1
    printf '%s\n' "$input_digest" > "$tree/.git/jidu6111-inputs" || return 1
    rm -- "$tree/.git/jidu6111-refreshing" || return 1
    printf 'Updated target overlays using native %s; retained compatible build state.\n' "$mode"
}

if [[ ${1:-} == --check-refresh ]]; then
    [[ $# == 2 && -d $destination/.git ]] || exit 2
    refresh_overlay "$destination" "$2" 1
    exit
fi
[[ $# == 0 ]] || exit 2

if [[ -e "$destination/.git" ]]; then
    if [[ -e "$destination/.git/jidu6111-refreshing" ]]; then
        echo 'A source refresh was interrupted. Preserve and inspect this checkout before retrying.' >&2
        exit 1
    fi
    if [[ $(git -C "$destination" rev-parse HEAD) != "$expected_commit" ]]; then
        printf 'The OpenWrt checkout uses a different revision. Preserve local edits and move it aside before running make source.\n' >&2
        exit 1
    fi
    if [[ ! -f "$destination/.git/jidu6111-inputs" || $(<"$destination/.git/jidu6111-inputs") != "$input_digest" ]]; then
        if refresh_overlay "$destination" "$(git -C "$project" rev-parse HEAD)"; then exit 0; fi
        printf '%s\n' 'The prepared OpenWrt inputs changed or cannot be identified. Preserve your local work, move openwrt/ aside and run make source again.' >&2
        exit 1
    fi
    printf 'OpenWrt checkout already exists at %s\n' "$destination"
    exit 0
fi

if [[ -e "$destination" || -L "$destination" ]]; then
    printf 'The OpenWrt destination already exists at %s\n' "$destination" >&2
    exit 1
fi

read -r -a parents <<<"$(awk '$1 == "parent" { print $2 }' "$sources/openwrt.commit" | paste -sd ' ' -)"
expected_tree=$(awk '$1 == "tree" { print $2; exit }' "$sources/openwrt.commit")
if [[ ${#parents[@]} != 2 || -z "$expected_tree" ]]; then
    echo 'Expected a pinned OpenWrt merge with two parents.' >&2
    exit 1
fi

checkout=$(mktemp -d "$project/.openwrt-source.XXXXXX")
trap 'rm -rf -- "$checkout"' EXIT
reference=${JIDU6111_OPENWRT_REFERENCE:-}
if [[ -n "$reference" ]]; then
    reference=$(realpath -e -- "$reference")
    [[ $(git -C "$reference" rev-parse --is-shallow-repository) == false ]] || {
        echo 'Use a complete OpenWrt Git checkout as the source reference.' >&2
        exit 1
    }
    git clone --quiet --local --no-checkout --no-tags --dissociate "$reference" "$checkout"
    git -C "$checkout" remote set-url origin https://github.com/openwrt/openwrt.git
else
    git -C "$checkout" init --quiet
    git -C "$checkout" remote add origin https://github.com/openwrt/openwrt.git
fi

# Local clone hardlinks immutable objects when both trees share a filesystem.
# Fetch only missing pins and reconstruct the exact merge if needed.
if git -C "$checkout" cat-file -e "$expected_commit^{commit}" 2>/dev/null; then
    git -C "$checkout" switch --quiet --detach "$expected_commit"
else
    if ! git -C "$checkout" cat-file -e "${parents[0]}^{commit}" 2>/dev/null; then
        git -C "$checkout" fetch --no-tags origin "${parents[0]}"
    fi
    if ! git -C "$checkout" cat-file -e "${parents[1]}^{commit}" 2>/dev/null; then
        if ! git -C "$checkout" fetch --no-tags origin "${parents[1]}"; then
            git -C "$checkout" fetch --no-tags https://github.com/SahilB69/openwrt.git "${parents[1]}"
        fi
    fi
    git -C "$checkout" switch --quiet --detach "${parents[0]}"
    git -C "$checkout" -c user.name='OpenWrt Source Bootstrap' -c user.email='openwrt-build@localhost' \
        merge --no-edit --no-commit --no-ff "${parents[1]}"
    if [[ $(git -C "$checkout" write-tree) != "$expected_tree" ]]; then
        echo 'The merged OpenWrt sources differ from the pinned tree.' >&2
        exit 1
    fi
    commit=$(git -C "$checkout" hash-object -t commit -w --stdin <"$sources/openwrt.commit")
    git -C "$checkout" reset --hard "$commit"
fi
[[ $(git -C "$checkout" rev-parse HEAD) == "$expected_commit" &&
   $(git -C "$checkout" rev-parse 'HEAD^{tree}') == "$expected_tree" ]] || {
    echo 'The prepared OpenWrt commit differs from the pin.' >&2
    exit 1
}
git -C "$checkout" apply "$sources/openwrt.patch"
while IFS= read -r -d '' overlay; do
    relative=${overlay#"$sources/openwrt/"}
    if [[ -e "$checkout/$relative" || -L "$checkout/$relative" ]]; then
        printf 'Downstream overlay overlaps the pinned source at %s. Verify upstream equivalence before continuing.\n' "$relative" >&2
        exit 1
    fi
done < <(find "$sources/openwrt" \( -type f -o -type l \) -print0)
cp -R "$sources/openwrt/." "$checkout/"
printf '%s\n' "$input_digest" > "$checkout/.git/jidu6111-inputs"
record_source "$checkout"
mv -nT -- "$checkout" "$destination"
if [[ -d "$checkout" ]]; then
    printf 'The OpenWrt destination appeared during setup at %s\n' "$destination" >&2
    exit 1
fi

printf 'OpenWrt source is ready at %s\n' "$destination"
