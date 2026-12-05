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

On an existing OpenWrt router, check the model in the LuCI overview and verify the board identifier using an SSH session (see [SSH setup](packages.md#prepare-your-computer)). Run on the **router**:

```sh
ubus call system board
```

The board name must be `jiorouter,ax6000-jidu6111`. A matching board name alone is not enough for compatibility; use the image validation step as well.

## 2. Select a release and image

Open the [release list](https://github.com/NICxKMS/openwrt-jidu6111/releases). Stable is the confirmed production release. Development is a test candidate; read its known issues and verification status.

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

On existing OpenWrt, use **System → Backup / Flash Firmware** in LuCI to download the configuration archive. Save optional application settings and data separately, including DNS filter databases when used. Export requested package names using the [package dashboard](packages.md#back-up-and-restore-packages).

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

Follow the [board maintainer's device-specific installation procedure](https://github.com/openwrt/openwrt/pull/26498). It uses UART/TFTP and a compatible RAM-boot image. The ordinary sysupgrade file is not a stock web-interface installation package.

Read the full procedure first, including the 3.3 V serial connection (115200 8N1), backups of ART, MFG, BDF and the U-Boot environment, and RAM-boot verification. Download the matching dual-band RAM-boot image when available. If the necessary image or verified recovery path is absent, stop. Do not improvise partition writes or use files for a different JIDU6J11 model.

This guide does not replace the upstream low-level procedure or establish compatibility with every stock firmware revision.

## Upgrade with LuCI

1. Confirm the backup, checksum and compatible board as above. Connect by Ethernet.
2. In LuCI, open **System → Backup / Flash Firmware** and choose the verified sysupgrade file. Review the displayed compatibility and checksum information. Stop if validation fails; never use a force option.
3. Keep settings only if the release notes and your migration path support doing so. Switching radio variants can leave stale wireless settings; be ready to configure wireless again. For an incompatible migration or downgrade, use a clean configuration and selectively restore compatible settings.
4. Confirm flashing. Wait for the router to finish and reboot. Do not disconnect power.
5. Reconnect to the LAN. Your existing LAN address may be retained; a fresh OpenWrt configuration normally uses `192.168.1.1`.

### Command-line alternative

Transfer the verified file to `/tmp` on the router, provided enough RAM is available. Verify its checksum there and validate it before flashing. On the **router**, substitute the real filename:

```sh
sha256sum /tmp/IMAGE.bin
sysupgrade -T /tmp/IMAGE.bin
```

Only after the checksum and compatibility test pass, run `sysupgrade /tmp/IMAGE.bin` for a compatible settings-preserving upgrade, or follow the release's clean-install instructions. Do not force an incompatible image. Use LuCI if you are not comfortable with the command line.

## After the router boots

Confirm wired management access, expected radio availability, WAN connectivity, DNS and basic firewall operation before adding optional services. Restore only compatible settings and install packages from the exact matching feed. Do not restore old APK binaries blindly.

Next: [configure the router](configuration.md) · [install packages](packages.md) · [troubleshoot](troubleshooting.md). If it does not boot, use [recovery](recovery.md).
