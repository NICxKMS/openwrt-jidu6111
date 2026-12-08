# Build firmware locally

[Contributing](../CONTRIBUTING.md) · [All guides](README.md)

This guide is for developers. To install a published image, use the [installation guide](user/installation.md); no compilation is needed.

## Requirements

Use x86-64 Linux (including WSL2), Ubuntu/Debian build dependencies, Git, Python with tarfile.data_filter support (3.10.12+, 3.11.4+, or 3.12+) for native feeds and prebuilt Go, and a Linux filesystem. Keep source paths simple and free of spaces. Build as a normal user. The dependency installer uses sudo.

Check host free space, available RAM and CPU before starting. The existing [local space advisory](../scripts/local-space.sh) uses these estimates of free disk space, not hard minimums or total workspace sizes:

| Build state | Firmware build | Source preparation |
| --- | ---: | ---: |
| General | 25 GiB | 16 GiB |
| External toolchain configured | 10 GiB | 6 GiB |
| Suitable retained compiler and kernel outputs | 2 GiB | 2 GiB |

Actual needs vary with cached state, downloads, SDKs and selected packages. Leave additional headroom for retained assets. The live reserve/inode guard remains authoritative; the planning estimate is advisory.

Install Git if needed, clone the repository and run the commands below from its root. The generated `openwrt/` checkout is created by source preparation; permanent changes belong in tracked `sources/`, `config/` or tooling, not that generated checkout.

```sh
git clone https://github.com/NICxKMS/openwrt-jidu6111.git
cd openwrt-jidu6111
```

```sh
make host-deps
make feeds
make configure
make build
```

For release output, follow [release operations](release-operations.md) instead of compiling an additional experimental tree.

## Configuration and inputs

The single [canonical configuration](../config/jidu6111.diffconfig) selects both radio profiles, the base system and optional APKs. `make feeds` prepares the immutable OpenWrt source, applies the overlay and installs the pinned packages, LuCI and routing feeds. The separately released monitor APKs are not built into this feed. The source pin, overlay and toolchain layer digests are maintained in [sources](../sources/).

| Command | Purpose |
| --- | --- |
| `make source` | Prepare the pinned OpenWrt tree |
| `make feeds` | Prepare sources and feeds |
| `make configure` | Resolve the canonical configuration for both variants |
| `make configure BUILD_RADIO=dual-band` | Select dual-band only |
| `make configure BUILD_RADIO=wcss-off` | Select memory-optimized 5 GHz-only firmware |
| `make configure OPTIONAL_PACKAGES=0` | Local firmware check without explicitly selected feed-only APKs |
| `make menuconfig` | Customize the local experimental configuration |
| `make download` | Prefetch source archives |
| `make build` | Compile the configured tree |

For a local firmware compilation check, use `make configure OPTIONAL_PACKAGES=0` then `make build`. This removes explicit modular feed selections from the configuration seed; native Kconfig still resolves necessary dependencies. It does not change the tracked canonical configuration. Use a suitable existing experimental checkout, not the sealed release workspace. Changing an existing configuration can require native cleanup; do not switch a compatible warm build back and forth solely for testing. Return to the normal configuration with `make configure`. The release builder always uses the canonical package selection and produces its required signed feed. AdGuard and Router Monitor APKs remain independent, on-demand builds.

Host tools and GCC 15.3.0/musl are imported from pinned official OpenWrt OCI layers without a container runtime. The importer checks SHA-256, byte size, toolchain source identity and compiler version. Native Make validates preparation stamps. If a pin cannot be verified or the compiler recipes are incompatible, stop and review the pins rather than substituting another compiler.

## Defaults and persistent storage

| Setting | Value |
| --- | --- |
| Parallel jobs | 8 (`JOBS=N` overrides) |
| Native logging | `V=w` (progress and warnings, no verbose compiler commands or per-package logs; explicitly use `V=s` for diagnostics) |
| Local compiler cache | Enabled by `make configure` (`CCACHE=0` disables) |
| Compiler cache policy | Content-based compiler identity, compression, 4 GiB managed trial limit |
| Native intermediate retention | AUTOREMOVE enabled for normal firmware builds; disabled for reusable supplemental SDK groups |
| Extra rootfs cache | Disabled; `ROOTFS_CACHE=1` opts in |
| Release compiler cache | Enabled by default; `RELEASE_CCACHE=0` selects an uncached reference build |

