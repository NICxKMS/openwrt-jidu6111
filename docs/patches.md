# Firmware patches and integration

[All guides](README.md) · [Platform provenance](../sources/jidu6111-driver-audit.md)

The firmware combines pinned OpenWrt source, overlays, pinned feeds and device-specific files. This catalog describes the current source, not the contents of every released image or a claim of hardware acceptance.

The [machine-readable inventory](../sources/patches.json) is authoritative for patch paths, identifiers, provenance and explicit dependencies. Run `make patch-report` to check the local inventory, dependency order, diff structure and recorded commit headers where present, and print content digests. This is not an upstream provenance or equivalence check; verify referenced upstream changes separately. The [platform guide](../sources/jidu6111-driver-audit.md) records upstream references and integration boundaries.

## Source composition

| Input | Role |
| --- | --- |
| [OpenWrt pin](../sources/openwrt.commit) | Exact base source and board-support integration |
| [Main overlay](../sources/openwrt.patch) | Kernel pin, board profile, networking, diagnostics and build integration |
| [Device and package additions](../sources/openwrt/) | Driver patches, board data, device tree and hotplug script |
| [Feed pins](../sources/feeds.conf) | Exact packages, LuCI and routing revisions |
| [Packages overlay](../sources/feeds/packages.patch) | Collectd and AdGuard Home recipe fixes |
| [Toolchain pins](../sources/prebuilt.json) | Verified official compiler and host-tool layer identities |
| [Firmware configuration](../config/jidu6111.diffconfig) | Target, radio variants, built-in and modular packages and diagnostics |

## Patch catalog

Each row links to the exact repository patch. The catalog includes all **62 inventory entries**; the main and feed overlays each contain multiple changes. Patch filename prefixes indicate their application order within their respective source directories. Source commit headers and recorded upstream links identify provenance, not a guarantee of upstream merge status.

### Board, kernel and build integration

| Patch | Purpose |
| --- | --- |
| [003-allow-compiler-command-arguments.patch](../sources/openwrt/package/libs/argp-standalone/patches/003-allow-compiler-command-arguments.patch) | Expand CC as a compiler command in the version probe, including wrapper arguments. |
| [900-service-memory-accounting-opt-in.patch](../sources/openwrt/package/system/procd/patches/900-service-memory-accounting-opt-in.patch) | Opt in to native service memory charging before the existing cgroup join; preserve startup on accounting failure. |
| [openwrt.patch](../sources/openwrt.patch) | Integrate device profile, kernel pin, networking, Wi-Fi control, diagnostics and native build policy; see overlay section below. |

### Qualcomm Wi-Fi driver: ath11k

