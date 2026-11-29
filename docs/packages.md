# Building and trusting APK packages

## Build and install

Use the feed for the exact installed build. Before running the helper, verify the router’s SSH host key through a trusted channel and add it to your known hosts. Set up authorized SSH key authentication for `root`. If your key has a passphrase, load it into an SSH agent. Open the browser-based installer from WSL:

```sh
make install-packages ROUTER=192.168.50.1
```

It automatically selects the matching managed Stable or Development feed, serves it privately through an SSH tunnel, and opens the local dashboard. Review dependency changes before confirming installs or single-package updates. Use `--no-browser` on the Python launcher to print the URL, `--terminal` for the numbered menu, or `--feed /path/to/extracted-feed` to use a verified matching local feed. No router-side package server or web app is required.

Before sysupgrade, use **Export package list** in the dashboard to save APK's requested package names without old version pins. Also save configuration and service data separately. After upgrading, **Restore package list** queues available missing packages; unavailable names are shown rather than installed from a wrong feed. Review and confirm the queue. Built-in packages already installed are skipped. The profile is not a backup of APKs, credentials, package configurations or data.

Alternatively, download and unpack the matching active release feed on your computer.

```sh
python3 scripts/release_feed.py download --router ROUTER_ADDRESS --output /path/to/existing-directory
```

