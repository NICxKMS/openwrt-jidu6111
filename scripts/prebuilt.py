"""Import pinned official OpenWrt OCI layers, without a container runtime.

The caller holds the checkout and shared download locks. Native host-tool
stamps remain authoritative; changed recipes are allowed to rebuild.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import tempfile
import tarfile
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


def owned_blob(path):
    """Only handle regular, account-owned cache files under the download lock."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1):
        raise ValueError(f"Unexpected prebuilt cache entry: {path}")
    return True


def blob(cache, repository, record):
    sha = record["sha256"]
    if (not re.fullmatch(r"[0-9a-f]{64}", sha)
            or type(record["size"]) is not int or record["size"] <= 0):
        raise ValueError("Invalid official prebuilt layer pin")
    dest = cache / f"{sha}.tar.gz"
    present = owned_blob(dest)
    if present and verified(dest, record):
        print(f"Reusing verified official layer: {dest.name}", flush=True)
        return dest
    partial = dest.with_suffix(".part")
    partial_exists = owned_blob(partial)
    if present:
        # Keep the corrupt final entry until its replacement is verified.
        # Never resume a potentially related partial during recovery.
        print(f"Reacquiring corrupt cached official layer: {dest.name}", flush=True)
    if partial_exists and (present or partial.stat().st_size >= record["size"]):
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
    if not owned_blob(partial) or not verified(partial, record):
        # An invalid complete download is not reusable. A short partial
        # left by a failed curl is still eligible for normal resume.
        if partial.exists() and partial.stat().st_size >= record["size"]:
            partial.unlink()
        raise ValueError(f"Incomplete or incorrect official layer: {partial}")
    partial.replace(dest)
    return dest


def acquire_go(cache, pin):
    """Acquire the verified official host distribution under the download lock."""
    if (os.uname().sysname, os.uname().machine) != ("Linux", "x86_64"):
        raise ValueError("Prebuilt Go requires a Linux x86-64 build host")
    if (not re.fullmatch(r"go[0-9]+\.[0-9]+\.[0-9]+", pin["version"])
            or pin["archive"] != pin["version"] + ".linux-amd64.tar.gz"
            or not re.fullmatch(r"[a-f0-9]{64}", pin["sha256"])
            or type(pin["size"]) is not int or pin["size"] <= 0):
        raise ValueError("Invalid official Go archive pin")
    folder = cache / "prebuilt-go"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
        raise ValueError("Use a private owned Go toolchain cache")
    archive = folder / pin["archive"]
    def valid(path):
        return owned_blob(path) and verified(path, pin)
    if archive.is_symlink() or (archive.exists() and not archive.is_file()):
        raise ValueError("Unexpected Go archive cache entry")
    if not valid(archive):
        with tempfile.TemporaryDirectory(prefix=".go-download-", dir=folder) as tmp:
            candidate = Path(tmp) / pin["archive"]
            subprocess.run(["curl", "--fail", "--location", "--retry", "3",
                            "--connect-timeout", "15", "--max-time", "600", "--output", candidate,
                            "https://go.dev/dl/" + pin["archive"]], check=True)
            if not valid(candidate):
                raise ValueError("Official Go archive checksum or size mismatch")
            candidate.replace(archive)
    root = folder / pin["version"]
    # Compare each cached file against the pinned archive before executing Go.
    # Only normal files and directories are supported for this distribution.
    def verify_tree(tree):
        if tree.is_symlink() or not tree.is_dir() or tree.stat().st_uid != os.getuid():
            raise ValueError("Unexpected Go distribution directory")
        files = set()
        dirs = {Path(".")}
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar:
                path = Path(member.name)
                if path.is_absolute() or not path.parts or path.parts[0] != "go" or ".." in path.parts:
                    raise ValueError("Unexpected path in official Go archive")
                rel = Path(*path.parts[1:])
                target = tree / rel
                if target.is_symlink():
                    raise ValueError("Unexpected link in Go distribution")
                dirs.update(rel.parents)
                if member.isdir():
                    dirs.add(rel)
                    if not target.is_dir():
                        raise ValueError("Missing Go distribution directory")
                elif member.isfile():
                    if rel in files or not target.is_file() or target.stat().st_size != member.size:
                        raise ValueError("Unexpected Go distribution file")
                    with tar.extractfile(member) as stream:
                        if digest(target) != hashlib.file_digest(stream, "sha256").hexdigest():
                            raise ValueError("Go distribution content mismatch")
                    if target.stat().st_mode & 0o777 != member.mode & 0o777:
                        raise ValueError("Go distribution mode mismatch")
                    files.add(rel)
                else:
                    raise ValueError("Unsupported Go archive member")
        for entry in tree.rglob("*"):
            rel = entry.relative_to(tree)
            if entry.is_symlink() or (entry.is_dir() and rel not in dirs) or (not entry.is_dir() and rel not in files):
                raise ValueError("Unexpected Go distribution entry")
    if root.is_symlink():
        raise ValueError("Unexpected Go distribution directory")
    if not root.exists():
        with tempfile.TemporaryDirectory(prefix=".go-extract-", dir=folder) as tmp:
            with tarfile.open(archive, "r:gz") as tar:
                tar.extractall(tmp, filter="data")
            candidate = Path(tmp) / "go"
            verify_tree(candidate)
            candidate.rename(root)
    else:
        verify_tree(root)
    return root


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


