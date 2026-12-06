#!/usr/bin/env python3
"""Materialize the maintained LuCI settings recipe from its immutable source."""
import argparse
import io
import os
from pathlib import Path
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
        ["git", "-C", str(checkout), "archive", "--format=tar", PIN, SUBDIR])
    with tempfile.TemporaryDirectory(prefix=".agh-luci-", dir=parent) as scratch:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(scratch, filter="data")
        recipe = Path(scratch) / SUBDIR
        if any(p.is_symlink() for p in recipe.rglob("*")):
            raise ValueError("Recipe must not contain symlinks")
        env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(recipe.parent))
        subprocess.run(["git", "apply", "--no-index", "--check", str(PATCH)], cwd=recipe, env=env, check=True)
        subprocess.run(["git", "apply", "--no-index", str(PATCH)], cwd=recipe, env=env, check=True)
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
