#!/usr/bin/env python3
"""Select and install signed APKs from a matching JIDU6111 release or local feed."""

import argparse
from contextlib import contextmanager, ExitStack
import filecmp
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import ipaddress
import os
import re
from pathlib import Path
import shlex
import signal
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import unquote, urlsplit

from package_dashboard import serve_dashboard
from package_transactions import PackageSession
from release_feed import APK_NAME, FEED_LIMIT, ROUTER_REPORT, download_feed, parse_router_report, select_feed
from release_workflow import digest


BOARD = "jiorouter,ax6000-jidu6111"
APK = ("apk", "--no-cache", "--repositories-file", "/dev/null")
FEATURED = {
    "luci-app-nicx-telemetry": "Nicx Router Monitor",
    "vnstat2": "Traffic totals",
    "luci-app-sqm": "SQM with CAKE",
    "zram-swap": "Compressed swap (zram)",
    "adguardhome": "AdGuard Home",
    "luci-app-adguardhome": "AdGuard Home settings (LuCI)",
    "luci-app-adblock-fast": "Adblock Fast",
    "luci-app-https-dns-proxy": "Encrypted DNS",
    "luci-app-nlbwmon": "Per-device bandwidth usage",
    "luci-app-statistics": "System graphs",
    "luci-proto-wireguard": "WireGuard",
    "htop": "Process and memory monitor",
}


ADGUARD_PROFILES = {
    "optimized": ("AdGuard Home — Optimized", "1.0.1o-r6"),
    "experimental": ("AdGuard Home — Experimental Filter", "1.0.1x-r6"),
}


# Explicitly admitted engine identities for safe transitions; recognition is
# not a claim of hardware qualification or eligibility as a current feed.
ADGUARD_ENGINE_VERSIONS = {
    "1.0.1-r3": "optimized",
    "1.0.1-r4": "experimental",
    "1.0.1-r5": "optimized",
    "1.0.1-r6": "experimental",
    "1.0.1-r7": "experimental",
    "1.0.1o-r1": "optimized",
    "1.0.1x-r1": "experimental",
    "1.0.1o-r2": "optimized",
    "1.0.1x-r2": "experimental",
    "1.0.1o-r3": "optimized",
    "1.0.1x-r3": "experimental",
    "1.0.1o-r4": "optimized",
    "1.0.1x-r4": "experimental",
    "1.0.1o-r5": "optimized",
    "1.0.1x-r5": "experimental",
    **{version: name for name, (_, version) in ADGUARD_PROFILES.items()},
}


def adguard_engine_switch_pair(installed_version, profile):
    previous = ADGUARD_ENGINE_VERSIONS.get(installed_version)
    if previous is None or previous == profile:
        return None
    target = ADGUARD_PROFILES[profile][1]
    # Compare only explicitly admitted versions of this upstream family.
    # APK compares the optional single letter before the numeric revision.
    def key(version):
        match = re.fullmatch(r"1\.0\.1([ox]?)-r([0-9]+)", version)
        return match[1], int(match[2])

    return installed_version, target, "Upgrading" if key(installed_version) < key(target) else "Downgrading"


