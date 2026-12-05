# OpenWrt for JIDU6111

Independent community-maintained OpenWrt firmware for the JioRouter AX6000 **JIDU6111 only**, with a lightweight base, memory-saving radio option and separately installable software.

**[Download Stable firmware](https://github.com/NICxKMS/openwrt-jidu6111/releases/latest)** · [All releases, including Development](https://github.com/NICxKMS/openwrt-jidu6111/releases) · [Installation guide](docs/user/installation.md) · [Recovery guide](docs/user/recovery.md)

<a id="device-and-firmware"></a>

## Is my router supported?

This project supports **JIDU6111 only**. Check the model printed on the router before downloading anything. Other JIDU6J11 models may look similar but require their own board support and calibration data.

| Hardware | Specification |
| --- | --- |
| Router | JioRouter AX6000 JIDU6111 |
| Platform | Qualcomm IPQ9554 SoC, QCN9074 5 GHz radio |
| RAM | 512 MiB |
| Storage | 256 MB SPI NAND (nominal) |
| Ethernet / USB | 1 WAN + 4 LAN Gigabit ports; USB 3.0 |
| OpenWrt board | `jiorouter,ax6000-jidu6111` |

## Choose your firmware

| | Dual-band | WCSS-off (memory optimized) |
| --- | --- | --- |
| 2.4 GHz Wi-Fi | Yes | No |
| 5 GHz Wi-Fi | Yes | Yes |
| Memory | Standard | Removes a 43 MiB memory reservation |
| Choose if | You need both bands | You can use 5 GHz or Ethernet exclusively |

**WCSS-off is designed to save RAM.** It disables the integrated 2.4 GHz radio and releases its 43 MiB reserved-memory region, about 8.4% of the router's physical capacity. This provides headroom for DNS filtering, SQM, VPNs and monitoring. It does not guarantee 43 MiB more free memory under every workload. Simply disabling Wi-Fi in LuCI is not the same as changing the firmware's memory reservation. [Technical explanation](docs/hardware-testing.md#memory-and-radio-variants).

If you are unsure whether your devices need 2.4 GHz, choose dual-band. Not every release offers both variants.

| Channel | Who should use it |
| --- | --- |
| Stable | Users who want the confirmed production release. |
| Development | Users prepared to test a candidate, review known issues and recover if needed. |

Check the [release and image selection guide](docs/user/installation.md#2-select-a-release-and-image) before downloading. Stable may lack WCSS-off or a recovery image; first installation from stock requires a separately verified recovery path. Do not mix images or feeds merely because they target the same board.

<a id="features"></a>

## What you get

- OpenWrt and LuCI, wired/wireless networking, firewall, DHCP and DNS.
- USB storage and Android tethering drivers, network diagnostics and downstream Qualcomm fixes.
- Current managed configuration: zram compressed swap in the base image and both radio profiles. Legacy Stable includes zram only in its optional package feed and has one radio profile.

Check the selected release notes and package manifest for the actual included software.

Add software only when you need it. Depending on the build, the matching package feed offers SQM/CAKE, WireGuard, Adblock-fast and other utilities. AdGuard Home, CAKE autorate and Vantage are maintained as separate recipes; [Nicx Router Monitor](https://github.com/NICxKMS/openwrt-router-monitor) is distributed independently. Check [package availability](docs/user/packages.md) for your release.

<a id="install-on-the-router"></a>
<a id="install-safely"></a>

## Install or upgrade

Already running compatible OpenWrt? Use the sysupgrade image, verify compatibility and back up first. Starting from stock firmware? Follow the device-specific first-installation procedure; the stock web interface is not a substitute.

[Start installation](docs/user/installation.md) · [Recover a router](docs/user/recovery.md)

<a id="documentation"></a>

## Guides

| I want to… | Guide |
| --- | --- |
| Install or upgrade OpenWrt | [Installation](docs/user/installation.md) |
| <a id="network-setup"></a> Set up internet and Wi-Fi | [Configuration](docs/user/configuration.md) |
| Add software or restore packages | [Packages](docs/user/packages.md) |
| Diagnose slow or broken networking | [Troubleshooting](docs/user/troubleshooting.md) |
| <a id="offline-recovery"></a> Restore access or a working firmware | [Recovery](docs/user/recovery.md) |
| Build or contribute | [Contributing](CONTRIBUTING.md) · [Building](docs/building.md) |

[All documentation](docs/README.md) · [Report a problem](https://github.com/NICxKMS/openwrt-jidu6111/issues)

<a id="build-on-linux-or-wsl2"></a>

## Development

The source targets `qualcommbe/ipq95xx` and uses `aarch64_cortex-a53` APKs. Developers can build locally on Linux or WSL2 using pinned official OpenWrt tools. See [CONTRIBUTING.md](CONTRIBUTING.md), [patch catalog](docs/patches.md) and [agent instructions](AGENTS.md).

## Credits

- **Sahil Bakshi (SahilB69)** maintains the community daily builds, developed the JIDU6J11 OpenWrt port and RX ring sizing patch, and submitted the IPQ9574 device ID to iwinfo. Robert Marko signed off the iwinfo change. [Community build](https://github.com/SahilB69/jidu6j11-openwrt) · [OpenWrt device support](https://github.com/openwrt/openwrt/pull/26498) · [iwinfo change](https://github.com/openwrt/iwinfo/pull/51)
- **AliLostInTheDark** packaged the model-specific IPQ9574 and QCN9074 board data used here. [Board-data contribution](https://github.com/openwrt/firmware_qca-wireless/pull/193)
- **Mark Ruvald Pedersen (eisbaw)** authored the ath11k interrupt lifecycle and per-ring RX memory patches. **Baochen Qiang, Jiale Yao, and ZhaoJinming** authored the upstream ath11k fixes for suspend/resume interrupt handling, short management frames, and interrupt setup cleanup. [RX memory patch series](https://github.com/openwrt/openwrt/pull/24254) · [Upstream driver patches](https://github.com/openwrt/openwrt/tree/ecd9120f0451920fd277c717fa06cc358d553409/package/kernel/mac80211/patches/ath11k)
- The firmware and packages build on the work of the **OpenWrt, Linux, LuCI, and APK Tools** contributors, the maintainers of the individual packages, and the JIDU6J11 community testers. [OpenWrt](https://github.com/openwrt/openwrt) · [Linux](https://kernel.org/) · [LuCI](https://github.com/openwrt/luci) · [APK Tools](https://gitlab.alpinelinux.org/alpine/apk-tools) · [Package feed revisions](sources/feeds.conf)

This is an independent community build for the JIDU6111. OpenWrt is licensed under [GPL-2.0-only](sources/licenses/GPL-2.0.txt). Individual packages and firmware retain their upstream licenses. The upstream [IPQ9574 license](sources/licenses/IPQ9574-firmware.txt), [QCN9074 license](sources/licenses/QCN9074-firmware.txt), and [QCN9074 notices](sources/licenses/QCN9074-notices.txt) are included here.
