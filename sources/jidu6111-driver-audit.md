# JIDU6111 platform and driver support

## Source baseline

The firmware targets Qualcomm IPQ9574/QCN9074 on the JioRouter AX6000 JIDU6111. The source pin combines OpenWrt main (`f76496253dfc6a987843a32c5f18b92f668dd3e0`) and [JIDU6111 board support](https://github.com/openwrt/openwrt/commit/727ed7916a1df588a5a325119e837fec5483c062), with Linux 6.18.65 and mac80211 backports 7.2. The authoritative inputs are [openwrt.commit](openwrt.commit), [openwrt.patch](openwrt.patch), [feeds.conf](feeds.conf), [prebuilt.json](prebuilt.json) and the [patch inventory](patches.json). The overlay adds device definitions, kernel and driver fixes, and build integration.

## Board profiles

Both profiles use the JIDU6111 board ID and matching IPQ9574/QCN9074 board data, with per-device calibration from ART. The dual-band profile enables both radios. The WCSS-off device tree disables `wifi0`, `q6v5_wcss` and `q6_region`, leaving the discrete 5 GHz radio available. Memory reserved by firmware, DMA allocations and reclaimable Linux memory are distinct; measure actual available RAM on hardware.

Board data matches the model-specific [firmware contribution](https://github.com/openwrt/firmware_qca-wireless/pull/193). Preserve device identity, MAC assignment, calibration and NAND recovery. The redistribution notices are in [licenses](licenses/).

The board-file blobs are also supplied by the tracked `ipq-wifi/src` overlay because they are absent from the pinned firmware archive. Preserve both files until an equivalent pinned package source supplies them.

The [complete patch catalog](../docs/patches.md) documents every inventory entry, the main overlay and device-specific files.

## Integrated fixes and provenance

| Area | Changes and sources |
| --- | --- |
| Kernel | Linux 6.18.65, the shared kernel patch refresh, and the mac80211 namespace compatibility update. [#26893](https://github.com/openwrt/openwrt/pull/26893) · [Merged 6.18.65 refresh](https://github.com/openwrt/openwrt/commit/1df002997799292918d4d3309cf82b6e9176380d) · [Stable kernel changelog](https://cdn.kernel.org/pub/linux/kernel/v6.x/ChangeLog-6.18.65) |
| Ethernet | PPE/EDMA NAPI budgets, teardown and port unwind, safe receive drops, TX error counters, TX queue wakeups and RX interrupt distribution. [#25405](https://github.com/openwrt/openwrt/pull/25405) · [#25569](https://github.com/openwrt/openwrt/pull/25569) · [#26055](https://github.com/openwrt/openwrt/pull/26055) · [#26461](https://github.com/openwrt/openwrt/pull/26461) · [#26741](https://github.com/openwrt/openwrt/pull/26741) |
| Shared network fixes | The standalone multicast table fix from the IPQ5424 series and the DHCP receive aggregation fix. [Linux multicast fix](https://github.com/torvalds/linux/commit/7baaa2bed6fd) · [#26122](https://github.com/openwrt/openwrt/pull/26122) · [#26492](https://github.com/openwrt/openwrt/pull/26492) |
| Wi-Fi driver | ath11k 160 MHz stream counts, retry statistics, PCIe receive interrupts, mesh A-MSDU interoperability, duplicate peer handling, failed recovery, and RAM-scaled mac80211 transmit queues. [#25807](https://github.com/openwrt/openwrt/pull/25807) · [#26075](https://github.com/openwrt/openwrt/pull/26075) · [#26253](https://github.com/openwrt/openwrt/pull/26253) · [#26866](https://github.com/openwrt/openwrt/pull/26866) · [#25520](https://github.com/openwrt/openwrt/pull/25520) · [#26161](https://github.com/openwrt/openwrt/pull/26161) · [#25733](https://github.com/openwrt/openwrt/pull/25733) |
| Wi-Fi control | Fixes for DFS, roaming, channel selection, regulatory state, BSS color, stale radio interfaces and post-boot packet steering. The iw update bounds its EHT capability buffer. [#26341](https://github.com/openwrt/openwrt/pull/26341) · [#26652](https://github.com/openwrt/openwrt/pull/26652) · [#26342](https://github.com/openwrt/openwrt/pull/26342) · [#26534](https://github.com/openwrt/openwrt/pull/26534) · [#26395](https://github.com/openwrt/openwrt/pull/26395) · [#26326](https://github.com/openwrt/openwrt/pull/26326) · [#26494](https://github.com/openwrt/openwrt/pull/26494) · [#26655](https://github.com/openwrt/openwrt/pull/26655) · [#26939](https://github.com/openwrt/openwrt/pull/26939) |
| Wi-Fi recovery and compatibility | Restore AP interfaces when a PHY reappears, handle hostapd allocation failures, avoid duplicate AP bridge traffic and honor VLAN isolation, and use the configured RADIUS secret for fast transition. [#26875](https://github.com/openwrt/openwrt/pull/26875) · [#26709](https://github.com/openwrt/openwrt/pull/26709) · [#26613](https://github.com/openwrt/openwrt/pull/26613) · [#26057](https://github.com/openwrt/openwrt/pull/26057) |
| WAN and Wi-Fi service recovery | Stop netifd from looping on a handler's end of output, let the hostapd event loop sleep when idle, advertise RSNXE use accurately during fast transition, and register monitor-mode interfaces with netifd. [#25851](https://github.com/openwrt/openwrt/pull/25851) · [#26164](https://github.com/openwrt/openwrt/pull/26164) · [#26653](https://github.com/openwrt/openwrt/pull/26653) · [#26894](https://github.com/openwrt/openwrt/pull/26894) |

## Integration boundaries

The merged RX-ring affinity and TX-queue wake patches remain local backports because their OpenWrt merge commits are newer than the pinned source. The adopted 6.18.65 refresh is retained; the subsequent 6.18.66 kernel update is not part of this pin.

The kernel overlay incorporates the generic and mac80211 portions of [#26893](https://github.com/openwrt/openwrt/pull/26893), the multicast-table fix from [#26122](https://github.com/openwrt/openwrt/pull/26122), the relevant ath11k fixes from [#25807](https://github.com/openwrt/openwrt/pull/25807) and [#26253](https://github.com/openwrt/openwrt/pull/26253), retry statistics from [#26075](https://github.com/openwrt/openwrt/pull/26075), and late-interface hotplug handling from [#26655](https://github.com/openwrt/openwrt/pull/26655). Refer to actual patch contents and inventory for exact scope; a reference to a pull request does not imply inclusion of its entire diff.

The WMI recovery integration follows [ath-next v3 05/13](https://lore.kernel.org/r/20261121230731.1206043-6-julius@bairaktaris.de). Patch 954 initializes CE descriptor queues before recovery can wake them. The QMI server-exit path and PCI reset worker establish recovery state before cleanup. WMI retry wait predicates return `-ESHUTDOWN` for ordinary senders during recovery; the restart worker may send setup commands. Successful firmware reconfiguration clears recovery before mac80211 resumes. QMI FW_READY clears it on initial registration.

The wireless reconciliation retains the closed #25807 and #25982 contributions through their open successors #26161 and #26075. The adopted recovery refresh preserves registered radio/debugfs ownership and tracks CE ring setup while retaining both downstream send guards. The PCI affinity refresh includes its IRQ setup unwind prerequisite and enables affinity only for QCN9074. These are scoped adaptations of the existing patches, not the full upstream series.

The ath11k configuration uses bounded RX ring sizing and private RXDMA page-fragment caches. JIDU6111 uses PSGMII; QSGMII-specific changes, IPQ5018/QCN6122, ath12k and unrelated switch-driver fixes are not assumptions about this platform. Alternative board definitions and fast-path redesigns are outside the supported profiles. The basic wpad variant determines available hostapd features.

## Verification

Run `make patch-report` to validate the local patch inventory, dependency order, diff structure, content digests and recorded commit headers where present. It does not establish upstream provenance, merge status or patch equivalence. Review the actual upstream changes and compare their effective content separately. Review patches against the pinned kernel, backport interfaces, actual device-tree bindings and board-data licenses. Inspect partial initialization, DMA ownership, IRQ lifecycle, reset, teardown, memory accounting and error paths. Keep performance claims tied to representative router measurements.

Use [hardware testing](../docs/hardware-testing.md) for Ethernet, Wi-Fi, WAN/WAN6, packet steering, SQM, memory, reconnects and recovery. A successfully prepared patch or compiled image is not proof of runtime stability.