def adguard_profile_feed(identity, choice="auto", explicit=None, *, state_root=None):
    """Select at most one matching, separately signed engine feed.

    Discovery only locates candidates; snapshot_supplement verifies identity
    and assets, and the native APK client verifies the signed repository.
    """
    if choice not in {"auto", "none", *ADGUARD_PROFILES}:
        raise ValueError("Unknown AdGuard Home profile")
    if explicit is not None and choice not in ADGUARD_PROFILES:
        raise ValueError("--adguard-feed requires an explicit --adguard-profile")
    if choice == "none":
        return None
    if not identity.build_id or not re.fullmatch(r"[0-9a-f]{32}", identity.build_id):
        if choice != "auto":
            raise ValueError("AdGuard Home profiles require an exact firmware build marker")
        return None
    root = state_root if state_root is not None else Path(
        os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    ) / "jidu6111/supplements"
    paths = {name: root / identity.build_id / "adguardhome" / version
             for name, (_, version) in ADGUARD_PROFILES.items()}
    if choice == "auto":
        # A test-only qualification directory never has firmware.json.
        found = [name for name, path in paths.items()
                 if (path / "firmware.json").is_file()]
        if "experimental" in found and sys.stdin.isatty():
            print("\nAdGuard Home engine feeds:")
            print("  1. Optimized (recommended)" +
                  ("" if "optimized" in found else " — unavailable"))
            print("  2. Experimental Filter (explicit opt-in)")
            print("  3. Neither (base feed only)")
            selected = input("Engine feed [1 if available, otherwise 3]: ").strip()
            if selected == "2":
                choice = "experimental"
            elif selected == "3" or (not selected and "optimized" not in found):
                return None
            elif selected in ("", "1") and "optimized" in found:
                choice = "optimized"
            else:
                raise ValueError("Select an available AdGuard Home engine feed")
        elif "optimized" in found:
            choice = "optimized"
        else:
            return None
    path = Path(explicit) if explicit is not None else paths[choice]
    if not (path / "firmware.json").is_file():
        raise ValueError(f"No installable signed {choice} AdGuard Home feed in {path}")
    return choice, path


def canonical_adguard_profile(feed):
    """Discover the canonical engine, never choose a conflicting supplement automatically."""
    profiles = [name for name, (_, version) in ADGUARD_PROFILES.items()
                if (feed / f"adguardhome-{version}.apk").is_file()]
    if len(profiles) > 1:
        raise ValueError("Canonical feed contains conflicting AdGuard engines")
    return profiles[0] if profiles else None


def select_adguard_source(identity, feed, choice, explicit=None):
    canonical = canonical_adguard_profile(feed)
    if explicit is None and canonical and choice in {"auto", "none", canonical}:
        return None
    return adguard_profile_feed(identity, choice, explicit)


def validate_adguard_profile(catalog, profile):
    expected = ADGUARD_PROFILES[profile][1]
    if catalog.get("adguardhome", {}).get("version") != expected:
        raise ValueError(f"AdGuard Home profile {profile} requires exact version {expected}")
    if set(catalog) != {"adguardhome"}:
        raise ValueError("AdGuard Home engine feed must contain only its qualified daemon APK")


class FeedHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        name = unquote(urlsplit(self.path).path).removeprefix("/")
        if name != "packages.adb" and APK_NAME.fullmatch(name) is None:
            self.send_error(404)
            return None
        return super().send_head()

    def log_request(self, code="-", size="-"):
        if code != 200:
            super().log_request(code, size)


def remote(ssh, command, *, capture=False, check=True, stderr=None, on_output=None, timeout=90):
    if on_output is not None:
        with subprocess.Popen(
            [*ssh, shlex.join(command)], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1,
            start_new_session=True,
        ) as process:
            def drain():
                for line in process.stdout:
                    on_output(line)
            reader = Thread(target=drain, daemon=True)
            reader.start()
            try:
                return process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                return 255
            finally:
                reader.join()
    return subprocess.run(
        [*ssh, shlex.join(command)], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else None, stderr=stderr, text=True, check=check,
        timeout=timeout,
    )


def packages(ssh, apk, source):
    output = remote(
        ssh, [*apk, "query", "--from", source, "--fields",
              "name,version,description,depends,installed-size,file-size,license,url,arch",
              "--format", "json", "*"], capture=True,
    ).stdout
    return {entry["name"]: entry for entry in json.loads(output)}


def resources(ssh):
    result = {}
    try:
        report = remote(ssh, ["sh", "-c",
            "ubus call system info; u=$?; printf '\n--JIDU-DF:%s--\n' \"$u\"; "
            "df -Pk /overlay; d=$?; printf '\n--JIDU-END:%s--\n' \"$d\""],
            capture=True, timeout=15).stdout
        match = re.fullmatch(r"(.*?)\n--JIDU-DF:(\d+)--\n(.*?)\n--JIDU-END:(\d+)--\n", report, re.S)
        if not match:
            return result
        info, memory_status, output, storage_status = match.groups()
    except (OSError, ValueError, subprocess.SubprocessError):
        return result
    if memory_status == "0":
        try:
            memory = json.loads(info).get("memory")
            if isinstance(memory, dict):
                result["memory"] = memory
        except (ValueError, AttributeError):
            pass
    if storage_status == "0":
        try:
            values = output.splitlines()[-1].split()
            total, free = int(values[-5]) * 1024, int(values[-3]) * 1024
            if 0 <= free <= total:
                result["storage"] = {"total": total, "free": free}
        except (ValueError, IndexError):
            pass
    return result


