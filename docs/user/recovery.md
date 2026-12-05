# Recover your router

[Home](../../README.md) · [All guides](../README.md) · [Troubleshooting](troubleshooting.md)

Choose the least disruptive recovery method. Keep this guide, the device-specific upstream recovery instructions, verified firmware/recovery images, matching signed feed and backups on a computer before upgrading.

## Management access

If the router boots but LuCI is inaccessible, connect directly by Ethernet and check the current LAN address. If SSH still works, inspect the configuration and logs. Correct the specific problem rather than resetting everything.

If configuration prevents both web and SSH access, use the [OpenWrt failsafe procedure](https://openwrt.org/docs/guide-user/troubleshooting/failsafe_and_factory_reset) for the running firmware and board. Confirm how to enter failsafe before attempting it. A factory reset loses settings and may remove optional application data; use it only when a recoverable configuration or backup is available.

## DNS service recovery

If you use the optional DNS enforcement helper, a missing or unhealthy resolver can leave clients without DNS. From an authorized wired router session, check `dns-enforcement status` and use `dns-enforcement off` to disable existing managed enforcement rules, even if the resolver is down. If the helper is unavailable, follow the manual LuCI fallback in the [DNS enforcement guide](../../scripts/router/README.md).

The helper does not repair DHCP-advertised DNS or replace a missing resolver. Restore an available resolver and verify both IPv4 and IPv6 DNS before re-enabling enforcement. Do not flush unrelated firewall rules or connection tracking.

## Restore packages or settings

Use the exact compatible signed feed and saved application configuration. If a package transaction was interrupted, confirm that the package manager is no longer running and inspect the installed state before retrying. Do not introduce another release's feed or bypass trust checks.

If restoring settings from a different firmware, verify compatibility first. Apply individual settings when a full archive is incompatible.

## Firmware rollback

If the current firmware still boots and a rollback image passes validation, use the [installation guide](installation.md) with the verified known-good image. Retain settings only when the downgrade is compatible. Use the corresponding signed feed and restore compatible data after boot. A rollback is not a reason to force an incompatible sysupgrade.

## Router does not boot

The [board maintainer's device-specific UART/TFTP procedure](https://github.com/openwrt/openwrt/pull/26498) is the reference for JIDU6111 RAM boot and low-level recovery. Use 3.3 V UART at 115200 8N1 and the verified appropriate initramfs FIT; the normal sysupgrade file is not the RAM-boot artifact.

Preserve the device's ART calibration, MFG factory data, BDF board data and U-Boot environment. Do not erase or rewrite bootloader/calibration partitions or use another router's data. Check the temporary RAM-boot environment and board identity before proceeding with any verified restoration procedure.

If there is no verified compatible recovery image, or there are signs of partition or calibration damage, stop and seek device-specific help. Do not experiment with NAND writes.

Once the router works, verify wired access, WAN, DNS, wireless and required services. Preserve the recovery artifacts for the next upgrade.