| Patch | Purpose |
| --- | --- |
| [102-wifi-ath11k-report-TX-retries-in-station-statistics.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/102-wifi-ath11k-report-TX-retries-in-station-statistics.patch) | Count unacknowledged MPDUs in valid TX completion reports for station statistics; leave TX failure accounting to mac80211. |
| [953-wifi-ath11k-apply-the-160-MHz-NSS-ratio-to-the-radio.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/953-wifi-ath11k-apply-the-160-MHz-NSS-ratio-to-the-radio.patch) | Compute 160 MHz NSS from radio chains and the firmware ratio; bound HE 160 and 80+80 MCS maps. |
| [954-wifi-ath11k-initialise-the-CE-descriptor-waitqueue-o.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/954-wifi-ath11k-initialise-the-CE-descriptor-waitqueue-o.patch) | Initialize CE descriptor waitqueues once per device so recovery cannot reset a queue with sleeping senders. |
| [955-wifi-ath11k-keep-the-radios-when-a-firmware-recovery.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/955-wifi-ath11k-keep-the-radios-when-a-firmware-recovery.patch) | Keep registered mac80211 radio objects and existing debugfs state alive when firmware recovery fails. |
| [956-wifi-ath11k-keep-the-srng-allocations-when-a-firmwar.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/956-wifi-ath11k-keep-the-srng-allocations-when-a-firmwar.patch) | Keep SRNG allocations during failed recovery, track CE ring setup and stop RX replenishment before cleanup. Preserve both pre- and post-poll CE crash checks. |
| [957-wifi-ath11k-clear-CRASH_FLUSH-only-after-recovery-re.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/957-wifi-ath11k-clear-CRASH_FLUSH-only-after-recovery-re.patch) | Keep CRASH_FLUSH set until CE and data rings are rebuilt. |
| [957-wifi-ath11k-don-t-send-A-MSDUs-on-mesh-interfaces.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/957-wifi-ath11k-don-t-send-A-MSDUs-on-mesh-interfaces.patch) | Limit mesh TX A-MSDU aggregation to one MSDU to avoid non-standard subframe lengths; RX behavior is retained. |
| [957-wifi-ath11k-make-external-IRQ-control-idempotent.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/957-wifi-ath11k-make-external-IRQ-control-idempotent.patch) | Guard physical IRQ transitions with NAPI lifecycle state; prevent repeated disables from increasing IRQ disable depth. |
| [957-wifi-ath11k-require-unique-station-addresses-per-radio.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/957-wifi-ath11k-require-unique-station-addresses-per-radio.patch) | Reject duplicate station addresses on the same radio across virtual interfaces. |
| [958-wifi-ath11k-hold-back-WMI-commands-while-the-firmwar.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/958-wifi-ath11k-hold-back-WMI-commands-while-the-firmwar.patch) | Reject ordinary WMI sends during firmware restart, including retrying waiters; allow restart-worker setup. |
| [958-wifi-ath11k-use-private-page-frag-caches-for-rxdma.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/958-wifi-ath11k-use-private-page-frag-caches-for-rxdma.patch) | Give RXDMA rings private page-fragment caches to isolate backing-page lifetimes and drain caches on teardown. |
| [959-wifi-ath11k-spread-the-PCI-DP-ring-interrupts-over-the-CPUs.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/959-wifi-ath11k-spread-the-PCI-DP-ring-interrupts-over-the-CPUs.patch) | Distribute independently vectored QCN9074 PCI data-path IRQs among CPUs, unwind setup failures and clear affinity hints on release. Shared MSI stays shared. |
| [999-ath11k-reduce-rx-monitor-rings.patch](../sources/openwrt/package/kernel/mac80211/patches/ath11k/999-ath11k-reduce-rx-monitor-rings.patch) | Limit RXDMA and monitor ring sizes to bound preallocated buffers on the 512 MB platform. |

### mac80211 queue memory

| Patch | Purpose |
| --- | --- |
| [306-mac80211-scale-the-TXQ-memory-limit-with-RAM.patch](../sources/openwrt/package/kernel/mac80211/patches/subsys/306-mac80211-scale-the-TXQ-memory-limit-with-RAM.patch) | Cap the default TXQ memory per wiphy at one thirty-second of kernel-visible RAM, respecting driver overrides. |

### Qualcomm Ethernet: PPE and EDMA

| Patch | Purpose |
| --- | --- |
| [0363-net-ethernet-qualcomm-honor-safe-NAPI-budgets.patch](../sources/openwrt/target/linux/qualcommbe/patches-6.18/0363-net-ethernet-qualcomm-honor-safe-NAPI-budgets.patch) | Use validated RX/TX NAPI budgets bounded by the networking core standard. |
| [0363-net-ethernet-qualcomm-ppe-fix-NAPI-disable-hang.patch](../sources/openwrt/target/linux/qualcommbe/patches-6.18/0363-net-ethernet-qualcomm-ppe-fix-NAPI-disable-hang.patch) | Track NAPI enabled state so repeated disable/delete operations cannot hang teardown. |
| [0364-net-ethernet-qualcomm-ppe-fix-port-unwind-in-ppe_port_mac_init.patch](../sources/openwrt/target/linux/qualcommbe/patches-6.18/0364-net-ethernet-qualcomm-ppe-fix-port-unwind-in-ppe_port_mac_init.patch) | Unwind only initialized Ethernet ports and clocks on setup failure; avoid negative array indexes. |
| [0365-net-ethernet-qualcomm-ppe-edma-rx-do-not-reuse-a-freed-skb.patch](../sources/openwrt/target/linux/qualcommbe/patches-6.18/0365-net-ethernet-qualcomm-ppe-edma-rx-do-not-reuse-a-freed-skb.patch) | Refresh the next skb for every RX descriptor so a dropped frame cannot be processed again after free. |
| [0366-net-ethernet-qualcomm-ppe-prevent-tx-error-counter-underflow.patch](../sources/openwrt/target/linux/qualcommbe/patches-6.18/0366-net-ethernet-qualcomm-ppe-prevent-tx-error-counter-underflow.patch) | Clamp XGMAC TX total-minus-good errors at zero to prevent unsigned counter wrap; does not correct hardware counter offsets. |
| [0368-net-ethernet-qualcomm-edma-spread-Rx-ring-interrupts-over-cores.patch](../sources/openwrt/target/linux/qualcommbe/patches-6.18/0368-net-ethernet-qualcomm-edma-spread-Rx-ring-interrupts-over-cores.patch) | Set EDMA RX ring IRQ affinity and hints per core; userspace may override affinity. |
| [0370-net-ethernet-qualcomm-edma-wake-the-Tx-queue-of-the-completed-ring.patch](../sources/openwrt/target/linux/qualcommbe/patches-6.18/0370-net-ethernet-qualcomm-edma-wake-the-Tx-queue-of-the-completed-ring.patch) | Wake the TX queue corresponding to the completed ring rather than the executing CPU. |
| [0371-net-ethernet-qualcomm-ppe-fix-multicast-queue-config.patch](../sources/openwrt/target/linux/qualcommbe/patches-6.18/0371-net-ethernet-qualcomm-ppe-fix-multicast-queue-config.patch) | Index multicast queue configuration relative to the multicast range and access its three-word entries. |