def world_profile(world):
    """Export requested APK names, not old version pins or repository tags."""
    names = set()
    for line in world.splitlines():
        match = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9_.+-]*)(?:@[A-Za-z0-9_.+-]+)?(?:[<>=~]+[^\s]+)?", line.strip())
        if match and match[1] != "kernel":
            names.add(match[1])
    return sorted(names)


def package_menu(ssh, apk, installed, available, verify_identity=lambda: True, *, featured=None, engine_switch_pair=None):
    """Use the same transaction engine as the browser, without an HTTP server."""
    import time
    featured = FEATURED if featured is None else featured
    kernel = installed.get("kernel", {}).get("version")
    engine = PackageSession("terminal", kernel, installed, available, featured,
                       partial(remote, ssh), apk, partial(packages, ssh, APK, "installed"),
                       partial(resources, ssh), verify_identity=verify_identity, explicit_packages=("adguardhome",), engine_switch_pair=engine_switch_pair)
    choices = [name for name in featured if name in available]
    while True:
        print("\nJIDU6111 package installer")
        for number, name in enumerate(choices, 1):
            label = featured.get(name, name)
            status = " [installed]" if name in engine.installed else ""
            print(f"  {number:3}. {label} ({name}){status}")
        answer = input("Numbers to install, /search, m for main menu, q to quit: ").strip()
        if answer.lower() == "q":
            return
        if answer.lower() == "m":
            choices = [name for name in featured if name in available]
            continue
        if answer.startswith("/"):
            choices = sorted(name for name in available if answer[1:].strip().lower() in name.lower())
            continue
        numbered = {str(i): name for i, name in enumerate(choices, 1)}
        selection = answer.split()
        if not selection or any(value not in numbered for value in selection):
            print("Select package numbers from the menu.")
            continue
        names = [numbered[value] for value in selection]
        upgrade = len(names) == 1 and names[0] == "adguardhome" and names[0] in engine.installed
        switch = upgrade and engine.can_switch_engine()
        status, plan = engine.review({"names": names, **({"engine_switch": True} if switch else
                                                       {"upgrade": True} if upgrade else {})})
        if status != 200:
            print(plan["message"])
            continue
        print(plan["output"])
        if switch:
            print("Engine switching restarts DNS. Keep a configuration backup, working DNS fallback and the previous signed feed.")
        if input("Switch engine? [y/N] " if switch else "Install these changes? [y/N] ").strip().lower() not in ("y", "yes"):
            continue
        # Defer SIGINT across admission and the entire wait. An admitted
        # transaction owns the feed until its worker has reached a final state.
        interrupted = False

        def request_exit(signum, frame):
            nonlocal interrupted
            interrupted = True

        previous = signal.signal(signal.SIGINT, request_exit)
        try:
            if interrupted:
                return
            status, job = engine.install({"id": plan["id"]})
        finally:
            try:
                notified = False
                while engine.busy():
                    if interrupted and not notified:
                        print("Waiting for the active transaction before closing…")
                        notified = True
                    time.sleep(.2)
            finally:
                signal.signal(signal.SIGINT, previous)
        if status not in (200, 202):
            print(job["message"])
            if interrupted:
                return
            continue
        job = engine.job_status()
        print(job["output"])
        print(job["message"])
        if job["state"] == "unverified":
            raise RuntimeError("Verify the router before retrying.")
        if interrupted:
            return

