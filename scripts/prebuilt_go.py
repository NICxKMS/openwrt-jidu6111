"""Optional verified Go host resource using the existing prebuilt cache helpers."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

from prebuilt import digest, owned_blob, verified


def acquire_go(cache, pin):
    """Acquire the verified official host distribution under the download lock."""
    if not hasattr(tarfile, "data_filter"):
        raise ValueError("Prebuilt Go requires Python tarfile.data_filter support (3.10.12+, 3.11.4+, or 3.12+)")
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
                        archived = hashlib.sha256()
                        for block in iter(lambda: stream.read(1024 * 1024), b""):
                            archived.update(block)
                        if digest(target) != archived.hexdigest():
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