Default paths (relative to `XDG_STATE_HOME`, or `~/.local/state`):

```text
jidu6111/
  ccache/             Persistent compiler cache
  builds/
    downloads/        Source archives, official layers, Go modules/actions, verified release assets
    current/          Canonical release workspace
    sdk/              SDK archives by build ID
    recovery/         Verified release recovery assets
    build.*/          Disposable independent builds
    package-sdk-cache/ Reusable native supplemental SDK groups
    package.*/        Disposable package output/verification workspaces
```

Local native feed preparation requires `umask 022`; the sealed firmware launcher sets it automatically after validating its private build root. Conflicting feed recipe links must actually be absent before a prepared source tree can be sealed.

The experimental checkout uses its own `openwrt/` tree. Override `JIDU6111_BUILD_ROOT` to choose a release workspace. The shared download cache defaults to the account-wide `${XDG_STATE_HOME:-$HOME/.local/state}/jidu6111/builds/downloads`, independently of the build root. Override `JIDU6111_DOWNLOAD_CACHE` to retain a previously populated custom cache or choose another shared location. No existing cache is moved automatically. Existing shared download directories must be private and account-owned (mode 0700); inspect and repair legacy permissions explicitly before using them. The builders do not silently change existing directory permissions. Override `JIDU6111_CCACHE_DIR` for the shared native compiler cache; use an account-owned simple absolute path outside the checkout and release build root. The compiler cache must not contain or overlap the checkout, build root or shared downloads, and must not be writable by other accounts. The cache survives local cleanup and workspace replacement. All managed builders use the same download-directory validation; keep downloads separate from disposable native workspaces and exact release SDK/recovery directories. Download writers are serialized. `JIDU6111_OPENWRT_REFERENCE` can point to a complete OpenWrt checkout to reuse available Git objects when preparing sources.

Example:

```sh
make configure
make build JOBS=8
make storage-report
```

The build-space guard checks free space and available inodes during compilation, including the actual configured local compiler-cache filesystem. `make storage-report` also warns below 20 GiB of available build-filesystem space; this is advisory only. Corrupt, account-owned regular official-layer cache entries are reacquired once per invocation and replaced only after matching the pinned size and SHA-256. Unexpected cache entry types or ownership are refused. Its default reserve is 1536 MiB; set `JIDU6111_RESERVE_MIB` to a value from 256 through 16384 to override it. A reserve violation terminates the guarded build. SDK archive creation uses zstd level 8 with two compression threads. Exact LuCI recipe-version capture uses up to four independent native Make probes after compilation, preserving the same deterministic metadata and limiting additional host CPU use. The log timestamps describe when output arrives; parallel tasks overlap.

## Native optional feed (default release mode)

The combined native buildroot was qualified with 269 APK package names
and the same 199 installed packages, kernel configuration and ABI as the
256-package baseline. The managed Makefile discovers latest stable Vantage, requires its checked-in exact source approval, and automatically
prepares a content-addressed native feed. Experimental AdGuard is selected
by default; use NATIVE_ADGUARD_PROFILE=optimized for the other engine.
A reviewed frozen snapshot can also be supplied explicitly:

    python3 -B scripts/build-supplements.py --prepare-feed-only --output /private/native-feed
    make build-firmware COMMIT=FULL_SHA SIGNING_KEY=/private/key.pem \
        OUTPUT=/private/new-firmware NATIVE_FEED=/private/native-feed

Use the current committed launcher revision. For qualification, set
JIDU6111_BUILD_ROOT to a new private workspace and use a test-only key;
the existing shared downloads and ccache remain available. The frozen
snapshot stays outside the build root and is copied using native src-cpy.
The launcher checks recipe identity, preserves all existing module and
installed selections, uses verified prebuilt Go, runs native download, and
records the downstream recipe and compiler provenance in build information.