### Generic networking

| Patch | Purpose |
| --- | --- |
| [301-ubus-validate-concrete-lease-identities.patch](../sources/openwrt/package/network/services/dnsmasq/patches/301-ubus-validate-concrete-lease-identities.patch) | Reject wildcard and truncated identities in the new dnsmasq DHCP lease RPC without modifying the request buffer; limit client IDs to the 255-byte lease-file reader boundary and reject unsafe hostname tokens. |
| [302-ubus-check-lease-reply-nests.patch](../sources/openwrt/package/network/services/dnsmasq/patches/302-ubus-check-lease-reply-nests.patch) | Return an RPC error when lease reply array or table allocation fails, avoiding an invalid blobmsg cookie. |
| [303-ubus-reject-malformed-lease-requests.patch](../sources/openwrt/package/network/services/dnsmasq/patches/303-ubus-reject-malformed-lease-requests.patch) | Reject malformed add/delete requests before any lease mutation. |
| [601-net-udp-keep-DHCP-out-of-GRO.patch](../sources/openwrt/target/linux/generic/hack-6.18/601-net-udp-keep-DHCP-out-of-GRO.patch) | Exclude DHCP traffic from UDP generic receive offload. |

### Wireless userspace: hostapd

| Patch | Purpose |
| --- | --- |
| [076-nl80211-do-not-drop-DFS-state-events-for-a-BSS-without-a-frequency.patch](../sources/openwrt/package/network/services/hostapd/patches/076-nl80211-do-not-drop-DFS-state-events-for-a-BSS-without-a-frequency.patch) | Retain DFS state events for a BSS without a known frequency. |
| [890-Do-not-show-a-hidden-SSID-in-unsolicited-broadcast-P.patch](../sources/openwrt/package/network/services/hostapd/patches/890-Do-not-show-a-hidden-SSID-in-unsolicited-broadcast-P.patch) | Do not expose a hidden SSID in unsolicited broadcast probe responses. |
| [891-ACS-Fall-back-to-the-BSS-based-study-when-the-survey.patch](../sources/openwrt/package/network/services/hostapd/patches/891-ACS-Fall-back-to-the-BSS-based-study-when-the-survey.patch) | Use BSS-based ACS when the survey-based study yields no channel. |
| [892-VLAN-Open-the-link-event-socket-only-for-a-BSS-that-.patch](../sources/openwrt/package/network/services/hostapd/patches/892-VLAN-Open-the-link-event-socket-only-for-a-BSS-that-.patch) | Open the VLAN link-event socket only for a BSS configured with VLANs. |
| [893-Leave-a-control-interface-directory-without-permissi.patch](../sources/openwrt/package/network/services/hostapd/patches/893-Leave-a-control-interface-directory-without-permissi.patch) | Allow control-interface directory cleanup to tolerate missing removal permission. |
| [895-hostapd-add-VHT160-for-a-channel-switch-to-160-MHz.patch](../sources/openwrt/package/network/services/hostapd/patches/895-hostapd-add-VHT160-for-a-channel-switch-to-160-MHz.patch) | Include VHT160 capability when switching a supported radio to 160 MHz. |
| [896-ft-defer-PTK-installation-for-unassociated-AP-clients.patch](../sources/openwrt/package/network/services/hostapd/patches/896-ft-defer-PTK-installation-for-unassociated-AP-clients.patch) | Defer FT pairwise key installation for clients that have not associated. |

