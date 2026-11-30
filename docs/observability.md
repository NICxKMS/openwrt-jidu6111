# Kernel observability contract

The JIDU6111 firmware supplies native Linux and Qualcomm diagnostic interfaces for the independent Nicx Router Monitor repository. Both radio profiles use one Linux configuration; the WCSS-off device tree changes radio availability and reserved memory, not the accounting policy. No monitor daemon, automatic advanced diagnostic activation, flash logging or additional process hierarchy is introduced here.

## Configuration and decisions

The pinned Linux 6.18.65 source and resolved configuration are the authority. OpenWrt copies CONFIG_KERNEL_* into the Linux target configuration before native Kconfig resolution. The overlay exposes kernel configuration introspection and optional scheduler statistics; upstream already exposes TASKSTATS and selects its three accounting options. The build collector checks the actual Linux .config using scripts/kernel_capabilities.py and retains the resolved configuration and capability assertions in jidu6111-buildinfo.json. Artifact collection and independent verification also decode IKCONFIG from all four bootable images and check the same capability contract. Sysupgrade and recovery kernel configurations legitimately differ in initramfs settings. A successful build is not runtime validation.

| Capability | Policy | Reason and cost |
| --- | --- | --- |
| PROC_PAGE_MONITOR, VM_EVENT_COUNTERS | On | PSS/USS estimation, fault/reclaim counters; page walks cost CPU on read |
| PSI, PSI_DEFAULT_DISABLED=n | On | CPU, memory and I/O contention, including cgroup pressure; ongoing stall bookkeeping |
| TICK_CPU_ACCOUNTING, IRQ_TIME_ACCOUNTING, CPU_FREQ_STAT | On | ARM64 separate interrupt time and frequency residency; clock sampling and transition bookkeeping |
| CGROUPS, CGROUP_CPUACCT, CGROUP_SCHED, MEMCG, BLK_CGROUP, CGROUP_PIDS | Compiled | Retain existing cgroup v2 functionality; controller presence does not mean subtree activation |
| MEMCG_V1 | Off | Unified hierarchy only for memory |
| SLUB_DEBUG, SLUB_DEBUG_ON=n | Support only | Slab statistics; no automatic poisoning, red zones or allocation tracking |
| IKCONFIG, IKCONFIG_PROC, KALLSYMS | On | Compressed running configuration and symbol names, not a full debug-symbol image |
| TASKSTATS, TASK_XACCT, TASK_IO_ACCOUNTING | On | Generic netlink and per-task I/O accounting; adds persistent per-task counters and exit-path work |
| TASK_DELAY_ACCT, SCHEDSTATS | Compiled, runtime inactive | Delay and scheduler investigations; additional task fields, code and possible scheduling overhead even inactive |
| MEM_ALLOC_PROFILING | Compiled; default boot mode never | Allows a deliberately selected diagnostic boot; permanent code/tag overhead remains unmeasured |
| PERF_EVENTS, KASAN, KCSAN, KFENCE, LOCKDEP, PAGE_OWNER, DEBUG_PAGEALLOC, ZRAM_MEMORY_TRACKING | Off | No demonstrated need for heavier debug instrumentation |
| MAC80211_DEBUGFS, DEBUG_FS | Retained | Existing driver diagnostics; no automatic verbose logging or tracing |

Optional htop, ip-full, iperf3, conntrack and tc-full are signed-feed packages. Existing ethtool and iw remain in the base image. SQM/CAKE support is retained. tc-full provides the same tc alternative as tc-tiny with additional features and dependencies; prefer the lightweight variant for ordinary SQM if sufficient. Do not install both deliberately just to collect counters. perf requires additional kernel instrumentation and is excluded. TASKSTATS consumers need a compatible generic-netlink client; do not add a resident collector solely to use this interface. /proc/PID/io already exposes useful I/O counters without such a client.

### Deliberate diagnostic activation

In Linux 6.18.65, kernel/delayacct.c initializes delay accounting inactive, and kernel/sched/core.c uses a false static key for optional scheduler statistics. An administrator may inspect and temporarily enable the following sysctls if present, after recording their existing values. Never set these at boot or from the monitor. Restore the original values after a bounded investigation; check the actual values rather than assuming defaults.