def snapshot_feed(source, destination):
    index = source / "packages.adb"
    packages = sorted(path for path in source.iterdir() if APK_NAME.fullmatch(path.name))
    if not index.is_file() or not packages:
        raise RuntimeError(f"No signed package feed in {source}. Use a directory with packages.adb and APK files.")
    paths = [index, *packages]
    if any(not path.is_file() or path.is_symlink() for path in paths):
        raise RuntimeError("The local feed contains an APK that is missing or is not a regular file.")
    size = sum(path.stat().st_size for path in paths)
    if size > min(FEED_LIMIT, shutil.disk_usage(destination.parent).free):
        raise RuntimeError("There is insufficient temporary storage for the local package feed.")
    destination.mkdir()
    for path in paths:
        shutil.copyfile(path, destination / path.name)
    if any(not filecmp.cmp(path, destination / path.name, shallow=False) for path in paths):
        raise RuntimeError("The local package feed changed while copying. Retry once its build finishes.")
    return destination


@contextmanager
def router_connection(router, workspace):
    address = f"root@{router}"
    ssh_socket = str(workspace / "ssh")
    ssh = ["ssh", "-S", ssh_socket, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=10", "-T"]
    print(f"Connecting to {address} …", flush=True)
    subprocess.run(
        ["ssh", "-M", "-fN", "-S", ssh_socket, "-o", "ControlPersist=no",
         "-o", "StrictHostKeyChecking=yes", "-o", "ClearAllForwardings=yes",
         "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15",
         "-o", "ServerAliveCountMax=2", "--", address],
        check=True,
    )
    try:
        yield [*ssh, "--", address], [*ssh, "-O", "forward"], address
    finally:
        subprocess.run(
            [*ssh, "-O", "exit", "--", address],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )


@contextmanager
def served_feed(feed):
    if not (feed / "packages.adb").is_file():
        raise RuntimeError(f"No packages.adb in {feed}. Pass a matching local repository with --feed.")
    handler = partial(FeedHandler, directory=str(feed.resolve()))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def router_identity(connection):
    report = subprocess.check_output([*connection, ROUTER_REPORT], text=True, timeout=30)
    return parse_router_report(report)


def snapshot_supplement(source, destination, identity):
    metadata = source / "firmware.json"
    if metadata.is_symlink() or not metadata.is_file() or metadata.stat().st_size > 1024 * 1024:
        raise ValueError("Supplement requires its firmware.json build receipt")
    receipt = json.loads(metadata.read_text())
    build = receipt["build"]
    if not identity.source or not identity.build_id:
        raise ValueError("Supplemental feeds require a current firmware build marker")
    if (any(build.get(field) != getattr(identity, field) for field in
            ("board", "target", "architecture", "kernel", "build_id"))
            or build.get("source_commit") != identity.source
            or build.get("key_sha256") not in identity.key_fingerprints):
        raise ValueError("Supplement does not match the installed firmware identity")
    snapshot_feed(source, destination)
    assets = receipt["assets"]
    if set(assets) != {path.name for path in destination.iterdir()} or any(
            digest(path) != assets[path.name] for path in destination.iterdir()):
        raise ValueError("Supplement assets differ from the build receipt")
    return destination


def validate_supplement_catalog(catalog, identity):
    if not catalog or "kernel" in catalog:
        raise ValueError("Supplemental repository must contain packages, not a replacement kernel")
    for name, entry in catalog.items():
        if entry.get("arch") not in {identity.architecture, "noarch", "all"}:
            raise ValueError(f"Supplemental APK architecture differs: {name}")
        abi = [dep for dep in entry.get("depends", []) if re.match(r"^!?kernel(?:$|[<>=~])", dep)]
        if (abi or name.startswith("kmod-")) and abi != [f"kernel={identity.kernel}"]:
            raise ValueError(f"Supplemental APK kernel ABI differs: {name}")


def install_with_feed(connection, forward, address, router, feed, label, identity, installed,
                      *, terminal, launch_browser, supplements=(), adguard_profile=None, adguard_feed=None):
    with ExitStack() as stack:
        feed_port = stack.enter_context(served_feed(feed))
        port = subprocess.check_output(
            [*forward, "-R", f"localhost:0:127.0.0.1:{feed_port}", "--", address], text=True,
        ).strip()
        if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
            raise RuntimeError("SSH did not return a usable port for the package feed.")

        feed_apk = [*APK, "-X", f"http://127.0.0.1:{port}/packages.adb"]
        available = packages(connection, feed_apk, "none")
        feed_kernel = available.get("kernel", {})
        if feed_kernel.get("version") != identity.kernel:
            raise RuntimeError(
                f"Kernel mismatch. Router: {identity.kernel}. "
                f"Feed: {feed_kernel.get('version') or 'unknown'}."
            )
        if identity.architecture and feed_kernel.get("arch") != identity.architecture:
            raise RuntimeError(
                f"Architecture mismatch. Router: {identity.architecture}. "
                f"Feed: {feed_kernel.get('arch') or 'unknown'}."
            )
        canonical_engine = ADGUARD_ENGINE_VERSIONS.get(available.get("adguardhome", {}).get("version"))
        # A canonical engine is already part of the selected signed firmware
        # feed. Treat it as the selected engine without adding another index.
        if not adguard_profile and canonical_engine in ADGUARD_PROFILES:
            if available["adguardhome"]["version"] == ADGUARD_PROFILES[canonical_engine][1]:
                adguard_profile = canonical_engine
        featured = dict(FEATURED)
        if adguard_profile:
            featured["adguardhome"] = ADGUARD_PROFILES[adguard_profile][0]
        selected_engine_entry = None
        if adguard_feed is not None:
            supplements = (*supplements, adguard_feed)
        for supplement in supplements:
            supplement_port = stack.enter_context(served_feed(supplement))
            port = subprocess.check_output(
                [*forward, "-R", f"localhost:0:127.0.0.1:{supplement_port}", "--", address], text=True
            ).strip()
            if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
                raise RuntimeError("SSH did not return a usable supplemental feed port.")
            repository = ["-X", f"http://127.0.0.1:{port}/packages.adb"]
            catalog = packages(connection, [*APK, *repository], "none")
            validate_supplement_catalog(catalog, identity)
            if supplement == adguard_feed:
                validate_adguard_profile(catalog, adguard_profile)
                selected_engine_entry = catalog["adguardhome"]
            elif "adguardhome" in catalog and (adguard_profile or
                    catalog["adguardhome"]["version"] in ADGUARD_ENGINE_VERSIONS):
                raise ValueError("Use a separate explicit AdGuard Home profile feed, not --supplement")
            feed_apk += repository
        if supplements:
            available = packages(connection, feed_apk, "none")
            if (available.get("kernel", {}).get("version"), available.get("kernel", {}).get("arch")) != (identity.kernel, identity.architecture):
                raise RuntimeError("Combined package feed changes the kernel identity.")
        if selected_engine_entry is not None:
            # A combined APK query may prefer the higher canonical version.
            # Keep the explicitly selected and independently validated engine
            # as the displayed target. The transaction engine pins name=version
            # and verifies the exact native solver action, including downgrades.
            available["adguardhome"] = selected_engine_entry
        if adguard_profile:
            validate_adguard_profile({"adguardhome": available.get("adguardhome", {})}, adguard_profile)
        elif ADGUARD_ENGINE_VERSIONS.get(available.get("adguardhome", {}).get("version")) == "experimental":
            raise ValueError("Experimental AdGuard Home requires explicit profile selection")
        if not adguard_profile:
            version = available.get("adguardhome", installed.get("adguardhome", {})).get("version")
            profile_name = ADGUARD_ENGINE_VERSIONS.get(version)
            if profile_name:
                featured["adguardhome"] = ADGUARD_PROFILES[profile_name][0]
        switch_pair = (adguard_engine_switch_pair(installed.get("adguardhome", {}).get("version"), adguard_profile)
                       if adguard_profile else None)
        if terminal:
            package_menu(connection, feed_apk, installed, available,
                         verify_identity=lambda: router_identity(connection) == identity, featured=featured,
                         engine_switch_pair=switch_pair)
            return
        serve_dashboard(
            PackageSession(
                router, identity.kernel, installed, available, featured,
                partial(remote, connection), feed_apk,
                partial(packages, connection, APK, "installed"),
                partial(resources, connection), feed_label=label,
                identity={"board": identity.board, "target": identity.target,
                          "architecture": identity.architecture, "build_id": identity.build_id,
                          "source": identity.source, "radio": identity.radio},
                verify_identity=lambda: router_identity(connection) == identity,
                explicit_packages=("adguardhome",), engine_switch_pair=switch_pair,
                engine_switch_resolver=(lambda inventory: adguard_engine_switch_pair(
                    inventory.get("adguardhome", {}).get("version"), adguard_profile)) if adguard_profile else None,
                profile=lambda: world_profile(remote(connection, ["cat", "/etc/apk/world"], capture=True).stdout),
            ),
            launch_browser=launch_browser,
        )


def install(router, feed, *, channel="auto", terminal, launch_browser, supplements=(),
            adguard_profile="auto", adguard_feed=None):
    with TemporaryDirectory(prefix="jidu6111-", dir="/tmp") as temp:
        workspace = Path(temp)
        with router_connection(router, workspace) as (connection, forward, address):
            identity = router_identity(connection)
            if identity.board != BOARD or identity.target != "qualcommbe/ipq95xx":
                raise RuntimeError("This installer requires JIDU6111 firmware.")
            installed = packages(connection, APK, "installed")
            if installed.get("kernel", {}).get("version") != identity.kernel:
                raise RuntimeError("Router kernel changed during discovery.")
            if feed is None:
                selection = select_feed(identity, channel)
                label = f"{selection.channel.title()} {selection.tag} · {identity.radio or 'radio unknown'}"
                print(f"Downloading and verifying {label}…", flush=True)
                feed = download_feed(selection, workspace)
            else:
                label = "Local signed package feed"
                feed = snapshot_feed(feed, workspace / "feed")
            selected = select_adguard_source(identity, feed, adguard_profile, adguard_feed)
            engine_name, engine_feed = None, None
            if selected:
                engine_name, engine_path = selected
                engine_feed = snapshot_supplement(engine_path, workspace / "adguard-profile", identity)
                label += " · " + ADGUARD_PROFILES[engine_name][0]
            staged = [snapshot_supplement(path, workspace / f"supplement-{i}", identity)
                      for i, path in enumerate(supplements)]
            if staged:
                label += f" + {len(staged)} supplement(s)"
            install_with_feed(
                connection, forward, address, router, feed, label, identity, installed,
                terminal=terminal, launch_browser=launch_browser, supplements=staged,
                adguard_profile=engine_name, adguard_feed=engine_feed,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--router", default="192.168.50.1", help="router address (default: %(default)s)")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--feed", type=Path, help="local directory containing signed APKs and packages.adb")
    source.add_argument(
        "--channel", choices=("auto", "stable", "development"), default="auto",
        help="release channel (default: prefer a matching Stable, then Development)",
    )
    parser.add_argument("--supplement", type=Path, action="append", default=[], help="matching signed supplemental feed directory; repeat as needed")
    parser.add_argument("--adguard-profile", choices=("auto", "none", *ADGUARD_PROFILES),
                        default="auto", help="select one exact-firmware AdGuard Home engine feed")
    parser.add_argument("--adguard-feed", type=Path, help="override the selected signed engine feed directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--terminal", action="store_true", help="use the numbered terminal menu")
    mode.add_argument("--no-browser", action="store_true", help="print the dashboard URL without opening it")
    args = parser.parse_args()
    try:
        try:
            ipaddress.ip_address(args.router)
        except ValueError:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}", args.router):
                parser.error("Use an IP address or SSH host name for --router.")
        install(
            args.router, args.feed, channel=args.channel,
            terminal=args.terminal, launch_browser=not args.no_browser, supplements=args.supplement,
            adguard_profile=args.adguard_profile, adguard_feed=args.adguard_feed,
        )
    except (EOFError, KeyboardInterrupt):
        print()
        return 130
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        print(f"Package installer: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
