# Hardware verification

## Establish the test identity

Use authorized read-only SSH access to the router. Verify the host key before connecting. Record the release tag, source commit, exact sysupgrade SHA-256, booted radio, build ID and complete kernel package version:

```sh
make verify-router ROUTER=192.168.50.1
```

Use the actual router address. This command reads the installed identity and trusted key fingerprints; it does not identify the release tag or recover the original sysupgrade file's digest. Record those separately from the verified installation artifact and release metadata. An older image may lack the build marker. Build-host verification confirms artifact integrity, not boot, functionality or stability. Only report observations from the exact image and configuration tested.

Before installing a candidate, preserve a known-good image, matching signed feed, configuration, requested package list, service databases and board recovery data. Use Ethernet and require `sysupgrade -T` to pass. Follow the [installation guide](user/installation.md).

## Acceptance checklist

| Check | Required evidence |
| --- | --- |
| Boot | Correct board/build identity, mounted filesystems, usable LuCI and SSH |
| Reboot | Successful repeated startup and automatic service recovery |
| Memory | MemTotal, MemAvailable, slab, swap/zram and process PSS at idle and representative load; no unexplained OOMs |
| Wi-Fi | Supported radios, association/reassociation, retries, throughput, loss, firmware errors and recovery |
| Network | Wired LAN, WAN/WAN6, DHCP, DNS, firewall, reconnects and configured VLAN/USB WAN |
| Packages | Exact signed feed, package dependency resolution, kernel ABI, service startup and configured monitoring |
| Recovery | Verified backup and rollback method; recovery boot or failsafe when relevant |

Compare identical client hardware, radio settings, workload and traffic conditions when measuring performance. Measure CAKE/SQM and hardware offloading in separate appropriate configurations. Capture IRQ distribution and packet-steering behavior where relevant. Check configured DNS filters and memory usage under realistic blocklists and traffic. Record any failure, unexpected restart, service interruption or omitted feature.

For intermittent failures or suspected memory growth, use an extended representative observation (for example 72 hours). Duration alone is not evidence of stability.

## Memory and radio variants

The board device tree declares `0x20000000` bytes (512 MiB) of physical RAM. The integrated WCSS radio uses a 43 MiB (`0x2b00000` bytes) reserved-memory region at `wcss@4ab00000`. The pinned OpenWrt Qualcomm BE patches 0407 (secure WCSS nodes) and 0411 (disable WCSS reservation by default) define the reservation; the board enables it for dual-band. The [WCSS-off device tree](../sources/openwrt/target/linux/qualcommbe/dts/ipq9554-jiorouter-ax6000-jidu6111-wcss-off.dts) disables the integrated radio, remote processor and that region. The [artifact verifier](../scripts/firmware_artifacts.py) checks its exact size and status in both profiles, plus the discrete 5 GHz radio and calibration identity.

The [Development v1.1.0-dev.2 release evidence](https://github.com/NICxKMS/openwrt-jidu6111/releases/tag/v1.1.0-dev.2) records 45,088,768 reserved bytes in dual-band and zero in WCSS-off; its published manifest does not claim hardware acceptance for either profile. 43 MiB is the reservation removed, not a measured increase in free RAM. It represents about 8.4% of physical capacity. Other firmware carveouts, driver allocations, kernel memory, page cache and running services remain. Disabling the interface at runtime does not change the boot-time reservation.

For a hardware comparison, use the same build, comparable settings and workload, and Ethernet for both variants. Record `MemTotal`, `MemAvailable`, slab and swap after boot and under the same load; confirm the expected radio state. Report the actual difference separately from the reservation size. Do not infer hardware measurements from device-tree checks alone.

## Read-only diagnostic collection

From an authorized router shell, collect the relevant counters at idle and during representative load:

```sh
ubus call system board
cat /rom/etc/jidu6111-build
apk info -v kernel
cat /proc/meminfo
cat /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
cat /proc/interrupts
cat /proc/softirqs
ip -s link
iw dev
logread
```

Compare counters over a known interval, not cumulative totals. All-CPU RPS or IRQ masks do not prove distribution. Native steering uses physical-device IRQ/NAPI topology; bridge and IFB masks can legitimately remain zero. Inspect per-core IRQ/softirq deltas, CPU time, RX queue settings and station counters under comparable wired, wireless and CAKE workloads.

Change one setting at a time and restore it if throughput, latency, errors or temperature regress. Do not add an affinity daemon or blanket masks without measured benefit. Compare zram physical allocation with logical swap occupancy; retain governor and swap defaults until pressure/load measurements justify a change.

Sanitize logs, identifiers, addresses and configuration before publishing. See [observability](observability.md) for counter semantics, advanced diagnostics and repeatable tests.

## Stable evidence

Stable promotion requires confirmed production installation and a completed functional or stability test with all required check categories passing. Supply a sanitized JSON report to `make promote`. The alternate image has its own build-verification status; do not transfer hardware results between variants.

Example structure only (replace all placeholders, timestamps and check results with actual observations):

```json
{
  "source_commit": "<firmware source SHA>",
  "production": {
    "radio": "dual-band",
    "installed_radio": "<radio reported from the booted device tree>",
    "image_sha256": "<installed sysupgrade SHA-256>",
    "build_id": "<build ID read from /rom/etc/jidu6111-build>",
    "installed_kernel": "<full kernel APK version>",
    "confirmed_installed": true,
    "level": "stability-tested",
    "started_at": "2026-01-01T08:00:00Z",
    "ended_at": "2026-01-04T08:00:00Z",
    "configuration": "<sanitized configuration>",
    "workload": "<clients and representative load>",
    "observations": "<measured results and scope>",
    "checks": {
      "boot": "pass", "reboot": "pass", "memory": "pass", "wifi": "pass",
      "network": "pass", "packages": "pass", "recovery": "pass"
    }
  }
}
```

Use `functionally-tested` for completed functional evidence and `stability-tested` only for a completed suitable stability observation. Keep the report with the exact artifacts. See [release operations](release-operations.md#hardware-acceptance-and-stable).