```sh
cat /proc/sys/kernel/task_delayacct /proc/sys/kernel/sched_schedstats
# Explicit diagnostic session only, as root:
sysctl -w kernel.task_delayacct=1
sysctl -w kernel.sched_schedstats=1
# After measurement, restore inactive state if that was the original state:
sysctl -w kernel.task_delayacct=0
sysctl -w kernel.sched_schedstats=0
```

Delay structures are allocated for tasks created while delay accounting is active. Already-running tasks without a structure cannot be assumed to acquire one or report historical delay. Disabling stops collection; it is not an accounting reset or a guarantee of immediate reclamation of existing task structures. Scheduler counters may retain prior values; use interval deltas within one activation epoch. /proc/PID/schedstat provides runtime, runqueue wait and timeslice counts where supported; /proc/schedstat is versioned, per-CPU/domain data. TASKSTATS units vary by field (see include/uapi/linux/taskstats.h); delay fields are ns and counters may be unavailable.

Allocation profiling support is compiled in, with MEM_ALLOC_PROFILING_ENABLED_BY_DEFAULT and MEM_ALLOC_PROFILING_DEBUG disabled. Documentation/mm/allocation-profiling.rst and lib/alloc_tag.c explicitly default to **never**: /proc/sys/vm/mem_profiling is read-only and /proc/allocinfo is absent in a normal boot. The default is intentionally not a runtime-toggleable state.

A recovery-tested diagnostic boot of the *same* image may supply the native kernel command-line parameter `sysctl.vm.mem_profiling=0,compressed` (inactive, potentially runtime-toggleable), or `sysctl.vm.mem_profiling=1,compressed` (active from boot). No boot arguments or bootloader settings are changed by the firmware or monitor. The safe device-specific method to supply a temporary boot argument has not been validated; do not edit persistent bootloader environment or flash a modified image merely to activate profiling.

After a deliberately supported diagnostic boot, confirm /proc/allocinfo is readable and /proc/sys/vm/mem_profiling writable; check kernel warnings for failed initialization. An administrator may then enable collection with `sysctl -w vm.mem_profiling=1` and disable it with `sysctl -w vm.mem_profiling=0`. Reboot normally to return to never and release boot-time profiling metadata. Enabling after boot does not account for earlier allocations. Treat snapshots as outstanding tagged allocation bytes/counts, not cumulative allocation traffic or total kernel memory; use sparse on-demand reads.

The uncompressed page-extension reference alone would be about 1 MiB for 512 MiB with 4 KiB pages (8 bytes per page), excluding extension alignment, sparse sections, tags, per-CPU counters and code. Compressed tags require available page flag bits and can fail; neither zero overhead nor later activation is guaranteed. Even never mode retains compiled code, static tags and changes to kernel structures (Kconfig selects CODE_TAGGING, PAGE_EXTENSION and SLAB_OBJ_EXT). Compare image size and idle memory against a configuration without profiling before accepting the candidate; remove support again if the cost is unjustified. No third firmware flavor.

## Service accounting and memory controller

Pinned procd fb611687 mounts cgroup2 in initd/early.c and places service instances in /sys/fs/cgroup/services/<service>/<instance> (service/instance.c), while jail/cgroups.c enables requested controllers for its own resource management. Ordinary services do not automatically activate controllers. Read-only inspection of the installed router found root and services subtree_control empty, while services/cpu.stat exists. Do not infer memory.current from CONFIG_MEMCG alone.

Use actual /proc/PID/cgroup membership, procd service list RPC and process start times to associate descendants. Sum instance CPU deltas or the parent aggregate, never both. For memory, use per-process PSS rollup with PID/start-time deduplication as the fallback; it is not equivalent to cgroup-charged memory.

The local procd patch implements an explicit opt-in within the existing service-start path. It checks the cgroup2 filesystem, prepares the existing service parent, and writes only +memory to the root, services and per-service subtree_control files before the instance joins its leaf. The kernel enforces controller availability and the no-internal-process rule. Failed writes produce a warning without replacing the original join result or changing VRF, restart, stop or cleanup behavior. The patch never sets limits, writes -memory or moves other processes. A partial activation can persist when an ancestor succeeds and a descendant fails; discover actual memory.current availability per instance rather than treating the marker as proof.

On an authorized candidate **after hardware boot testing**, create the root-owned marker and reboot normally to activate accounting consistently; do not create it mid-session (newly started services would otherwise attempt activation while existing charges remain elsewhere):

