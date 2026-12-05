# Install additional software

[Home](../../README.md) · [All guides](../README.md) · [Package development](../packages.md)

The firmware starts with a small base system. Install extra software only when needed. You do not need to rebuild firmware or use an SDK to install an existing compatible signed package.

## Choose software

| Goal | Software | Where to look |
| --- | --- | --- |
| Reduce latency under load | `luci-app-sqm` | Matching firmware feed |
| Lightweight DNS filtering | `luci-app-adblock-fast` | Matching firmware feed |
| Encrypted upstream DNS | `luci-app-https-dns-proxy` | Matching firmware feed |
| VPN | `luci-proto-wireguard` | Matching firmware feed |
| Data usage and diagnostics | `luci-app-nlbwmon`, `iperf3`, `htop` | Matching firmware feed |
| Advanced DNS filtering | AdGuard Home | Maintained supplemental recipe |
| Variable-rate SQM | CAKE autorate | Maintained supplemental recipe |
| Alternative LuCI appearance | Vantage | Maintained supplemental recipes |
| Detailed router monitoring | Nicx Router Monitor | [Separate releases](https://github.com/NICxKMS/openwrt-router-monitor/releases) |

This table describes the current source's intended package selection, not a promise that every release contains every APK. Check the actual feed and release notes. Maintained recipes are not automatically published packages; install only when a compatible, trusted signed feed exists. Never install test-key qualification outputs.

Choose one DNS filtering arrangement and one autorate controller. Extra services consume RAM and flash space.

## Prepare your computer

The browser package dashboard runs on your computer, not on the router. Use Linux or WSL2 (on Windows), Git, Python 3 and OpenSSH; use a normal user and a Linux filesystem. On Windows without WSL, follow the [Microsoft WSL installation guide](https://learn.microsoft.com/en-us/windows/wsl/install) and open your Linux distribution before running the following commands. Install Make if you want the Make shortcut. For Ubuntu/Debian, on the **computer**:

```sh
sudo apt update
sudo apt install git python3 openssh-client make
git clone https://github.com/NICxKMS/openwrt-jidu6111.git
cd openwrt-jidu6111
```

Use the actual router address shown in your network settings. The examples use `192.168.50.1`; a fresh default installation normally uses `192.168.1.1`.

### Set up secure SSH access

1. On the computer, use an existing SSH key or generate one with `ssh-keygen -t ed25519`. Do not overwrite an existing key.
2. For the default key, display only its public part with `cat ~/.ssh/id_ed25519.pub`; use the actual public-key path if different. Add the public key through LuCI's SSH access settings. Keep the private key on the computer.
3. Verify the router's host key fingerprint through a trusted independent source (such as an already trusted local administration session). When connecting for the first time, compare the displayed fingerprint before accepting it. Stop if the identity cannot be established or has unexpectedly changed; do not disable host-key checking.
4. Test noninteractive authentication from the computer, replacing ROUTER_IP:

   ```sh
   ssh -o BatchMode=yes -o StrictHostKeyChecking=yes root@ROUTER_IP true
   ```

   The command should finish without a password prompt. Load a passphrase-protected key into your SSH agent if needed. The dashboard requires this working key access.


## Open the package dashboard

On the **computer**, from the repository:

```sh
make install-packages ROUTER=192.168.50.1
```

The installer identifies the installed firmware, verifies a matching managed release feed, and serves it privately through SSH. It opens a local browser page. In WSL, open the complete displayed local URL manually if your browser does not launch. Keep the installer terminal running, and keep the session URL private. You can use the direct script with `--no-browser` or `--terminal` if needed.

If the installed firmware is legacy-format or the matching release has been retired, use a verified local feed instead; see [local feeds](../packages.md#legacy-releases-and-local-feeds). Never select a newer feed merely because it is available.

1. In **Discover** or **All packages**, search for the software you want. Select the application rather than its internal libraries.
2. Review the planned transaction, including dependencies, versions and storage estimate. Stop if the proposal changes unexpected packages.
3. Confirm the transaction and watch **Activity** until it finishes. The review plan expires after five minutes; review again if necessary.
4. Check **Installed**, then configure the application using its LuCI menu or guide. Installing a package does not necessarily enable its service.

Use **Updates** to review a specific newer compatible package. Do not run a blanket system upgrade against an unrelated repository. Avoid other package manager sessions during a dashboard transaction. If a result is uncertain, verify the package manager has stopped and inspect the router before restarting the installer or retrying. A refreshed list alone cannot prove a transaction completed.

## Remove software you no longer use

The current dashboard installs and updates packages; its Remove control removes a queued selection, not an installed package. Do not assume it can uninstall software. Back up application settings, stop the optional service safely (particularly if it provides DNS or traffic shaping), then use the installed firmware's native package management and review dependencies before confirming removal. Do not remove base networking, web management or recovery packages to free memory.

## Back up and restore packages

Before upgrading firmware, use **Backup** in the dashboard to export requested package names. Save application configuration and data separately. After upgrading, open the dashboard against the newly installed firmware and preview restoration of available packages. Inspect missing names and the new transaction; the package list does not save binaries, databases or old version pins.

## Install supplemental software

A supplemental feed must match the installed managed build, have a verified `firmware.json` receipt and use an authorized trusted signing key. With the verified directory on your computer, use:

```sh
python3 scripts/install-packages.py --router 192.168.50.1 \
  --supplement /path/to/verified/supplement
```

Repeat the option for additional compatible feeds. Keep the matching canonical firmware feed. If no installable supplemental artifacts are available, do not build or import an untrusted key just to install the package. See [supplements](../supplements.md) for maintainer build requirements and service details.

For AdGuard Home, use the [first-run setup](../packages.md#adguard-home-first-run-setup) and keep DHCP functional. For SQM, use the [configuration guide](../sqm-autorate.md). For Router Monitor, follow its independent release instructions and the [compatibility reference](../packages.md#monitoring).

## Problems installing?

See [package troubleshooting](troubleshooting.md#packages-fail-to-install). The [technical package guide](../packages.md) covers manual/offline installation, feed verification, signing and SDK compilation.
