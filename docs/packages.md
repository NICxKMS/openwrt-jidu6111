# Package development and reference

For ordinary installation, start with the [user package guide](user/packages.md). This page covers compatibility, installer behavior, SDK builds and manual recovery.

## Package selection

The base image contains essential networking, web management, SSH, recovery and hardware support. Optional packages are distributed as signed APKs, rather than installed automatically.

| Need | Package examples |
| --- | --- |
| Traffic shaping | `luci-app-sqm` |
| VPN | `luci-proto-wireguard`, `kmod-tun` |
| DNS filtering and privacy | `luci-app-adblock-fast`, `luci-app-https-dns-proxy` |
| Monitoring | `luci-app-nlbwmon`, `vnstat2`; Nicx Monitor from its separate signed releases |
| Diagnostics | `iperf3`, `ip-full`, `htop` |
| Extra hardware | `kmod-usb-net-rtl8152`, `kmod-usb-net-asix-ax88179`, `kmod-usb-storage-extras`, `kmod-fs-ntfs3` |

AdGuard Home, collectd/RRD statistics and disk utilities such as blkid, dosfstools and fdisk are available through on-demand SDK compilation. AdGuard Home requires Go compilation. The supported feed set is packages, LuCI and routing; trusted additional recipes can be supplied explicitly.

## Install packages with the browser dashboard

