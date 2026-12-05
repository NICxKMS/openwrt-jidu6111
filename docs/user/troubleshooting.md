# Troubleshooting

[Home](../../README.md) · [All guides](../README.md) · [Recovery](recovery.md)

Start with wired access and low-risk checks. Record the installed release and what changed before the problem appeared. Do not reset the router, reinstall firmware or change several settings at once as the first step.

## Cannot open LuCI

Connect to a LAN port, check link indicators and inspect the computer's assigned address and default gateway (`ipconfig` on Windows or `ip route show default` on Linux). Try that gateway in the browser. No address or a self-assigned address can indicate DHCP or link failure; it does not prove the router is bricked. If SSH works but LuCI does not, focus on the web service rather than flashing. See [management recovery](recovery.md#management-access).

## Internet connection fails

Check **Network → Interfaces** for WAN link, an address and default route. Check the upstream device and provider connectivity. If addresses conflict, see [LAN setup](configuration.md#lan-and-wi-fi). Test IP connectivity separately from DNS; an unanswered ping alone is not proof that the internet is down.

On the router, these are read-only checks:

```sh
ip -4 route show
ip -6 route show
nslookup openwrt.org
```

Interpret the observations before making changes:

| Observation | Check next |
| --- | --- |
| WAN link down | Cable, port and upstream equipment |
| No usable WAN address | DHCP/PPPoE status, provider VLAN/credentials |
| No default route for the affected family | Interface and provider routing configuration |
| IP connectivity works but name resolution fails | Active resolver and advertised DNS |
| Router can reach the internet but clients cannot | LAN address, DHCP, DNS and forwarding |

A default route alone does not prove reachability. Compare a known reachable IP destination and name lookup on the router and a client. Inspect DNS settings and listener conflicts if only names fail; see [DNS recovery](recovery.md#dns-service-recovery). Do not disable the firewall to diagnose ordinary WAN problems.

## Wi-Fi missing or unstable

Confirm the installed variant. WCSS-off intentionally has no 2.4 GHz. Check country, available radios, security mode and client capabilities. Test wired networking to separate a wireless issue from WAN problems. On the router, `iw dev` lists interfaces and `logread` can show radio errors. Preserve logs before restarting a failed service.

## Packages fail to install

Check the installed firmware identity, exact feed, package architecture and signature trust. If the installer cannot find a managed build marker, use the verified matching local feed rather than an unrelated release. Check writable storage (`df -h /overlay /tmp`) and memory (`cat /proc/meminfo`) from an authorized router shell. Stop on unexpected dependency replacement, kernel compatibility or signature errors.

If a transaction was interrupted, preserve its Activity output and check `pidof apk` on the router. A returned PID indicates that an APK process remains; do not kill it or start another transaction. When no APK process remains, inspect the installed package/version with `apk info -v PACKAGE` and the relevant service status/logs before retrying. No PID alone does not prove success. See [package installation](packages.md) and [saved feeds](packages.md#save-a-feed-for-offline-use).

## Router is running out of memory

LuCI's memory display is a useful starting point. On the router:

```sh
cat /proc/meminfo
cat /proc/swaps
logread | grep -i -E 'out of memory|oom|killed process'
```

Linux uses otherwise idle RAM for caches. Prefer `MemAvailable` over free memory alone; zram is compressed swap, not extra physical RAM. Review optional services and DNS filter sizes before changing system-wide memory parameters. If 2.4 GHz is not required, WCSS-off can remove the 43 MiB radio reservation after a compatible firmware change. See [practical memory management](configuration.md#manage-memory) and [memory verification](../hardware-testing.md#memory-and-radio-variants).

## High latency or low throughput

Test a wired client first, then Wi-Fi under comparable conditions. Determine whether the slowdown occurs only during uploads/downloads. If so, [SQM](../sqm-autorate.md) may help. Check software and hardware flow offloading independently from shaping. Do not assume a high Wi-Fi link rate is actual internet throughput.

## Need to report a problem?

Provide the exact release, radio variant, board identifier, expected and actual behavior, steps to reproduce, relevant logs and whether the issue occurs on wired or wireless connections. Remove credentials, client identifiers, public/private addresses as appropriate, and private configuration; retain enough sanitized context to explain the problem. Use the [issue tracker](https://github.com/NICxKMS/openwrt-jidu6111/issues). For a failed flash or inaccessible router, see [recovery](recovery.md).
