# Qualcomm PPE and EDMA counters

[All guides](README.md) · [Hardware testing](hardware-testing.md)

Authority: the pinned Linux 6.18.66 tree under drivers/net/ethernet/qualcomm/ppe, specifically ppe_debugfs.c, ppe_regs.h, edma_debugfs.c, edma.h, edma_rx.h, edma_tx.h, edma_ethtool.c, edma_port.c and ppe_port.c. Both JIDU6111 profiles retain the Ethernet PPE/EDMA device; WCSS-off disables the integrated radio, not Ethernet. Actual availability depends on driver initialization, debugfs mount, permissions and interface type. The fixtures were captured on Linux 6.18.60; the interface descriptions refer to the pinned 6.18.66 source. No new driver instrumentation is introduced.

## Prefer standard interface counters

Read /proc/net/dev or rtnetlink (prefer one batched read to many sysfs attributes). The EDMA netdev ndo_get_stats64 calls ppe_port_get_stats64, which derives standard link statistics from MAC MIBs. These are not simply software DMA traffic counters. Count selected WAN/logical interface totals once and distinguish port/bridge/VLAN/IFB scope; do not add them together.

`ethtool -S IF` on a PPE Ethernet netdev emits a decimal name/value list. The driver emits 20 EDMA per-netdev counters **first**, followed by the MAC MIB block (edma_gstrings_stats and xgmib_info). Duplicate keys include rx_bytes and tx_bytes. Parse as an ordered list or use separate namespaces; a dictionary keyed only by name silently loses a counter. Do not use order on an unknown driver: validate the exact EDMA prefix first. The [sanitized fixture](fixtures/ethtool-wan.txt) preserves the duplicate names.

- EDMA block (u64 software counters): rx_bytes/tx_bytes are bytes; rx_packets, tx_packets, rx_dropped, tx_dropped, rx_fraglist_packets, rx_nr_frag_packets, rx_nr_frag_headroom_err, tx_nr_frag_packets, tx_fraglist_packets, tx_fraglist_nr_frags_packets, tx_tso_packets, tx_tso_drop_packets, tx_gso_packets, tx_gso_drop_packets and tx_queue_stopped_cpu0..3 are event/packet counts. Segmentation/fragment events do not necessarily equal wire packets. Per-CPU snapshots are summed; lifetime is netdev/driver state.
- MAC block: tx_bytes, tx_bytes_g, rx_bytes, rx_bytes_g, rx_drop_bytes are bytes; tx_lpi_usec and rx_lpi_usec are microseconds; other names are frame/event counts, including size buckets, pause, CRC, FIFO, LPI transitions and drop frames. The driver exposes u64 values, but raw XGMAC registers are 64 bits except tx_lpi_usec, tx_lpi_tran, rx_frag_err, rx_jabber_err, rx_undersize_g, rx_oversize_g, rx_wdog_err, rx_lpi_usec, rx_lpi_tran (32 bits). GMAC registers are 32 bits except byte counters (64 bits). The driver accumulates GMAC samples in u64 fields on its existing 120000 ms delayed work and merges them into unified XGMAC names; this can cause stepwise updates. Some exported fields combine multiple underlying counters. Raw 32-bit register rollover/driver reset can therefore produce discontinuities even in a u64 export. No extra polling worker is needed. Do not assume a globally atomic snapshot or invent unseen values on failed hardware reads.
- Read invokes the driver's existing per-CPU snapshot and MIB register reads; no explicit counter clear in the ethtool read callback. GMAC accumulation is already handled by the driver. Begin with 30–60 s sampling for detailed errors; use ordinary interface stats for frequent rates.

## PPE debugfs

Paths are /sys/kernel/debug/ppe/ plus each filename below. Output is sparse, section-labeled decimal records with optional wrapped continuation lines. Port, vsi and queue numbers are zero-padded **decimal**, not octal, and are hardware indexes (not Linux ifindexes). A complete successful read is sparse. In port_rx and l2_forward the source prints rows only if the primary packet counter is nonzero, so a missing row does not prove the drop count is zero. Other sections use their own nonzero predicates. Missing file, failed/truncated read or unmapped index is unknown. Do not assume index-to-interface mapping without verifying the device tree and driver setup.

