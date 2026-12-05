# Local building

## Requirements

Use x86-64 Linux (including WSL2), Ubuntu/Debian build dependencies, Git, Python 3.10+ and a Linux filesystem. Keep source paths simple and free of spaces. Build as a normal user. The dependency installer uses sudo. Allow generous free storage for source trees, target compilation, downloads and SDKs; actual requirements depend on selected packages and retained state.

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
| `make configure BUILD_RADIO=wcss-off` | Select 5 GHz only |
| `make menuconfig` | Customize the local experimental configuration |
| `make download` | Prefetch source archives |
| `make build` | Compile the configured tree |

Host tools and GCC 15.3.0/musl are imported from pinned official OpenWrt OCI layers without a container runtime. The importer checks SHA-256, byte size, toolchain source identity and compiler version. Native Make validates preparation stamps. If a pin cannot be verified or the compiler recipes are incompatible, stop and review the pins rather than substituting another compiler.

## Defaults and persistent storage

| Setting | Value |
| --- | --- |
| Parallel jobs | 8 (`JOBS=N` overrides) |
| Native logging | `V=w` (progress and warnings, no verbose compiler commands or per-package logs; explicitly use `V=s` for diagnostics) |
| Local compiler cache | Enabled by `make configure` (`CCACHE=0` disables) |
| Compiler cache policy | Content-based compiler identity, compression, 2 GB default limit |
| Native intermediate retention | AUTOREMOVE enabled |
| Extra rootfs cache | Disabled; `ROOTFS_CACHE=1` opts in |
| Release compiler cache | Disabled |

Default paths (relative to `XDG_STATE_HOME`, or `~/.local/state`):

```text
jidu6111/
  ccache/             Persistent compiler cache
  builds/
    downloads/        Source archives, official layers and Go modules
    current/          Canonical release workspace
    sdk/              SDK archives by build ID
    recovery/         Verified release recovery assets
    build.*/          Disposable independent builds
    package.*/        Disposable package workspaces
```

The experimental checkout uses its own `openwrt/` tree. Override `JIDU6111_BUILD_ROOT` to choose a release workspace and `JIDU6111_DOWNLOAD_CACHE` for shared downloads. Override `JIDU6111_CCACHE_DIR` for the local compiler cache; use an account-owned simple absolute path outside the checkout and release build root. The cache survives local cleanup and workspace replacement. Download writers are serialized. `JIDU6111_OPENWRT_REFERENCE` can point to a complete OpenWrt checkout to reuse available Git objects when preparing sources.

Example:

```sh
make configure
make build JOBS=8
make storage-report
```

The build-space guard checks free space and available inodes during compilation. Its default reserve is 1536 MiB; set `JIDU6111_RESERVE_MIB` to a value from 256 through 16384 to override it. A reserve violation terminates the guarded build. SDK archive creation uses zstd level 8 with two compression threads. Exact LuCI recipe-version capture uses up to four independent native Make probes after compilation, preserving the same deterministic metadata and limiting additional host CPU use. The log timestamps describe when output arrives; parallel tasks overlap.

## Incremental compilation

Use native Make stamps and the persistent compiler cache instead of deleting generated objects on every run. Re-run `make configure` after a source refresh.

Measured WSL validation on 2026-11-30 (eight jobs, shared download cache): the initial efficient observability build took 32m 17.77s, while a descendant containing only host-side tooling and documentation changes took 1m 45.86s using the same retained native workspace. The latter included new images, a signed feed, and an archived SDK; the resolved kernel configuration and base package inventories were identical and independently verified. This demonstrates compatible incremental reuse, not a cold-build speedup or a guarantee for kernel/recipe changes. The reported GNU time maximum RSS is per-process/child maximum, not total parallel-build RAM. Eight jobs remains the standard build setting.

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

For a failure, inspect the first actionable diagnostic and retry with fewer jobs and verbose output:

```sh
make build JOBS=1 V=s
```

The same `V=s` override works with `make build-firmware` and `make package` (including channel-specific SDK builds); direct script calls accept `--verbosity s`. Without an override all three use warning mode. Do not enable persistent per-package logs.

Keep the configuration, source commit, compiler identity, complete error context and disk/memory observations with bug reports. A successful build does not prove hardware functionality or reproducibility across independent builds.

## Storage maintenance

| Command | Action |
| --- | --- |
| `make storage-report` | Show workspaces, downloads, compiler cache and SDKs |
| `make clean-local` | Remove experimental target outputs; retain source, host tools and compiler cache |
| `make clean-local FULL=1` | Also remove native host/toolchain build state; retain external compiler cache |
| `make cleanup` | Preview disposable release/package workspace cleanup |
| `make cleanup APPLY=1` | Remove eligible listed workspaces |
| `make cleanup PRIMARY=1` | Include canonical workspace in preview |
| `make prune-sdk` | Preview eligible retired-release SDK removal |

Export needed images and APKs before cleaning. Use `PRIMARY=1 APPLY=1` only after inspecting the preview and preserving needed release assets. Cleanup checks ownership and locks; shared downloads, persistent compiler cache, SDKs and recovery assets are not ordinary scratch. Keep irreplaceable keys and recovery files backed up outside WSL.

The build and package commands automatically clean eligible unlocked disposable scratch. `KEEP_FAILED=1` retains failed disposable builds for diagnosis. Use the [release guide](release-operations.md) for canonical release workspaces and [package guide](packages.md) for SDKs.
