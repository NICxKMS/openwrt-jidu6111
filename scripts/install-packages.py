#!/usr/bin/env python3
"""Select and install signed APKs from a matching JIDU6111 release or local feed."""

import argparse
from contextlib import contextmanager, ExitStack
import filecmp
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import ipaddress
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import unquote, urlsplit

from package_dashboard import Dashboard, apk_operations, expected_inventory, reviewed_changes, serve_dashboard, versions
from release_feed import APK_NAME, FEED_LIMIT, ROUTER_REPORT, download_feed, parse_router_report, select_feed
from release_workflow import digest


BOARD = "jiorouter,ax6000-jidu6111"
APK = ("apk", "--no-cache", "--repositories-file", "/dev/null")
FEATURED = {
    "luci-app-nicx-telemetry": "Nicx Router Monitor",
    "vnstat2": "Traffic totals",
    "luci-app-sqm": "SQM with CAKE",
    "zram-swap": "Compressed swap (zram)",
    "luci-app-adguardhome": "AdGuard Home",
    "luci-app-adblock-fast": "Adblock Fast",
    "luci-app-https-dns-proxy": "Encrypted DNS",
    "luci-app-nlbwmon": "Per-device bandwidth usage",
    "luci-app-statistics": "System graphs",
    "luci-proto-wireguard": "WireGuard",
    "htop": "Process and memory monitor",
}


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
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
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
        info = remote(ssh, ["ubus", "call", "system", "info"], capture=True, timeout=10).stdout
        result["memory"] = json.loads(info).get("memory", {})
        output = remote(ssh, ["df", "-Pk", "/overlay"], capture=True, timeout=10).stdout
        values = output.splitlines()[-1].split()
        result["storage"] = {
            "total": int(values[-5]) * 1024,
            "free": int(values[-3]) * 1024,
        }
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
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


def package_menu(ssh, apk, installed, available, verify_identity=lambda: True):
    featured = [name for name in FEATURED if name in available]
    choices = featured
    print("\nJIDU6111 package installer")
    while True:
        print()
        for number, name in enumerate(choices, 1):
            description = FEATURED.get(name)
            label = f"{description} ({name})" if description else name
            status = " [installed]" if name in installed else ""
            print(f"  {number:3}. {label}{status}")

        answer = input("\nNumbers to install, /search, m for main menu, q to quit: ").strip()
        if answer.lower() == "q":
            return
        if answer.lower() == "m":
            choices = featured
            continue
        if answer.startswith("/"):
            term = answer[1:].strip().lower()
            matches = sorted(name for name in available if term in name.lower())
            if matches:
                choices = matches
            else:
                print(f"No packages match {term!r}.")
            continue

        numbered_packages = {str(number): name for number, name in enumerate(choices, 1)}
        selections = answer.split()
        if not selections or any(number not in numbered_packages for number in selections):
            print("Enter one or more numbers from the menu, separated by spaces.")
            continue

        selected = dict.fromkeys(numbered_packages[number] for number in selections)
        installed = packages(ssh, APK, "installed")
        pending = [name for name in selected if name not in installed and name != "kernel"]
        if not pending:
            print("Those packages are already installed.")
            continue

        pinned = [f"{name}={available[name]['version']}" for name in pending]
        command = [*apk, "--progress=no"]
        simulate = [*command, "--simulate", "add", "--", *pinned]
        if not verify_identity():
            raise RuntimeError("Router firmware changed. Restart the installer.")
        preview = remote(ssh, simulate, capture=True, check=False, stderr=subprocess.STDOUT)
        while True:
            print(f"Preview for {', '.join(pending)}", flush=True)
            print(preview.stdout)
            if preview.returncode:
                print("APK could not resolve the installation.")
                break
            try:
                changes, size = reviewed_changes(preview.stdout, pending, available)
            except ValueError as error:
                print(error)
                break
            free = resources(ssh).get("storage", {}).get("free")
            if free is not None and size > free:
                print("The selected packages exceed the router's free storage.")
                break
            if input("Install these changes? [y/N] ").strip().lower() not in ("y", "yes"):
                break
            if not verify_identity():
                raise RuntimeError("Router firmware changed. Restart the installer.")
            fresh = remote(ssh, simulate, capture=True, check=False, stderr=subprocess.STDOUT)
            if fresh.returncode or fresh.stdout != preview.stdout:
                print("The package plan changed. Review the current plan before confirming.")
                preview = fresh
                continue
            free = resources(ssh).get("storage", {}).get("free")
            if free is not None and size > free:
                print("The selected packages exceed the router's current free storage.")
                break
            try:
                before = packages(ssh, APK, "installed")
                if before != installed:
                    print("Installed packages changed. Review the queue again.")
                    break
                result = remote(ssh, [*command, "add", "--", *pinned], capture=True,
                                stderr=subprocess.STDOUT, check=False, timeout=900)
                print(result.stdout)
                code = result.returncode
            except (OSError, subprocess.SubprocessError):
                code = 255
            if code == 255:
                raise RuntimeError("The installation outcome is unknown. Reconnect and check the router before retrying.")
            try:
                installed = packages(ssh, APK, "installed")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                raise RuntimeError("Reconnect and check the installed packages before retrying.") from error
            matched = (versions(installed) == expected_inventory(before, changes)
                       and apk_operations(result.stdout) == apk_operations(preview.stdout))
            if code == 0 and matched:
                print("The requested package versions are installed.")
            else:
                print("APK did not verify the reviewed changes. Check the output and installed packages.")
            break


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
                      *, terminal, launch_browser, supplements=()):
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
        for supplement in supplements:
            supplement_port = stack.enter_context(served_feed(supplement))
            port = subprocess.check_output(
                [*forward, "-R", f"localhost:0:127.0.0.1:{supplement_port}", "--", address], text=True
            ).strip()
            if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
                raise RuntimeError("SSH did not return a usable supplemental feed port.")
            repository = ["-X", f"http://127.0.0.1:{port}/packages.adb"]
            validate_supplement_catalog(packages(connection, [*APK, *repository], "none"), identity)
            feed_apk += repository
        if supplements:
            available = packages(connection, feed_apk, "none")
            if (available.get("kernel", {}).get("version"), available.get("kernel", {}).get("arch")) != (identity.kernel, identity.architecture):
                raise RuntimeError("Combined package feed changes the kernel identity.")
        if terminal:
            package_menu(connection, feed_apk, installed, available,
                         verify_identity=lambda: router_identity(connection) == identity)
            return
        serve_dashboard(
            Dashboard(
                router, identity.kernel, installed, available, FEATURED,
                partial(remote, connection), feed_apk,
                partial(packages, connection, APK, "installed"),
                partial(resources, connection), feed_label=label,
                verify_identity=lambda: router_identity(connection) == identity,
                profile=lambda: world_profile(remote(connection, ["cat", "/etc/apk/world"], capture=True).stdout),
            ),
            launch_browser=launch_browser,
        )


def install(router, feed, *, channel="auto", terminal, launch_browser, supplements=()):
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
            staged = [snapshot_supplement(path, workspace / f"supplement-{i}", identity)
                      for i, path in enumerate(supplements)]
            if staged:
                label += f" + {len(staged)} supplement(s)"
            install_with_feed(
                connection, forward, address, router, feed, label, identity, installed,
                terminal=terminal, launch_browser=launch_browser, supplements=staged,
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