| File | Exact section labels and tuple order | Source widths / units | Source work per complete read |
| --- | --- | --- | --- |
| bm | BM SILENT_DROP: count(port); BM OVERFLOW_DROP: count(port); BM USED/REACT: used/react(port) | drop u32 packets; used 11-bit and react 9-bit current buffer gauges | 8 + 30 + 2×15 table/register accesses |
| parse | PARSE TPRX/IPRX: tunnel/ingress(port) | both u32 packets | 2×8 |
| port_rx | PORT RX/RX_DROP and VPORT RX/RX_DROP: rx/drop(port) | both u32 packets; drop assembled from 24+8 bits | 8 + 256 five-word entries |
| vlan_rx | VLAN RX: count(vsi) | u32 packets | 64 three-word entries |
| l2_forward | L2 RX/RX_DROP: rx/drop(vsi) | u32 packets | 64 five-word entries |
| cpu_code | CPU CODE: count(cpucode:N) or count(port=NNNN),dropcode:N | u32 packets; 256 CPU codes, then 128 drop codes × 8 ports | 1280 three-word entries |
| vlan_tx | VLAN TX: count(vsi) | u32 packets | 64 three-word entries |
| port_tx | VPORT TX/TX_DROP and PORT TX/TX_DROP: tx/drop(port) | both u32 packets, separate tables | 2×(256 + 8) three-word entries |
| qm | QUEUE TX/PEND/DROP: tx/pending/drop(queue) | tx/drop u32 packets, pending 13-bit queue gauge; selected forced-drop counts, not comprehensive drop totals | 300 × (3-word tx, 1-word pending, 3-word drop) |

The read callback dispatches to register reads/bulk reads and seq_file formatting; it does not invoke the separate counter-clearing write callback. Hardware-specific read semantics beyond the driver source are not claimed. Never write these files, even if privileged and mode appears read-only. A read is not an atomic snapshot across all entries. Hardware u32 counts can wrap; compute modulo 2^32 only with a continuous identity and plausible interval, otherwise mark a reset/unknown. Reboot, driver reinitialization, explicit counter clears and table reuse invalidate deltas. Gauges are not cumulative and must not use rollover arithmetic.

The table access counts above are structural cost estimates, not CPU benchmarks. Sparse output does not avoid scanning the full table. cpu_code, qm, port_rx and port_tx are particularly unsuitable for frequent collection. Keep PPE scans on demand; benchmark before enabling periodic reads. See [PPE fixture](fixtures/ppe.txt).

## EDMA ring and error diagnostics

Paths under /sys/kernel/debug/ppe/edma/stats/:

| File | Record keys | Width / meaning |
| --- | --- | --- |
| rx_ring_stats | rxdesc[N]:src_port_inval, src_port_inval_type, src_port_inval_netdev; rxfill[N]:alloc_failed, page_alloc_failed | u64 event counts for invalid source port/type/netdev and receive-buffer/page allocation failures |
| tx_ring_stats | txcmpl[N]:invalid_buffer, errors, desc_with_more_bit, no_pending_desc; txdesc[N]:no_desc_avail, tso_max_seg_exceed | u64 completion/descriptor events; more-bit events are not necessarily errors; no descriptor and excessive TSO segment counts indicate pressure/limits |
| err_stats | axi read error; axi write error; Rx descriptor fifo full; Rx buffer size error; Tx SRAM full; Tx data length error; Tx timeout; Tx completion buffer full | u64 event counts aggregated over possible CPUs |

Output includes banners, blank lines and section headers. Match decimal ring IDs and field names, not line numbers. Ring IDs start at the configured hardware ring_start and need not start at zero. Read callbacks allocate temporary arrays proportional to the number of rings, copy synchronized software counters and format them; error reads allocate one aggregate and iterate possible CPUs. No read-side clearing or register scanning in these callbacks. Counters are cumulative since driver/ring initialization; handle reinitialization and possible u64 wrap (practically rare), do not subtract a new ring's counters from a previous instance. These are not queue occupancy or exact lost-packet counts. Begin on demand; sparse periodic error polling can be considered after measuring. See [EDMA fixture](fixtures/edma.txt).

## Boundaries

These counter domains overlap. MAC, EDMA, PPE ingress/egress, queue and conntrack numbers describe different stages. None supplies a general offload ratio, active hardware flow count, flow-table occupancy or hardware memory charge. Do not derive these quantities by subtraction or aggregation. For SQM use qdisc counters; for traffic use the appropriate interface counters. WCSS-off and dual-band should expose the same Ethernet interfaces when healthy, but actual runtime validation of both is pending.