```sh
touch /etc/jidu6111-service-memory-accounting
# Reboot during an approved maintenance window, then inspect:
cat /sys/fs/cgroup/cgroup.subtree_control
cat /sys/fs/cgroup/services/cgroup.subtree_control
# Inspect the service and instance discovered from actual cgroup membership.
```

To return to ordinary operation, remove the marker and reboot in an approved maintenance window. Removing it alone does not disable already enabled controllers. The marker is absent by default; recreate it explicitly after a firmware upgrade if not preserved. Root activation changes accounting for immediate children of the root and may alter charging/reclaim behavior. Existing allocations are not automatically reattributed when tasks move; memory limits are unchanged, but memory-controller overhead is real. Restarts can recreate cgroups, resetting their lifetime counters. Use the native hierarchy only; CPU controller activation is not needed for basic cpu.stat usage accounting. No monitor-side cgroup writes or process migration.

The opt-in code is not a claim of successful live activation. Validate boot, normal and jailed service lifecycle, VRF-bound services, respawn, busy parent fallback, memory.current/peak/stat/events availability, overhead and no changes in limits on both radio configurations before relying on it. Use PSS fallback when the controller is inactive or unavailable.

## Interface contract for the monitoring repository

Read as an authorized local observer. Proc/sysfs accessibility varies by kernel policy, interface, namespace and privileges; smaps, task I/O, kernel logs, debugfs and some taskstats requests may require root or capabilities. Never relax access controls or expose raw diagnostics directly to the internet. Missing or inaccessible values are unknown, not zero. The following interfaces are expected from the resolved config and inspected source, not promises that every device exports every field. Read rate suggestions are upper bounds to start with, not measured performance results.

