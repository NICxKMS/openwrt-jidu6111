# Packages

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

Verify the router SSH host key independently and add it to known hosts. Configure authorized root SSH key authentication; load an encrypted SSH key into an agent when necessary.

From the repository on your computer:

```sh
make install-packages ROUTER=192.168.50.1
```

Replace the address with your router's IP. The launcher reads firmware identity, selects the matching managed release (preferring Stable when it matches), verifies the assets and serves the feed privately through an SSH tunnel. It opens a local browser dashboard. Review dependency changes and confirm each operation. The installer does not rewrite the router's configured repositories.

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

Before upgrading, export the package list using the dashboard. Back up service settings and data separately. After boot, restore the list to queue available missing requested packages. Inspect unavailable names and the proposed queue. The list stores package names, not executable APKs, configuration, version pins or databases.

## Build packages without rebuilding firmware

For maintained optional recipes, follow the strict exact-base workflow in [supplements.md](supplements.md). General package updates below retain the existing compatible-upgrade mode.

Choose the managed channel and the firmware maintainer’s EC private signing key whose public-key fingerprint matches the selected firmware. Use a new output directory with an existing parent:

```sh
make package PACKAGE=luci-app-adguardhome CHANNEL=development \
  SIGNING_KEY=/private/firmware.pem OUTPUT=/linux/path/adguard-apks
```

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

Keep the exact Stable and Development SDKs and recovery feeds. Use `make prune-sdk` to preview eligible SDK cleanup and `make prune-sdk APPLY=1` to remove only eligible archives. Use `KEEP_FAILED=1` for package build diagnosis; the retained workspace does not retain the private-key symlink.

## AdGuard Home first-run setup

The pinned recipe restricts the unconfigured web setup listener to router loopback on port 3000. After installing the matching signed supplement, use an authorized SSH tunnel:

```sh
ssh -N -L 127.0.0.1:3000:127.0.0.1:3000 root@192.168.50.1
```

Open `http://127.0.0.1:3000` on the computer while the tunnel is running. Select an appropriate management binding and DNS port during setup. Keep dnsmasq for DHCP and avoid conflicts between DNS listeners. Restrict administrative access to trusted networks. The loopback restriction applies to the unconfigured setup wizard; subsequent listeners follow the service configuration.

The [patch catalog](patches.md) also documents collectd's shared RRD mutex and the other package-level changes.

## Manual and offline installation

To extract a verified release feed into an existing directory:

```sh
python3 scripts/release_feed.py download --router 192.168.50.1 \
  --output /linux/path/downloads
```

The tool writes a `feed/` subdirectory. It checks the read-only firmware marker, board, target, architecture, complete kernel package version, public-key fingerprint and asset digests. If no exact managed release matches, do not substitute a newer feed.

### Legacy releases and local feeds

Stable v1.0.0 uses the legacy release format and predates the managed build marker. Download its original APK feed archive and `SHA256SUMS` from the [release page](https://github.com/NICxKMS/openwrt-jidu6111/releases/tag/v1.0.0). Verify the archive against its published checksum, extract it, and locate the directory containing `packages.adb` and the APKs. Use that exact known matching feed:

```sh
python3 scripts/install-packages.py --router 192.168.50.1 \
  --feed /linux/path/to/extracted/packages
```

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
