#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf '%s\n' 'Usage: scripts/build-firmware.sh --commit FULL_SHA --output NEW_DIR --signing-key FILE' \
        '       [--jobs N] [--verbosity w|s] [--ccache 0|1] [--native-feed SNAPSHOT]' \
        'JIDU6111_BUILD_ROOT controls the persistent workspace. Choose an output on the same disk.' \
        'Use CLEAN=1 for an independent build. Failed persistent builds can be resumed with the same inputs.'
}

fail() { printf '%s\n' "$*" >&2; exit 1; }

# OpenWrt rejects PATH entries it cannot safely split. Apply this to direct script calls as well.
PATH=$(printf '%s' "$PATH" | command -p awk -v RS=: '/^\// && !/[[:space:]]/ { printf "%s%s", separator, $0; separator = ":" }')
export PATH

project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
commit= output= key= jobs=8 package_metadata= verbosity=w ccache= native_feed=
while (( $# )); do
    case "$1" in
        --help|-h) usage; exit 0 ;;
        --commit|--output|--signing-key|--jobs|--package-metadata|--verbosity|--ccache|--native-feed)
            (( $# >= 2 )) || fail "Missing value for $1"
            case "$1" in
                --commit) commit=$2 ;;
                --output) output=$2 ;;
                --signing-key) key=$2 ;;
                --jobs) jobs=$2 ;;
                --verbosity) verbosity=$2 ;;
                --ccache) [[ $2 == 0 || $2 == 1 ]] || fail 'Release ccache must be 0 or 1.'; ccache=$2 ;;
                --package-metadata) package_metadata=$(realpath -e -- "$2") ;;
                --native-feed) native_feed=$(realpath -e -- "$2") ;;
            esac
            shift 2 ;;
        *) fail "Unknown build argument: $1" ;;
    esac
done

[[ $commit =~ ^[a-f0-9]{40}$ && -n $output && -n $key ]] || { usage >&2; exit 2; }
[[ $jobs =~ ^[1-9][0-9]{0,2}$ ]] || fail 'Build jobs must be a positive integer up to 999.'
[[ $verbosity == w || $verbosity == s ]] || fail 'Build verbosity must be w (warnings) or s (verbose diagnostics).'
if [[ -z $ccache ]]; then
    if [[ -n $package_metadata ]]; then ccache=0; else ccache=1; fi
fi
[[ $ccache == 0 || $ccache == 1 ]] || fail 'Release ccache must be 0 or 1.'
[[ -z $package_metadata || $ccache == 0 ]] || fail 'Historical SDK reconstruction must use its original configuration.'
unset JIDU6111_NATIVE_FEED JIDU6111_PREBUILT_GO_ROOT
if [[ -n $native_feed && -n $package_metadata ]]; then
    fail 'Historical SDK reconstruction requires its exact retained native SDK.'
