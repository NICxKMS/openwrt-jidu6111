# JIDU6111 hardware verification

Record the release tag, source commit, radio, exact sysupgrade SHA-256, booted image build ID and full installed kernel package version. Package or image verification on a build host establishes build verification. Record boot, functional, stability and confirmed production results only for the images actually observed. Use an authorized, read-only `make verify-router ROUTER=<address>` to collect firmware identity before and after testing.

| Area | Checks |
| --- | --- |
| Boot and recovery | Run `sysupgrade -T` before authorized flashing. Check board identity, filesystems, settings, services, repeated boot, Ethernet management and the saved rollback path. Test RAM boot or failsafe when recovery changes. |
| Radios | Check both radios on dual-band and 5 GHz on WCSS-off. Check association, throughput, retries, loss and ath11k or remoteproc errors. |
| Network | Exercise Ethernet, WAN/WAN6, DHCP, DNS, firewall, VLANs and USB WAN when configured. Check reconnects, IRQs and steering. Measure SQM/CAKE and hardware offload in the appropriate separate configurations. |
| Memory and stability | Capture MemTotal, MemAvailable, pressure, slab, zram/swap and process usage at idle and under representative load. Record OOM events, crashes, service restarts, connectivity failures and memory growth. |
| Packages | Verify matching signed index and APK install, dependency resolution and full kernel ABI. Exercise local monitoring, settings and statistics where installed. |

Choose observation time by risk. Changes to kernel, driver, device tree or memory warrant extended representative load and repeated reconnects. Use a 72-hour observation where relevant to intermittent failures or memory growth. Keep the clients, Wi-Fi settings, traffic, time and configuration comparable for before-and-after measurements. Report actual outcomes and describe any configured features omitted.

For Stable, record the one confirmed production installation and disclose the untested alternate. Use only sanitized observations. The approval confirms the exact recorded image and its use as production.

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
    "started_at": "2026-12-01T08:00:00Z",
    "ended_at": "2026-12-04T08:00:00Z",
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

Use `functionally-tested` when the production image has functional evidence. Reserve `stability-tested` for a suitable completed observation. Keep reports with the exact retained artifacts.
