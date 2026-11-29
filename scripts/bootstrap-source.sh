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
if [[ -e "$destination/.git" ]]; then
    if [[ $(git -C "$destination" rev-parse HEAD) != "$expected_commit" ]]; then
        printf 'The OpenWrt checkout uses a different revision. Preserve local edits and move it aside before running make source.\n' >&2
        exit 1
    fi
    if [[ ! -f "$destination/.git/jidu6111-inputs" || $(<"$destination/.git/jidu6111-inputs") != "$input_digest" ]]; then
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
git -C "$checkout" init --quiet
git -C "$checkout" remote add origin https://github.com/openwrt/openwrt.git
reference=${JIDU6111_OPENWRT_REFERENCE:-}
if [[ -n "$reference" ]]; then
    reference=$(realpath -e -- "$reference")
    [[ $(git -C "$reference" rev-parse --is-shallow-repository) == false ]] || {
        echo 'Use a complete OpenWrt Git checkout as the source reference.' >&2
        exit 1
    }
fi

# If the exact reconstructed merge already exists locally, fetch it once.
# Otherwise reuse whichever parent objects the reference actually contains.
if [[ -n $reference ]] && git -C "$reference" cat-file -e "$expected_commit^{commit}" 2>/dev/null; then
    git -C "$checkout" fetch --no-tags "$reference" "$expected_commit"
    git -C "$checkout" switch --quiet --detach "$expected_commit"
else
    if [[ -n $reference ]] && git -C "$reference" cat-file -e "${parents[0]}^{commit}" 2>/dev/null; then
        git -C "$checkout" fetch --no-tags "$reference" "${parents[0]}"
    else
        git -C "$checkout" fetch --no-tags origin "${parents[0]}"
    fi
    if ! git -C "$checkout" cat-file -e "${parents[1]}^{commit}" 2>/dev/null; then
        if [[ -n $reference ]] && git -C "$reference" cat-file -e "${parents[1]}^{commit}" 2>/dev/null; then
            git -C "$checkout" fetch --no-tags "$reference" "${parents[1]}"
        elif ! git -C "$checkout" fetch --no-tags origin "${parents[1]}"; then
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
mv -nT -- "$checkout" "$destination"
if [[ -d "$checkout" ]]; then
    printf 'The OpenWrt destination appeared during setup at %s\n' "$destination" >&2
    exit 1
fi

printf 'OpenWrt source is ready at %s\n' "$destination"
