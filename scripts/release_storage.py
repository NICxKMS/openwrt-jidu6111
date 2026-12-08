"""Report storage and reap abandoned firmware workspaces."""

import argparse
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile


from release_workflow import GitHub, REPO, digest


def build_root():
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return Path(os.environ.get("JIDU6111_BUILD_ROOT") or state / "jidu6111/builds").resolve()


def download_cache_path():
    """Use one account-wide cache even when native workspaces are disposable."""
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return Path(os.environ.get("JIDU6111_DOWNLOAD_CACHE") or state / "jidu6111/builds/downloads").resolve()


def prepare_download_cache(root):
    """Validate the same persistent download directory for all builders."""
    cache = download_cache_path()
    root = Path(root).resolve()
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    default_root = (state / "jidu6111/builds").resolve()
    # Protect both the requested root and the account-wide default root.
    # A custom build root must not make another root's disposable state safe.
    for workspace_root in (root, default_root):
        if workspace_root.is_relative_to(cache):
            raise ValueError("Shared downloads must stay outside disposable build workspaces")
        if cache.is_relative_to(workspace_root):
            first = cache.relative_to(workspace_root).parts[0]
            if first in ("current", "adguard-sdk-cache", "package-sdk-cache", "sdk", "recovery") or first.startswith(("build.", "package.")):
                raise ValueError("Shared downloads must stay outside disposable build workspaces and release assets")
    checkout = Path(__file__).resolve().parents[1]
    native = checkout / "openwrt"
    if checkout.is_relative_to(cache) or cache.is_relative_to(native.resolve()):
        raise ValueError("Shared downloads must stay outside the native checkout")
    if not re.fullmatch(r"/[A-Za-z0-9_./+-]+", str(cache)):
        raise ValueError("Use a simple download-cache path owned by your account")
    if cache == default_root / "downloads":
        default_root.mkdir(parents=True, mode=0o700, exist_ok=True)
        info = default_root.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("Default build root must be private and owned by your account (chmod 700)")
    cache.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = cache.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("Shared download cache must be private and owned by your account (chmod 700)")
    return cache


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
                if (root / name / "config-refresh.json").exists():
                    raise ValueError("Finish the pending configuration refresh before cleaning the primary workspace")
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



