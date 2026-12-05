# Configure your router

[Home](../../README.md) · [All guides](../README.md) · [Troubleshooting](troubleshooting.md)

Start after a successful firmware installation. Make one change at a time so you can identify what caused a problem.

## First login

Connect your computer to a LAN port and obtain an address automatically. A fresh installation normally uses `https://192.168.1.1`; if settings were retained, use your existing LAN address instead. Confirm you are connecting to the intended local router before accepting its initial self-signed certificate.

Set a strong root password in **System → Administration** before connecting to an untrusted network. Keep administration accessible only from trusted networks. Do not expose LuCI or SSH to the internet.

## Internet connection

Connect the upstream modem or router to the WAN port. In **Network → Interfaces**, choose the protocol your provider actually uses.

| Connection | Configuration |
| --- | --- |
| Behind another router | DHCP client on WAN; use a different LAN subnet from the upstream network. |
| Direct DHCP connection | DHCP client; use provider-specific VLAN settings only if required. |
| PPPoE | Use the credentials and VLAN requirements supplied by your provider. |

If the existing connection works, leave its protocol unchanged. Double NAT or carrier-grade NAT can prevent incoming connections even when ordinary browsing works.

For IPv6, use the provider's supported WAN6 configuration and delegated prefix. Check that clients receive usable addresses and can reach IPv6 destinations; do not invent a prefix or disable IPv4 as a troubleshooting shortcut.

## LAN and Wi-Fi

If the upstream network and your LAN use the same subnet, choose a distinct private LAN range. For example, if an upstream router uses `192.168.1.1/24`, JIDU6111 could use `192.168.50.1/24`, provided no other connected or VPN network uses that subnet.

1. Keep a computer connected to a JIDU6111 LAN port. In **Network → Interfaces**, edit **LAN** and change its IPv4 address/netmask to the selected subnet. Keep its DHCP server enabled for ordinary routed operation.
2. Save and apply. Reconnect the computer or renew its DHCP lease and open LuCI at the new LAN address. If the confirmation window appears, confirm only after reconnecting successfully; use the normal rollback mechanism if access fails.
3. Connect the upstream router to the WAN port and set WAN to DHCP client. Verify that WAN receives an address on the upstream network, while LAN clients receive addresses on the new LAN subnet.

This example creates a routed network behind another router, normally with double NAT for IPv4. Ordinary outbound access can work, but inbound connections may require changes on both routers and may be unavailable behind provider CGNAT. Do not use this example unchanged for a bridged access point or a direct ISP connection.

In **Network → Wireless**, enable the available radio or radios, select the correct country and set an SSID and strong WPA2/WPA3-compatible password. Use a security mode supported by your clients. WCSS-off has no integrated 2.4 GHz radio; it cannot be enabled through LuCI. Keep a wired connection while changing wireless settings.

## Performance and optional services

Do not enable every available feature at once.

| Goal | Next step |
| --- | --- |
| Reduce latency while uploading/downloading | [SQM and CAKE](../sqm-autorate.md). Measure first and verify the offload interaction. |
| Block DNS-based advertisements | [Choose an optional DNS filter](packages.md#choose-software). |
| Monitor traffic or memory | [Package choices](packages.md#choose-software). |
| Recover more RAM | Consider WCSS-off only if 2.4 GHz is unnecessary; [compare variants](../../README.md#choose-your-firmware). |
| Use Android tethering as backup internet | Configure the USB network interface in LuCI and give the backup route a higher metric. A route metric alone does not detect upstream outages. |

Keep the firewall enabled. Leave advanced driver parameters, CPU tuning and memory controller settings unchanged unless measurements justify a change.

## Manage memory

On a 512 MiB router, add services gradually and observe memory before and after changing them. In LuCI, check memory usage and the system log; in a router shell, use `cat /proc/meminfo` and `cat /proc/swaps`.

| Value | Meaning |
| --- | --- |
| MemTotal | RAM available to Linux after boot-time reservations and other exclusions |
| MemAvailable | Estimated RAM available for new workloads without swapping |
| Cached / SReclaimable | Cache and reclaimable slab; not all reported usage is permanent |
| Swap / zram | Logical swap space; compressed zram itself uses physical RAM |
| OOM messages | Evidence that the kernel encountered memory exhaustion and may have killed a process |

If memory becomes tight, review optional services, filter-list sizes, query/log retention and monitoring frequency first. Use smaller lists before increasing resource-intensive settings. Check the actual release before relying on zram; legacy Stable offers it as an optional package, not in the base image. If 2.4 GHz is unnecessary, a compatible WCSS-off build removes the 43 MiB radio reservation. Do not treat this as guaranteed free RAM or change kernel memory knobs blindly.

See [memory troubleshooting](troubleshooting.md#router-is-running-out-of-memory) for diagnostic checks and [hardware measurements](../hardware-testing.md#memory-and-radio-variants) for controlled comparisons.

## Check your setup

Test access to LuCI, local clients, a website, DNS resolution and each enabled wireless band. Save a fresh configuration backup once the router works. See [troubleshooting](troubleshooting.md) if a check fails.
