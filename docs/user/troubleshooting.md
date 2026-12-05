# Troubleshooting

[Home](../../README.md) · [All guides](../README.md) · [Recovery](recovery.md)

Start with wired access and low-risk checks. Record the installed release and what changed before the problem appeared. Do not reset the router, reinstall firmware or change several settings at once as the first step.

## Cannot open LuCI

Connect to a LAN port, check link indicators and inspect your computer's assigned address and default gateway. Try the actual router address (fresh configuration normally uses `192.168.1.1`). Disconnect VPNs or other networks that route the same subnet while diagnosing. If access remains unavailable, see [management recovery](recovery.md#management-access).

## Internet connection fails

Check **Network → Interfaces** for WAN link, an address and default route. Check the upstream device and provider connectivity. If addresses conflict, see [LAN setup](configuration.md#lan-and-wi-fi). Test IP connectivity separately from DNS; an unanswered ping alone is not proof that the internet is down.

On the router, these are read-only checks:

```sh
ip -4 route show
ip -6 route show
nslookup openwrt.org
```

If other destinations work but name resolution fails, inspect the active resolver, listener conflicts and client-advertised DNS. See [DNS recovery](recovery.md#dns-service-recovery). Do not disable the firewall to diagnose ordinary WAN problems.

## Wi-Fi missing or unstable

Confirm the installed variant. WCSS-off intentionally has no 2.4 GHz. Check country, available radios, security mode and client capabilities. Test wired networking to separate a wireless issue from WAN problems. On the router, `iw dev` lists interfaces and `logread` can show radio errors. Preserve logs before restarting a failed service.

## Packages fail to install

Check the installed firmware identity, exact feed, package architecture and signature trust. If the installer cannot find a managed build marker, use the verified matching local feed rather than an unrelated release. Check writable storage and memory. Stop on unexpected dependency replacement, kernel compatibility or signature errors. See [package installation](packages.md) and [local feed recovery](../packages.md#legacy-releases-and-local-feeds).

## Router is running out of memory

LuCI's memory display is a useful starting point. On the router:

```sh
cat /proc/meminfo
cat /proc/swaps
logread | grep -i -E 'out of memory|oom|killed process'
```

Linux uses otherwise idle RAM for caches. Prefer `MemAvailable` over free memory alone; zram is compressed swap, not extra physical RAM. Review optional services and DNS filter sizes before changing system-wide memory parameters. If 2.4 GHz is not required, WCSS-off can remove the 43 MiB radio reservation after a compatible firmware change. Compare memory under the same workload; see [memory verification](../hardware-testing.md#memory-and-radio-variants).

## High latency or low throughput

Test a wired client first, then Wi-Fi under comparable conditions. Determine whether the slowdown occurs only during uploads/downloads. If so, [SQM](../sqm-autorate.md) may help. Check software and hardware flow offloading independently from shaping. Do not assume a high Wi-Fi link rate is actual internet throughput.

## Need to report a problem?

Provide the exact release, radio variant, board identifier, expected and actual behavior, steps to reproduce, relevant logs and whether the issue occurs on wired or wireless connections. Remove credentials, client identifiers, public/private addresses as appropriate, and private configuration; retain enough sanitized context to explain the problem. Use the [issue tracker](https://github.com/NICxKMS/openwrt-jidu6111/issues). For a failed flash or inaccessible router, see [recovery](recovery.md).
