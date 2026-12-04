#!/usr/bin/env bash
set -euo pipefail

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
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
    if [[ $(git -C "$project" rev-parse --show-toplevel 2>/dev/null || true) == "$project" ]]; then
        status=$(git -C "$project" status --porcelain --untracked-files=all -- sources/openwrt.commit sources/openwrt.patch sources/openwrt) || return 1
        [[ -z $status ]] || return 0
        git -C "$project" rev-parse HEAD > "$tree/.git/jidu6111-source-commit" || return 1
        source_seal "$tree" > "$tree/.git/jidu6111-source-seal" || return 1
    fi
}

if [[ ${1:-} == --seal ]]; then
    [[ $# == 2 ]] || exit 2
    source_seal "$2"
    exit
fi
if [[ ${1:-} == --check-refresh || ${1:-} == --refresh ]]; then
    [[ $# == 2 && -d $destination/.git ]] || exit 2
    args=()
    [[ $1 != --check-refresh ]] || args+=(--check)
    exec python3 -B "$(dirname -- "${BASH_SOURCE[0]}")/source_transition.py" "$project" "$destination" "$2" "${args[@]}"
fi
[[ $# == 0 ]] || exit 2

if [[ -e "$destination/.git" ]]; then
    if [[ -e "$destination/.git/jidu6111-refreshing" ]]; then
        echo 'A source refresh was interrupted. Preserve and inspect this checkout before retrying.' >&2
        exit 1
    fi
    if [[ $(git -C "$destination" rev-parse HEAD) != "$expected_commit" ||
          ! -f "$destination/.git/jidu6111-inputs" || $(<"$destination/.git/jidu6111-inputs") != "$input_digest" ]]; then
        if python3 -B "$(dirname -- "${BASH_SOURCE[0]}")/source_transition.py" "$project" "$destination" "$(git -C "$project" rev-parse HEAD)"; then
            exit 0
        fi
        printf '%s\n' 'Could not refresh the prepared sources. Preserve local work and inspect the checkout before retrying.' >&2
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
# Optional CI cache: a Git bundle of immutable objects, never a cached working
# tree, hooks, configuration, index or native build state. Local references
# and incremental workspaces retain their existing behavior.
bundle=${JIDU6111_OPENWRT_BUNDLE:-}
if [[ -n $bundle ]]; then
    [[ $bundle == /* && ! -L $bundle && ( ! -e $bundle || -f $bundle ) ]] || {
        echo 'Use an absolute regular-file path for the OpenWrt object bundle.' >&2
        exit 1
    }
fi
initialize_checkout() {
    if [[ -n "$reference" ]]; then
        reference=$(realpath -e -- "$reference")
        [[ $(git -C "$reference" rev-parse --is-shallow-repository) == false ]] || {
            echo 'Use a complete OpenWrt Git checkout as the source reference.' >&2
            exit 1
        }
        clone_options=(--no-checkout --no-tags --dissociate)
        if [[ $(stat -c %d -- "$reference/.git/objects") != "$(stat -c %d -- "$checkout")" ]]; then
            clone_options+=(--no-hardlinks)
        fi
        git clone --quiet "${clone_options[@]}" "$reference" "$checkout"
        git -C "$checkout" remote set-url origin https://github.com/openwrt/openwrt.git
    else
        git -C "$checkout" init --quiet
        git -C "$checkout" remote add origin https://github.com/openwrt/openwrt.git
    fi
}
initialize_checkout

if [[ -n $bundle && -f $bundle ]]; then
    if git -C "$checkout" fetch --no-tags "$bundle" HEAD &&
       [[ $(git -C "$checkout" rev-parse FETCH_HEAD) == "$expected_commit" ]]; then
        echo 'Reused pinned OpenWrt Git bundle.'
    else
        # A cache is an optimization, not a prerequisite. Do not reuse any
        # objects from a failed or wrong-pin fetch, nor overwrite the cache.
        echo 'Ignoring invalid OpenWrt bundle; retrying exact pinned source acquisition.' >&2
        rm -rf -- "$checkout"
        checkout=$(mktemp -d "$project/.openwrt-source.XXXXXX")
        initialize_checkout
        bundle=
    fi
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
if [[ -n $bundle && ! -e $bundle ]]; then
    # Do not pack or cache overlays. Publish the bundle atomically, and never
    # replace an existing cache entry. The workflow supplies the parent dir.
    bundle_tmp=$(mktemp -- "$(dirname -- "$bundle")/.openwrt-bundle.XXXXXXXX")
    trap 'rm -rf -- "$checkout"; rm -f -- "$bundle_tmp"' EXIT
    git -C "$checkout" bundle create "$bundle_tmp" HEAD
    mv -nT -- "$bundle_tmp" "$bundle"
    [[ ! -e $bundle_tmp ]] || { echo 'OpenWrt bundle appeared during setup.' >&2; exit 1; }
fi
[[ ! -s $sources/openwrt.patch ]] || git -C "$checkout" apply "$sources/openwrt.patch"
while IFS= read -r -d '' overlay; do
    relative=${overlay#"$sources/openwrt/"}
    if git -C "$checkout" check-ignore --no-index -q -- "$relative"; then
        printf 'Downstream overlay is Git-ignored and cannot be sealed: %s\n' "$relative" >&2
        exit 1
    fi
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
