# Recover your router

[Home](../../README.md) · [All guides](../README.md) · [Troubleshooting](troubleshooting.md)

Choose the least disruptive recovery method. A boot failure, missing DNS service and forgotten configuration are different problems; do not reset or reflash for every failure.

## Prepare before a failure

Save these on a computer that can be used without internet access, with the applicable checksums and installation/recovery instructions:

| Backup | What it restores |
| --- | --- |
| Verified known-good sysupgrade | Firmware, if the router can run a compatible sysupgrade |
| Verified compatible initramfs / recovery path | Temporary boot or board-specific recovery |
| Matching signed feed | Compatible optional software |
| LuCI configuration archive | Supported settings, not a complete flash backup |
| Package list and separate service data | Requested applications and their saved data |
| Original device-specific flash backups and boot environment | Calibration, factory data and stock recovery prerequisites |

Keep private backups secure. A legacy Stable release may have no attached recovery image; establish a verified path independently before a risky upgrade. Do not treat an unrelated RAM-boot image as a guaranteed recovery solution. Save local copies of the relevant upstream reference and this guide.

## Management access

If the router boots but LuCI is inaccessible:

1. Connect directly to a LAN port. Disconnect conflicting VPNs or other local routes and set the computer to obtain an IP address automatically.
2. Check the computer's default gateway; try that LAN address in a browser. If a clean OpenWrt configuration is expected, try `192.168.1.1`. If DHCP does not respond, use a temporary static address only on the known LAN subnet (for default LAN, e.g. `192.168.1.2/24`). Return the computer to automatic addressing afterward.
3. If an authorized SSH session is still available, inspect the active configuration and logs. Correct the specific problem rather than resetting everything. If the address or network is unknown, do not guess flash settings.

If configuration prevents both web and SSH access, use the [OpenWrt failsafe procedure](https://openwrt.org/docs/guide-user/troubleshooting/failsafe_and_factory_reset) for the running firmware and board. Confirm how to enter failsafe before attempting it. A factory reset loses settings and may remove optional application data; use it only when a recoverable configuration or backup is available.

## DNS service recovery

If you use the optional DNS enforcement helper, a missing or unhealthy resolver can leave clients without DNS. From an authorized wired router session, check `dns-enforcement status` and use `dns-enforcement off` to disable existing managed enforcement rules, even if the resolver is down. If the helper is unavailable, follow the manual LuCI fallback in the [DNS enforcement guide](../../scripts/router/README.md).

The helper does not repair DHCP-advertised DNS or replace a missing resolver. Restore the known-good dnsmasq/DNS service and previous compatible DHCP-advertised DNS settings from your backup. Renew client leases if necessary, then test name resolution from a client over each configured address family before re-enabling enforcement. Do not flush unrelated firewall rules or connection tracking.

## Restore packages or settings

Use the exact compatible signed feed and saved application configuration. If a package transaction was interrupted, confirm that the package manager is no longer running and inspect the installed state before retrying. Do not introduce another release's feed or bypass trust checks.

If restoring settings from a different firmware, verify compatibility first. Apply individual settings when a full archive is incompatible.

## Firmware rollback

If the current firmware still boots and a rollback image passes validation, use the [installation guide](installation.md) with the verified known-good image. Retain settings only when the downgrade is compatible. Use the corresponding signed feed and restore compatible data after boot. A rollback is not a reason to force an incompatible sysupgrade.

## Router does not boot

The [pinned JIDU6111 UART/TFTP instructions](https://github.com/openwrt/openwrt/commit/727ed7916a1df588a5a325119e837fec5483c062) are the source reference for temporary RAM boot. See [first-install prerequisites](installation.md#first-installation-from-stock) for the 3.3 V serial requirement and boot-environment backup. A normal sysupgrade file is not a RAM-boot artifact.

Preserve the device's ART calibration, MFG factory data, BDF board data and U-Boot environment. Do not erase or rewrite bootloader/calibration partitions or use another router's data. Temporary RAM boot is not itself permanent recovery: verify the booted board and the intended restoration path before proceeding. Returning to stock requires the original environment and an independently verified stock recovery procedure, which this project does not supply as a complete kit.

If there is no verified compatible recovery image, or there are signs of partition or calibration damage, stop and seek device-specific help. Do not experiment with NAND writes.

Once the router works, verify wired access, WAN, DNS, wireless and required services. Preserve the recovery artifacts for the next upgrade.
