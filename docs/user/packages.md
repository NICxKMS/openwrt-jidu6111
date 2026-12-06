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

Availability depends on your installed firmware:

- **Included:** already in its firmware package manifest.
- **Matching feed:** install only if the actual feed lists the package.
- **Maintained recipe:** a compatible, trusted signed supplement must first be built and made available. No SDK is needed by users who already have such a feed.
- **Independent release:** check the other project's dependencies and signing trust.

The table describes the current source's intended selection, not a guarantee for every release. Never install test-key qualification outputs.

Legacy Stable v1.0.0 cannot use the managed supplemental-feed workflow. Its signed feed contains the older upstream AdGuard Home package (not the maintained supplemental recipe) and optional zram. Its feed lacks `coreutils-stat`, required by the monitor APK pair described in the [technical monitor guide](../packages.md#monitoring). Use a separately verified compatible monitor release/dependency set or wait for compatible firmware; do not mix unrelated feeds.

Choose one DNS filtering arrangement and one autorate controller. Extra services consume RAM and flash space.

## Prepare your computer

The browser package dashboard runs on your computer, not on the router. Use Linux or WSL2 (on Windows), Git, Python 3.10 or newer and OpenSSH; use a normal user and a Linux filesystem. On Windows without WSL, follow the [Microsoft WSL installation guide](https://learn.microsoft.com/en-us/windows/wsl/install) and open your Linux distribution before running the following commands. Install Make if you want the Make shortcut. For Ubuntu/Debian, on the **computer**:

```sh
sudo apt update
sudo apt install git python3 openssh-client make
git clone https://github.com/NICxKMS/openwrt-jidu6111.git
cd openwrt-jidu6111
```

Check `python3 --version` on the computer. Keep temporary space available for the feed archive and its extracted copy; the installer stages files under `/tmp` on the Linux/WSL host, not the router. The current published feed archives are tens of MiB, but future feeds may be larger.

Use the router's actual LAN address. On a directly connected computer, inspect the default gateway (`ipconfig` on Windows, `ip route show default` on Linux). A fresh OpenWrt LAN normally uses `192.168.1.1`; replace ROUTER_IP throughout with your actual address.

### Set up secure SSH access

SSH authenticates both sides: the router's host key identifies the router; your public key authorizes your login; the corresponding private key stays on your computer. These keys are different from the APK signing keys. Set the router's administrator password first.

1. On the computer, use an existing SSH key or generate one with `ssh-keygen -t ed25519`. Do not overwrite an existing key.
2. For the default key, display only its public part with `cat ~/.ssh/id_ed25519.pub`; use the actual public-key path if different. Add the public key through LuCI's SSH access settings. Keep the private key on the computer.
3. Establish the router's host-key fingerprint from a trusted local console or already authenticated management session. For example, on the router, `dropbearkey -y -f /etc/dropbear/dropbear_ed25519_host_key` displays the public Ed25519 key and fingerprint if that host key exists; check the same key type offered by SSH. Do not copy private host-key files. Connect from the computer with `ssh root@ROUTER_IP`, compare the presented fingerprint with the trusted value, and accept only if it matches. Type `exit` when finished. If a key changes after a clean flash, establish the new identity independently before updating the saved entry. Do not disable host-key checking. If you cannot establish identity, stop.
4. Test noninteractive authentication from the computer, replacing ROUTER_IP:

   ```sh
   ssh -o BatchMode=yes -o StrictHostKeyChecking=yes root@ROUTER_IP true
   ```

   The command should finish without a router password prompt. If your key has a passphrase, load it into your SSH agent (for the default key, `ssh-add ~/.ssh/id_ed25519` after starting an agent if one is not running). The dashboard requires working noninteractive key access.

## Open the package dashboard

Choose the path for the **installed** firmware, not the image you intend to flash next.

### Managed release

On the computer, from the repository, replace ROUTER_IP:

```sh
make install-packages ROUTER=ROUTER_IP
```

The installer identifies the installed firmware, downloads and verifies the exact matching managed release feed, and serves it privately through SSH. If automatic selection reports no exact match, use the saved matching feed as described below. Do not select another build to bypass the error.

### Legacy Stable v1.0.0

This release predates the managed build marker, so automatic selection cannot work. If this is the exact installed firmware, download these two files from [Stable v1.0.0](https://github.com/NICxKMS/openwrt-jidu6111/releases/tag/v1.0.0):

- `jidu6111-6.18.60-apk-feed.tar.gz`
- `SHA256SUMS`

On the computer, in the download directory, run:

```sh
sha256sum jidu6111-6.18.60-apk-feed.tar.gz
```

Compare the full hash with the entry for that archive in SHA256SUMS. Stop on any mismatch. Extract the verified archive into a new private directory:

```sh
mkdir -m 700 stable-feed &&
  tar -xzf jidu6111-6.18.60-apk-feed.tar.gz -C stable-feed
```

The published archive extracts to `stable-feed/packages/`, containing `packages.adb` and the APK files. Obtain its absolute path with `realpath stable-feed/packages`. From the repository, launch the installer using that path:

```sh
python3 scripts/install-packages.py --router ROUTER_IP --feed /path/to/stable-feed/packages
```

Verify the exact installed release first; the directory alone does not prove compatibility. The installer still requires native package signatures and dependencies to pass.

### Save a feed for offline use

For a managed release, while the router and internet are reachable, save the exact matching feed using the verified download tool. On the computer, from the repository:

```sh
mkdir -m 700 "$HOME/jidu-feed-backup"
python3 scripts/release_feed.py download --router ROUTER_IP \
  --output "$HOME/jidu-feed-backup"
```

Use a new backup directory for each build. The command selects the exact installed managed release, verifies and extracts the archive into `feed/` (it does not retain the downloaded archive). Save the selected release's manifest and original feed archive separately from its release page if you also want the original distribution files; check the archive's SHA-256 against the manifest. Keep the feed with the verified installation image and build identity. A retired release may no longer be downloadable.

To use the saved managed feed, from the repository:

```sh
python3 scripts/install-packages.py --router ROUTER_IP \
  --feed "$HOME/jidu-feed-backup/feed"
```

For legacy feeds use the actual extracted directory instead. Use only the known matching signed feed; local-feed mode cannot establish an exact release match by itself. If installing supplements against a saved managed feed, add the applicable `--supplement` option as below.

### Use the dashboard

The installer opens a local browser page. In WSL, open the complete displayed local URL manually if needed. Keep the installer terminal running and the session URL private. The direct script accepts `--no-browser` to print the URL or `--terminal` for a numbered menu.

1. In **Discover** or **All packages**, search for the software you want. Select the application rather than its internal libraries.
2. Review the planned transaction, including dependencies, versions and storage estimate. Stop if the proposal changes unexpected packages.
3. Confirm the transaction and watch **Activity** until it finishes. The review plan expires after five minutes; review again if necessary.
4. Check **Installed**, then configure the application using its LuCI menu or guide. Installing a package does not necessarily enable its service.

Use **Updates** to review a specific newer compatible package. Do not run a blanket system upgrade against an unrelated repository. Avoid other package manager sessions during a dashboard transaction. If a result is uncertain, preserve the Activity output and follow [package troubleshooting](troubleshooting.md#packages-fail-to-install) before retrying. A refreshed list alone cannot prove a transaction completed.

## Remove software you no longer use

The current dashboard installs and updates packages; its Remove control removes a queued selection, not an installed package. Do not assume it can uninstall software. Back up application settings, stop the optional service safely (particularly if it provides DNS or traffic shaping), then use the installed firmware's native package management. For an optional package you installed, preview removal in an authorized router shell with `apk --simulate del PACKAGE` (substitute the exact package name). Check every proposed removal; stop if it affects base packages or other services. Only after reviewing the preview and arranging recovery, use `apk del PACKAGE`. Application data may remain or be affected by package scripts, so retain the backup. Do not remove essential networking, web management or recovery packages to free memory.

## Back up and restore packages

Before upgrading firmware, use **Backup** in the dashboard to export requested package names. Save application configuration and data separately. After upgrading, open the dashboard against the newly installed firmware and preview restoration of available packages. Inspect missing names and the new transaction; the package list does not save binaries, databases or old version pins.

## Install supplemental software

A supplemental feed must match the installed managed build, have a verified `firmware.json` receipt and use an authorized trusted signing key. With the verified directory on your computer, use:

```sh
python3 scripts/install-packages.py --router ROUTER_IP \
  --supplement /path/to/verified/supplement
```

Repeat the option for additional compatible feeds. Keep the matching canonical firmware feed. If no installable supplemental artifacts are available, do not build or import an untrusted key just to install the package. See [supplements](../supplements.md) for maintainer build requirements and service details.

For SQM, use the [configuration guide](../sqm-autorate.md). For Router Monitor, follow its independent release instructions and the [compatibility reference](../packages.md#monitoring).

### AdGuard Home first-run setup

This applies to the maintained supplemental recipe, not every upstream AdGuard Home package. It is disabled initially; review the [recipe's lifecycle requirements](../../sources/supplements/adguardhome/README.md#lifecycle-and-migration) and explicitly enable/start it only when ready. Keep wired access and an existing working DNS service during setup. For the fresh maintained recipe only, after confirming the expected UCI section and reviewing its settings, explicitly opt in from the router shell:

```sh
uci set adguardhome.config.enabled='1'
uci commit adguardhome
/etc/init.d/adguardhome enable
/etc/init.d/adguardhome start
```

Check service status and logs if startup fails. Do not use these steps to overwrite or bypass an existing migrated configuration.

The unconfigured wizard listens on router loopback port 3000. On your computer, use a verified SSH connection (replace ROUTER_IP):

```sh
ssh -N -L 127.0.0.1:3000:127.0.0.1:3000 root@ROUTER_IP
```

Open `http://127.0.0.1:3000` on the computer while the tunnel is running. Set a strong web password and restrict the management listener to trusted access. Keep dnsmasq for DHCP and local names; do not configure two DNS servers to listen on the same address and port. Before switching clients to AdGuard Home, confirm its resolver is working on the intended IPv4/IPv6 addresses. Retain a known-good DNS configuration and [recovery path](recovery.md#dns-service-recovery). Start with a modest set of filters and check memory during updates. Do not turn on DNS enforcement until ordinary DNS works.

## Problems installing?

See [package troubleshooting](troubleshooting.md#packages-fail-to-install). The [technical package guide](../packages.md) covers manual/offline installation, feed verification, signing and SDK compilation.