fi
export V="$verbosity"
[[ ! -e $output && ! -L $output ]] || fail "Output already exists: $output"
output_parent=$(realpath -e -- "$(dirname -- "$output")")
output="$output_parent/$(basename -- "$output")"
[[ -f $key ]] || fail 'Select an existing APK signing private key.'
key=$(realpath -e -- "$key")
key_mode=$(stat -c %a -- "$key")
(( (8#$key_mode & 8#077) == 0 )) || fail 'APK signing key must be private (chmod 600).'
[[ $(git -C "$project" rev-parse --verify "$commit^{commit}") == "$commit" ]] || fail 'Select an exact local Git commit.'

dependencies=(awk flock git gzip make openssl python3 tar zstd)
[[ -x /usr/bin/time ]] || fail 'Missing build dependency: /usr/bin/time'
if [[ -z $package_metadata ]]; then dependencies+=(dumpimage fdtget unsquashfs); fi
for tool in "${dependencies[@]}"; do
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

# Native OpenWrt requires umask 022. The validated private workspace root
# and mktemp directories protect build data; the external key remains 0600.
umask 022
for program in gcc ld make; do
    command -v "$program" >/dev/null || fail "Missing build dependency: $program"
done
native_identity=
if [[ -n $native_feed ]]; then
    case "$native_feed/" in "$scratch/"*) fail 'Native feed snapshot must stay outside the build root.' ;; esac
    [[ $native_feed =~ ^/[A-Za-z0-9_./+-]+$ ]] || fail 'Use a simple native feed snapshot path.'
    [[ $commit == "$(git -C "$project" rev-parse HEAD)" ]] || fail 'Native feed mode requires the current reviewed launcher revision.'
    [[ -z $(git -C "$project" status --porcelain --untracked-files=all) ]] || fail 'Commit native build integration before qualification.'
    python3 -c 'import tarfile; assert hasattr(tarfile, "data_filter")' || fail 'Native builds require Python with tarfile.data_filter support (3.10.12+, 3.11.4+, or 3.12+).'
    native_identity=$(python3 -B "$project/scripts/native_firmware.py" identity "$native_feed")
fi
build_inputs=$(
    printf '%s\n' "$fingerprint" "$(uname -sm)" "$(getconf GNU_LIBC_VERSION)"
    git -C "$project" ls-tree "$commit" -- Makefile sources/feeds.conf sources/feeds scripts/bootstrap-source.sh scripts/source_transition.py scripts/prepare-feeds.sh scripts/configure.sh scripts/prebuilt.py sources/prebuilt.json .gitignore .gitattributes
    if [[ -n $package_metadata ]]; then sha256sum < "$package_metadata"; fi
    if [[ -n $native_feed ]]; then
        printf '%s\n' "$native_identity"
        for input in scripts/native_firmware.py scripts/package_build.py scripts/prebuilt_go.py sources/prebuilt-go.json; do
            sha256sum < "$project/$input"
        done
    fi
    sha256sum /etc/os-release
    for program in gcc ld make; do "$program" --version; done
    # Packaging, dashboard, promotion and publication tooling do not change
    # native compiled objects. Include only current source/build preparation.
    for script in build-firmware.sh bootstrap-source.sh source_transition.py prepare-feeds.sh configure.sh release_storage.py; do
        sha256sum < "$project/scripts/$script"
    done
)
base_identity=$(printf '%s\n' "$build_inputs" | sha256sum | cut -d' ' -f1)
identity=$(
    { printf '%s\n' "$base_identity"; git -C "$project" ls-tree "$commit" -- config/jidu6111.diffconfig sources/openwrt.commit sources/openwrt.patch sources/openwrt; } |
        sha256sum | cut -d' ' -f1
)
case "$key" in
    "$scratch/package-sdk-cache"|"$scratch/package-sdk-cache/"*|"$scratch/adguard-sdk-cache"|"$scratch/adguard-sdk-cache/"*|"$scratch/current"|"$scratch/current/"*|"$scratch"/build.*|"$scratch"/package.*)
        fail 'Signing keys must stay outside disposable build workspaces.' ;;
esac
case "$output" in
    "$scratch/package-sdk-cache"|"$scratch/package-sdk-cache/"*|"$scratch/adguard-sdk-cache"|"$scratch/adguard-sdk-cache/"*|"$scratch/current"|"$scratch/current/"*|"$scratch"/build.*)
        fail 'Release output must stay outside disposable build workspaces.' ;;
    "$scratch"/package.*)
        [[ -n $package_metadata && $output == "$scratch"/package.????????/reconstructed ]] ||
            fail 'Release output must stay outside disposable build workspaces.' ;;
esac
JIDU6111_BUILD_ROOT="$scratch" python3 -B "$project/scripts/release_storage.py" cleanup --apply --auto
disposable=${CLEAN:-0}
if [[ -n $package_metadata ]]; then disposable=1; fi
if [[ $disposable == 1 ]]; then
    workspace=$(mktemp -d "$scratch/build.XXXXXXXX")
else
    workspace="$scratch/current"
    mkdir -p -m 700 -- "$workspace"
    [[ ! -L $workspace && -O $workspace ]] || fail 'Invalid persistent workspace.'
