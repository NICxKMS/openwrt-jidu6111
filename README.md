# OpenWrt for JIDU6111

Independent OpenWrt firmware for the JioRouter AX6000 JIDU6111, with a small base image, signed optional packages and native incremental builds.

[Download firmware and packages](https://github.com/NICxKMS/openwrt-jidu6111/releases)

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

| Variant | Sysupgrade file | Wi-Fi |
| --- | --- | --- |
| Dual-band | `jidu6111-dual-band-sysupgrade.bin` | 2.4 GHz and 5 GHz |
| WCSS-off | `jidu6111-wcss-off-sysupgrade.bin` | 5 GHz only |

WCSS-off disables the integrated radio and its WCSS reserved-memory region. Available RAM depends on the running system. Managed releases of this configuration provide both variants, matching initramfs FITs and a shared signed APK feed.

**Stable** (GitHub Latest) records the confirmed production build; **Development** (prerelease) is the current test candidate. Check the exact release's assets and hardware verification status, not the current source version. Legacy-format releases may have only one radio variant and use their original checksum and feed format.

## Features

The base image includes LuCI HTTPS, SSH, DHCP/DNS, firewall, Ethernet and Wi-Fi, zram, USB storage and Android USB tethering, common diagnostics and board recovery support.

Optional packages include SQM/CAKE, WireGuard, TUN, Adblock-fast, HTTPS DNS proxy, traffic monitoring, additional USB adapters, NTFS3 and diagnostic tools. Install from the exact matching signed feed or build against the release SDK. AdGuard Home, CAKE autorate and Vantage are [maintained supplements](docs/supplements.md), not firmware defaults. [Nicx Router Monitor](https://github.com/NICxKMS/openwrt-router-monitor) supplies its own signed APKs.

The [patch catalog](docs/patches.md) describes the Qualcomm PPE/EDMA, ath11k, networking, memory and build changes. The [platform provenance](sources/jidu6111-driver-audit.md) records the underlying upstream contributions.

<a id="install-on-the-router"></a>

## Install safely

1. Confirm the case label and run `ubus call system board` on an OpenWrt router. Stop if the board ID does not match; never force an incompatible sysupgrade.
2. Connect by Ethernet. Back up configuration, package selections, service data, calibration/recovery files and the known-good image with its signed feed.
3. Verify the selected image SHA-256 against the release manifest, or the legacy-format release's `SHA256SUMS` if it predates managed manifests. Copy the verified sysupgrade image to the router and run `sysupgrade -T /tmp/IMAGE.bin` with the actual filename.
4. Flash through LuCI or `sysupgrade /tmp/IMAGE.bin` only after validation. Retain settings only when compatible. After boot, verify wired access, WAN, DNS, radios, memory, package trust and enabled services against the [hardware checklist](docs/hardware-testing.md).

For first installation from stock or a non-booting system, follow the [board maintainer's UART/TFTP procedure](https://github.com/openwrt/openwrt/pull/26498). Use 3.3 V UART at 115200 8N1. Preserve `0:ART`, `MFG`, `0:BDF` and the U-Boot environment before writing NAND. Verify the matching dual-band RAM-boot image first.

### Network setup

On a fresh boot, connect to LAN and open `https://192.168.1.1`. Set a root password and Wi-Fi credentials. Behind an upstream router, connect upstream LAN to JIDU WAN, use DHCP on WAN and select a distinct LAN subnet if necessary. Keep the WAN firewall enabled. Double NAT/CGNAT affects incoming connections; IPv6 requires suitable prefix delegation.

For traffic shaping see [SQM and autorate](docs/sqm-autorate.md). For DNS filtering, avoid competing listeners and retain DHCP service; see [supplements](docs/supplements.md).

### Offline recovery

Keep verified sysupgrade, initramfs, matching feed and backups off the router. Use wired access if wireless fails, [OpenWrt failsafe](https://openwrt.org/docs/guide-user/troubleshooting/failsafe_and_factory_reset) for configuration lockout, or the matching RAM-boot procedure for boot failures. USB tethering with a higher route metric can provide backup connectivity when the primary route disappears; detecting an upstream outage requires separate configuration.

## Build on Linux or WSL2

Use an ordinary user on x86-64 Linux or WSL2 with a Linux filesystem and sufficient storage. On Ubuntu/Debian:

```sh
make host-deps
make feeds
make configure
make build
```

Images are in `openwrt/bin/targets/qualcommbe/ipq95xx/`. See the [build guide](docs/building.md) for prerequisites, configuration and caches. No Docker is needed for local builds.

After verifying the router's SSH host key and configuring authorized root key authentication, launch the local package dashboard:

```sh
make install-packages ROUTER=192.168.50.1
```

Substitute the actual router address. The dashboard selects the matching managed signed feed and supports supplemental feeds and package-list backup/restore. For a legacy-format or unmatched build, see [local feeds](docs/packages.md#legacy-releases-and-local-feeds).

## Documentation

| Guide | Contents |
| --- | --- |
| [Building](docs/building.md) | Configuration, incremental builds, tools, storage |
| [Packages](docs/packages.md) | Installer, SDK compilation, signing and trust |
| [Supplements](docs/supplements.md) | Optional recipes, qualification and recovery |
| [DNS enforcement](scripts/router/README.md) | Optional firewall helper and resolver-outage recovery |
| [Release operations](docs/release-operations.md) | Publication, promotion and retention |
| [Hardware testing](docs/hardware-testing.md) | Acceptance checks and measurements |
| [SQM and autorate](docs/sqm-autorate.md) | Traffic shaping, offload and variable rates |
| [Observability](docs/observability.md) | Native diagnostic and accounting interfaces |
| [PPE/EDMA](docs/ppe-edma.md) | Ethernet hardware counter semantics |
| [Diagnostic fixtures](docs/fixtures/README.md) | Sanitized parser samples and their limitations |
| [Patch catalog](docs/patches.md) | Downstream patches and device files |
| [Platform provenance](sources/jidu6111-driver-audit.md) | Board and upstream driver support |
| [Contributing](AGENTS.md) | Source layout, review and release rules |

Work from `main` in an isolated temporary worktree. Run `make test-release` and `make patch-report` before review. Report hardware evidence separately from host verification.

## Credits

- **Sahil Bakshi (SahilB69)** maintains the community daily builds, developed the JIDU6J11 OpenWrt port and RX ring sizing patch, and submitted the IPQ9574 device ID to iwinfo. Robert Marko signed off the iwinfo change. [Community build](https://github.com/SahilB69/jidu6j11-openwrt) · [OpenWrt device support](https://github.com/openwrt/openwrt/pull/26498) · [iwinfo change](https://github.com/openwrt/iwinfo/pull/51)
- **AliLostInTheDark** packaged the model-specific IPQ9574 and QCN9074 board data used here. [Board-data contribution](https://github.com/openwrt/firmware_qca-wireless/pull/193)
- **Mark Ruvald Pedersen (eisbaw)** authored the ath11k interrupt lifecycle and per-ring RX memory patches. **Baochen Qiang, Jiale Yao, and ZhaoJinming** authored the upstream ath11k fixes for suspend/resume interrupt handling, short management frames, and interrupt setup cleanup. [RX memory patch series](https://github.com/openwrt/openwrt/pull/24254) · [Upstream driver patches](https://github.com/openwrt/openwrt/tree/ecd9120f0451920fd277c717fa06cc358d553409/package/kernel/mac80211/patches/ath11k)
- The firmware and packages build on the work of the **OpenWrt, Linux, LuCI, and APK Tools** contributors, the maintainers of the individual packages, and the JIDU6J11 community testers. [OpenWrt](https://github.com/openwrt/openwrt) · [Linux](https://kernel.org/) · [LuCI](https://github.com/openwrt/luci) · [APK Tools](https://gitlab.alpinelinux.org/alpine/apk-tools) · [Package feed revisions](sources/feeds.conf)

This is an independent community build for the JIDU6111. OpenWrt is licensed under [GPL-2.0-only](sources/licenses/GPL-2.0.txt). Individual packages and firmware retain their upstream licenses. The upstream [IPQ9574 license](sources/licenses/IPQ9574-firmware.txt), [QCN9074 license](sources/licenses/QCN9074-firmware.txt), and [QCN9074 notices](sources/licenses/QCN9074-notices.txt) are included here.
