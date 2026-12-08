#!/usr/bin/env python3
"""Cache pinned shallow feed Git objects, never repository configuration or worktrees."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def git(tree, *args, **kwargs):
    return subprocess.check_output(["git", "-C", str(tree), *args], **kwargs)


def pins(path):
    result = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"src-git\s+([A-Za-z0-9_]+)\s+(https://[^\s^]+)\^([a-f0-9]{40})", line.strip())
        if not match or match[1] in result:
            raise ValueError("Unexpected feed pin format")
        result[match[1]] = match[2], match[3]
    return result


def has_submodules(tree, pin):
    return any(line.startswith(b"160000 ") for line in git(tree, "ls-tree", "-r", "-z", pin).split(b"\0"))


def save(tree, cache, name, pin):
    source = tree / "feeds" / name
    if (git(source, "rev-parse", "HEAD").decode().strip() != pin
            or git(source, "rev-parse", "--is-shallow-repository").strip() != b"true"
            or (source / ".git/shallow").read_text().splitlines() != [pin]
            or has_submodules(source, pin)):
        print(f"{name}: not a supported exact shallow snapshot; use native fetch")
        return False
    target = cache / (name + ".pack")
    if target.is_symlink() or target.exists():
        raise ValueError(f"Unexpected existing pack: {name}")
    with tempfile.TemporaryDirectory(prefix=".feed-pack-", dir=cache) as temp:
        candidate = Path(temp) / "objects.pack"
        with candidate.open("wb") as stream:
            subprocess.run(["git", "-C", str(source), "pack-objects", "--stdout", "--revs"],
                           input=(pin + "\n").encode(), stdout=stream, check=True)
        candidate.rename(target)
    print(f"{name}: saved {target.stat().st_size} object bytes")
    return True


def restore(tree, cache, name, url, pin):
    pack = cache / (name + ".pack")
    if pack.is_symlink():
        raise ValueError(f"Unexpected pack symlink: {name}")
    if not pack.exists():
        return False
    if not pack.is_file():
        raise ValueError(f"Unexpected cached object pack: {name}")
    feeds = tree / "feeds"
    feeds.mkdir(exist_ok=True)
    target = feeds / name
    if feeds.is_symlink() or target.exists() or target.is_symlink():
        raise ValueError(f"Expected fresh feed checkout: {name}")
    with tempfile.TemporaryDirectory(prefix=".ci-feed-", dir=feeds) as temp:
        checkout = Path(temp) / "checkout"
        checkout.mkdir()
        git(checkout, "init", "-q")
        (checkout / ".git/shallow").write_text(pin + "\n")
        with pack.open("rb") as stream:
            git(checkout, "index-pack", "--stdin", "--strict", stdin=stream)
        git(checkout, "fsck", "--full", "--no-reflogs", "--no-dangling", pin)
        if has_submodules(checkout, pin):
            print(f"{name}: submodules require native fetch")
            return False
        git(checkout, "remote", "add", "origin", url)
        git(checkout, "-c", "core.autocrlf=false", "switch", "--quiet", "--detach", pin)
        if git(checkout, "rev-parse", "HEAD").decode().strip() != pin:
            raise ValueError(f"Restored feed pin differs: {name}")
        checkout.rename(target)
    print(f"{name}: restored exact {pin}")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["restore", "save"])
    parser.add_argument("tree", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("pins", type=Path)
    args = parser.parse_args()
    try:
        if args.cache.is_symlink() or not args.cache.is_dir():
            raise ValueError("Expected private feed object cache")
        for name, (url, pin) in pins(args.pins).items():
            if args.mode == "save":
                save(args.tree, args.cache, name, pin)
            else:
                restore(args.tree, args.cache, name, url, pin)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Feed object cache verification failed: {error}\n")


if __name__ == "__main__":
    main()
