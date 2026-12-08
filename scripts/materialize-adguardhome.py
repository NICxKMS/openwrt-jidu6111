#!/usr/bin/env python3
"""Create a separate recipe snapshot for an AdGuard Home engine profile."""
import argparse
from pathlib import Path
import shutil
import stat
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / "sources/supplements/adguardhome"
PROFILES = ("optimized", "experimental")


def materialize(profile, output):
    if profile not in PROFILES:
        raise ValueError(f"Unknown profile: {profile}")
    output = Path(output).absolute()
    parent = output.parent.resolve(strict=True)
    output = parent / output.name
    if output.exists() or output.is_symlink() or output.is_relative_to(SOURCE):
        raise ValueError("Use a new recipe destination outside the source recipe")
    with tempfile.TemporaryDirectory(prefix=".agh-profile-", dir=parent) as scratch:
        staged = Path(scratch) / "recipe"
        shutil.copytree(SOURCE, staged, ignore=shutil.ignore_patterns("__pycache__", ".git"), symlinks=True)
        if any(p.is_symlink() for p in staged.rglob("*")):
            raise ValueError("Recipe must not contain symlinks")
        # The top-level guide is not a native build input. Keep it in the
        # repository, not in a snapshot whose file hashes drive Make stamps.
        (staged / "README.md").unlink(missing_ok=True)
        (staged / "engine-profile").write_text(profile + "\n")
        # This maintained Git recipe has canonical Git modes. The native
        # install rules choose target config/bin permissions explicitly.
        # Do not let a private checkout's umask fragment SDK identities.
        for path in (staged, *staged.rglob("*")):
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                path.chmod(0o755)
            elif stat.S_ISREG(mode):
                path.chmod(0o755 if mode & stat.S_IXUSR else 0o644)
            else:
                raise ValueError("Recipe must contain only regular files and directories")
        if output.exists() or output.is_symlink():
            raise ValueError("Recipe destination already exists")
        staged.rename(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(materialize(args.profile, args.output))