fi
exec {workspace_lock}<"$workspace"
flock -xn "$workspace_lock" || fail "Build workspace is busy: $workspace"
[[ "$workspace" -ef /proc/self/fd/$workspace_lock ]] || fail 'Build workspace changed while acquiring its lock.'
[[ ! -e $workspace/source-refresh ]] || fail 'An overlay refresh was interrupted; preserve and inspect the workspace.'
[[ ! -e $workspace/.jidu6111-cleaning ]] || fail 'Workspace cleanup was interrupted; finish cleanup before building.'
operation=firmware
[[ -z $package_metadata ]] || operation=prepare
# Fresh builds need room before allocating/fetching inputs. For a retained
# workspace, defer the stage check until incompatible target state is cleaned.
if [[ ! -d $workspace/source/openwrt ]] &&
   ! bash "$project/scripts/local-space.sh" "$workspace/source/openwrt" "$operation"; then
    if [[ $disposable == 1 ]]; then
        # This newly allocated disposable directory is empty.
        rmdir -- "$workspace"
    fi
    exit 1
fi
refresh=0
if [[ -f $workspace/inputs ]]; then
    [[ -f $workspace/base-inputs && $(<"$workspace/base-inputs") == "$base_identity" ]] ||
        fail "Build source, tooling, host or key changed. Preview cleanup with PRIMARY=1, or use CLEAN=1."
    if [[ $(<"$workspace/inputs") != "$identity" || -e $workspace/config-refresh.json ]]; then
        [[ $disposable == 0 ]] || fail 'Unexpected disposable workspace configuration change.'
        [[ -z $native_feed ]] || fail 'Native feed source/configuration transitions require separate qualification. Use an independent workspace.'
        refresh=1
    fi
elif [[ -n $(find "$workspace" -mindepth 1 -maxdepth 1 ! -name .jidu6111-owned ! -name .jidu6111-transient ! -name inputs.tmp ! -name base-inputs ! -name base-inputs.tmp -print -quit) ]]; then
    fail "The build workspace is not empty and has no input identity: $workspace"
else
    : > "$workspace/.jidu6111-owned"
    if [[ $disposable == 1 && ${KEEP_FAILED:-0} != 1 ]]; then
        : > "$workspace/.jidu6111-transient"
    fi
    printf '%s\n' "$base_identity" > "$workspace/base-inputs.tmp"
    mv -T -- "$workspace/base-inputs.tmp" "$workspace/base-inputs"
    printf '%s\n' "$identity" > "$workspace/inputs.tmp"
    mv -T -- "$workspace/inputs.tmp" "$workspace/inputs"
fi
# The lock makes these safe to reap after a killed build.
shopt -s nullglob
for abandoned in "$workspace"/{artifacts,checkout}.????????; do
    [[ -d $abandoned && ! -L $abandoned ]] && rm -rf -- "$abandoned"
done
artifacts=$(mktemp -d "$workspace/artifacts.XXXXXXXX")
cleanup() {
    local status=$?
    if [[ -L $workspace/source/openwrt/private-key.pem &&
          $(readlink -- "$workspace/source/openwrt/private-key.pem") == "$key" ]]; then
        rm -- "$workspace/source/openwrt/private-key.pem"
    fi
    [[ ! -d $artifacts ]] || rm -rf -- "$artifacts"
    if [[ $disposable == 1 && ( $status == 0 || ${KEEP_FAILED:-0} != 1 ) ]]; then
        rm -rf -- "$workspace"
    elif (( status )); then
        printf 'Build workspace retained at %s. See %s\n' "$workspace" "$log" >&2
    fi
}
log="$scratch/build.log"
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Overwrite the previous log for this workspace to bound retained disk use.
if [[ $disposable == 1 ]]; then log="$scratch/clean-build.log"; fi
if [[ -n $package_metadata ]]; then log="$scratch/package-prepare.log"; fi
exec {log_lock}>>"$log.lock"
flock -xn "$log_lock" || fail "Another build is using $log"
exec > >(tee "$log") 2>&1
mkdir -p -- "$workspace/tmp" "$workspace/cache"
downloads=$(JIDU6111_BUILD_ROOT="$scratch" python3 -B "$project/scripts/release_storage.py" prepare-download-cache)
# OpenWrt download locks are per TMP_DIR, not per DL_DIR. Serialize writers sharing dl.
exec {download_lock}<"$downloads"
flock -xn "$download_lock" || fail "Shared download cache is in use: $downloads"
export TMPDIR="$workspace/tmp" XDG_CACHE_HOME="$workspace/cache" CCACHE_DISABLE=1
unset JIDU6111_RADIO JIDU6111_CCACHE JIDU6111_OPTIONAL_PACKAGES JIDU6111_OPENWRT_PROJECT
export MAKEFLAGS= MFLAGS=