| Interface | Units and meaning | Lifecycle / read policy |
| --- | --- | --- |
| /proc/stat | Per CPU USER_HZ ticks: user, nice, system, idle, iowait, irq, softirq, steal, guest, guest_nice; guest is already included in user/nice | Cumulative since boot; delta over interval, account for CPU hotplug and iowait decreasing; 5–10 s |
| /proc/PID/stat, status, statm | CPU ticks, start time ticks, RSS pages or KiB per field, faults/counts | PID + start time identity; counters reset with task; 10–30 s |
| /proc/PID/smaps_rollup (PROC_PAGE_MONITOR) | KiB RSS/PSS; USS estimate Private_Clean + Private_Dirty (account for huge-page fields separately); Swap, SwapPss | Snapshot, page-table walk; collect selected services at 30–60 s or slower; do not sum raw RSS for shared memory |
| /proc/meminfo | KiB except fields with explicit other units; MemAvailable is an estimate; slab, stacks, page tables, per-CPU, vmalloc, swap | Snapshot, overlapping fields; 10 s; no additive reconciliation of all fields |
| /proc/vmstat (VM_EVENT_COUNTERS) | Mixed counts and page counts; use field definitions and page size for byte conversion | Some gauges, most event counters cumulative; 10–30 s; reboot resets |
| /proc/pressure/{cpu,memory,io} (PSI) | avg10/60/300 percentages; some/full total microseconds stalled | Averages + cumulative totals, boot/cgroup lifetime; 10 s; system CPU full is not meaningful |
| /sys/devices/system/cpu/cpufreq/policy*/stats/time_in_state | Frequency kHz and residency in USER_HZ units; policy related_cpus, governor, current freq kHz where available | Cumulative policy lifetime; not independent per-core values for shared policy; 30 s; conditional driver support |
| /proc/interrupts, /proc/softirqs | Per-CPU interrupt/event counts, including CE, DP_EXT and NET_RX/NET_TX | Cumulative, IRQ remapping/rebind can reset; 10–30 s; compare deltas, not utilization |
| /proc/irq/N/{smp_affinity_list,effective_affinity_list} and /sys/class/net/IF/queues/{rx-*,tx-*}/{rps_cpus,xps_cpus} | CPU lists or hexadecimal masks | Configuration snapshots; optional files, inspect at startup or on change; never write |
| /proc/net/softnet_stat | 15 hex columns described below | Per CPU cumulative counters and queue gauges; 10 s; handle 32-bit wrap and CPU ID |
| /sys/class/net/IF/statistics/*; /proc/net/dev; ethtool IF / ethtool -S IF | Bytes, packets, errors, drops; link speed Mb/s, link state; driver-specific names | Interface lifetime, driver reset possible; 10 s standard counters, slower detailed driver reads |
| /sys/fs/cgroup/services/.../cpu.stat, cpu.stat.local | usage_usec/user_usec/system_usec, conditional controller throttling fields; local excludes descendant contribution for fields exposed | Cumulative cgroup lifetime; 10–30 s; do not assume local includes all usage fields |
| cgroup cpu.pressure, memory.pressure, io.pressure | PSI fields as above | Cgroup lifetime; conditional |
| memory.current, memory.peak, memory.stat, memory.events, memory.events.local, memory.swap.current | Bytes for memory gauges, event counts in events and selected stat fields | Conditional controller activation; memory.peak high water mark, events cumulative; no resetting peak; memory.stat mixed units |
| io.stat, pids.current | Per-device bytes and I/O counts; current task count | Conditional io/pids controller; device/cgroup lifetime, gauges separate from counters |
| /proc/PID/io, TASKSTATS, /proc/PID/schedstat, /proc/schedstat | Per-task byte counts, syscall counts, CPU/delay nanoseconds per documented field | Cumulative task lifetime/activation epoch; 30–60 s or targeted; no persistent exit accounting listener |
| /proc/slabinfo, /sys/kernel/slab/ | Object counts, object size bytes, slab pages and allocator data | Snapshot, aliases and merged caches; 60–300 s or on demand; no debug attribute writes |
| /proc/vmallocinfo, /proc/buddyinfo, /proc/zoneinfo, /proc/pagetypeinfo | Virtual ranges/bytes, free blocks by order, pages, zone and fragmentation statistics | Snapshot, potentially large/expensive; on demand or 5 min; not all virtual bytes are resident RAM |
| /proc/net/sockstat, sockstat6 | Socket counts and protocol-specific memory page counters | Snapshot, convert only documented page fields; 30 s |
| /proc/iomem, /sys/firmware/devicetree/base/{memory*,reserved-memory} | Physical ranges; big-endian DT cells per #address-cells/#size-cells | Boot inventory, privileged addresses may be masked; do not treat reserved regions as Linux allocator allocations |
| /sys/kernel/debug/dma_buf/bufinfo, /sys/devices/.../dma_pool where present | Driver DMA-BUF/pool-specific byte and object counters | Conditional, on demand; not comprehensive DMA accounting |
| /sys/block/zram*/mm_stat, /proc/swaps | zram fields in bytes (plus pages/count fields per ABI), swap KiB | Device lifetime, reset possible; 30 s; no per-entry tracking |
| /proc/diskstats, df -Pk, df -Pi | I/O counts, 512-byte sectors, ms; filesystem KiB/inodes | Device cumulative and filesystem gauges; 30–60 s; avoid double counting partitions |
| /sys/class/thermal/thermal_zone*/{type,temp}, cooling_device*/{type,cur_state,max_state} | Millidegrees C where standard thermal ABI; cooling state index | Snapshot, optional; 30 s; cooling state is not necessarily measured CPU throttling |
| /proc/sys/net/netfilter/nf_conntrack_{count,max}, /proc/net/stat/nf_conntrack | Current entries/limit; header-defined hexadecimal per-CPU statistics | Conditional module; 10–30 s; count is a gauge, do not sum duplicate entries field; conntrack -S optional |
| tc -s qdisc show dev IF | Bytes/packets, drops, backlog, ECN and qdisc-specific delay fields | Conditional installed tc/qdisc; cumulative since qdisc creation, backlog instantaneous; 10–30 s |
| iw dev IF station dump, iw dev IF survey dump | dBm, PHY bitrate, bytes/packets, retries/failures, airtime us where present; survey time ms and noise dBm | Station association/driver lifetime; 30 s; channel busy / active delta, not PHY throughput |
| logread / dmesg | Events incl. OOM, ath11k crash/recovery, allocation failures | Bounded rings, timestamps and resets; consume incrementally, sanitize sensitive content; no persistent flash writes |
| /proc/allocinfo (MEM_ALLOC_PROFILING, diagnostic boot only) | Outstanding bytes and allocation counts by source tag; not total kernel RAM | Privileged snapshot, on demand; absent in normal never mode, reset on boot, no pre-activation history |
| /proc/config.gz, /proc/kallsyms | Kernel configuration and symbols | Boot identity; read once; addresses restricted by kernel policy |