def import_compiler(openwrt, cache, pin, archive=None):
    check_toolchain(openwrt, pin)
    root = openwrt / TOOLCHAIN
    marker = root / ".jidu6111-layer"
    wanted = pin["toolchain"]["sha256"]
    if root.exists() or root.is_symlink():
        if root.is_symlink() or not marker.is_file() or marker.read_text().strip() != wanted:
            raise ValueError("External compiler differs from its pin; run make clean-local FULL=1 or use a fresh release workspace")
        ensure_compiler(root, pin)
        print("Reusing pinned official OpenWrt cross-toolchain.", flush=True)
        return
    root.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prebuilt-", dir=openwrt / "tmp") as work:
        work = Path(work)
        unpack(archive if archive is not None else blob(cache, "toolchain", pin["toolchain"]), work)
        roots = list(work.glob("external-toolchain/openwrt-toolchain-qualcommbe-ipq95xx_*/toolchain-aarch64_cortex-a53_*"))
        if len(roots) != 1 or roots[0].is_symlink():
            raise ValueError("Unexpected official toolchain layout")
        ensure_compiler(roots[0], pin)
        (roots[0] / marker.name).write_text(wanted + "\n")
        roots[0].rename(root)
    print("Imported verified official OpenWrt cross-toolchain.", flush=True)


# Names generated by OpenWrt's include/prereq-build.mk for this source pin.
# Unknown links (including dangling links) are local state, not disposable.
PREREQ_LINKS = frozenset("""
    gcc g++ git rsync tar find bash xargs patch diff cp seq awk grep egrep
    getopt realpath stat gzip unzip bzip2 wget install perl python python3
    file which xxd ldconfig
""".split())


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
    marker = host / ".prereq-build"
    if marker.is_symlink() or (marker.exists() and not marker.is_file()):
        return False
    return all((p.name in PREREQ_LINKS and p.is_symlink())
               or (p.name == "mkhash" and not p.is_symlink() and p.is_file())
               for p in bin_dir.iterdir()) if bin_dir.is_dir() else True


def import_tools(openwrt, cache, pin, archives=None):
    staging, builds = openwrt / "staging_dir/host", openwrt / "build_dir/host"
    # Do not replace compiled or locally modified tools. Native Make handles
    # any missing/outdated tools on an already initialized checkout.
    if not prereq_only(staging) or builds.exists() or builds.is_symlink():
        print("Retaining existing native host-tool state; Make validates stamps.", flush=True)
        return
    staging.parent.mkdir(exist_ok=True)
    builds.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prebuilt-", dir=openwrt / "tmp") as temp:
        work = Path(temp)
        for archive in archives if archives is not None else (blob(cache, "tools", record) for record in pin["tools"]):
            unpack(archive, work)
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


def acquire_fresh_layers(cache, pin):
    """Overlap immutable downloads; extract sequentially in OCI layer order."""
    requests = [("toolchain", pin["toolchain"]), *(("tools", record) for record in pin["tools"])]
    # A shared destination must never have two partial-file writers.
    if len({record["sha256"] for _, record in requests}) != len(requests):
        raise ValueError("Duplicate official layer identities")
    with ThreadPoolExecutor(max_workers=min(3, len(requests))) as pool:
        return list(pool.map(lambda request: blob(cache, *request), requests))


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
    compiler = openwrt / TOOLCHAIN
    staging, builds = openwrt / "staging_dir/host", openwrt / "build_dir/host"
    if (not compiler.exists() and not compiler.is_symlink()
            and prereq_only(staging) and not builds.exists() and not builds.is_symlink()
            and any(not (cache / (record["sha256"] + ".tar.gz")).is_file()
                    for record in [pin["toolchain"], *pin["tools"]])):
        check_toolchain(openwrt, pin)
        archives = acquire_fresh_layers(cache, pin)
        import_compiler(openwrt, cache, pin, archives[0])
        import_tools(openwrt, cache, pin, archives[1:])
    else:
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
