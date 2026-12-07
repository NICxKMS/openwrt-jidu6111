#!/usr/bin/env python3
"""Materialize the maintained LuCI settings recipe from its immutable source."""
import argparse
import io
import os
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import tempfile

PIN = "8d1aecd0216a02ad52c830e9a03c21da734bf630"
SUBDIR = "applications/luci-app-adguardhome"
PATCH = Path(__file__).resolve().parents[1] / "sources/supplements/luci-adguardhome/luci.patch"


def materialize(checkout, output):
    checkout = Path(checkout).resolve(strict=True)
    output = Path(output).absolute()
    parent = output.parent.resolve(strict=True)
    output = parent / output.name
    if output.exists() or output.is_symlink():
        raise ValueError("Use a new recipe destination")
    archive = subprocess.check_output(
        ["git", "-c", "tar.umask=0022", "-C", str(checkout),
         "archive", "--format=tar", PIN, SUBDIR])
    with tempfile.TemporaryDirectory(prefix=".agh-luci-", dir=parent) as scratch:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            # git archive contains only regular recipe files and directories.
            # Validate that contract explicitly, including on Python 3.10
            # releases which do not provide tarfile extraction filters.
            members = tar.getmembers()
            for member in members:
                path = PurePosixPath(member.name)
                if (path.is_absolute() or ".." in path.parts
                        or not (member.isfile() or member.isdir())
                        or not (path.is_relative_to(SUBDIR) or
                                (member.isdir() and PurePosixPath(SUBDIR).is_relative_to(path)))):
                    raise ValueError("Unexpected file in pinned LuCI recipe archive")
            tar.extractall(scratch, members=members)
        recipe = Path(scratch) / SUBDIR
        if any(p.is_symlink() for p in recipe.rglob("*")):
            raise ValueError("Recipe must not contain symlinks")
        env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(recipe.parent))
        # git apply rewrites patched files using the process umask. Keep
        # browser assets readable even when the caller protects signing data
        # with umask 077; the enclosing temporary directory remains private.
        subprocess.run(["git", "apply", "--no-index", "--check", str(PATCH)],
                       cwd=recipe, env=env, umask=0o022, check=True)
        subprocess.run(["git", "apply", "--no-index", str(PATCH)],
                       cwd=recipe, env=env, umask=0o022, check=True)
        if output.exists() or output.is_symlink():
            raise ValueError("Recipe destination already exists")
        recipe.rename(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(materialize(args.checkout, args.output))
