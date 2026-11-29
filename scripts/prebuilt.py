"""Import pinned official OpenWrt OCI layers, without a container runtime.

The caller holds the checkout and shared download locks. Native host-tool
stamps remain authoritative; changed recipes are allowed to rebuild.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile
import urllib.request

TARGET = "aarch64-openwrt-linux-musl"
TOOLCHAIN = "staging_dir/jidu6111-external-toolchain"


def digest(path):
    with path.open("rb") as file:
        h = hashlib.sha256()
        for block in iter(lambda: file.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()


def verified(path, record):
    return (path.is_file() and not path.is_symlink()
            and path.stat().st_size == record["size"] and digest(path) == record["sha256"])


def blob(cache, repository, record):
    sha = record["sha256"]
    if not re.fullmatch(r"[0-9a-f]{64}", sha) or not isinstance(record["size"], int):
        raise ValueError("Invalid official prebuilt layer pin")
    dest = cache / f"{sha}.tar.gz"
    if verified(dest, record):
        return dest
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"Corrupt cached official layer: {dest}; remove it explicitly")
    partial = dest.with_suffix(".part")
    if partial.is_symlink():
        raise ValueError("Unexpected prebuilt partial symlink")
    if partial.exists() and partial.stat().st_size >= record["size"]:
        partial.unlink()
    with urllib.request.urlopen(
        f"https://ghcr.io/token?scope=repository:openwrt/{repository}:pull&service=ghcr.io",
        timeout=30,
    ) as response:
        token = json.load(response)["token"]
    # Public registry pull token, not GitHub credentials. Verify the entire
    # resumed file, including the already downloaded portion, before use.
    subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                    "--retry", "3", "--connect-timeout", "15", "--max-time", "600",
                    "--continue-at", "-", "--output", partial,
                    "--header", f"Authorization: Bearer {token}",
                    f"https://ghcr.io/v2/openwrt/{repository}/blobs/sha256:{sha}"], check=True)
    if not verified(partial, record):
        raise ValueError(f"Incomplete or incorrect official layer: {partial}")
    partial.rename(dest)
    return dest


def unpack(archive, directory):
    subprocess.run(["tar", "--no-same-owner", "--no-same-permissions",
                    "-xzf", archive, "-C", directory], check=True)


def check_toolchain(openwrt, pin):
    tree = subprocess.check_output(["git", "-C", openwrt, "rev-parse", "HEAD:toolchain"], text=True).strip()
    status = subprocess.check_output(["git", "-C", openwrt, "status", "--porcelain",
                                      "--untracked-files=all", "--", "toolchain"], text=True)
    if tree != pin["toolchain_tree"] or status:
        raise ValueError("OpenWrt toolchain recipes changed; review and update the official prebuilt pin")


def ensure_compiler(root, pin):
    compiler = root / "bin" / f"{TARGET}-gcc"
    if not compiler.is_file():
        raise ValueError("Official compiler is missing")
    version = subprocess.check_output([compiler, "--version"], text=True).splitlines()[0]
    if f"OpenWrt GCC {pin['gcc']} toolchain-{pin['toolchain_hash']}" not in version:
        raise ValueError("Unexpected official OpenWrt compiler identity")
    if subprocess.check_output([compiler, "-dumpmachine"], text=True).strip() != TARGET:
        raise ValueError("Unexpected official compiler target")


def import_compiler(openwrt, cache, pin):
    check_toolchain(openwrt, pin)
    root = openwrt / TOOLCHAIN
    marker = root / ".jidu6111-layer"
    wanted = pin["toolchain"]["sha256"]
    if root.exists() or root.is_symlink():
        if root.is_symlink() or not marker.is_file() or marker.read_text().strip() != wanted:
            raise ValueError("External compiler differs from its pin; run make clean-local FULL=1 or use a fresh release workspace")
        ensure_compiler(root, pin)
        return
    root.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prebuilt-", dir=openwrt / "tmp") as work:
        work = Path(work)
        unpack(blob(cache, "toolchain", pin["toolchain"]), work)
        roots = list(work.glob("external-toolchain/openwrt-toolchain-qualcommbe-ipq95xx_*/toolchain-aarch64_cortex-a53_*"))
        if len(roots) != 1 or roots[0].is_symlink():
            raise ValueError("Unexpected official toolchain layout")
        ensure_compiler(roots[0], pin)
        (roots[0] / marker.name).write_text(wanted + "\n")
        roots[0].rename(root)
    print("Imported verified official OpenWrt cross-toolchain.", flush=True)


def prereq_only(host):
    if host.is_symlink():
        return False
    if not host.exists():
        return True
    if any(p.name not in {".prereq-build", "bin"} for p in host.iterdir()):
        return False
    bin_dir = host / "bin"
    if bin_dir.is_symlink() or (bin_dir.exists() and not bin_dir.is_dir()):
        return False
    return all(p.is_symlink() or (p.name == "mkhash" and p.is_file())
               for p in bin_dir.iterdir()) if bin_dir.is_dir() else True


def import_tools(openwrt, cache, pin):
    staging, builds = openwrt / "staging_dir/host", openwrt / "build_dir/host"
    # Do not replace compiled or locally modified tools. Native Make handles
    # any missing/outdated tools on an already initialized checkout.
    if not prereq_only(staging) or builds.exists() or builds.is_symlink():
        return
    staging.parent.mkdir(exist_ok=True)
    builds.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prebuilt-", dir=openwrt / "tmp") as temp:
        work = Path(temp)
        for record in pin["tools"]:
            unpack(blob(cache, "tools", record), work)
        host = work / "prebuilt_tools/staging_dir/host"
        stamps = work / "prebuilt_tools/build_dir/host"
        if not (host / "stamp").is_dir() or not stamps.is_dir():
            raise ValueError("Unexpected official host-tools layout")
        if staging.exists():
            staging.rename(work / "prereq-only")
        host.rename(staging)
        stamps.rename(builds)
        (staging / ".prereq-build").unlink(missing_ok=True)
    subprocess.run(["bash", "scripts/ext-tools.sh", "--refresh"], cwd=openwrt, check=True)
    print("Imported official host tools; native Make validates preparation stamps.", flush=True)


def prepare(openwrt, cache, pin_file):
    config = (openwrt / ".config").read_text().splitlines()
    if "CONFIG_EXTERNAL_TOOLCHAIN=y" not in config:
        return  # The currently installed native-compiler release may need reconstruction.
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("Official pinned prebuilt resources require x86-64 Linux")
    if f'CONFIG_TOOLCHAIN_ROOT="{openwrt / TOOLCHAIN}"' not in config:
        raise ValueError("Unexpected external compiler root; run make configure")
    if "CONFIG_AUTOREMOVE=y" not in config:
        raise ValueError("Official host-tool stamps require CONFIG_AUTOREMOVE=y")
    pin = json.loads(pin_file.read_text())
    if (f'CONFIG_EXTERNAL_GCC_VERSION="{pin["gcc"]}"' not in config
            or "CONFIG_TARGET_qualcommbe_ipq95xx=y" not in config
            or "CONFIG_EXTERNAL_TOOLCHAIN_LIBC_USE_MUSL=y" not in config):
        raise ValueError("External configuration differs from the official target/compiler pin")
    cache = cache / ".jidu6111-prebuilt"
    cache.mkdir(mode=0o700, exist_ok=True)
    if cache.is_symlink() or cache.stat().st_uid != os.getuid() or cache.stat().st_mode & 0o077:
        raise ValueError("Use a private owned prebuilt download directory")
    (openwrt / "tmp").mkdir(exist_ok=True)
    import_compiler(openwrt, cache, pin)
    import_tools(openwrt, cache, pin)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("openwrt", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("pins", type=Path)
    args = parser.parse_args()
    try:
        prepare(args.openwrt.resolve(strict=True), args.cache.resolve(strict=True), args.pins)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Prebuilt preparation failed: {error}\n")