### Wireless inspection tools

| Patch | Purpose |
| --- | --- |
| [100-iw-util-fix-the-EHT-PHY-capabilities-buffer-size.patch](../sources/openwrt/package/network/utils/iw/patches/100-iw-util-fix-the-EHT-PHY-capabilities-buffer-size.patch) | Correct the EHT PHY capability buffer size in iw; not an enablement of EHT on this device. |
| [900-add-ipq9574-device-id.patch](../sources/openwrt/package/network/utils/iwinfo/patches/900-add-ipq9574-device-id.patch) | Recognize IPQ9574 in iwinfo device metadata. |

### Optional package recipes

| Patch | Purpose |
| --- | --- |
| [packages.patch](../sources/feeds/packages.patch) | Serialize non-thread-safe RRD creation/update calls; bind the unconfigured AdGuard Home setup wizard to loopback. |
| [900 client identity](../sources/supplements/adguardhome/patches/900-openwrt-lan-client-identity.patch) | Capture downstream client identity changes; final policy restricted by patch 920. |
| [910 RAM staging](../sources/supplements/adguardhome/patches/910-ram-stage-filter-updates.patch) | Stage normalized filters in RAM; replace changed content atomically. |
| [920 bound staging and snapshots](../sources/supplements/adguardhome/patches/920-bound-staging-and-neighbor-snapshots.patch) | Bound filter/snapshot input, opt-in persistent cache, statistics-only hints. |
| [930 fail-closed stage cleanup](../sources/supplements/adguardhome/patches/930-fail-closed-filter-stage-cleanup.patch) | Recover only verified abandoned stage files under an exclusive lock; reject cleanup failure before replacement. |
| [940 filter directory defaults](../sources/supplements/adguardhome/patches/940-preserve-filter-directory-defaults.patch) | Preserve defaults, require absolute persistent-cache work paths and tighten legacy data directory permissions as the service user. |
| [LuCI settings compatibility](../sources/supplements/luci-adguardhome/luci.patch) | Align LuCI form fields with the maintained service contract without changing firmware feeds. |
| [950 filter boundaries and setup](../sources/supplements/adguardhome/patches/950-validate-filter-boundaries-and-web-setup.patch) | Reject empty first downloads, enforce exact raw byte bounds, refuse unauthenticated existing configurations. |
| [010-golibs-pr13-lazy-logging.patch](../sources/supplements/adguardhome/dependency-patches/010-golibs-pr13-lazy-logging.patch) | Lazy log formatting. |
| [020-dnsproxy-pr554-lazy-dns-logging.patch](../sources/supplements/adguardhome/dependency-patches/020-dnsproxy-pr554-lazy-dns-logging.patch) | Avoid formatting disabled debug messages. |
| [030-urlfilter-pr55-file-read.patch](../sources/supplements/adguardhome/dependency-patches/030-urlfilter-pr55-file-read.patch) | Correct offsets and long-line retrieval. |
| [040-urlfilter-pr56-scanner.patch](../sources/supplements/adguardhome/dependency-patches/040-urlfilter-pr56-scanner.patch) | Reduce scanner allocations; preserve and report terminal I/O errors. |
| [050-urlfilter-pr57-parser.patch](../sources/supplements/adguardhome/dependency-patches/050-urlfilter-pr57-parser.patch) | Avoid unnecessary host-rule parsing. |
| [060-urlfilter-pr58-simple-match.patch](../sources/supplements/adguardhome/dependency-patches/060-urlfilter-pr58-simple-match.patch) | Direct simple domain matching with Unicode fallback and hostname normalization. |
| [070-urlfilter-pr60-compact-index.patch](../sources/supplements/adguardhome/dependency-patches/070-urlfilter-pr60-compact-index.patch) | Compact shortcuts and host index; supersedes PR54/59; expose DNS engine construction failures and test deduplication. |
| [080-urlfilter-pr60-preserve-window-order.patch](../sources/supplements/adguardhome/dependency-patches/080-urlfilter-pr60-preserve-window-order.patch) | Local compatibility adaptation preserves original shortcut ordering. |
| [090-urlfilter-bounded-cache.patch](../sources/supplements/adguardhome/dependency-patches/090-urlfilter-bounded-cache.patch) | Bound parsed-rule cache with CLOCK eviction. |
| [960-agh-pr8512-retry-backoff.patch](../sources/supplements/adguardhome/patches/960-agh-pr8512-retry-backoff.patch) | Cap retry interval. |
| [970-agh-pr8517-custom-rule-lock.patch](../sources/supplements/adguardhome/patches/970-agh-pr8517-custom-rule-lock.patch) | Serialize custom-rule updates. |
| [980-agh-pr8498-rebuild-lifecycle.patch](../sources/supplements/adguardhome/patches/980-agh-pr8498-rebuild-lifecycle.patch) | Serialize rebuild and close; release unpublished storage on failure. |
| [Experimental urlfilter 909f167](../sources/supplements/adguardhome/dependency-patches/100-urlfilter-experimental-909f167.patch) | Alternative complete engine; mutually exclusive with optimized urlfilter patches. |
| [120 experimental local adaptations](../sources/supplements/adguardhome/dependency-patches/120-urlfilter-experimental-local-adaptations.patch) | Consolidated local scanner, matching, attribution policy and regression corrections to the pinned experimental engine. |
| [990 reject incomplete filter scans](../sources/supplements/adguardhome/patches/990-agh-reject-incomplete-filter-scans.patch) | Preserve the previous engine and metadata; retry failed local rebuilds and prevent publication after shutdown. |
| [995 compressed query log](../sources/supplements/adguardhome/patches/995-querylog-bounded-compressed-storage.patch) | Opt-in bounded compressed blocks, asynchronous storage, disposable-history recovery and failure isolation. |
| [996 query-log defaults](../sources/supplements/adguardhome/patches/996-querylog-persist-new-defaults.patch) | Populate missing storage mode and budget through native configuration loading and writing; preserve explicit settings. |

