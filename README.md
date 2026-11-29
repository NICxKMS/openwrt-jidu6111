# OpenWrt for the JioRouter AX6000 JIDU6111

This community firmware targets the JIDU6111 on `qualcommbe/ipq95xx` with Linux 6.18.65. It includes LuCI over HTTPS, Ethernet and USB networking, Qualcomm ath11k, board calibration support and local diagnostic tools. Build with pinned official OpenWrt GCC 15.3.0 and precompiled host tools using one [firmware configuration](config/jidu6111.diffconfig), on x86-64 Linux or WSL without Docker.

## Downloads

Use GitHub **Latest** for the installed and verified Stable build. The **Development** prerelease contains the active build-verified candidate. Check the manifest for each image's actual hardware test status. [GitHub Releases](https://github.com/NICxKMS/openwrt-jidu6111/releases).

**Temporary transition:** The installed 6.18.60 baseline is still Stable `v1.0.0`. Its original signed feed remains available until the planned move to a verified new-format Development candidate. See the [transition note and documentation cleanup condition](docs/release-operations.md#temporary-transition-note--installed-v100).

| Variant | Sysupgrade image | Radio support |
| --- | --- | --- |
| Dual-band | `jidu6111-dual-band-sysupgrade.bin` | 2.4 GHz and 5 GHz |
| WCSS-off | `jidu6111-wcss-off-sysupgrade.bin` | 5 GHz only, with the 43 MiB integrated-radio reservation disabled |

Both images from one build use its matching `jidu6111-feed.tar.gz`. Each has a matching `jidu6111-<radio>-initramfs.itb` for temporary RAM boot. WCSS-off's actual available RAM depends on the router and workload.

## Build locally

On Ubuntu or Debian, use a Linux filesystem, including under WSL2. Run as a normal user. `make host-deps` uses sudo to install build tools.

```sh
make host-deps
make feeds
make configure
make build JOBS=8
```

`make feeds` prepares the pinned OpenWrt checkout and feeds. Use `make configure BUILD_RADIO=dual-band` or `BUILD_RADIO=wcss-off` to build one radio variant. Canonical package additions can retain target objects; removals or kernel-related selections clean obsolete target outputs (export needed images and APKs first). For non-package configuration changes, use `make clean-local FULL=1` before reconfiguring. Use `make menuconfig` for local choices (clean incompatible outputs after manual changes), `make download` to prefetch sources, and `make build JOBS=1 V=s` to diagnose a failure. Local `make configure` enables compiler caching by default using the imported official host ccache; `CCACHE=0` disables it. The cache is stored outside build workspaces at `~/.local/state/jidu6111/ccache` (respecting XDG_STATE_HOME; override `JIDU6111_CCACHE_DIR`). It survives normal and full local cleans. Release builds remain cache-free. First builds import checksum-pinned official OpenWrt host tools and compiler layers directly from GHCR; rebuilds reuse native OpenWrt stamps and the shared download cache. The native AUTOREMOVE mode keeps completed packages and installed tools without retaining most compilation intermediates. Global userspace LTO is disabled to favor standard compilation and avoid unnecessary link-time overhead; package-specific and kernel optimizations remain unchanged. Existing GCC 14 workspaces need an explicit full clean or a fresh release workspace. The compiler pin must be reviewed when upstream toolchain recipes change. Eight jobs is the measured local default (13m32s compared with 22m44s at four jobs, using the same pinned GCC 15 configuration and shared downloads); override with `JOBS=4` or `JOBS=1` on smaller hosts. Native warning mode `V=w` is the default; `V=s` remains available for local diagnostics. By default the local build skips the duplicate root filesystem cache; opt in with `ROOTFS_CACHE=1` if repeated image assembly is more important than space. Committed OpenWrt pin and downstream patch changes can refresh a sealed checkout in place. The builder compares independently prepared effective source trees, then chooses a conservative native cleanup level. An upstream merge of an identical downstream patch does not invalidate compiled objects. Run `make configure` after a source transition before compiling. Feed-pin or build-host/tooling changes still require separate preparation; preserve local edits and export needed artifacts first. Set `JIDU6111_OPENWRT_REFERENCE=/path/to/previous/openwrt` to reuse available Git objects without depending on the old checkout afterward. Use `make storage-report` for disk usage, `make prune-sdk` to preview retired SDK cleanup and `make clean-local` only when you explicitly want to remove generated target outputs; save needed images and feeds first.

Images and local checksums are in `openwrt/bin/targets/qualcommbe/ipq95xx/`. Use `sha256sum -c sha256sums` in that directory to check local outputs. For ordinary firmware releases, run the [maintainer build command](docs/release-operations.md#build-and-publish-development) directly on WSL instead of compiling a second full experimental tree first. Keep the local `make build` path for actual experiments.

## Packages and resource use

The base image keeps LuCI, DHCP/DNS, firewall, SSH, hardware and recovery support, and zram. Monitoring tools (Nicx telemetry from its [pinned external feed](sources/feeds.conf), vnStat and nlbwmon) are optional signed APKs. Legacy collectd/RRD statistics and extra disk inspection/formatting utilities are built on demand with the matching SDK. Video and telephony feeds are omitted from new firmware builds; routing and the standard packages/LuCI feeds remain pinned. AdGuard Home is built on demand because it requires a Go host compiler; prepare its supplemental feed before an upgrade if you use it. Keep service configurations and usage databases in separate backups. AdGuard Home and dnsmasq need distinct DNS ports when both provide DNS; keep dnsmasq for DHCP. When using CAKE, shape the actual uplink and disable hardware flow offloading on the shaped traffic.

Optional packages include `luci-app-sqm`, `luci-app-adblock-fast`, `luci-app-https-dns-proxy`, `iperf3`, `ip-full`, `htop` and additional USB or filesystem drivers. For managed releases, use `make install-packages ROUTER=192.168.50.1` to open the local browser installer. During the temporary v1.0.0 transition, use the matching local feed as described in the package guide. The [package guide](docs/packages.md) explains matching feeds, supplemental APKs and package-profile export/restore.

## Board support and drivers

Track OpenWrt changes in `sources/openwrt.patch` and additions in `sources/openwrt/` with their OpenWrt paths. The Qualcomm target contains the DTS and image definitions. The local ath11k series is under `package/kernel/mac80211/patches/ath11k/` inside the overlay. Both radios use JIDU6111 board data, with per-device calibration from ART. Use `make patch-report` and the [driver audit](sources/jidu6111-driver-audit.md) to inspect patch provenance and dependencies.

## Install on the router

1. Check the case label for **JIDU6111**. Confirm the board using `ubus call system board`. Choose the matching sysupgrade image and compare its SHA-256 with the release manifest before uploading. Use the matching `initramfs.itb` for temporary RAM boot.
2. Connect by Ethernet and back up the LuCI configuration, `apk info -v` package list, existing image and matching signed feed. Keep a private copy of `/etc/config/nicx-telemetry`, applicable files under `/etc/nicx-telemetry/`, and the actual configured vnStat, nlbwmon and collectd/RRD database paths. Save DNS filtering configuration and data where used.
3. The regular image expects `jiorouter,ax6000-jidu6111`. For `jiorouter,ax6000-jidu6j11-6111`, the dated JIDU6111 board-ID transition image and its checksum are required. Use your verified local copy of the November 19, 2026 transition image. If you lack that image or its checksum, stop and obtain the matching recovery files. Run `sysupgrade -T /tmp/<image-name>.bin` before every flash. Proceed in LuCI or with `sysupgrade /tmp/<image-name>.bin` only after validation. Keep settings for a compatible upgrade. For the temporary v1.0.0 transition, boot the dual-band candidate first (see the transition note above). Keep the original firmware, matching signed APK repository and backups available offline.
4. After reboot, check the build identity, Ethernet, WAN, DNS, radios, package trust and any enabled local monitoring services. Check WAN6 and USB WAN where configured.
5. For first installation from stock, use the device maintainer's UART/TFTP and RAM-boot procedure. The JIDU6111 uses **3.3 V UART at 115200 8N1**. Back up `0:ART`, `MFG`, `0:BDF` and the U-Boot environment before writing NAND. Verify Ethernet and both radios on the dual-band RAM boot. [JIDU6111 board support and installation](https://github.com/openwrt/openwrt/pull/26498)

### Connect behind an upstream router

1. Connect your computer to a JIDU LAN port. On a clean boot, open LuCI at `https://192.168.1.1`. If you kept settings during upgrade, use the LAN address from your saved configuration. If the upstream router also uses `192.168.1.0/24`, set the JIDU LAN to a different subnet in LuCI before connecting the uplink.
2. Connect an upstream **LAN** port to the JIDU **WAN** port. Leave JIDU WAN on DHCP and keep the WAN firewall and IPv4 masquerading enabled. The JIDU serves DHCP to its own clients. Enable Wi-Fi with your country and a password. If all Wi-Fi clients are moving to the JIDU, you can turn off the upstream router's radios.

If both routers perform NAT, outbound IPv4 traffic uses double NAT. Inbound port forwarding then needs matching rules on both routers. A connection behind carrier-grade NAT also needs a reachable public address or another way in. IPv6 for LAN clients depends on the upstream router delegating a prefix to the JIDU.

### Recover without an internet connection

For a booting system, roll back to the saved verified sysupgrade image after checking `sysupgrade -T`. Restore its matching configuration and signed feed. If a package operation fails or an APK has the wrong kernel ABI, return to the feed for the installed build. If Wi-Fi becomes unavailable, use wired LAN. If a kernel or memory regression prevents reliable boot, use the matching recovery FIT and reinstall the verified prior image.

- The image includes `nano`, `tcpdump-mini`, `ethtool`, and `lsusb` for inspecting settings and diagnosing the uplink over local SSH. It can read USB storage formatted as ext4, FAT, or exFAT. Use `block info` to identify the backup drive.
- Android USB tethering ships in the image. Create and test a DHCP uplink for your phone in LuCI before you need it. Give the backup interface a higher route metric than the primary WAN if you configure both. The backup takes over when the primary route goes away. Detecting an upstream outage while the Ethernet link stays up requires separate configuration.
- Download a configuration backup from LuCI and keep a copy of the matching RAM-boot image and checksum on your computer. To recover from a configuration lockout, disconnect the upstream cable, plug your computer directly into LAN1, and enter [OpenWrt failsafe](https://openwrt.org/docs/guide-user/troubleshooting/failsafe_and_factory_reset). Set the computer to `192.168.1.10/24`, connect with `ssh root@192.168.1.1`, and use `mount_root` to access saved settings. If OpenWrt cannot boot, use the UART/TFTP recovery path above.

## Development and limitations

Open firmware changes against `main`, using a temporary development branch and a separate worktree. Run `make test-release` and `make patch-report` locally. The pinned board support is a community build. Hardware and performance results apply to the tested image and configuration. Full image builds require substantial local disk space. Follow the [release guide](docs/release-operations.md) and [contributor instructions](AGENTS.md).

## Credits

- **Sahil Bakshi (SahilB69)** maintains the community daily builds, developed the JIDU6J11 OpenWrt port and RX ring sizing patch, and submitted the IPQ9574 device ID to iwinfo. Robert Marko signed off the iwinfo change. [Community build](https://github.com/SahilB69/jidu6j11-openwrt) · [OpenWrt device support](https://github.com/openwrt/openwrt/pull/26498) · [iwinfo change](https://github.com/openwrt/iwinfo/pull/51)
- **AliLostInTheDark** packaged the model-specific IPQ9574 and QCN9074 board data used here. [Board-data contribution](https://github.com/openwrt/firmware_qca-wireless/pull/193)
- **Mark Ruvald Pedersen (eisbaw)** authored the ath11k interrupt lifecycle and per-ring RX memory patches. **Baochen Qiang, Jiale Yao, and ZhaoJinming** authored the upstream ath11k fixes for suspend/resume interrupt handling, short management frames, and interrupt setup cleanup. [RX memory patch series](https://github.com/openwrt/openwrt/pull/24254) · [Upstream driver patches](https://github.com/openwrt/openwrt/tree/ecd9120f0451920fd277c717fa06cc358d553409/package/kernel/mac80211/patches/ath11k)
- The firmware and packages build on the work of the **OpenWrt, Linux, LuCI, and APK Tools** contributors, the maintainers of the individual packages, and the JIDU6J11 community testers. [OpenWrt](https://github.com/openwrt/openwrt) · [Linux](https://kernel.org/) · [LuCI](https://github.com/openwrt/luci) · [APK Tools](https://gitlab.alpinelinux.org/alpine/apk-tools) · [Package feed revisions](sources/feeds.conf)

This is an independent community build for the JIDU6111. OpenWrt is licensed under [GPL-2.0-only](sources/licenses/GPL-2.0.txt). Individual packages and firmware retain their upstream licenses. The upstream [IPQ9574 license](sources/licenses/IPQ9574-firmware.txt), [QCN9074 license](sources/licenses/QCN9074-firmware.txt), and [QCN9074 notices](sources/licenses/QCN9074-notices.txt) are included here.
