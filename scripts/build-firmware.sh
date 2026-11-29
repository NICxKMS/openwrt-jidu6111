#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf '%s\n' 'Usage: scripts/build-firmware.sh --commit FULL_SHA --output NEW_DIR --signing-key FILE' \
        '       [--jobs N]' \
        'JIDU6111_BUILD_ROOT controls the disposable workspaces. Choose an output on the same disk.' \
        'Set KEEP_FAILED=1 to retain a failed workspace without its signing key link.'
}

fail() { printf '%s\n' "$*" >&2; exit 1; }

# OpenWrt rejects PATH entries it cannot safely split. Apply this to direct script calls as well.
PATH=$(printf '%s' "$PATH" | command -p awk -v RS=: '/^\// && !/[[:space:]]/ { printf "%s%s", separator, $0; separator = ":" }')
export PATH

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
commit= output= key= jobs=4
while (( $# )); do
    case "$1" in
        --help|-h) usage; exit 0 ;;
        --commit|--output|--signing-key|--jobs)
            (( $# >= 2 )) || fail "Missing value for $1"
            case "$1" in
                --commit) commit=$2 ;;
                --output) output=$2 ;;
                --signing-key) key=$2 ;;
                --jobs) jobs=$2 ;;
            esac
            shift 2 ;;
        *) fail "Unknown build argument: $1" ;;
    esac
done

[[ $commit =~ ^[a-f0-9]{40}$ && -n $output && -n $key ]] || { usage >&2; exit 2; }
[[ $jobs =~ ^[1-9][0-9]{0,2}$ ]] || fail 'Build jobs must be a positive integer up to 999.'
[[ ! -e $output && ! -L $output ]] || fail "Output already exists: $output"
output_parent=$(realpath -e -- "$(dirname -- "$output")")
output="$output_parent/$(basename -- "$output")"
[[ -f $key ]] || fail 'Select an existing APK signing private key.'
key=$(realpath -e -- "$key")
key_mode=$(stat -c %a -- "$key")
(( (8#$key_mode & 8#077) == 0 )) || fail 'APK signing key must be private (chmod 600).'
[[ $(git -C "$project" rev-parse --verify "$commit^{commit}") == "$commit" ]] || fail 'Select an exact local Git commit.'

for tool in awk dumpimage fdtget flock git make openssl python3 unsquashfs; do
    command -v "$tool" >/dev/null || fail "Missing build dependency: $tool"
done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail 'Release builds require Python 3.10 or newer.'
# Read the key before allocating or fetching build inputs.
openssl ec -in "$key" -passin pass: -check -noout >/dev/null 2>&1 \
    || fail 'Select a valid unencrypted OpenWrt EC APK signing key.'
fingerprint=$(openssl pkey -in "$key" -passin pass: -pubout | sha256sum | cut -d' ' -f1)
if [[ -n ${FIRMWARE_KEY_SHA256:-} && $fingerprint != "$FIRMWARE_KEY_SHA256" ]]; then
    fail 'Signing key fingerprint differs from the configured release trust.'
fi

scratch=${JIDU6111_BUILD_ROOT:-${XDG_STATE_HOME:-$HOME/.local/state}/jidu6111/builds}
mkdir -p -m 700 -- "$scratch"
scratch=$(realpath -e -- "$scratch")
[[ -O $scratch ]] || fail 'Use a build workspace owned by your account.'
scratch_mode=$(stat -c %a -- "$scratch")
(( (8#$scratch_mode & 8#077) == 0 )) || fail 'The build workspace root must be private (chmod 700).'
[[ $scratch =~ ^/[A-Za-z0-9_./+-]+$ ]] || fail 'Use a simple Linux path for the build workspace.'
[[ $(stat -c %d -- "$scratch") == "$(stat -c %d -- "$output_parent")" ]] \
    || fail 'The build workspace and output must be on the same filesystem.'

workspace=$(mktemp -d "$scratch/build.XXXXXXXX")
exec {workspace_lock}<"$workspace"
flock -xn "$workspace_lock"
cleanup() {
    local status=$?
    rm -f -- "$workspace/source/openwrt/private-key.pem"
    if (( status )) && [[ ${KEEP_FAILED:-0} == 1 ]]; then
        printf 'Failed build workspace retained at %s\n' "$workspace" >&2
    else
        rm -rf -- "$workspace"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
: > "$workspace/.jidu6111-owned"
mkdir -p -- "$workspace/artifacts" "$workspace/tmp" "$workspace/cache" "$workspace/downloads"
export TMPDIR="$workspace/tmp" XDG_CACHE_HOME="$workspace/cache" CCACHE_DISABLE=1
unset JIDU6111_RADIO JIDU6111_CCACHE
export MAKEFLAGS= MFLAGS=

source="$workspace/source"
git clone --quiet --shared --no-checkout "$project" "$source"
git -C "$source" switch --quiet --detach "$commit"
checkout_status=$(git -C "$source" status --porcelain) || fail 'Could not verify the isolated source checkout.'
[[ -z $checkout_status ]] || fail 'The isolated source changed during checkout.'

collector="$source/scripts/firmware_artifacts.py"
openwrt="$source/openwrt"
make -C "$source" source feeds
ln -s -- "$workspace/downloads" "$openwrt/dl"
openssl pkey -in "$key" -passin pass: -pubout -out "$openwrt/public-key.pem"
[[ $(sha256sum "$openwrt/public-key.pem" | cut -d' ' -f1) == "$fingerprint" ]] \
    || fail 'The APK signing key changed during source preparation.'
ln -s -- "$key" "$openwrt/private-key.pem"

mkdir -p -- "$openwrt/files/etc"
build_id=$(openssl rand -hex 16)
[[ $build_id =~ ^[0-9a-f]{32}$ ]] || fail 'Could not generate a build identity.'
printf 'source_commit=%s\nbuild_id=%s\n' "$commit" "$build_id" > "$openwrt/files/etc/jidu6111-build"
make -C "$source" configure BUILD_RADIO=both CCACHE=0
for required in CONFIG_USE_APK=y CONFIG_SIGNED_PACKAGES=y CONFIG_SIGN_EACH_PACKAGE=y; do
    grep -Fqx -- "$required" "$openwrt/.config" || fail "Required APK setting missing: $required"
done
if grep -Eq '^CONFIG_(CCACHE|BUILD_LOG)=y$' "$openwrt/.config"; then
    fail 'The selected source enables a compiler cache or per-package log files.'
fi
make -C "$openwrt" -j"$jobs"
make -C "$openwrt" package/index package/merge-index

shopt -s nullglob
cross_tools=("$openwrt"/staging_dir/toolchain-*/bin/aarch64-openwrt-linux-musl-{gcc,ld})
[[ ${#cross_tools[@]} -eq 2 ]] || fail 'Could not identify the OpenWrt cross-compiler and linker.'
tool_args=()
for tool in gcc ld "${cross_tools[@]}"; do
    version=$("$tool" --version)
    tool_args+=(--tool-version "${tool##*/}" "${version%%$'\n'*}")
done
PATH="$openwrt/staging_dir/host/bin:$PATH" python3 -B "$collector" collect \
    --openwrt "$openwrt" --output "$workspace/artifacts" --commit "$commit" "${tool_args[@]}"
mv -nT -- "$workspace/artifacts" "$output"
[[ ! -d $workspace/artifacts ]] || fail "Output appeared while building: $output"
printf 'Verified build assets are ready at %s\n' "$output"
