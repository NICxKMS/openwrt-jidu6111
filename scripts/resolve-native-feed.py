#!/usr/bin/env python3
"""Resolve latest maintained inputs once, retain immutable native feed snapshots."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from native_firmware import snapshot_identity

ROOT = Path(__file__).resolve().parents[1]


def resolve(directory, profile="experimental"):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink() or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077:
        raise ValueError("Native feed cache must be private and account-owned")
    with tempfile.TemporaryDirectory(prefix=".resolve-", dir=directory) as temp:
        candidate = Path(temp) / "snapshot"
        subprocess.run([sys.executable, "-B", ROOT / "scripts/build-supplements.py",
                        "--prepare-feed-only", "--adguard-profile", profile,
                        "--output", candidate], cwd=ROOT, stdout=sys.stderr, check=True)
        identity = snapshot_identity(candidate)
        name = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        target = directory / name
        # Serialize publication, not network resolution. GNU mv -n has
        # different collision exit codes across supported Linux hosts.
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if not target.exists() and not target.is_symlink():
                candidate.rename(target)
            if target.is_symlink() or snapshot_identity(target) != identity:
                raise ValueError("Stored native feed snapshot identity differs")
        finally:
            os.close(fd)
        return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state") / "jidu6111"
    parser.add_argument("--directory", type=Path, default=state/"native-feeds")
    parser.add_argument("--adguard-profile", choices=("experimental","optimized"), default="experimental")
    args = parser.parse_args()
    try:
        print(resolve(args.directory, args.adguard_profile))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
