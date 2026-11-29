"""Report storage and reap abandoned firmware workspaces."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys


from release_workflow import GitHub, REPO, digest


def build_root():
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return Path(os.environ.get("JIDU6111_BUILD_ROOT") or state / "jidu6111/builds").resolve()


def cleanup(root, *, apply, primary=False, automatic=False):
    if not root.is_dir() or root.is_symlink():
        return []
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        root_info = os.fstat(root_fd)
        if root_info.st_uid != os.getuid() or root_info.st_mode & 0o077:
            raise ValueError("Build workspace root must be private and owned by your account (chmod 700)")
        return clean_private_root(root, root_fd, apply=apply, primary=primary, automatic=automatic)
    finally:
        os.close(root_fd)


def remove_workspace(root_fd, name, fd):
    for entry in sorted(os.listdir(fd)):
        if entry in {".jidu6111-owned", ".jidu6111-cleaning", ".jidu6111-transient"}:
            continue
        info = os.stat(entry, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            shutil.rmtree(Path(f"/proc/self/fd/{fd}") / entry)
        else:
            os.unlink(entry, dir_fd=fd)
    for marker in (".jidu6111-cleaning", ".jidu6111-transient"):
        if marker in os.listdir(fd):
            os.unlink(marker, dir_fd=fd)
    os.unlink(".jidu6111-owned", dir_fd=fd)
    os.rmdir(name, dir_fd=root_fd)


def clean_private_root(root, root_fd, *, apply, primary, automatic=False):
    candidates = []
    for name in sorted(os.listdir(root_fd)):
        if not (primary and name == "current") and not re.fullmatch(r"(?:build|package)\.[A-Za-z0-9_]{8}", name):
            continue
        try:
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        except (FileNotFoundError, NotADirectoryError):
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or not os.path.samestat(
                info, os.stat(name, dir_fd=root_fd, follow_symlinks=False)
            ):
                continue
            marker = os.stat(".jidu6111-owned", dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISREG(marker.st_mode) or marker.st_uid != os.getuid():
                continue
            if automatic:
                # Only automatically reap scratch explicitly marked disposable
                # by this version. Older or intentionally retained work stays.
                if name == "current":
                    continue
                transient = os.stat(".jidu6111-transient", dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISREG(transient.st_mode) or transient.st_uid != os.getuid():
                    continue
            if name == "current":
                # Record a successful safety check before starting deletion, so an
                # interrupted cleanup can resume without inspecting half-deleted sources.
                try:
                    cleaning = os.stat(".jidu6111-cleaning", dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    verify_primary(root / name)
                    if apply:
                        marker_fd = os.open(".jidu6111-cleaning", os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=fd)
                        os.close(marker_fd)
                else:
                    if not stat.S_ISREG(cleaning.st_mode) or cleaning.st_uid != os.getuid():
                        raise ValueError("Invalid primary cleanup marker")
            if apply:
                remove_workspace(root_fd, name, fd)
            candidates.append(root / name)
        except (BlockingIOError, FileNotFoundError):
            continue
        finally:
            os.close(fd)
    return candidates


def verify_primary(workspace):
    source = workspace / "source"
    if not source.exists():
        return
    openwrt = source / "openwrt"
    status = subprocess.check_output(["git", "-C", source, "status", "--porcelain", "--untracked-files=all"])
    if status or not (workspace / "prepared").is_file():
        raise ValueError("Primary source has changes or incomplete preparation. Preserve and inspect it manually.")
    snapshot = subprocess.check_output(["bash", Path(__file__).with_name("prepare-feeds.sh"),
                                        "--snapshot", openwrt], text=True).strip()
    if snapshot != (workspace / "prepared").read_text().strip():
        raise ValueError("Primary source or feed trees contain edits. Preserve them before cleanup.")
    config = workspace / "config.sha256"
    if not config.is_file() or not (openwrt / ".config").is_file() or (
        digest(openwrt / ".config") != config.read_text().split()[0]
    ):
        raise ValueError("Primary configuration has changes or is incomplete. Preserve and inspect it manually.")
    files = openwrt / "files"
    if {path.relative_to(files).as_posix() for path in files.rglob("*")} != {"etc", "etc/jidu6111-build"}:
        raise ValueError("Primary workspace contains unexpected local rootfs files.")
    key = openwrt / "private-key.pem"
    if key.exists() and not key.is_symlink():
        raise ValueError("Primary workspace contains a private key. Move it out before cleanup.")


def report(root, remote):
    anchor = next(path for path in (root, *root.parents) if path.is_dir())
    disk = shutil.disk_usage(anchor)
    print(f"Build filesystem free: {disk.free:,} bytes")
    inodes = os.statvfs(anchor)
    print(f"Build filesystem free inodes: {inodes.f_favail:,}")
    openwrt = root / "current/source/openwrt"
    sections = {
        "Primary source and workspace": [root / "current"],
        "Toolchain and host tools (within the primary workspace)": [
            *openwrt.glob("build_dir/toolchain-*"), *openwrt.glob("build_dir/host*"),
            *openwrt.glob("staging_dir/toolchain-*"), *openwrt.glob("staging_dir/host*"),
        ],
        "Target intermediates (within the primary workspace)": list(openwrt.glob("build_dir/target-*")),
        "Shared downloads (includes the Go module cache)": [
            Path(os.environ.get("JIDU6111_DOWNLOAD_CACHE") or root / "downloads"),
        ],
        "Optional compiler and Go build cache": [openwrt / ".ccache", openwrt / "tmp/go-build"],
        "Local SDK archives by build ID": sorted((root / "sdk").glob("*")),
        "Local release recovery copies": sorted((root / "recovery").glob("*")),
        "Abandoned disposable workspaces": cleanup(root, apply=False),
        "Local experimental checkout": [Path("openwrt")],
    }
    for label, paths in sections.items():
        existing = [str(path) for path in paths if path.exists()]
        if existing:
            print(label, flush=True)
            subprocess.run(["du", "-sh", "--", *existing], check=True)
    if remote:
        github = GitHub(REPO)
        caches = [cache for page in github.api("actions/caches", paginate=True) for cache in page["actions_caches"]]
        print(f"GitHub Actions caches: {len(caches)} using {sum(cache['size_in_bytes'] for cache in caches):,} bytes")
        print(json.dumps([
            {"tag": release["tag_name"], "draft": release["draft"],
             "bytes": sum(asset["size"] for asset in release["assets"])}
            for release in github.releases()
        ], indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("report", "cleanup"))
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--remote", action="store_true")
    parser.add_argument("--primary", action="store_true")
    parser.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.operation == "report":
            report(build_root().absolute(), args.remote)
        else:
            for path in cleanup(build_root(), apply=args.apply, primary=args.primary, automatic=args.auto):
                print(("Removed" if args.apply else "Would remove") + f" {path}")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