### softnet_stat, Linux 6.18.65

From net/core/net-procfs.c softnet_seq_show: columns are hexadecimal, 1-based as follows: 1 processed, 2 drops, 3 time_squeeze, 4–9 reserved zeros, 10 received_rps, 11 flow_limit_count, 12 combined input/process queue length, 13 CPU ID, 14 input queue length, 15 process queue length. Columns 1–3, 10–11 are cumulative u32 counters; 12, 14, 15 are instantaneous queue lengths, not cumulative packets. CPU ID is explicit because offline CPUs are omitted. Time-squeeze measures budget/time exhaustion events, not packet loss. Driver offload traffic may bypass software backlog.

### Qualcomm driver-specific interfaces

The pinned PPE driver (drivers/net/ethernet/qualcomm/ppe/ppe_debugfs.c) exposes /sys/kernel/debug/ppe/{bm,parse,port_rx,vlan_rx,l2_forward,cpu_code,vlan_tx,port_tx,qm}. It reads hardware tables and may contain many indexed entries; inspect the driver-specific field widths, table and direction, not a universal interface schema. Do not write any file: the implementation has counter-clear operations even though these entries are registered with read-only mode. Counter wraps, driver reset and hardware table index reuse are possible. The EDMA subdirectory exposes edma/stats/{rx_ring_stats,tx_ring_stats,err_stats}, with ring-indexed allocation, invalid descriptor and error counts. Read these only on demand initially. The installed router exposed the PPE directory; the new image requires independent runtime validation.

The presence of PPE packet counters does not establish a flow count, flow-table occupancy, per-flow bytes, acceleration hit rate or a total forwarded traffic number. Use conntrack and software qdisc/interface statistics separately; do not sum overlapping hardware and software counters or claim a precise offload ratio. No new driver debug hooks are needed for this scope. ath11k/mac80211 station and survey data are preferred; debugfs driver files are conditional on radio, backports and firmware. Preserve existing MAC80211_DEBUGFS; do not enable ath11k debug logging or firmware tracing. Ring depth is not an exact memory charge. Radio recovery events may be inferred from log messages, not a universally exported counter.

## Verification and performance

Before publication, inspect the resolved OpenWrt and Linux configurations, capability assertions and both image inventories. Verify the APK feed and SDK identity. Confirm /proc/config.gz satisfies the capability contract and matches the embedded config for the booted image (the saved build config can contain recovery-specific initramfs settings) and sample the interfaces above with the monitor disabled. Confirm task_delayacct and sched_schedstats are 0 before any diagnostic session. Check service startup/restart/stop, cgroup membership and missing controller behavior without activating limits. Compare marker absent and present only after approved reboots, and verify default never-mode profiling has no allocinfo file. Use a recovery-tested temporary diagnostic boot before measuring active profiling.

Compare the currently installed firmware and candidate with identical router/client hardware, radio profile, MTU, routing/offload, test endpoints and environmental conditions. Record boot duration, idle CPU, MemAvailable/slab, task count, image sizes, interface/IRQ counters and thermal readings. At minimum repeat 3 comparable wired forwarding tests, Wi-Fi tests, loaded latency and SQM/CAKE tests, with offload and SQM measured in their appropriate separate modes; repeat monitor disabled/enabled and advanced modes inactive/active separately. Use identical sample intervals, report medians and variation; avoid attributing differences between unrelated kernel revisions to accounting alone. Prefer an accounting-only comparison using identical source/config apart from the new capabilities. Targets: less than 2% forwarding throughput regression, preferably less than 1 ms additional loaded latency, no material idle CPU/RAM regression, no persistent telemetry writes, no PPE or radio regressions. Record failure and unknown results. No physical results are claimed by build verification.

RAM accounting must distinguish physical capacity, Linux-managed memory, firmware carveouts, shared userspace pages, kernel caches and overlapping counters. Neither PSS nor memcg equals total attributable physical RAM. Qualcomm firmware and hardware may allocate memory outside accessible kernel counters; report unattributed/reserved memory explicitly rather than inventing a reconciliation.
