# OpenWrt for JIDU6111

Independent OpenWrt firmware for the JioRouter AX6000 JIDU6111. Version 1 focuses on reliable networking, a small base system, signed installable packages and efficient local builds.

## Device and firmware

| | Specification |
| --- | --- |
| Device | JioRouter AX6000 JIDU6111 |
| Board ID | `jiorouter,ax6000-jidu6111` |
| OpenWrt target | `qualcommbe/ipq95xx` |
| Package architecture | `aarch64_cortex-a53` |
| Platform | Qualcomm IPQ9574, QCN9074; 512 MB RAM |
| Kernel at the source pin | Linux 6.18.65 |
| Toolchain | Official OpenWrt GCC 15.3.0 / musl |

[Download firmware and packages](https://github.com/NICxKMS/openwrt-jidu6111/releases)

Choose **Stable** (GitHub Latest) for the confirmed production build or **Development** (prerelease) for candidate testing. Use a managed release containing the release manifest and build information. Consult the manifest for the exact build identity and hardware verification of each image.

| Variant | Sysupgrade file | Wi-Fi |
| --- | --- | --- |
| Dual-band | `jidu6111-dual-band-sysupgrade.bin` | 2.4 GHz and 5 GHz |
| WCSS-off | `jidu6111-wcss-off-sysupgrade.bin` | 5 GHz only |

WCSS-off disables the integrated radio and its WCSS reserved-memory region. Actual available RAM depends on the running system. Both variants have matching initramfs FITs and share the signed APK feed from their build.

## What's included

| Base firmware | Optional signed packages |
| --- | --- |
| LuCI HTTPS, SSH, DHCP/DNS, firewall, Ethernet and Wi-Fi | SQM/CAKE, WireGuard, TUN |
| Zram, USB storage (ext4, FAT, exFAT), Android USB tethering | Adblock-fast, HTTPS DNS proxy |
| Nano, ethtool, tcpdump-mini, lsusb | Nicx telemetry, nlbwmon, vnStat |
| Board calibration and recovery support | iperf3, ip-full, htop, additional USB adapters and NTFS3 |

Build optional services on demand against the matching firmware SDK. See the [maintained supplements and recovery guide](docs/supplements.md) for AdGuard Home, CAKE autorate, Vantage and DNS enforcement. The [package guide](docs/packages.md) explains installation, trust and supplemental packages. [Nicx Router Monitor](https://github.com/NICxKMS/openwrt-router-monitor) supplies independently signed router packages through its own releases.

## Firmware engineering

The source integration includes Qualcomm PPE/EDMA fixes, ath11k firmware-recovery and IRQ lifecycle fixes, bounded wireless buffers, RAM-scaled transmit queues, Wi-Fi management and roaming fixes, DHCP handling, kernel diagnostics, packet-steering hotplug and targeted package fixes.

See the [kernel observability contract](docs/observability.md) and [complete patch catalog](docs/patches.md) for every included patch, the board-data and device-tree additions, and the main OpenWrt overlay. See [platform and driver support](sources/jidu6111-driver-audit.md) for upstream provenance. The changes target correctness, recoverability and resource use; hardware results must be recorded for the exact tested build.

## Install safely

1. Confirm the case label and run `ubus call system board`. Use these images only on the supported JIDU6111 board. If the board ID does not match, stop and consult the [device installation guide](https://github.com/openwrt/openwrt/pull/26498); never force an incompatible sysupgrade.
2. Connect by Ethernet. Back up configuration, package selections, service data, calibration/recovery files and the known-good firmware with its signed feed.
3. Verify the image SHA-256 against the release manifest. Copy the selected sysupgrade image to the router and run `sysupgrade -T /tmp/IMAGE.bin` (replace the filename). Flash through LuCI or `sysupgrade /tmp/IMAGE.bin` only after validation. Retain settings only when compatible.
4. After boot, check wired access, WAN, DNS, radio operation, memory, package trust and any enabled services. See [hardware verification](docs/hardware-testing.md).

For first installation from stock or a non-booting system, follow the [board maintainer's UART/TFTP recovery procedure](https://github.com/openwrt/openwrt/pull/26498). Use 3.3 V UART at 115200 8N1. Preserve `0:ART`, `MFG`, `0:BDF` and the U-Boot environment before writing NAND. Verify the matching dual-band RAM-boot image before installation.

### Network setup

On a fresh boot, connect to a LAN port and open `https://192.168.1.1`. Set a root password and Wi-Fi credentials. When using an upstream router, connect its LAN to the JIDU WAN port, use DHCP on WAN, and choose a distinct LAN subnet if needed. Keep the WAN firewall enabled. Double NAT and carrier-grade NAT affect incoming connections; IPv6 requires suitable prefix delegation.

For SQM, shape the measured uplink and downlink and disable hardware flow offloading for shaped traffic. For DNS filtering, choose one filtering service; if using AdGuard Home with dnsmasq, assign non-conflicting DNS ports and retain DHCP service.

### Offline recovery

Keep the verified sysupgrade, initramfs, feed and configuration backups on a computer or USB drive. Use wired LAN if wireless fails. For configuration lockout, follow [OpenWrt failsafe](https://openwrt.org/docs/guide-user/troubleshooting/failsafe_and_factory_reset). For boot failures, use the matching RAM-boot recovery procedure. A configured USB tethering uplink with a higher route metric can provide backup connectivity when the primary route disappears; upstream outage detection requires separate configuration.

## Build on Linux or WSL2

Use an x86-64 Linux filesystem, an ordinary user account and sufficient disk space. On Ubuntu/Debian:

```sh
make host-deps
make feeds
make configure
make build
```

The build uses pinned official OpenWrt host tools and GCC, eight jobs, native incremental compilation, shared downloads and a persistent compressed compiler cache for local development. No Docker is required for local builds. Outputs are in `openwrt/bin/targets/qualcommbe/ipq95xx/`.

Open the package installer for an authorized SSH-accessible router:

```sh
make install-packages ROUTER=192.168.50.1
```

Use the actual router address. The dashboard selects the matching signed release feed and supports supplemental packages and package-list backup/restore.

## Documentation

| Guide | Contents |
| --- | --- |
| [Local building](docs/building.md) | Prerequisites, configuration, caching, incremental builds, diagnostics and storage |
| [Packages](docs/packages.md) | Browser installer, SDK compilation, supplemental feeds and signing |
| [Maintained supplements](docs/supplements.md) | Optional recipes, operator controls, qualification and recovery |
| [Release operations](docs/release-operations.md) | Versioning, GitHub setup, publication, promotion and retention |
| [Hardware testing](docs/hardware-testing.md) | Acceptance checks, measurements and evidence |
| [Patch catalog](docs/patches.md) | Complete patch inventory, board files, overlay changes and resource policies |
| [Driver and board support](sources/jidu6111-driver-audit.md) | Supported platform, patches and upstream provenance |
| [Contributor instructions](AGENTS.md) | Engineering and review rules |

## Repository map

| Path | Responsibility |
| --- | --- |
| `config/jidu6111.diffconfig` | Canonical device and package configuration |
| `sources/` | Pinned OpenWrt/feeds/toolchain, overlays, patch inventory and licenses |
| `scripts/` | Source preparation, build, artifact verification, package dashboard and release tools |
| `scripts/tests/` | Repository and workflow regression tests |
| `.github/` | CI verification and protected release publication |
| `.coderabbit/` | Review instructions |
| `docs/` | Operational documentation |

Work from `main` in a temporary branch/worktree. Run `make test-release` and `make patch-report` before requesting review. Host verification does not establish physical-router stability; report hardware evidence separately.

## Credits

- **Sahil Bakshi (SahilB69)** maintains the community daily builds, developed the JIDU6J11 OpenWrt port and RX ring sizing patch, and submitted the IPQ9574 device ID to iwinfo. Robert Marko signed off the iwinfo change. [Community build](https://github.com/SahilB69/jidu6j11-openwrt) · [OpenWrt device support](https://github.com/openwrt/openwrt/pull/26498) · [iwinfo change](https://github.com/openwrt/iwinfo/pull/51)
- **AliLostInTheDark** packaged the model-specific IPQ9574 and QCN9074 board data used here. [Board-data contribution](https://github.com/openwrt/firmware_qca-wireless/pull/193)
- **Mark Ruvald Pedersen (eisbaw)** authored the ath11k interrupt lifecycle and per-ring RX memory patches. **Baochen Qiang, Jiale Yao, and ZhaoJinming** authored the upstream ath11k fixes for suspend/resume interrupt handling, short management frames, and interrupt setup cleanup. [RX memory patch series](https://github.com/openwrt/openwrt/pull/24254) · [Upstream driver patches](https://github.com/openwrt/openwrt/tree/ecd9120f0451920fd277c717fa06cc358d553409/package/kernel/mac80211/patches/ath11k)
- The firmware and packages build on the work of the **OpenWrt, Linux, LuCI, and APK Tools** contributors, the maintainers of the individual packages, and the JIDU6J11 community testers. [OpenWrt](https://github.com/openwrt/openwrt) · [Linux](https://kernel.org/) · [LuCI](https://github.com/openwrt/luci) · [APK Tools](https://gitlab.alpinelinux.org/alpine/apk-tools) · [Package feed revisions](sources/feeds.conf)

This is an independent community build for the JIDU6111. OpenWrt is licensed under [GPL-2.0-only](sources/licenses/GPL-2.0.txt). Individual packages and firmware retain their upstream licenses. The upstream [IPQ9574 license](sources/licenses/IPQ9574-firmware.txt), [QCN9074 license](sources/licenses/QCN9074-firmware.txt), and [QCN9074 notices](sources/licenses/QCN9074-notices.txt) are included here.
