#!/usr/bin/env bash
set -euo pipefail

operation=${1:-}
repo=NICxKMS/openwrt-jidu6111
tag=${JIDU_OP_TAG:?Set TAG to a new firmware version}
commit=${JIDU_OP_COMMIT:?Set COMMIT to the exact firmware source revision}
output=${JIDU_OP_OUTPUT:?Set OUTPUT to the verified release asset directory}

default_branch=$(gh api "repos/$repo" --jq .default_branch)
[[ $default_branch == main ]] || { echo 'Release publication requires main as the default branch.' >&2; exit 1; }
main=$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha)
[[ $commit =~ ^[0-9a-f]{40}$ ]] || exit 2
if ! git cat-file -e "$main^{commit}" 2>/dev/null; then
    git fetch --no-tags "https://github.com/$repo.git" "$main"
fi
git merge-base --is-ancestor "$commit" "$main" || {
    echo 'Source must be reachable from the current origin/main. Fetch and verify the release source.' >&2
    exit 1
}
retire_tag= retire_receipt=
case "$operation" in
    development)
        channel=development
        if [[ ${KEEP_DEVELOPMENT:-0} != 1 ]]; then
            if archived=$(python3 -B scripts/release_workflow.py archive-development --channel development \
                    --tag "$tag" --directory "${JIDU6111_BUILD_ROOT:?}/recovery"); then
                if [[ -n $archived ]]; then read -r retire_tag retire_receipt <<< "$archived"; fi
            else
                printf 'Could not verify the previous candidate recovery copy. GitHub will retain it.\n' >&2
            fi
        fi
        ;;
    stable)
        channel=stable
        output=$(python3 -B scripts/promotion.py prepare --commit "$commit" --tag "$tag" \
            --dev "${JIDU_OP_DEV:?Set DEV to the verified Development tag}" \
            --evidence "${JIDU_OP_EVIDENCE:?Set EVIDENCE to the hardware report}" --directory "$output")
        ;;
    *) printf '%s\n' 'Choose development or stable.' >&2; exit 2 ;;
esac

python3 -B scripts/release_workflow.py stage --channel "$channel" --tag "$tag" --commit "$commit" \
    --directory "$output" ${JIDU_OP_NOTES:+--notes-file "$JIDU_OP_NOTES"}
digest=$(sha256sum "$output/release-manifest.json" | cut -d ' ' -f1)
gh workflow run firmware-release.yml --repo "$repo" --ref main \
    -f "channel=$channel" -f "source_commit=$commit" -f "tag=$tag" -f "manifest_sha=$digest" \
    -f "retire_tag=$retire_tag" -f "retire_receipt=$retire_receipt"