## Main OpenWrt overlay

The following changes live together in [sources/openwrt.patch](../sources/openwrt.patch), rather than in separate inventory entries.

| Component | Effective behavior |
| --- | --- |
| Linux 6.18.65 | Pin the kernel archive and checksum; maintain generic kernel patch compatibility and the mac80211 sysfs namespace guard. |
| Kernel patch integration | Align generic networking, bridge/switchdev, PPPoE GRO/GSO, flowtable, IPv6, SMB, USB/PCI, crypto, MTD/block, LEDs and kernel tooling patch context with the pinned kernel. Not every context adjustment adds functionality. |
| WCSS-off profile | Add a 5 GHz-only profile using the JIDU6111 board identifier and its dedicated DTS. |
| netifd handler utility | Stop line reading at end of output; avoid spinning on EOF. |
| Wi-Fi regulatory handling | Only active radios contribute country configuration. |
| Monitor interfaces | Register monitor-mode virtual interfaces with netifd. |
| Wi-Fi recovery | Retry on PHY removal, detect vanished interfaces and restart their wireless device. |
| AP bridge and VLAN | Honor isolation and multicast-to-unicast settings, including inherited VLAN settings; avoid duplicate AP bridge setup paths. |
| HE spatial reuse | Advertise spatial-reuse restrictions when BSS coloring is unavailable. |
| Fast transition | Use the configured RADIUS shared secret or personal-network key for FT key derivation as applicable. |
| hostapd 824 | Wait indefinitely in epoll when no timeout exists, rather than busy-loop while idle. |
| hostapd 897 | Set RSNXE Used only when the AP advertises an RSNXE. |
| hostapd ubus | Guard allocation failures, retain requested channel across restart and validate supported 160 MHz channel switches. |
| Kernel diagnostics | Expose interrupt CPU-time accounting, running kernel configuration, optional scheduler statistics and allocation profiling configuration controls. |
| Build preparation | Include relevant build configuration in package preparation stamps to prevent incompatible object reuse. |
| Compiler integration | Enable supported source-path prefix mapping for the pinned official GCC; configure content-checked compressed local compiler caching. |
| Image assembly | Allow skipping the duplicate rootfs cache while maintaining the root filesystems needed by image assembly. |
| SDK assembly | Support bounded SDK archive compression; the release/package builder uses two zstd threads at level 8. |

