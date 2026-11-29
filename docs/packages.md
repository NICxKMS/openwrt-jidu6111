# Packages

## Package selection

The base image contains essential networking, web management, SSH, recovery and hardware support. Optional packages are distributed as signed APKs, rather than installed automatically.

| Need | Package examples |
| --- | --- |
| Traffic shaping | `luci-app-sqm` |
| VPN | `luci-proto-wireguard`, `kmod-tun` |
| DNS filtering and privacy | `luci-app-adblock-fast`, `luci-app-https-dns-proxy` |
| Monitoring | `luci-app-nicx-telemetry`, `nicx-telemetry`, `luci-app-nlbwmon`, `vnstat2` |
| Diagnostics | `iperf3`, `ip-full`, `htop` |
| Extra hardware | `kmod-usb-net-rtl8152`, `kmod-usb-net-asix-ax88179`, `kmod-usb-storage-extras`, `kmod-fs-ntfs3` |

AdGuard Home, collectd/RRD statistics and disk utilities such as blkid, dosfstools and fdisk are available through on-demand SDK compilation. AdGuard Home requires Go compilation. The supported feed set is packages, LuCI, routing and Nicx Monitor; trusted additional recipes can be supplied explicitly.

## Install packages with the browser dashboard

Verify the router SSH host key independently and add it to known hosts. Configure authorized root SSH key authentication; load an encrypted SSH key into an agent when necessary.

From the repository on your computer:

```sh
make install-packages ROUTER=192.168.50.1
```

Replace the address with your router's IP. The launcher reads firmware identity, selects the matching managed release (preferring Stable when it matches), verifies the assets and serves the feed privately through an SSH tunnel. It opens a local browser dashboard. Review dependency changes and confirm each operation. The installer does not rewrite the router's configured repositories.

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

Choose the managed channel and an existing signing key. Use a new output directory with an existing parent:

```sh
make package PACKAGE=luci-app-adguardhome CHANNEL=development \
  SIGNING_KEY=/private/firmware.pem OUTPUT=/linux/path/adguard-apks
```

Use `CHANNEL=stable` for the production build, or `TAG` to select its exact managed release. `RECIPE=/absolute/path/to/package` supplies a trusted new or updated OpenWrt recipe. Assign changed packages a new version or release; custom LuCI recipes need an explicit package version. Prepare required supplements before installing the target firmware.

The builder selects the exact firmware build ID and corresponding SDK, or reconstructs the SDK from the release's pinned source and configuration when necessary. The SDK contains the exact compiler and LuCI version metadata. The compiler and generated paths are relocated during extraction. The disposable workspace compiles the selected package and required dependencies, without assembling firmware images. A supplied recipe changes only the disposable SDK tree.

The output contains signed APKs, `packages.adb` and `firmware.json`, which identifies the target firmware and asset digests. Dependency verification is performed against the canonical signed index. Runtime compatibility requires separate testing. Packages requiring unavailable kernel options or incompatible firmware libraries need a new firmware build.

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

The tool writes a `feed/` subdirectory. It checks the read-only firmware marker, board, target, architecture, complete kernel package version, public-key fingerprint and asset digests. If no exact managed release matches, use a known verified local feed for that build.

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

[Nicx Router Monitor](https://github.com/NICxKMS/openwrt-router-monitor) owns the telemetry agent, its LuCI application and hosted monitoring service. Its pinned feed supplies both router recipes. Install the compatible signed packages and configure the service using that project's documentation. Independent compatible package updates do not require a firmware rebuild. Treat package dependencies, API compatibility and signing trust as separate requirements.

## Signing and compatibility

The firmware maintainer uses an access-restricted OpenWrt EC APK private key held outside Git and build output. The corresponding public PEM is embedded in the firmware; the manifest records its SHA-256 fingerprint. The package files and repository index are signed. Keep encrypted offline key backups.

The canonical feed and supplemental receipts bind to the exact build. Kernel modules require the complete matching kernel package version, including ABI. Userspace and architecture-independent packages still need compatible dependencies and behavior. An SDK is a compilation input, not an installation prerequisite.

For independently signed feeds, authenticate the publisher's public PEM and exact fingerprint through a trusted channel before adding it to `/etc/apk/keys/`. APK trust grants the signing publisher system-wide package authority. Restrict repository selection and verify signatures. For key rotation, establish trust in the replacement key before distributing packages; keep the recovery feed and public key required for authorized recovery. If a key is compromised, remove its trust and recover from verified artifacts.

References: [OpenWrt SDK](https://openwrt.org/docs/guide-developer/toolchain/start), [APK security model](https://github.com/alpinelinux/apk-tools/blob/master/SECURITY.md).
