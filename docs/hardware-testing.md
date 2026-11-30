# Hardware verification

## Establish the test identity

Use authorized read-only SSH access to the router. Verify the host key before connecting. Record the release tag, source commit, exact sysupgrade SHA-256, booted radio, build ID and complete kernel package version:

```sh
make verify-router ROUTER=192.168.50.1
```

Use the actual router address. Build-host verification confirms artifact integrity, not boot, functionality or stability. Only report observations from the exact image and configuration tested.

Before installing a candidate, preserve a known-good image, matching signed feed, configuration, requested package list, service databases and board recovery data. Use Ethernet and require `sysupgrade -T` to pass. Follow the [installation guide](../README.md#install-safely).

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

Compare interrupt and interface counters over a known interval rather than using cumulative counts as rates. An all-CPU RPS or effective IRQ mask does not establish that interrupts or packet work are actually distributed. The pinned native steering implementation considers physical devices and their IRQ/NAPI topology; bridge and IFB masks can legitimately remain zero. Compare actual per-core IRQ/softirq deltas and CPU time during equal wired, wireless and CAKE workloads before changing affinity. Test one setting at a time and restore its prior value if throughput, latency, errors or thermal behavior regress. Do not enable an extra affinity daemon or blanket masks without a measured benefit. Compare zram physical allocator usage against logical swap occupancy, and keep the existing governor and swap defaults until representative pressure/load measurements justify a change. Inspect RX queue steering settings and Wi-Fi station counters for the actual configured interfaces. Sanitize logs, network identifiers, addresses and configuration before publishing results. Follow the [kernel observability contract](observability.md) for interface semantics, advanced diagnostic activation and repeatable performance tests.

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
