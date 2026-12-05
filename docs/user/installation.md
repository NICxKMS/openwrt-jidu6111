# Install or upgrade OpenWrt

[Home](../../README.md) · [All guides](../README.md) · [Recovery](recovery.md)

Use this guide for the JioRouter AX6000 JIDU6111. You do not need to compile firmware or install a software development kit.

## Before starting

- Confirm the model on the case label is JIDU6111. Other models require different firmware.
- Use a computer connected to a LAN port by Ethernet and a reliable power supply. Allow time for the router to reboot; do not interrupt power during a flash.
- Keep the existing working firmware, its matching package feed, backups and recovery instructions on the computer. Do not rely on the router for internet access to those files.
- If this is your only internet connection, arrange an alternate connection before starting.

## 1. Choose your installation path

| Current state | What to do |
| --- | --- |
| Original manufacturer firmware | Follow [first installation](#first-installation-from-stock). |
| Compatible OpenWrt on JIDU6111 | Follow [upgrade with LuCI](#upgrade-with-luci). |
| Unknown model, board identity or firmware | Stop and establish compatibility. Do not force an image. |
| Router does not boot | See [recovery](recovery.md). |

On an existing OpenWrt router, check the model in the LuCI overview and verify the board identifier using an SSH session (see [SSH access](packages.md#set-up-secure-ssh-access)). Run on the **router**:

```sh
ubus call system board
```

The board name must be `jiorouter,ax6000-jidu6111`. A matching board name alone is not enough for compatibility; use the image validation step as well.

## 2. Select a release and image

Open the [release list](https://github.com/NICxKMS/openwrt-jidu6111/releases). Stable is the confirmed production release; Development is a candidate for testing. Check the selected release's assets, known issues and hardware verification before proceeding.

The following is the availability of two specific published releases, not a promise about future releases:

| Release | Sysupgrade | RAM-boot images | Feed / verification |
| --- | --- | --- | --- |
| [Stable v1.0.0](https://github.com/NICxKMS/openwrt-jidu6111/releases/tag/v1.0.0) | Dual-band only | None attached | Legacy signed feed; SHA256SUMS |
| [Development v1.1.0-dev.2](https://github.com/NICxKMS/openwrt-jidu6111/releases/tag/v1.1.0-dev.2) | Both profiles | Both profiles | Managed signed feed; manifest marks both profiles not hardware-tested at publication |

Stable v1.0.0 is an upgrade image distribution, not a complete stock-installation kit. For a stock router, obtain a separately verified, compatible RAM-boot and restoration path before flashing. The presence of a Development initramfs does not prove it can safely recover another release; do not substitute it blindly. If no verified path exists, stop.

Choose dual-band if any client needs 2.4 GHz. WCSS-off retains 5 GHz and removes a 43 MiB reserved-memory region, but disables 2.4 GHz completely. Choose it only when that trade-off suits your network. The two variants share the matching feed **within the same managed build**.

Managed releases use these artifact names:

| File | Purpose |
| --- | --- |
| `jidu6111-dual-band-sysupgrade.bin` | Install or upgrade dual-band OpenWrt |
| `jidu6111-wcss-off-sysupgrade.bin` | Install or upgrade memory-optimized OpenWrt |
| `jidu6111-*-initramfs.itb` | Temporary RAM boot/recovery, not a normal sysupgrade |
| `release-manifest.json` | Artifact checksums and verification status |
| `jidu6111-buildinfo.json` | Build identity and package inventories |
| `jidu6111-feed.tar.gz` | Matching signed packages |

Legacy-format Stable v1.0.0 has different filenames, a single dual-band image and `SHA256SUMS`. Do not assume a missing variant exists. Use the files published together for your chosen release.

## 3. Back up

On existing OpenWrt, use **System → Backup / Flash Firmware** in LuCI to download the configuration archive. Save optional application settings and data separately, including DNS filter databases when used. Export requested package names using the [package dashboard](packages.md#back-up-and-restore-packages). Save and verify the matching feed and rollback assets on your computer before upgrading; see [recovery preparation](recovery.md#prepare-before-a-failure).

A configuration archive is not a complete NAND backup and does not contain all installed packages. For first installation or low-level recovery, preserve the device-specific calibration, factory data and bootloader environment as described in the upstream procedure. Keep backups private; they may contain passwords, keys and hardware identifiers.

If optional DNS enforcement is active, disable it before an upgrade that may remove the resolver; see [DNS recovery](recovery.md#dns-service-recovery).

## 4. Verify the download

On your **computer**, compute the SHA-256 of the downloaded image.

Linux or WSL:

```sh
sha256sum /path/to/downloaded-image.bin
```

Windows PowerShell:

```powershell
Get-FileHash -Algorithm SHA256 .\downloaded-image.bin
```

Replace the example filename with the actual download. Compare the entire hash against the corresponding file entry in the release manifest or the legacy release's `SHA256SUMS`. Stop if it differs, if the file is missing from the published record, or if the model/variant is wrong.

## First installation from stock

The [pinned board-support commit and its installation instructions](https://github.com/openwrt/openwrt/commit/727ed7916a1df588a5a325119e837fec5483c062) by Sahil Bakshi are the reference for this source baseline. The [upstream PR](https://github.com/openwrt/openwrt/pull/26498) may change independently. Follow the procedure for **JIDU6111**, not another model.

First installation is an advanced hardware operation using UART (serial console), TFTP (local file transfer) and a compatible RAM-boot image. The normal sysupgrade image is not a stock web-interface installation package.

**Before writing flash:** preserve the stock ART, MFG and BDF partitions and the output of the U-Boot environment on your computer. ART contains per-device calibration and MAC addresses. The first sysupgrade initializes NAND boot and changes the boot environment; returning to stock requires restoring the original environment and a verified device-specific restoration procedure. A normal OpenWrt downgrade does not restore stock.

For JIDU6111, the pinned instructions specify 3.3 V UART at 115200 8N1. Confirm the exact board, wiring and signal voltage from verified device documentation before connecting anything. Use the matching verified images, check temporary RAM boot and board identity, and stop on any unexpected result. Do not improvise partition writes or use another device's calibration data.

If the required backup or recovery path cannot be established, do not flash. This reference is source-reviewed, not a claim that every stock revision or first-install path has been hardware-tested.

## Upgrade with LuCI

1. Confirm the backup, checksum and compatible board as above. Connect by Ethernet.
2. In LuCI, open **System → Backup / Flash Firmware** and choose the verified sysupgrade file. Review compatibility and checksum information on the confirmation screen. If the image is rejected, compare the board ID and release asset name again; stop rather than selecting a force option.
3. Leave **Keep settings** checked only if the release notes and migration path support it. Otherwise uncheck it for a clean upgrade; this resets configuration. Switching radio variants can leave stale wireless settings. For incompatible migrations or downgrades, restore only compatible individual settings after boot.
4. Confirm flashing. Wait for the router to finish and reboot. Do not disconnect power.
5. Reconnect to the LAN. Your existing LAN address may be retained; a fresh OpenWrt configuration normally uses `192.168.1.1`.

### Command-line alternative

Use an authorized wired connection and [SSH access](packages.md#set-up-secure-ssh-access). The router's `/tmp` filesystem uses RAM. Check `df -h /tmp` and `MemAvailable` in `/proc/meminfo` on the router. Allow room for the image and the upgrade process; free space alone does not guarantee sufficient RAM. If memory is tight, stop and resolve the pressure before transferring or flashing (including via LuCI).

On the **computer**, substitute the actual verified filename and router address. OpenSSH's legacy SCP mode is useful when the router lacks an SFTP server:

```sh
scp -O ./IMAGE.bin root@ROUTER_IP:/tmp/IMAGE.bin
```

On the **router**, verify the full checksum against the release record again, then test compatibility:

```sh
sha256sum /tmp/IMAGE.bin
sysupgrade -T /tmp/IMAGE.bin
```

Stop on a mismatch or failed test. Only after both checks pass, choose **one** of the following on the router:

- Settings-preserving upgrade, if compatible: `sysupgrade /tmp/IMAGE.bin`.
- Clean upgrade, which discards current configuration: `sysupgrade -n /tmp/IMAGE.bin`.

Do not use force options. The SSH connection will drop during reboot. Reconnect using the retained LAN address or fresh default settings; use the [management recovery guide](recovery.md#management-access) if needed.

## After the router boots

Confirm wired management access, expected radio availability, WAN connectivity, DNS and basic firewall operation before adding optional services. Restore only compatible settings and install packages from the exact matching feed. Do not restore old APK binaries blindly.

Next: [configure the router](configuration.md) · [install packages](packages.md) · [troubleshoot](troubleshooting.md). If it does not boot, use [recovery](recovery.md).
