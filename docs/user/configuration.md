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

If the upstream network and your LAN use the same subnet, choose a distinct private LAN range and reconnect to the new address after applying changes. Keep DHCP enabled on the LAN unless another intended DHCP server provides addresses.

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

## Check your setup

Test access to LuCI, local clients, a website, DNS resolution and each enabled wireless band. Save a fresh configuration backup once the router works. See [troubleshooting](troubleshooting.md) if a check fails.