The helper writes a `feed/` subdirectory. It matches the read-only firmware marker, board, target, architecture, full kernel APK version and installed public key. It checks the release and file digests. When an exact build is unavailable, use the original verified local feed. For the temporary v1.0.0 transition, download the [signed APK feed from Stable v1.0.0](https://github.com/NICxKMS/openwrt-jidu6111/releases/tag/v1.0.0). Verify the archive against the release's `SHA256SUMS`, extract it, and serve its `packages/` directory as the feed. Replace any saved branch-based repository URL with the verified local feed.

Serve the matching feed from a trusted local system or copy it to the router for offline use. APK verifies repository and package signatures using the installed key.

```sh
python3 -m http.server 8000 --bind BUILD_HOST_LAN_IP --directory /path/to/feed
# On the router
apk --repositories-file /dev/null -X http://BUILD_HOST_LAN_IP:8000/packages.adb add luci-app-sqm
```

For offline installation, use an extracted feed directory and `-X file:///mnt/usb/feed/packages.adb`. Keep the full kernel ABI for kernel-dependent packages. Architecture-independent and userspace packages can be compatible across builds when their dependencies and runtime behavior permit it.

Compile for the exact published build without assembling firmware. Choose an APK that is absent from the canonical feed, or bump the release of a compatible local recipe.

```sh
make package PACKAGE=htpdate CHANNEL=stable SIGNING_KEY=/private/firmware.pem OUTPUT=/linux/path/stable-apks
make package PACKAGE=luci-app-example CHANNEL=development SIGNING_KEY=/private/firmware.pem OUTPUT=/linux/path/dev-apks
```

Use `TAG` for an exact release and `RECIPE=/path/to/package` to build a trusted updated or new OpenWrt recipe against that firmware. Existing recipes are replaced only inside the disposable SDK; the caller's checkout and the firmware's pinned sources are not changed. Bump the package version or release for changed bytes. LuCI SDK archives retain the exact Git-derived source, translation and branch versions without retaining Git history. For a custom LuCI recipe, set an explicit `PKG_VERSION` and bump it or its release for changed bytes. SDK archives created before version capture must be moved aside and reconstructed from the exact managed release; the builder refuses to silently fall back to timestamp-based versions. The command uses the release-specific local SDK archive. It reconstructs an absent archive from the pinned firmware sources and closes over native package dependencies. A first reconstruction restores the pinned official compiler and prepares kernel objects (older managed native-compiler firmware may require native compilation). External-toolchain SDK archives include the exact compiler bytes and relocate the generated OpenWrt configuration and wrappers on extraction; they do not depend on the original build directory. Later requests unpack the compact SDK into scratch and compile only the selected package and its required dependency recipes. The SDK archives are indexed by firmware build ID, so exact-byte promotion keeps using the same SDK. Keep the active Stable and Development SDKs backed up as needed. `make prune-sdk` previews removal of SDKs belonging to retired Development tags with verified recovery copies; add `APPLY=1` only when those builds are no longer needed. It will not remove an SDK shared with Stable, a current or draft release, or the active workspace. The SDK and recipe archives contain public build inputs and must stay separate from signing keys. Package compilation prints native build errors. For diagnosis only, set `KEEP_FAILED=1` to retain a failed package workspace, with the external signing-key symlink removed. The normal command starts from the verified SDK again; inspect the retained workspace before explicitly cleaning it with `make cleanup`.

The result is a **supplemental** signed index and APK set, with `firmware.json` naming the exact build. Keep the canonical feed alongside it. To browse and install the supplement with the same dashboard:

```sh
python3 scripts/install-packages.py --router 192.168.50.1 \
  --supplement /linux/path/dev-apks
```

Repeat `--supplement` for multiple verified local supplemental feeds. The installer checks the exact build receipt, asset checksums, target, architecture, kernel ABI and trusted signing key, and the router's APK verifies the signed indexes. It never rewrites the installed system repositories. Use a new package version for changed package bytes. The offline APK dependency check validates declared requirements against the canonical signed index. Test runtime behavior separately. A kernel package must use the selected build's complete ABI, and the SDK can only build against available kernel options and symbols.

AdGuard Home and its LuCI app, collectd/RRD statistics (including luci-app-statistics), and additional disk utilities (blkid, dosfstools and fdisk) are intentionally not precompiled in new firmware builds. Their recipes remain in the retained feeds or base source; build them against the exact managed SDK when needed. When desired, build them for the exact managed release (for example `make package PACKAGE=luci-app-adguardhome CHANNEL=development SIGNING_KEY=/private/firmware.pem OUTPUT=/linux/path/adguard-apks`). Supply the resulting supplement to the installer. A dependency update that requires incompatible firmware libraries or kernel options must be handled in a new firmware build. Build any required supplemental feed before upgrading the router. In particular, if your exported package profile includes collectd/RRD statistics or disk utilities, prepare their supplemental APKs before upgrading to the leaner release.

When serving both indexes from a USB drive, use the router's APK with both repositories.

```sh
apk --repositories-file /dev/null \
  -X file:///mnt/usb/canonical/packages.adb \
  -X file:///mnt/usb/supplemental/packages.adb add htpdate
```

New package compilation requires a managed release with the current manifest and build information. No historical SDK reconstruction or automatic discovery for older release formats is supported. The temporary v1.0.0 instructions above will be removed after the maintainer confirms the transition described in the [release guide](release-operations.md#temporary-transition-note--installed-v100).

For a locally configured experimental build, use `make menuconfig`, `make package PACKAGE=name` and `make package-index`. Serve `openwrt/staging_dir/packages/qualcommbe/` directly so the APK links resolve. [OpenWrt SDK and build system](https://openwrt.org/docs/guide-developer/toolchain/start)

The baseline `nicx-telemetry` and `luci-app-nicx-telemetry` recipes from the pinned external feed package scripts and LuCI resources. The verified artifacts have different APK architecture metadata: telemetry 1.0.0-r9 uses `aarch64_cortex-a53` and LuCI 1.0.0-r5 uses `noarch`. Neither APK declared a kernel dependency. Both still need compatible installed dependencies. The LuCI recipe needs the host minifier. For a prepared firmware build tree:

```sh
make package PACKAGE=nicx-telemetry
make package PACKAGE=luci-app-nicx-telemetry
make package-index
```

For independent publication, use a compatible OpenWrt packaging environment, the recipes' declared dependencies and the package publisher's signing key. An independently signed compatible update can be installed without reflashing after establishing trust. A full firmware SDK download is unnecessary for consumers installing built packages. Record the built APK architectures, dependency metadata and checksums and test on the supported firmware before distributing.

External installers can use their local-feed option with the verified extracted directory. Automatic discovery requires support for the single `build` manifest and `-dev.N` prerelease tags. [Monitoring packages](https://github.com/NICxKMS/openwrt-router-monitor)

New builds omit the unused video and telephony feeds entirely. Their recipes are not included in new SDK archives; use an explicit compatible recipe and any required dependencies if needed. Older release SDKs retain their original pinned feeds. The fwknop recipe group and Qt 5/6 in older SDKs produce recursive Kconfig dependencies, so feed preparation excludes the conflicting recipe links when present.

## Signing and trust

Keep the firmware APK private key offline or in private maintainer storage outside the repository and scratch tree. Keep encrypted recovery backups and record the public SHA-256 fingerprint. The build embeds the public PEM, signs the package files and index, and records its exact file hash. The release workflow requires this fingerprint to match the configured trusted key. Reused key files must be the expected format and access-restricted. CI verifies signatures with public keys. APK signing authenticates the package distribution. Verify firmware images against the immutable release manifest.

For a separately signed package feed, obtain the publisher's public PEM and its SHA-256 fingerprint through a separately verified publisher channel. Compare the exact downloaded bytes before installing the public key in `/etc/apk/keys/`. Verify the index and APKs with the router's APK tools before installation. Scope the feed used by the install command to the intended repositories. APK trust applies to signatures and grants a trusted publisher system-wide package authority. Repository choice aids dependency selection. [APK keys and package verification](https://github.com/alpinelinux/apk-tools/blob/master/doc/apk.8.scd) · [APK security model](https://github.com/alpinelinux/apk-tools/blob/master/SECURITY.md)

Use distinct signing keys for independent publishers. For rotation, distribute and authenticate the replacement public key with trusted instructions before publishing packages that require it. Keep the previous public key and its signed recovery feed as needed for recovery. Remove a compromised key from the router trust store and switch to verified recovery artifacts or packages before resuming normal installs. The firmware signing key remains with the firmware maintainer.
