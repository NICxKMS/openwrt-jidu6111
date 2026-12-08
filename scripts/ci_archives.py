#!/usr/bin/env python3
"""Copy only source archives whose SHA-256 matches a current native recipe.

The cache is an optimization, never a source of authority. Unrecognized
source updates use the ordinary native download path, without cache reuse.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "sources/ci/patch-archives.json"
MAC80211_FIRMWARE = ROOT / "sources/ci/mac80211-firmware.json"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def eligible(tree, entries):
    result = {}
    for entry in entries:
        if len(entry) not in (4, 5):
            raise ValueError("Invalid archive manifest entry")
        name, digest, recipe, field = entry[:4]
        recipe_hash = entry[4] if len(entry) == 5 else None
        if (not re.fullmatch(r"[A-Za-z0-9_.~+-]+", name)
                or name in {".", ".."} or name in result
                or not re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError("Invalid archive manifest entry")
        path = tree / recipe
        if not path.is_file():
            print(f"Native source missing: {recipe}; not caching {name}")
            continue
        values = re.findall(r"(?m)^[ \t]*" + re.escape(field) + r"[ \t]*:?=[ \t]*([a-f0-9]{64})[ \t]*$",
                            path.read_text())
        # Conditional download definitions can have several hashes. Admit
        # the reviewed archive only when the entire native recipe matches
        # its pinned bytes, not merely because a hash occurs in the file.
        if recipe_hash is not None:
            if not re.fullmatch(r"[a-f0-9]{64}", recipe_hash):
                raise ValueError("Invalid conditional archive recipe identity")
            matches = sha256(path) == recipe_hash and values.count(digest) == 1
        else:
            matches = values == [digest]
        if not matches:
            print(f"Native hash changed: {recipe}; not caching {name}")
            continue
        result[name] = digest
    return result


def transfer(mode, tree, cache, downloads, entries):
    for directory in (cache, downloads):
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("Archive directories must be private real directories")
    if cache.resolve() == downloads.resolve():
        raise ValueError("Archive cache must be separate from native downloads")
    expected = eligible(tree, entries)
    source, target = (cache, downloads) if mode == "restore" else (downloads, cache)
    count = size = 0
    for name, digest in expected.items():
        original, destination = source / name, target / name
        if original.is_symlink():
            raise ValueError(f"Unexpected archive symlink: {name}")
        if not original.exists():
            continue
        if not original.is_file() or sha256(original) != digest:
            raise ValueError(f"Archive hash mismatch: {name}; bypass cache and retry")
        if destination.is_symlink() or destination.exists():
            if destination.is_symlink() or not destination.is_file() or sha256(destination) != digest:
                raise ValueError(f"Unexpected destination archive: {name}")
        else:
            shutil.copyfile(original, destination)
            if sha256(destination) != digest:
                raise ValueError(f"Archive changed during copy: {name}")
        count += 1
        size += destination.stat().st_size
    print(f"{mode}: {count} verified archive(s), {size} bytes")
    return count, size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["restore", "save"])
    parser.add_argument("group")
    parser.add_argument("tree", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("downloads", type=Path)
    args = parser.parse_args()
    try:
        entries = json.loads(MANIFEST.read_text())[args.group]
        if args.group == "mac80211":
            entries += json.loads(MAC80211_FIRMWARE.read_text())
        transfer(args.mode, args.tree, args.cache, args.downloads, entries)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