The generic kernel patch changes include context maintenance and removal of redundant patch hunks; they should not be counted as independent runtime features. The canonical configuration enables pressure-stall information, process page monitoring, IRQ-time accounting and SLUB debugging support (without enabling SLUB debugging by default). Allocation profiling is excluded from the normal build; the mapping is retained for deliberate developer experiments. See [kernel observability](observability.md) for the capability contract, runtime activation and limitations.

## Device-specific files

| File | Purpose |
| --- | --- |
| [IPQ9574 board data](../sources/openwrt/package/firmware/ipq-wifi/src/board-jiorouter_ax6000-jidu6j11.ipq9574) | Integrated radio board data |
| [QCN9074 board data](../sources/openwrt/package/firmware/ipq-wifi/src/board-jiorouter_ax6000-jidu6j11.qcn9074) | Discrete radio board data |
| [WCSS-off DTS](../sources/openwrt/target/linux/qualcommbe/dts/ipq9554-jiorouter-ax6000-jidu6111-wcss-off.dts) | Disable integrated Wi-Fi, WCSS remoteproc and its reserved-memory node |
| [Packet steering hotplug](../sources/openwrt/package/network/config/netifd/files/etc/hotplug.d/net/20-packet-steering) | Reload enabled packet steering after WLAN interface creation; coalesce events using a pending directory and three-second delay |

Board-data redistribution is covered by the [included licenses](../sources/licenses/). Preserve the device-specific ART calibration and MAC/partition identity.

## Resource policies

### Receive-ring sizing

The ath11k ring-sizing patch configures the following entries per radio data path where applicable:

| Ring | Entries |
| --- | ---: |
| RXDMA buffer | 2048 |
| RXDMA refill | 2048 |
| RX monitor status | 256 |
| RX monitor buffer | 256 |
| RX monitor destination | 512 |
| RX monitor descriptor | 256 |

The policy bounds receive-buffer allocations while retaining TX completion ring sizing. Private RXDMA page-fragment caches reduce mixed backing-page lifetimes. Smaller monitor rings can affect capture workloads; measure actual throughput, drops and memory rather than assuming a fixed saving.

The mac80211 default transmit-queue memory limit is capped at kernel-visible RAM divided by 32 per wiphy, subject to its VHT/non-VHT defaults and driver-provided overrides. Kernel-visible RAM is not the advertised physical capacity.

### Networking and CPU distribution

PPE/EDMA and ath11k IRQ patches address separate receive paths. Ethernet affinity follows RX rings, while PCI wireless affinity requires independent MSI vectors. The hotplug script reapplies configured software packet steering. None guarantees equal CPU use for every flow. Verify IRQ placement, RPS, SQM/CAKE behavior and offload in representative traffic tests.

### Recovery and package integration

The ath11k WMI recovery patch explicitly depends on patches 954, 955, 956 and the CRASH_FLUSH patch 957. Apply them as an ordered group. Retain the distinction between cold initialization, failed recovery and driver removal when reviewing ownership and cleanup.

The feed overlay serializes non-thread-safe collectd RRD operations and restricts the base AdGuard Home setup listener to loopback. These recipes are built on demand. The maintained supplemental AdGuard recipe has its own patches and is selected explicitly; none is applied to the firmware root filesystem. See [packages](packages.md) and [supplements](supplements.md).

## Validation and maintenance

Use the exact source pin, applied patch order and native preparation results. Review upstream revisions and their effective content before changing any pin or patch. A patch reference may cover only part of an upstream submission.

Run the repository tests and scoped native preparation for affected areas. Check both board profiles and exact artifact/ABI identity for release builds. Exercise networking, radios, recovery, memory and enabled optional services using the [hardware checklist](hardware-testing.md). Record failures and untested cases; build success alone does not establish device stability.