def prune_package_cache(root, *, apply=False, group="", held_lock=None, expected_ready=None):
    """Preview or explicitly remove a generated SDK group under the package lock.

    Never select SDK archives, downloads, output feeds, or firmware workspaces.
    """
    if group and not re.fullmatch(r"(?:[a-f0-9]{24}|legacy)", group):
        raise ValueError("CACHE_GROUP must be a listed group ID or legacy")
    if apply and not group:
        raise ValueError("Select one listed CACHE_GROUP before applying cleanup")
    if expected_ready is not None and (not apply or not group):
        raise ValueError("Expected readiness requires one explicit removal")
    if not root.exists():
        return []
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(root_fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Build workspace root must be private and owned by your account")
        lock_fd = (os.open("package.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW,
                           0o600, dir_fd=root_fd) if held_lock is None else os.dup(held_lock))
        try:
            if (not stat.S_ISREG(os.fstat(lock_fd).st_mode)
                    or not os.path.samestat(os.fstat(lock_fd),
                                            os.stat("package.lock", dir_fd=root_fd, follow_symlinks=False))):
                raise ValueError("Invalid package lock")
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            candidates = []
            for parent, label in ((root, "legacy"), (root / "package-sdk-cache", "native")):
                if parent.is_symlink():
                    raise ValueError("Invalid native SDK cache directory")
                if not parent.is_dir():
                    continue
                fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    parent_info = os.fstat(fd)
                    if parent_info.st_uid != os.getuid() or parent_info.st_mode & 0o077:
                        raise ValueError("Native SDK cache directory must be private and owned")
                    names = ["adguard-sdk-cache"] if label == "legacy" else sorted(os.listdir(fd))
                    for name in names:
                        identifier = "legacy" if label == "legacy" else name
                        if (label != "legacy" and not re.fullmatch(r"[a-f0-9]{24}", name)) or (group and group != identifier):
                            continue
                        try:
                            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                        except (FileNotFoundError, NotADirectoryError):
                            continue
                        try:
                            child_info = os.fstat(child)
                            owner = os.stat(".jidu6111-owned", dir_fd=child, follow_symlinks=False)
                            if (child_info.st_uid != os.getuid() or child_info.st_mode & 0o077
                                    or not stat.S_ISREG(owner.st_mode) or owner.st_uid != os.getuid()
                                    or not os.path.samestat(child_info, os.stat(name, dir_fd=fd, follow_symlinks=False))):
                                continue
                            fcntl.flock(child, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            if expected_ready is not None:
                                ready_fd = os.open("ready.json", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=child)
                                with os.fdopen(ready_fd, "r") as stream:
                                    if (not stat.S_ISREG(os.fstat(stream.fileno()).st_mode)
                                            or stream.read(len(expected_ready) + 1) != expected_ready):
                                        continue
                            if apply:
                                # An interrupted deletion must not leave a
                                # partially removed SDK eligible for warm reuse.
                                try:
                                    os.unlink("ready.json", dir_fd=child)
                                except (FileNotFoundError, IsADirectoryError):
                                    pass
                                remove_workspace(fd, name, child)
                            candidates.append((identifier, parent / name))
                        except (FileNotFoundError, BlockingIOError):
                            continue
                        finally:
                            os.close(child)
                finally:
                    os.close(fd)
            if group and not candidates:
                raise ValueError("Selected cache group is missing, unowned or busy")
            return candidates
        finally:
            os.close(lock_fd)
    finally:
        os.close(root_fd)

def verify_source_history(source, project=None):
    project = project or Path(__file__).resolve().parents[1]
    if subprocess.run(["git", "-C", source, "show-ref", "--verify", "--quiet", "refs/stash"]).returncode == 0:
        raise ValueError("Primary source contains stashed changes. Preserve them before refreshing or cleaning.")
    revisions = subprocess.check_output(["git", "-C", source, "for-each-ref",
                                         "--format=%(objectname)", "refs/heads", "refs/tags"], text=True).splitlines()
    revisions.append(subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip())
    for revision in set(revisions):
        if subprocess.run(["git", "-C", project, "cat-file", "-e", f"{revision}^{{commit}}"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            raise ValueError("Primary source has local-only Git history. Preserve it before refreshing or cleaning.")
        refs = subprocess.check_output(["git", "-C", project, "for-each-ref", "--contains", revision,
                                        "--format=%(refname)", "refs/heads", "refs/remotes", "refs/tags"], text=True)
        if not refs.strip():
            raise ValueError("Primary source has local-only Git history. Preserve it before refreshing or cleaning.")


def verify_primary(workspace, *, check_config=True):
    source = workspace / "source"
    if not source.exists():
        return
    verify_source_history(source)
    openwrt = source / "openwrt"
    status = subprocess.check_output(["git", "-C", source, "status", "--porcelain", "--untracked-files=all"])
    if status or not (workspace / "prepared").is_file():
        raise ValueError("Primary source has changes or incomplete preparation. Preserve and inspect it manually.")
    snapshot = subprocess.check_output(["bash", Path(__file__).with_name("prepare-feeds.sh"),
                                        "--snapshot", openwrt], text=True).strip()
    if snapshot != (workspace / "prepared").read_text().strip():
        raise ValueError("Primary source or feed trees contain edits. Preserve them before cleanup.")
    config = workspace / "config.sha256"
    if check_config and (not config.is_file() or not (openwrt / ".config").is_file() or (
        digest(openwrt / ".config") != config.read_text().split()[0]
    )):
        raise ValueError("Primary configuration has changes or is incomplete. Preserve and inspect it manually.")
    files = openwrt / "files"
    if {path.relative_to(files).as_posix() for path in files.rglob("*")} != {"etc", "etc/jidu6111-build"}:
        raise ValueError("Primary workspace contains unexpected local rootfs files.")
    key = openwrt / "private-key.pem"
    if key.exists() and not key.is_symlink():
        raise ValueError("Primary workspace contains a private key. Move it out before cleanup.")


def atomic_text(path, value, *, temporary_dir=None, mode=None):
    with tempfile.NamedTemporaryFile(mode="w", dir=temporary_dir or path.parent, prefix=f".{path.name}.", delete=False) as output:
        temporary = Path(output.name)
        try:
            if mode is not None:
                os.fchmod(output.fileno(), mode)
            output.write(value)
            output.flush()
            os.fsync(output.fileno())
            output.close()
            temporary.replace(path)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            temporary.unlink(missing_ok=True)


def config_options(config):
    options = {}
    for line in config.splitlines():
        if match := re.fullmatch(r"(CONFIG_[^=]+)=(.*)", line):
            options[match[1]] = match[2]
        elif match := re.fullmatch(r"# (CONFIG_\S+) is not set", line):
            options[match[1]] = "n"
    return options


def config_transition(before, after, packages, kernel_packages=()):
    old, new = config_options(before), config_options(after)
    changes = {key for key in old.keys() | new.keys() if old.get(key, "n") != new.get(key, "n")}
    selections = {"CONFIG_PACKAGE_" + name for name in packages}
    if (not changes <= selections or any(
            old.get(key, "n") not in {"y", "m", "n"} or new.get(key, "n") not in {"y", "m", "n"}
            for key in changes)):
        raise ValueError("Resolved non-package configuration changed; use a fresh build workspace")
    kernel_selections = {"CONFIG_PACKAGE_" + name for name in kernel_packages}
    if all(old.get(key, "n") == "n" and new.get(key, "n") in {"y", "m"} and key not in kernel_selections
           and not key.startswith("CONFIG_PACKAGE_kmod-") and key != "CONFIG_PACKAGE_kernel"
           for key in changes):
        return "incremental"
    return "clean"



def package_config_metadata(text):
    packages, kernel_packages = set(), set()
    package = None
    for line in text.splitlines():
        if line.startswith("Package: "):
            package = line.removeprefix("Package: ")
            packages.add(package)
        elif line.startswith("Source-Makefile: "):
            package = None
        elif package and line.startswith("Kernel-Config: "):
            kernel_packages.add(package)
    return packages, kernel_packages

def verify_completed_sdk(workspace):
    # The previous successful build must still have its exact SDK before
    # target outputs can be discarded or updated to another build.
    completed = workspace / "completed-build"
    if completed.is_file():
        from package_build import check_sdk
        build_id = completed.read_text().strip()
        if not re.fullmatch(r"[0-9a-f]{32}", build_id):
            raise ValueError("Invalid previous completed build identity")
        sdk = workspace.parent / "sdk" / build_id
        from firmware_artifacts import safe_file
        record = json.loads(safe_file(sdk, "identity.json").read_text())
        if record["build"]["build_id"] != build_id:
            raise ValueError("Previous build SDK identity differs")
        check_sdk(sdk, record["build"])


def refresh_overlay(workspace, commit, identity):
    if (workspace / "config-refresh.json").exists():
        raise ValueError("Resume the pending configuration refresh before changing source pins")
    verify_primary(workspace)
    verify_completed_sdk(workspace)
    source = workspace / "source"
    openwrt = source / "openwrt"
    current = subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip()
    if subprocess.run(["git", "-C", source, "diff", "--quiet", current, commit, "--",
                       "sources/feeds.conf", "sources/feeds"], check=False).returncode:
        raise ValueError("Source refresh requires unchanged feed inputs")
    # The helper prepares the exact new source before modifying the live tree.
    # Keep the transaction marker until source, config and feed seals agree.
    marker = workspace / "source-refresh"
    source_record = openwrt / ".git/jidu6111-source-commit"
    previous_seal = source_record.read_text().strip()
    atomic_text(marker, current + "\n" + commit + "\n")
    try:
        subprocess.run(["bash", source / "scripts/bootstrap-source.sh", "--refresh", commit], check=True)
    except subprocess.CalledProcessError:
        # A failure after the inner marker was removed can still mean that
        # the new source was installed. Verify the old full source snapshot
        # before clearing the outer transaction marker.
        if not (openwrt / ".git/jidu6111-refreshing").exists():
            try:
                snapshot = subprocess.check_output(["bash", Path(__file__).with_name("prepare-feeds.sh"),
                                                    "--snapshot", openwrt], text=True).strip()
                sealed_commit = source_record.read_text().strip()
                if snapshot == (workspace / "prepared").read_text().strip() and sealed_commit == previous_seal:
                    marker.unlink()
            except (OSError, subprocess.SubprocessError):
                pass
        raise
    subprocess.run(["git", "-C", source, "switch", "--quiet", "--detach", "--no-overwrite-ignore", commit], check=True)
    # Re-resolve the configuration because new upstream defaults/dependencies
    # can change it, even when the seed is identical. Never silently accept
    # incompatible compiler settings.
    with tempfile.TemporaryDirectory(prefix=".source-config-", dir=workspace) as temp:
        resolved = Path(temp) / "resolved"
        subprocess.run(["bash", source / "scripts/configure.sh", "--resolve",
                        source / "config/jidu6111.diffconfig", resolved], check=True)
        packages, kernel = package_config_metadata((openwrt / "tmp/.packageinfo").read_text())
        try:
            config_transition((openwrt / ".config").read_text(), resolved.read_text(), packages, kernel)
        except ValueError:
            # The earlier source transition already removed incompatible
            # objects where required. Avoid repeating native cleanup if no
            # compiled state survives (prepare-tmpinfo makes info.mk).
            compiled = any(openwrt.glob("build_dir/*")) or any(openwrt.glob("staging_dir/toolchain-*/bin/*-gcc"))
            if compiled:
                subprocess.run(["make", "-C", openwrt, "dirclean"], check=True)
        subprocess.run(["bash", source / "scripts/configure.sh"], check=True)
    snapshot = subprocess.check_output(["bash", Path(__file__).with_name("prepare-feeds.sh"),
                                        "--snapshot", openwrt], text=True).strip()
    atomic_text(workspace / "config.sha256", digest(openwrt / ".config") + "\n")
    atomic_text(workspace / "prepared", snapshot + "\n")
    atomic_text(workspace / "inputs", identity + "\n")
    marker.unlink()


def refresh_configuration(workspace, commit, identity):
    """Advance a sealed workspace only when source and build tooling are unchanged.

    The launcher holds the workspace and download locks and checks the base input
    fingerprint. Persist one small transaction before touching generated state so
    an interrupted native clean or seal update can be retried.
    """
    source = workspace / "source"
    openwrt = source / "openwrt"
    config = openwrt / ".config"
    pending = workspace / "config-refresh.json"
    current = subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip()
    current_identity = (workspace / "inputs").read_text().strip()
    if not (workspace / "prepared").is_file() or not config.is_file():
        raise ValueError("Configuration refresh needs a fully prepared workspace")
    if pending.exists():
        transaction = json.loads(pending.read_text())
        if transaction["commit"] != commit or transaction["identity"] != identity:
            raise ValueError("Resume the pending configuration refresh with its original commit")
        verify_primary(workspace, check_config=False)
        if (current not in {transaction["previous_commit"], commit}
                or current_identity not in {transaction["previous_identity"], identity}
                or digest(config) not in {transaction["previous_config"], transaction["config_digest"]}
                or transaction["mode"] not in {"incremental", "clean"}):
            raise ValueError("Configuration refresh state changed; preserve and inspect the workspace")
        if sha256(transaction["config"].encode()).hexdigest() != transaction["config_digest"]:
            raise ValueError("Saved resolved configuration changed")
    else:
        verify_primary(workspace)
        verify_completed_sdk(workspace)
        with tempfile.TemporaryDirectory(prefix=".config-preview-", dir=workspace) as temporary:
            seed = Path(temporary) / "seed"
            resolved = Path(temporary) / "resolved"
            seed.write_bytes(subprocess.check_output(
                ["git", "-C", source, "show", f"{commit}:config/jidu6111.diffconfig"]))
            subprocess.run(["bash", source / "scripts/configure.sh", "--resolve", seed, resolved], check=True)
            if digest(config) != (workspace / "config.sha256").read_text().strip():
                raise ValueError("Configuration preview changed the active configuration")
            new_config = resolved.read_text()
            packages, kernel_packages = package_config_metadata((openwrt / "tmp/.packageinfo").read_text())
            mode = config_transition(config.read_text(), new_config, packages, kernel_packages)
            transaction = {
                "commit": commit, "identity": identity, "previous_commit": current,
                "previous_identity": current_identity, "previous_config": digest(config),
                "config": new_config, "config_digest": digest(resolved), "mode": mode,
            }
        atomic_text(pending, json.dumps(transaction))

    # The native target clean removes stale APKs, indexes and kernel/target
    # objects while keeping host tools and the cross-toolchain.
    if transaction["mode"] == "clean":
        subprocess.run(["make", "-C", openwrt, "clean"], check=True)
    else:
        print("Keeping native target state for additive userspace package selection.", flush=True)
    atomic_text(config, transaction["config"], temporary_dir=openwrt / "tmp")
    if current != commit:
        subprocess.run(["git", "-C", source, "switch", "--quiet", "--detach", "--no-overwrite-ignore", commit], check=True)
    atomic_text(workspace / "config.sha256", transaction["config_digest"] + "\n")
    atomic_text(workspace / "inputs", identity + "\n")
    pending.unlink()


def report(root, remote):
    anchor = next(path for path in (root, *root.parents) if path.is_dir())
    disk = shutil.disk_usage(anchor)
    print(f"Build filesystem free: {disk.free:,} bytes")
    if disk.free < 20 * 1024**3:
        print("Space advisory: less than 20 GiB free; review retained caches. "
              "No automatic cleanup or build refusal.")
    inodes = os.statvfs(anchor)
    print(f"Build filesystem free inodes: {inodes.f_favail:,}")
    openwrt = root / "current/source/openwrt"
    print("Sizes below are allocated disk usage; nested subdivisions overlap their totals.")
    sections = {
        "Primary source and workspace": [root / "current"],
        "Toolchain and host tools (within the primary workspace)": [
            *openwrt.glob("build_dir/toolchain-*"), *openwrt.glob("build_dir/host*"),
            *openwrt.glob("staging_dir/toolchain-*"), *openwrt.glob("staging_dir/host*"),
            openwrt / "staging_dir/jidu6111-external-toolchain",
        ],
        "Target intermediates (within the primary workspace)": list(openwrt.glob("build_dir/target-*")),
        "Shared downloads (total; includes the subdivisions below)": [download_cache_path()],
        "Shared Go compilation and module caches": [
            download_cache_path() / "go-build", download_cache_path() / "go-mod-cache",
        ],
        "Shared verified prebuilt layers and release assets": [
            download_cache_path() / ".jidu6111-prebuilt", download_cache_path() / "release-assets",
        ],
        "Persistent shared compiler cache": [
            Path(os.environ.get("JIDU6111_CCACHE_DIR") or
                 Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "jidu6111/ccache"),
        ],
        "Legacy workspace compiler and Go build cache": [openwrt / ".ccache", openwrt / "tmp/go-build"],
        "Reusable native supplemental SDKs": sorted((root / "package-sdk-cache").glob("*")),
        "Legacy AdGuard native SDK cache": [root / "adguard-sdk-cache"],
        "Exact-base SDK archives by build ID (release-aware pruning only)": sorted((root / "sdk").glob("*")),
        "Local release recovery copies (not ordinary caches)": sorted((root / "recovery").glob("*")),
        "Abandoned disposable workspaces": cleanup(root, apply=False),
        "Local experimental checkout": [Path("openwrt")],
    }
    for label, paths in sections.items():
        existing = [str(path) for path in paths if path.exists()]
        if existing:
            print(label, flush=True)
            subprocess.run(["du", "-sh", "--", *existing], check=True)
    for group in sections["Reusable native supplemental SDKs"]:
        if group.is_symlink() or not group.is_dir():
            continue
        ready = group / "ready.json"
        state = "ready marker present" if ready.is_file() and not ready.is_symlink() else "no valid ready marker"
        print(f"Native SDK group {group.name}: {state} (not a pruning decision)")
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
    parser.add_argument("operation", choices=("report", "cleanup", "prune-package-cache", "refresh-config", "refresh-overlay", "prepare-download-cache"))
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--cache-group", default="")
    parser.add_argument("--remote", action="store_true")
    parser.add_argument("--primary", action="store_true")
    parser.add_argument("--workspace", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--commit", help=argparse.SUPPRESS)
    parser.add_argument("--identity", help=argparse.SUPPRESS)
    parser.add_argument("--lock-fd", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.operation == "prepare-download-cache":
            print(prepare_download_cache(build_root()))
        elif args.operation == "report":
            report(build_root().absolute(), args.remote)
        elif args.operation == "prune-package-cache":
            for identifier, path in prune_package_cache(build_root(), apply=args.apply, group=args.cache_group):
                print(("Removed" if args.apply else "Would remove") + f" [{identifier}] {path}")
                if not args.apply:
                    subprocess.run(["du", "-sh", "--", path], check=True)
        elif args.operation in {"refresh-config", "refresh-overlay"}:
            if args.workspace != build_root() / "current" or not re.fullmatch(r"[0-9a-f]{40}", args.commit or "") or not re.fullmatch(r"[0-9a-f]{64}", args.identity or ""):
                raise ValueError("Invalid internal configuration refresh request")
            if args.lock_fd is None or not os.path.samestat(os.fstat(args.lock_fd), args.workspace.stat()):
                raise ValueError("Configuration refresh requires the locked workspace descriptor")
            fcntl.flock(args.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            action = refresh_overlay if args.operation == "refresh-overlay" else refresh_configuration
            action(args.workspace, args.commit, args.identity)
        else:
            for path in cleanup(build_root(), apply=args.apply, primary=args.primary, automatic=args.auto):
                print(("Removed" if args.apply else "Would remove") + f" {path}")
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