Follow the [user guide](user/packages.md#open-the-package-dashboard) for computer setup, SSH authentication, launching the dashboard and performing transactions. The installer reads firmware identity, selects the matching managed release (preferring Stable when it matches), verifies artifacts and serves the feed privately through an SSH tunnel. It does not rewrite the router's configured repositories.

The dashboard provides:

| View | Purpose |
| --- | --- |
| Discover | Recommended networking features, with search across the package catalog |
| All packages | Software catalog with categories, search, availability and an explicit supporting-package filter |
| Installed | Packages reported by the connected router |
| Updates | Review one explicitly selected newer version confirmed by native APK, including supporting components |
| Activity | Review exact versions and dependencies, confirm, follow results and inspect session history |
| Backup | Export requested package names and preview restoration |
| Router | Last checked device identity, repository, memory and writable storage |

Select user-facing software rather than its libraries or service components. Supporting packages (including named dependencies and common internal package families) are hidden by default. Enable **Show supporting packages** to inspect them or explicitly queue a component when necessary. Useful standalone hardware drivers and diagnostics remain visible. The classification is a browsing heuristic, not an APK solver. Direct named references do not resolve virtual providers or version constraints. Installed package details distinguish APK world entries (which include firmware defaults) from packages not explicitly requested, when the world list is readable.

APK resolves dependencies for the complete selection. Review separates requested and automatic changes, excluding already satisfied dependencies. The installed-size estimate is the full size of the affected packages, not the net storage change.

Use the review action to inspect the APK simulation. The plan expires after five minutes and is checked again before execution. Duplicate submissions of an accepted plan return its recorded transaction within the session. Installation and update operations use the same transaction engine as the terminal installer. Close or refresh the browser without closing the running WSL installer if a transaction is active. The browser refreshes its installed inventory after every transaction, including immediately completed transactions, before admitting new changes. An uncertain result blocks further changes; when the APK exit status is unavailable, inspect the router and restart the installer only after confirming the package manager has stopped. A refreshed inventory alone cannot prove that an interrupted transaction finished safely.

Activity retains up to 20 jobs for the session and can export a receipt or bounded APK log. Avoid concurrent external package operations; they can change state between simulation and execution.

The installer uses native web modules, local assets and the Python standard library. For optional local browser regression testing with an existing Puppeteer installation, run:

```sh
PUPPETEER_MODULE=/path/to/puppeteer node scripts/tests/dashboard_browser.mjs
```

This test uses a synthetic local router fixture, not live SSH or package installation.


| Option on `scripts/install-packages.py` | Purpose |
| --- | --- |
| `--router ADDRESS` | Target an authorized router |
| `--channel stable` / `development` | Choose a managed channel explicitly |
| `--feed DIRECTORY` | Use a verified extracted local feed |
| `--supplement DIRECTORY` | Include a matching supplemental feed; repeat as needed |
| `--terminal` | Use the numbered terminal menu |
| `--no-browser` | Print the local dashboard URL |

The [backup and restore guide](user/packages.md#back-up-and-restore-packages) covers the user workflow. The export stores requested package names, not executable APKs, configuration, version pins or databases.

## Build packages without rebuilding firmware

For maintained optional recipes, follow the strict exact-base workflow in [supplements.md](supplements.md). General package updates below retain the existing compatible-upgrade mode.

Choose the managed channel and the firmware maintainer’s EC private signing key whose public-key fingerprint matches the selected firmware. Use a new output directory with an existing parent:

```sh
make package PACKAGE=luci-app-adguardhome CHANNEL=development \
  SIGNING_KEY=/private/firmware.pem OUTPUT=/linux/path/adguard-apks
```

The example above builds the stock feed LuCI app. For the maintained AdGuard Home settings app, use the pinned recipe materialization and exact-base instructions in [supplements.md](supplements.md).

Use `CHANNEL=stable` for the production build or `CHANNEL=development` for the candidate. Optionally specify `TAG` alongside the required `CHANNEL` to select an exact managed release. `RECIPE=/absolute/path/to/package` supplies a trusted new or updated OpenWrt recipe. Assign changed installable package bytes a new version or release; custom LuCI recipes need an explicit package version. Isolated test-key qualification is not an installable artifact. Prepare required supplements before installing the target firmware.

If a trusted external package also needs a recipe absent from the pinned feeds, use the same SDK builder directly with repeatable `--dependency-recipe NAME=PATH`. Both recipes are copied into the private disposable workspace, and only the requested package and its required new APKs are emitted. Entirely new local recipes use native package metadata regeneration without a redundant feed refresh. Replacing a previously indexed recipe still refreshes the feed indexes. For example, after reviewing and pinning an upstream controller and its companion recipe:

```sh
python3 -B scripts/package_build.py build --channel development --jobs 8 \
  --key /private/firmware.pem --output /linux/path/autorate-apks \
  --recipe /trusted/recipes/sqm-autorate \
  --dependency-recipe lua-vstruct=/trusted/recipes/lua-vstruct sqm-autorate
```

Invalid local recipe paths and existing output directories are rejected before SDK preparation. In ordinary trusted builds, the signing key must match the selected release manifest before its build information and feed are downloaded. Isolated exact-base qualification instead verifies the canonical public key and uses a distinct test signing key; see [supplements](supplements.md). This example does not select or install a controller in firmware. Use the actual reviewed recipes and verify their declared dependencies, package versions and init behavior before installing.

In general compatible-upgrade mode, the builder selects the exact firmware build ID and matching SDK, reconstructing it from the release's pinned source and configuration when necessary. Strict exact-base qualification requires the retained SDK and does not reconstruct it. The SDK contains the exact compiler and LuCI version metadata. The compiler and generated paths are relocated during extraction. The disposable workspace compiles the selected package and required dependencies, without assembling firmware images. A supplied recipe changes only the disposable SDK tree.

Ordinary trusted builds output signed APKs, `packages.adb` and `firmware.json`, which identifies the target firmware and asset digests. Isolated qualification outputs test-key artifacts and `qualification.json` instead, never an installable receipt. Dependency verification is performed against the canonical signed index. The final supplemental subset must also resolve alongside all base firmware package names and the exact kernel package version. The verifier checks concrete APK installation actions so a virtual provider cannot silently replace a required base package. This prevents an incompatible dependency from requiring removal of a base package or replacement of the kernel; compatible package upgrades remain possible and require review on the router. Runtime compatibility requires separate testing. Packages requiring unavailable kernel options or incompatible firmware libraries need a new firmware build.

Install a supplemental feed alongside the canonical feed:

```sh
python3 scripts/install-packages.py --router 192.168.50.1 \
  --supplement /linux/path/adguard-apks
```

Matching supplemental builds use reusable native SDK groups, including
test-key qualification and the authorized release-key build. A signer
change invalidates packaged outputs, not compiled objects; native Make
recreates the signed APKs and the usual feed checks run again. The two
AdGuard Home profiles share one SDK, with separate retained build trees.
Packages using the same pinned SDK recipe graph share its native workspace.
Switching the selected package discards its previous packaged outputs, not
compiled state. Different external recipe/dependency graphs stay isolated.
Base-package upgrades
continue to use isolated workspaces.

The Go module and compilation caches survive disposable workspaces. Immutable
release manifests, build information and canonical feed archives are reused
only after matching the current GitHub asset size and SHA-256 digest.
Use the same build root for retained native SDK objects; different build roots still share the default account-wide download cache. Use the same optional
`JIDU6111_GO_BOOTSTRAP` for matching builds. See the
[AdGuard Home build guide](../sources/supplements/adguardhome/README.md)
for the paired build command. Inspect retained groups with
`make storage-report`. Use `make prune-package-cache` for a size and ID
preview, then `make prune-package-cache CACHE_GROUP=<id> APPLY=1` to remove
one inactive group. This leaves exact SDK archives, feeds and downloads intact.

Keep the exact Stable and Development SDKs and recovery feeds. Use `make prune-sdk` to preview eligible SDK cleanup and `make prune-sdk APPLY=1` to remove only eligible archives. Use `KEEP_FAILED=1` for package build diagnosis; the retained workspace does not retain the private-key symlink.

## Local package update

For the verified local firmware (rather than a GitHub channel), use:

    make update-package PACKAGE=NAME RECIPE=/trusted/updated-recipe \
        SIGNING_KEY=/private/firmware.pem OUTPUT=/private/new-package-feed

PACKAGE_BASE defaults to the local outputs/firmware alias; override it for
the exact firmware actually installed. The exact-base SDK and native APK
solver preserve installed base versions. ccache is enabled, and known Go
packages use verified prebuilt Go. The recipe must assign a fresh package
version/release unless it is a distinct engine alternative. The output is
a signed supplemental feed, not a new firmware image or an installation.
The command uses the qualified native path when the recipe and exact base
match; otherwise it uses the retained exact SDK. Independent monitor
release policy is unchanged.

### Native asset-only updates (qualified)

For changed Vantage recipes whose native Makefile contract is unchanged
except the version/release, use the native-first dispatcher:

    python3 -B scripts/update-package.py --recipe /trusted/updated-recipe \
        --key /private/firmware.pem --output /private/new-package-feed luci-theme-vantage

The exact matching current firmware buildroot and its verified retained SDK archive are required. A higher package
version/release is required. Compilation and packaging use native OpenWrt
targets and an isolated APK output directory. The original recipe, source
seal, resolved configuration and original APK hashes must verify again
before the separate signed update feed is exposed. For related packages,
repeat --also-package NAME=RECIPE. All selected compatible native roots build
in one native dependency graph; all subset and combined solver checks must
pass before the collection directory is published. No firmware images or SDK
archives are regenerated. Other recipe/build contracts use the exact-base
SDK, or select --sdk explicitly. An unsuccessful native attempt never
silently falls back to another builder. An interrupted update leaves a
durable journal; recover it explicitly with:

    python3 -B scripts/update-package.py --recover

Recovery refuses to overwrite unrecognized recipe edits or ignore modified
canonical APKs. Do not remove the journal before recovering the original.
The make update-package target now calls this same dispatcher. For the
previously built workspace, scripts/reconcile-update-entrypoint.py verifies
the exact old and new input identities and permits only the reviewed
host-only Makefile transition. Its default mode is read-only; --apply
records the transition and replaces the identity markers under build locks.
It does not authorize other source, feed, compiler or configuration changes.
The earlier 316625f Makefile-only reconciliation cannot migrate that workspace
to later native helper revisions. Use an independent managed build root for a
new full build; preserve the existing workspace and its retained SDK.

## Maintained supplemental collection

Build the entire maintained optional collection with one command:

    python3 -B scripts/build-supplements.py --local-base /private/firmware-build \
        --key /private/firmware.pem --output /private/new-collection

For a managed published release, replace --local-base with --channel and
optionally --tag. A retained matching SDK is required. The launcher resolves
the latest stable Vantage release against its checked-in source approval, materializes only the selected AdGuard recipe,
and retains the recipe snapshots and upstream provenance alongside the
verified feeds. Native ccache and verified prebuilt Go are enabled for this
known Go-containing collection; --no-ccache and --source-go retain the
alternatives. --qualification-public-key supports the existing test-key path.
Use --luci-checkout if the exact pinned LuCI Git revision is not in the
persistent firmware checkout.

For an isolated native OpenWrt feed preparation (no signing or compilation), use:

    python3 -B scripts/build-supplements.py --prepare-feed-only --output /private/new-native-feed

The resulting feed/ contains the experimental engine and reviewed optional recipes.
The normal launcher copies the verified snapshot using native src-cpy. Select
--adguard-profile optimized explicitly only if that alternative is wanted.

Only the selected engine is prepared or compiled. The collection is exposed
only after the requested subsets and combined exact-base installation simulation
pass. This supplemental collection is for new or changed packages relative to
the exact base; the canonical native firmware already includes unchanged optional
packages, so do not rebuild those as a collection. Nothing is installed or published.

## Native multi-package compilation (exact-base qualification)

Use the existing SDK builder with repeatable `--also-package NAME OUTPUT` to
select related packages together. Supply every external recipe in the shared
recipe graph using `--recipe` and `--dependency-recipe NAME=PATH`. Native
Kconfig resolves the complete selection and `make package/compile` traverses
one dependency graph restricted to the requested native recipe roots (and
all their native dependencies), rather than rebuilding the SDK default
firmware package selection. The existing APK solver produces and verifies each
requested output feed independently. The graph remains part of native cache
identity; conflicting recipes require separate groups. The historical paired-profile
option is limited to standalone AdGuard outputs; multi-package collections
must select one engine. Normal firmware builds select one engine. Reviewed Vantage asset-only recipe updates
can reuse the collection workspace when all other identities and native recipe
contracts match. Native clean runs for the changed application; package outputs
are regenerated. Native dependency or build-rule changes remain isolated. For an atomic batch, use
`--collection-output DIRECTORY` and name every feed directly beneath that
new directory. The complete collection is verified before a single rename.
Legacy separate output paths are supported but cannot provide a single atomic
rename across distinct directories.

For a verified unpublished firmware directory, use `--local-base DIRECTORY`
with `--exact-base` instead of `--channel`. The complete manifest, assets,
signing identity and retained SDK must match; receipts are labeled
`local-unpublished-<build-id>` and are not published release receipts.

For individual builds, use `--ccache` to opt in to the same shared native Make compiler-cache
settings as firmware builds, with the configured 4 GiB default and the live
space guard monitoring the cache filesystem. No Kconfig mutation or cache
path rewriting is required. Existing single-package commands remain valid.

## Official prebuilt host Go (opt-in qualification)

For the reviewed Go 1.27.4 Linux AMD64 native recipe, the collection launcher
enables prebuilt Go by default. For direct `scripts/package_build.py build` calls,
pass `--prebuilt-go` or set `JIDU6111_PREBUILT_GO=1`.
The official distribution and reviewed native recipe are pinned in
`sources/prebuilt-go.json` and acquired by `prebuilt_go.py` using the existing prebuilt resource verification helpers. The archive is checked by SHA-256 and byte length, cached under
the shared download directory, and its extracted files are checked against
the archive before executing the compiler. Native OpenWrt preparation,
installation, compiler helpers, cross-compilation and APK verification
remain in use. Unlike the source-built OpenWrt host compiler, the official distribution is
not a PIE executable on the reviewed Linux x86-64 host. This is a host
hardening trade-off; native target compilation flags are unchanged.
The historical bootstrap chain, final host compiler compilation and
redundant host source extraction are skipped. The external distribution is a read-only build
input; a native SDK still stages its own installed host tools.

Prebuilt mode has a separate compatibility identity, binds the actual
reviewed Go recipe and integration, and refuses unreviewed recipe versions.
Do not combine it with `JIDU6111_GO_BOOTSTRAP` or external Go recipes.
Use `--source-go` with the maintained collection launcher to build from source.
For direct package-builder calls, omit `--prebuilt-go` and unset
`JIDU6111_PREBUILT_GO`. Prebuilt Go is not enabled by default for unrelated
individual packages. It does not change the firmware's resolved configuration.

## AdGuard Home first-run setup

The [user setup guide](user/packages.md#adguard-home-first-run-setup) covers the loopback wizard, secure access, resolver configuration and recovery. See [supplement lifecycle](supplements.md#adguard-home) and the recipe for the exact service contract.

The [patch catalog](patches.md) also documents collectd's shared RRD mutex and the other package-level changes.

## Manual and offline installation

Follow [save a feed for offline use](user/packages.md#save-a-feed-for-offline-use) for the managed download command. The tool writes a `feed/` subdirectory and checks the read-only firmware marker, board, target, architecture, complete kernel package version, public-key fingerprint and asset digests. If no exact managed release matches, do not substitute a newer feed.

### Legacy releases and local feeds

The [legacy Stable procedure](user/packages.md#legacy-stable-v100) explains download verification, extraction and the local-feed installer command. For managed builds or retired releases see [offline preparation](user/packages.md#save-a-feed-for-offline-use).

For local feeds, the operator establishes the artifact's provenance and exact firmware match before selection; the installer cannot infer a managed release identity from the directory. Native APK signature and dependency checks still apply. A supplemental feed requires a managed build marker; do not mix supplements with the legacy-format Stable feed.

Serve the extracted feed only from a trusted computer on the local network:

```sh
python3 -m http.server 8000 --bind BUILD_HOST_LAN_IP --directory /path/to/feed
# On the router (substitute the real host IP):
apk --repositories-file /dev/null -X http://BUILD_HOST_LAN_IP:8000/packages.adb add luci-app-sqm
```

For offline USB installation, use the matching repositories:

```sh
apk --repositories-file /dev/null \
  -X file:///mnt/usb/canonical/packages.adb \
  -X file:///mnt/usb/supplemental/packages.adb add luci-app-adguardhome
```

Include supplemental repositories only when needed; retain the matching canonical repository. Never bypass signature or dependency verification.

For an experimental local build, select the package with `make menuconfig`, compile with `make package PACKAGE=name` and run `make package-index`. Serve `openwrt/staging_dir/packages/qualcommbe/` so its APK links resolve. Use the key and configuration for that experimental build.

## Monitoring

[Nicx Router Monitor](https://github.com/NICxKMS/openwrt-router-monitor) distributes its telemetry agent and LuCI app independently. Use its compatible signed pair with the installed firmware's exact dependency feed. Artifact verification requires the monitor dependencies, rejects either monitor APK in the firmware inventory or canonical feed, and checks dependency closure while preserving every base version. This validates the firmware feed, not the independent monitor release. Verify the monitor release's API compatibility and signing trust separately; compatible updates need no firmware rebuild.

### Install the independent APK pair

Download both agent and LuCI APKs from the same compatible monitor release and verify their published checksums. Transfer the two files to a temporary router directory. Use the already trusted signing key (or authenticate a separately published key as described below) and the canonical feed for the installed firmware. For example, with the matching feed on USB and the release filenames substituted:

```sh
apk verify /tmp/nicx-telemetry-VERSION.apk /tmp/luci-app-nicx-telemetry-VERSION.apk
apk --repositories-file /dev/null -X file:///mnt/usb/canonical/packages.adb \
  --simulate add --force-non-repository /tmp/nicx-telemetry-VERSION.apk /tmp/luci-app-nicx-telemetry-VERSION.apk
# Inspect the transaction. Stop on signature, dependency or unexpected package changes.
apk --repositories-file /dev/null -X file:///mnt/usb/canonical/packages.adb \
  add --force-non-repository /tmp/nicx-telemetry-VERSION.apk /tmp/luci-app-nicx-telemetry-VERSION.apk
```

The explicit local APK paths are not in the canonical repository index; `--force-non-repository` permits that local-file transaction, not untrusted signatures. Keep the verified pair for recovery. The old 6.18.60 Stable feed lacks coreutils-stat and cannot resolve the current pair without a compatible supplemental dependency. Do not install an unverified key or use `--allow-untrusted`. Follow the monitor guide for enrollment and service configuration.

## Signing and compatibility

The firmware maintainer uses an access-restricted OpenWrt EC APK private key held outside Git and build output. The corresponding public PEM is embedded in the firmware; the manifest records its SHA-256 fingerprint. The package files and repository index are signed. Keep encrypted offline key backups.

The canonical feed and supplemental receipts bind to the exact build. Kernel modules require the complete matching kernel package version, including ABI. Userspace and architecture-independent packages still need compatible dependencies and behavior. An SDK is a compilation input, not an installation prerequisite.

For independently signed feeds, authenticate the publisher's public PEM and exact fingerprint through a trusted channel before adding it to `/etc/apk/keys/`. APK trust grants the signing publisher system-wide package authority. Restrict repository selection and verify signatures. For key rotation, establish trust in the replacement key before distributing packages; keep the recovery feed and public key required for authorized recovery. If a key is compromised, remove its trust and recover from verified artifacts.

References: [OpenWrt SDK](https://openwrt.org/docs/guide-developer/toolchain/start), [APK security model](https://github.com/alpinelinux/apk-tools/blob/master/SECURITY.md).


### Native supplemental workspace reuse

Keep the account-wide downloads and exact SDK archives. The native cache
compatibility epoch is independent of the complete builder SHA-256 recorded
in each receipt; advance the epoch when native preparation, compiler inputs
or build semantics become incompatible. Existing exact SDK, host tools,
bootstrap, recipe, download and provenance checks still apply.

For the paired AdGuard profiles only, a verified application-patch or
numeric APK release update may reuse the existing native workspace at its
original absolute path. Native Make cleans both previous application
profiles and builds the replacement; the unchanged dependency graph,
toolchain, host Go compiler and native Go caches stay available. Changes
to source pins, recipe build commands, dependencies, module patches or
other inputs require an isolated group. Readiness is removed before
transition and restored only after successful native verification. Keep
signed rollback packages; do not preserve a full SDK extraction for every
obsolete application revision. After a verified, normally signed newer
single-application override succeeds, the builder retires older generated
cache groups for that same package, exact SDK and host inputs. Both AdGuard
profiles must have succeeded before retirement. Equal/newer revisions,
other SDKs, other dependency override graphs, qualification builds, active
or unrecognized groups and signed feeds are preserved. Set
`KEEP_SUPERSEDED=1` to retain older generated groups for investigation.

Eight jobs remain the default for paired builds. The explicit four-job
fallback requires a failed native compile and an observed Linux OOM-kill
counter increase. Lock, disk and ordinary deterministic errors are not
automatically retried; rerun with four jobs explicitly if needed.