Retain the exact SDK archive: it contains physical downstream recipes and
frozen LuCI version metadata. Its restored native Go configuration does not
inherit an obsolete build-host path. Reconstructing a missing native-feed
SDK from release metadata alone is not supported yet. Existing firmware
release mode remains available with NATIVE_FEED=0; changing launcher
inputs or the frozen native feed requires an independently qualified
workspace rather than rewriting the old compatibility seal.

The experimental AdGuard engine is the default canonical optional package.
Optimized remains a separately selectable alternative. This is the owner’s
profile choice, not a claim that independent experimental runtime qualification
has passed. Never put both daemon versions into one canonical update feed.
The standard Make entrypoint defaults to native; historical reconstruction
continues to use the explicit low-level launcher and retained exact SDK.

## Incremental compilation

Use native Make stamps and the persistent compiler cache instead of deleting generated objects on every run.

The managed release builder enables native compiler caching by default.
Use `RELEASE_CCACHE=0` (or `--ccache 0` on the launcher) for an uncached
reference. This is a host build setting, not a new firmware configuration: the native OpenWrt compilation invocation selects its
existing compiler wrappers and the shared cache, while the resolved
Kconfig, Go cache namespace, SDK reconstruction and firmware identity
checks remain unchanged. The disk guard also monitors the cache filesystem. Release qualification disables ccache BASEDIR path rewriting: the compiler retains its existing prefix maps, including header paths used by __FILE__. This trades some cross-workspace cache hits for reproducibility. Both local and release builds trial a 4 GiB compiler-cache capacity (`CCACHE_MAXSIZE=4Gi`); override it with native ccache size syntax, for example `make build CCACHE_MAXSIZE=2Gi`. This is a host cache limit, not a firmware Kconfig change. The native source patch retains its fallback for direct unmanaged OpenWrt invocations. Successful managed release builds report cumulative native ccache statistics when the native tool is available. These statistics may include previous or concurrent builds; counters are not reset. Measure cache eviction and warm-build performance before increasing the trial limit.
Controlled uncached, cold-cache and warm-cache builds at the same absolute
path matched all 256 APK payloads and both normal kernels. Both radio
filesystem and recovery comparisons matched except the unique build marker
and corresponding recovery GNU build ID. A cold cache costs time to populate;
warm compatible builds benefit from reuse. Historical exact SDK reconstruction
remains uncached. Do not bypass native input seals or cleanup checks to force reuse of
an older launcher workspace; use a separate root if compatibility is not
established. Re-run `make configure` after a source refresh.

The local firmware/package entry points and the sealed firmware builder use
persistent Go action caches keyed by the prepared source seal, normalized
resolved configuration and host tool versions. Matching independent
firmware workspaces therefore reuse compatible Go actions even when their
output paths differ. Supplemental SDK builds use an exact SDK namespace
(and isolate explicit dependency overrides). Native release firmware
workspaces remain bound to their signing identity, because their trust
key is embedded in the image; the full native tree is not interchangeable
across firmware signing keys. Release C/C++ compiler caching is enabled by default. Different build roots use the same account-wide download cache by default; if overriding it, use the same explicit path for matching builds.

Incremental reuse depends on the effective source, configuration and retained build state. Compare cold and warm builds separately; record cache state, jobs, wall time, aggregate memory and disk use. GNU time maximum RSS is not aggregate parallel-build memory.

GitHub CI classifies changes conservatively as documentation, host tooling, configuration or full patch preparation. All classes run repository tests and syntax checks. Known host-only changes also run native image-tool tests without re-preparing firmware sources. Configuration changes verify both profiles, package selection and the official compiler. Unknown paths, deletions and renames receive full native preparation. The required PR/push gate fails if an expected job is skipped or fails.

Hosted runners may reuse exact-pin Git objects and verified compressed OCI layers, but never mutable build or staging trees. Fresh workspaces still verify the source, apply overlays, regenerate configuration and validate native tools. Release publication does not consume these caches. Manual dispatch supports the check class, full verification (including the existing `patch_apply` option), and cache bypass for fresh benchmarks. Manual checks use a separate gate name and cannot substitute for required PR/push checks.