if [[ -z ${JIDU6111_OPENWRT_REFERENCE:-} && -d $project/openwrt/.git ]] &&
   [[ $(git -C "$project/openwrt" rev-parse --is-shallow-repository 2>/dev/null) == false ]]; then
    export JIDU6111_OPENWRT_REFERENCE="$project/openwrt"
fi

guard=(python3 -B "$project/scripts/build-space.py" --path "$workspace" --path "$downloads")
cache_args=()
if [[ $ccache == 1 ]]; then
    cache_maxsize=${CCACHE_MAXSIZE:-4Gi}
    cache=$(realpath -m -- "${JIDU6111_CCACHE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/jidu6111/ccache}")
    [[ $cache =~ ^/[A-Za-z0-9_./+-]+$ && $cache != / ]] || fail 'Use a simple absolute compiler-cache path.'
    case "$cache/" in
        "$project/"*|"$scratch/"*) fail 'Compiler cache must stay outside the checkout and release build root.' ;;
    esac
    for other in "$project" "$scratch" "$downloads"; do
        case "$other/" in "$cache/"*) fail 'Compiler cache cannot contain the checkout, build root or downloads.' ;; esac
        case "$cache/" in "$other/"*) fail 'Compiler cache must be separate from the checkout, build root and downloads.' ;; esac
    done
    (umask 077; mkdir -p -- "$cache")
    [[ -d $cache && -O $cache && ! -L $cache ]] || fail 'Compiler cache must be owned by your account.'
    mode=$(stat -c %a -- "$cache")
    (( (8#$mode & 8#022) == 0 )) || fail 'Compiler cache must not be writable by other accounts.'
    # The pinned native rules choose the compiler wrappers, content hashing
    # and cache settings. Do not mutate the resolved firmware Kconfig.
    # Native BASEDIR rewrites compiler arguments, including header paths
    # used by __FILE__. Preserve the compiler's existing prefix mapping
    # and actual inputs; cross-directory hits may consequently be lower.
    cache_args=(CONFIG_CCACHE=y "CONFIG_CCACHE_DIR=$cache" CCACHE_BASEDIR= "CCACHE_MAXSIZE=$cache_maxsize")
    guard+=(--path "$cache")
    printf 'Native release ccache: %s (limit %s; resolved config unchanged)\n' "$cache" "$cache_maxsize"
fi
guard+=(--)
source="$workspace/source"
if [[ ! -d $source ]]; then
    [[ $refresh == 0 ]] || fail 'Configuration refresh requires the original prepared source.'
    checkout=$(mktemp -d "$workspace/checkout.XXXXXXXX")
    git clone --quiet --shared --no-checkout "$project" "$checkout"
    git -C "$checkout" switch --quiet --detach "$commit"
    mv -T -- "$checkout" "$source"
fi
source_status=$(git -C "$source" status --porcelain --untracked-files=all)
[[ -z $source_status ]] || fail 'Prepared firmware repository contains local changes.'
previous_commit=$(git -C "$source" rev-parse HEAD)
if [[ $previous_commit != "$commit" ]] && ! git -C "$source" merge-base --is-ancestor "$previous_commit" "$commit"; then
    fail 'The persistent workspace advances only to descendant commits. Use CLEAN=1 for independent or older builds.'
fi
if [[ $refresh == 1 ]] && ! git -C "$source" diff --quiet "$previous_commit" "$commit" -- sources/openwrt.commit sources/openwrt.patch sources/openwrt; then
    [[ ! -e $workspace/config-refresh.json ]] || fail 'Resume the pending configuration refresh before changing source pins.'
    JIDU6111_BUILD_ROOT="$scratch" python3 -B "$project/scripts/release_storage.py" refresh-overlay \
        --workspace "$workspace" --commit "$commit" --identity "$identity" --lock-fd "$workspace_lock"
elif [[ $refresh == 1 ]]; then
    JIDU6111_BUILD_ROOT="$scratch" python3 -B "$project/scripts/release_storage.py" refresh-config \
        --workspace "$workspace" --commit "$commit" --identity "$identity" --lock-fd "$workspace_lock"
elif [[ $previous_commit != "$commit" ]]; then
    # The identity check above includes the build recipes, source and config
    # tree hashes. Only non-build changes may use this path.
    git -C "$source" switch --quiet --detach --no-overwrite-ignore "$commit"
fi

# The artifact contract belongs to the selected source, not the mutable launcher checkout.
collector="$source/scripts/firmware_artifacts.py"
[[ -f $collector ]] || fail 'Selected source has no artifact collector.'
openwrt="$source/openwrt"
"${guard[@]}" make -C "$source" source
if [[ ! -f $workspace/prepared ]]; then
    if [[ -z $native_feed || ! -f $workspace/native-input/preparation.json ]]; then
        "${guard[@]}" make -C "$source" feeds
    fi
    if [[ -n $native_feed ]]; then
        export JIDU6111_NATIVE_FEED="$workspace/native-input"
        "${guard[@]}" python3 -B "$project/scripts/native_firmware.py" prepare \
            "$openwrt" "$native_feed" "$JIDU6111_NATIVE_FEED" "$downloads" --expected "$native_identity"
        export JIDU6111_PREBUILT_GO_ROOT="$(<"$JIDU6111_NATIVE_FEED/go-root")"
    fi
    prepared=$(bash "$project/scripts/prepare-feeds.sh" --snapshot "$openwrt")
    printf '%s\n' "$prepared" > "$workspace/prepared.tmp"
    mv -T -- "$workspace/prepared.tmp" "$workspace/prepared"
elif [[ -n $native_feed ]]; then
    export JIDU6111_NATIVE_FEED="$workspace/native-input"
    "${guard[@]}" python3 -B "$project/scripts/native_firmware.py" prepare \
        "$openwrt" "$native_feed" "$JIDU6111_NATIVE_FEED" "$downloads" --expected "$native_identity" --warm
    export JIDU6111_PREBUILT_GO_ROOT="$(<"$JIDU6111_NATIVE_FEED/go-root")"
fi
bash "$source/scripts/prepare-feeds.sh" --check
[[ $(bash "$project/scripts/prepare-feeds.sh" --snapshot "$openwrt") == "$(<"$workspace/prepared")" ]] ||
    fail 'Prepared OpenWrt or feed sources changed. Preserve your edits and use a separate build workspace.'
if [[ ! -e $openwrt/dl && ! -L $openwrt/dl ]]; then
    ln -s -- "$downloads" "$openwrt/dl"
fi
[[ -L $openwrt/dl && $(readlink -- "$openwrt/dl") == "$downloads" ]] ||
    fail 'The prepared workspace uses a different download cache.'
if [[ ! -f $openwrt/public-key.pem ]]; then
    openssl pkey -in "$key" -passin pass: -pubout -out "$openwrt/public-key.pem"
fi
[[ $(sha256sum "$openwrt/public-key.pem" | cut -d' ' -f1) == "$fingerprint" ]] \
    || fail 'The APK signing key changed during source preparation.'
if [[ -L $openwrt/private-key.pem && $(readlink -- "$openwrt/private-key.pem") == "$key" ]]; then
    rm -- "$openwrt/private-key.pem" # A terminated build can leave its link behind.
fi
ln -s -- "$key" "$openwrt/private-key.pem"

mkdir -p -- "$openwrt/files/etc"
if [[ ! -f $workspace/build-seed ]]; then
    openssl rand -hex 16 > "$workspace/build-seed.tmp"
    mv -T -- "$workspace/build-seed.tmp" "$workspace/build-seed"
fi
seed=$(<"$workspace/build-seed")
[[ $seed =~ ^[0-9a-f]{32}$ ]] || fail 'Could not read the workspace build identity.'
build_id=$(printf '%s\n' "$seed" "$commit" | sha256sum | cut -c1-32)
marker="source_commit=$commit"$'\n'"build_id=$build_id"
marker_path="$openwrt/files/etc/jidu6111-build"
if [[ -e $marker_path ]]; then
    # A marker from a previous compatible source commit is generated state,
    # not an arbitrary developer overlay. Verify its ID before replacing it.
    old_commit=$(sed -n 's/^source_commit=//p' "$marker_path")
    [[ $old_commit =~ ^[a-f0-9]{40}$ ]] || fail 'The prepared build marker changed.'
    old_id=$(printf '%s\n' "$seed" "$old_commit" | sha256sum | cut -c1-32)
    [[ $(<"$marker_path") == "source_commit=$old_commit"$'\n'"build_id=$old_id" ]] ||
        fail 'The prepared build marker changed.'
fi
if [[ ! -e $marker_path || $(<"$marker_path") != "$marker" ]]; then
    printf '%s\n' "$marker" > "$workspace/build-marker.tmp"
    mv -T -- "$workspace/build-marker.tmp" "$marker_path"
fi
unexpected=$(find "$openwrt/files" ! -path "$openwrt/files" ! -path "$openwrt/files/etc" \
    ! -path "$openwrt/files/etc/jidu6111-build" -print -quit)
[[ -z $unexpected ]] || fail "Unexpected root filesystem overlay: $unexpected"

if [[ -f $workspace/config.sha256 ]]; then
    [[ $(sha256sum < "$openwrt/.config" | cut -d' ' -f1) == "$(<"$workspace/config.sha256")" ]] ||
        fail 'The prepared release configuration changed.'
else
    if [[ -n $package_metadata ]]; then
        python3 -B "$project/scripts/package_build.py" configure "$package_metadata" "$openwrt"
    else
        "${guard[@]}" make -C "$source" configure BUILD_RADIO=both CCACHE=0 OPTIONAL_PACKAGES=1
        if [[ -n $native_feed ]]; then
            "${guard[@]}" python3 -B "$project/scripts/native_firmware.py" configure "$openwrt" "$JIDU6111_PREBUILT_GO_ROOT"
        fi
    fi
    sha256sum < "$openwrt/.config" | cut -d' ' -f1 > "$workspace/config.sha256.tmp"
    mv -T -- "$workspace/config.sha256.tmp" "$workspace/config.sha256"
fi
for required in CONFIG_USE_APK=y CONFIG_SIGNED_PACKAGES=y CONFIG_SIGN_EACH_PACKAGE=y; do
    grep -Fqx -- "$required" "$openwrt/.config" || fail "Required APK setting missing: $required"
done
bash "$project/scripts/local-space.sh" "$openwrt" "$operation"
go_cache=$(bash "$project/scripts/go-cache.sh" "$openwrt" "$downloads" "$(<"$workspace/prepared")")
if grep -Fqx CONFIG_EXTERNAL_TOOLCHAIN=y "$openwrt/.config"; then
    "${guard[@]}" python3 -B "$source/scripts/prebuilt.py" "$openwrt" "$downloads" "$source/sources/prebuilt.json"
fi
if [[ -n $package_metadata ]]; then
    # prepare builds tools, the cross-toolchain and kernel objects, without assembling images.
    "${guard[@]}" /usr/bin/time -v make -C "$openwrt" -j"$jobs" V="$verbosity" GO_BUILD_CACHE_DIR="$go_cache" prepare
    "${guard[@]}" make -C "$openwrt" -j"$jobs" V="$verbosity" GO_BUILD_CACHE_DIR="$go_cache" package/system/apk/host/compile
    "${guard[@]}" make -C "$openwrt" -j"$jobs" V="$verbosity" GO_BUILD_CACHE_DIR="$go_cache" package/kernel/linux/compile
    "${guard[@]}" python3 -B "$project/scripts/package_build.py" archive "$openwrt" "$package_metadata" "$artifacts"
else
if grep -Eq '^CONFIG_(CCACHE|BUILD_LOG)=y$' "$openwrt/.config"; then
    fail 'The selected source enables a compiler cache or per-package log files.'
fi
if [[ -n $native_feed ]]; then
    "${guard[@]}" make -C "$openwrt" -j"$jobs" V="$verbosity" GO_BUILD_CACHE_DIR="$go_cache" download
fi
if [[ $ccache == 1 ]]; then
    for variable in ${!CCACHE_@}; do unset "$variable"; done
fi
"${guard[@]}" /usr/bin/time -v make -C "$openwrt" -j"$jobs" V="$verbosity" GO_BUILD_CACHE_DIR="$go_cache" JIDU6111_NO_ROOTFS_CACHE=1 "${cache_args[@]}"
if [[ $ccache == 1 && -x $openwrt/staging_dir/host/bin/ccache ]]; then
    printf 'Native compiler cache statistics (cumulative; may include other builds):\n'
    CCACHE_DIR="$cache" CCACHE_MAXSIZE="$cache_maxsize" CCACHE_CONFIGPATH=/dev/null \
        "$openwrt/staging_dir/host/bin/ccache" --show-stats || echo 'Compiler cache statistics unavailable.'
fi
export CCACHE_DISABLE=1
[[ $(sha256sum < "$openwrt/.config" | cut -d' ' -f1) == "$(<"$workspace/config.sha256")" ]] ||
    fail 'OpenWrt changed the resolved configuration during the build.'
if [[ -n $native_feed ]]; then
    [[ $(bash "$project/scripts/prepare-feeds.sh" --snapshot "$openwrt") == "$(<"$workspace/prepared")" ]] ||
        fail 'Native feed or prepared source changed during compilation.'
fi

shopt -s nullglob
if grep -Fqx CONFIG_EXTERNAL_TOOLCHAIN=y "$openwrt/.config"; then
    cross_tools=("$openwrt"/staging_dir/jidu6111-external-toolchain/bin/aarch64-openwrt-linux-musl-{gcc,ld})
else
    cross_tools=("$openwrt"/staging_dir/toolchain-*/bin/aarch64-openwrt-linux-musl-{gcc,ld})
fi
[[ ${#cross_tools[@]} -eq 2 ]] || fail 'Could not identify the OpenWrt cross-compiler and linker.'
tool_args=()
for tool in gcc ld "${cross_tools[@]}"; do
    version=$("$tool" --version)
    tool_args+=(--tool-version "${tool##*/}" "${version%%$'\n'*}")
done
PATH="$openwrt/staging_dir/host/bin:$PATH" "${guard[@]}" python3 -B "$collector" collect \
    --openwrt "$openwrt" --output "$artifacts" --commit "$commit" "${tool_args[@]}"
"${guard[@]}" python3 -B "$project/scripts/package_build.py" archive "$openwrt" "$artifacts/release-manifest.json" "$scratch/sdk"
printf '%s\n' "$build_id" > "$workspace/completed-build.tmp"
mv -T -- "$workspace/completed-build.tmp" "$workspace/completed-build"
fi
mv -nT -- "$artifacts" "$output"
[[ ! -d $artifacts ]] || fail "Output appeared while building: $output"
printf 'Verified build assets are ready at %s\n' "$output"