The source refresh checks the sealed checkout, prepares the requested source pin independently, applies downstream patches and compares effective Git trees by content and mode. The cleanup level depends on the changed inputs:

| Change | Cleanup policy |
| --- | --- |
| Identical effective source, documentation, independently verified unrelated target data | No explicit native clean |
| Qualcomm BE DTS/patches, mac80211 patches, base-files runtime changes | Native `clean` |
| Generic kernel/header/version and recognized compiler/libc/binutils recipe changes | Native `targetclean` |
| Shared build-system, host-tool or unclassified changes | Native `dirclean` |

Other targets' build scripts can affect metadata scanning; independence is checked, not assumed. Feed pin/patch changes and incompatible preparation or host inputs require separate preparation. A sealed workspace advances only to descendant commits; an interrupted refresh requires inspection or resumption. Never overwrite local edits or force incompatible build objects into a signed feed.

Canonical additive userspace package selections can retain target state. Removals and kernel-related changes clean target outputs. For incompatible non-package configuration changes, export needed outputs and run `make clean-local FULL=1` before configuring. Clean incompatible outputs after manual menuconfig changes as well.

## Output and troubleshooting

Images, manifest and native checksums are under `openwrt/bin/targets/qualcommbe/ipq95xx/`. APKs are under the build's package output directories. Verify native output:

```sh
(cd openwrt/bin/targets/qualcommbe/ipq95xx && sha256sum -c sha256sums)
```

For a failure, inspect the first actionable diagnostic. Use eight jobs normally; if parallel compilation fails because of host memory pressure, address that pressure and retry with four jobs. Use a single verbose job only when isolating a compilation error, rather than as the normal fallback:

```sh
make build JOBS=4
# For an isolated compiler diagnostic, if needed:
make build JOBS=1 V=s
```

`V=s` also works with `make build-firmware` and `make package`, including channel-specific SDK builds. Their direct script entrypoints accept `--verbosity s`. The default is warning mode; do not enable persistent per-package logs.

Keep the configuration, source commit, compiler identity, complete error context and disk/memory observations with bug reports. A successful build does not prove hardware functionality or reproducibility across independent builds.

## Storage maintenance

| Command | Action |
| --- | --- |
| `make prune-package-cache` | Preview generated SDK groups; specify `CACHE_GROUP=<id> APPLY=1` to remove one |
| `make storage-report` | Show workspaces, downloads, compiler cache and SDKs |
| `make clean-local` | Remove experimental target outputs; retain source, host tools and compiler cache |
| `make clean-local FULL=1` | Also remove native host/toolchain build state; retain external compiler cache |
| `make cleanup` | Preview disposable release/package workspace cleanup |
| `make cleanup APPLY=1` | Remove eligible listed workspaces |
| `make cleanup PRIMARY=1` | Include canonical workspace in preview |
| `make prune-sdk` | Preview eligible retired-release SDK removal |

Firmware updates use the existing native source/configuration transition: incompatible target objects are removed using native clean levels, unchanged host tools and compatible inputs are retained, and successful disposable builds remove their generated workspace. Marked abandoned scratch is reaped automatically. Retired SDK archives and recovery copies are not blindly deleted by a successful firmware build: the installed router, Stable, Development and unpublished candidates can require different exact SDK identities. Use the existing retirement and cleanup previews for those cases.

Export needed images and APKs before cleaning. Use `PRIMARY=1 APPLY=1` only after inspecting the preview and preserving needed release assets. Cleanup checks ownership and locks; shared downloads, persistent compiler cache, SDKs and recovery assets are not ordinary scratch. Keep irreplaceable keys and recovery files backed up outside WSL.

The build and package commands automatically clean eligible unlocked disposable scratch. `KEEP_FAILED=1` retains failed disposable builds for diagnosis. Use the [release guide](release-operations.md) for canonical release workspaces and [package guide](packages.md) for SDKs.
