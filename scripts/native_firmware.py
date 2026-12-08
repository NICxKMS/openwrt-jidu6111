"""Prepare a frozen optional feed for the normal native firmware build."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from package_build import (digest, package_recipe, prebuilt_go_recipe,
                           prepare_prebuilt_go, recipe_tree_digest)
from firmware_artifacts import output_json
from release_storage import config_options

LOCAL = frozenset({
    "adguardhome", "luci-app-adguardhome", "cake-autorate", "luci-app-status-leds",
    "luci-theme-vantage", "luci-app-vantage", "luci-app-vantage-aps",
    "luci-app-vantage-traffic", "luci-app-vantage-tailscale",
})
OPTIONAL = LOCAL | {"tailscale", "luci-app-tailscale-community"}
PROVENANCE = "recipes/vantage/vantage-source.json"


def snapshot_identity(snapshot):
    feed = snapshot / "feed"
    provenance = snapshot / PROVENANCE
    if (snapshot.is_symlink() or feed.is_symlink() or not feed.is_dir()
            or {p.name for p in feed.iterdir()} != LOCAL
            or provenance.is_symlink() or not provenance.is_file()):
        raise ValueError("Select a complete maintained native feed snapshot")
    if any(path.is_symlink() or ".git" in path.relative_to(feed).parts
           or not (path.is_file() or path.is_dir()) for path in feed.rglob("*")):
        raise ValueError("Native feed requires plain materialized recipe files")
    if any(path.is_symlink() for path in (snapshot / "recipes", snapshot / "recipes/vantage")):
        raise ValueError("Native feed provenance cannot be linked")
    for name in LOCAL:
        if not (feed / name / "Makefile").is_file():
            raise ValueError(f"Missing native recipe: {name}")
    profile = (feed / "adguardhome/engine-profile").read_text().strip()
    if profile not in {"experimental", "optimized"}:
        raise ValueError("Unknown canonical AdGuard engine")
    data = json.loads(provenance.read_text())
    if not re.fullmatch(r"[a-f0-9]{40}", data["commit"]):
        raise ValueError("Missing exact Vantage revision")
    return {"feed_sha256": recipe_tree_digest(feed), "vantage_sha256": digest(provenance)}


def native_command(tree, *args):
    result = subprocess.run(args, cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors="replace")
    print(result.stdout, end="", file=sys.stderr, flush=True)
    result.check_returncode()
    if "ERROR: please fix" in result.stdout:
        raise ValueError("Native feed metadata scan failed")


def prepare(tree, snapshot, frozen, cache, *, warm=False, expected=None):
    identity = snapshot_identity(snapshot)
    if expected is not None and identity != expected:
        raise ValueError("Native snapshot changed after input identity was calculated")
    if not warm:
        if frozen.exists() or frozen.is_symlink() or (tree / "feeds/jidu").exists():
            raise ValueError("Incomplete native feed preparation; inspect retained workspace")
    # Download and verify the host compiler before creating frozen state
    # or modifying the native recipe. Transient acquisition errors are retryable.
    go = prepare_prebuilt_go(cache)
    if not warm:
        frozen.mkdir(mode=0o700)
        shutil.copytree(snapshot / "feed", frozen / "feed")
        (frozen / PROVENANCE).parent.mkdir(parents=True)
        shutil.copyfile(snapshot / PROVENANCE, frozen / PROVENANCE)
    if snapshot_identity(frozen) != identity:
        raise ValueError("Frozen native feed differs from requested snapshot")
    prebuilt_go_recipe(tree, go, warm=warm)
    os.environ["JIDU6111_PREBUILT_GO_ROOT"] = go["root"]
    feed = tree / "feeds/jidu"
    line = f"src-cpy jidu {frozen / 'feed'}\n"
    configuration = tree / "feeds.conf"
    if not warm:
        configuration.write_text(line + configuration.read_text())
        native_command(tree, "./scripts/feeds", "update", "jidu")
        # The normal launcher has already installed the pinned upstream
        # feeds. Native install does not replace an already installed
        # feed recipe, even with a preferred feed. Remove only the two
        # reviewed overlapping links before selecting the downstream feed.
        native_command(tree, "./scripts/feeds", "uninstall",
                       "adguardhome", "luci-app-adguardhome")
        native_command(tree, "./scripts/feeds", "install", "-a", "-p", "jidu")
        native_command(tree, "./scripts/feeds", "install", "-a")
        native_command(tree, "bash", Path(__file__).with_name("prepare-feeds.sh"),
                       "--exclude-conflicts", tree)
    if (not feed.is_dir() or feed.is_symlink() or not configuration.read_text().startswith(line)
            or recipe_tree_digest(feed) != identity["feed_sha256"]):
        raise ValueError("Native copied feed differs from frozen snapshot")
    receipt = {"snapshot": identity, "adguard_profile": (feed / "adguardhome/engine-profile").read_text().strip(), "vantage": json.loads((frozen / PROVENANCE).read_text()),
               "go": {key: value for key, value in go.items() if key != "root"}}
    record = frozen / "native-inputs.json"
    go_record = frozen / "go-root"
    if warm:
        if (json.loads(record.read_text()) != receipt
                or go_record.read_text().strip() != go["root"]):
            raise ValueError("Native prebuilt resource or feed identity changed")
    else:
        output_json(record, receipt)
        go_record.write_text(go["root"] + "\n")
    return go["root"]


def configure(tree, go):
    path = tree / ".config"
    before = config_options(path.read_text())
    values = {"CONFIG_PACKAGE_" + name: "m" for name in OPTIONAL}
    values.update({"CONFIG_GOLANG_BUILD_BOOTSTRAP": "n",
                   "CONFIG_GOLANG_EXTERNAL_BOOTSTRAP_ROOT": f'"{go}"'})
    text = path.read_text()
    for key, value in sorted(values.items()):
        text = re.sub(r"(?m)^(?:# " + re.escape(key) + r" is not set|" +
                      re.escape(key) + r"=.*)\n", "", text)
        text += (f"# {key} is not set" if value == "n" else f"{key}={value}") + "\n"
    path.write_text(text)
    native_command(tree, "make", "defconfig")
    after = config_options(path.read_text())
    allowed = {"CONFIG_GOLANG_BUILD_BOOTSTRAP", "CONFIG_GOLANG_EXTERNAL_BOOTSTRAP_ROOT",
               "CONFIG_FEED_jidu"}
    for key in before.keys() | after.keys():
        a, b = before.get(key, "n"), after.get(key, "n")
        if a != b and (key not in allowed and
                       (not key.startswith("CONFIG_PACKAGE_") or (a, b) != ("n", "m"))):
            raise ValueError(f"Optional feed unexpectedly changed base configuration: {key}")
    for name in sorted(OPTIONAL):
        if after.get("CONFIG_PACKAGE_" + name) != "m":
            raise ValueError(f"Native optional package is not a module: {name}")
        origin = package_recipe(tree, name)
        prefix = ("package/feeds/jidu/" if name in LOCAL else
                  "package/feeds/packages/" if name == "tailscale" else "package/feeds/luci/")
        if not origin.startswith(prefix):
            raise ValueError(f"Unexpected native package origin: {name}")
    if (after.get("CONFIG_GOLANG_BUILD_BOOTSTRAP", "n") != "n"
            or after.get("CONFIG_GOLANG_EXTERNAL_BOOTSTRAP_ROOT") != f'"{go}"'):
        raise ValueError("Native configuration rejected the prebuilt Go compiler")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest="operation", required=True)
    identify = operations.add_parser("identity")
    identify.add_argument("snapshot", type=Path)
    prep = operations.add_parser("prepare")
    for name in ("tree", "snapshot", "frozen", "cache"):
        prep.add_argument(name, type=Path)
    prep.add_argument("--warm", action="store_true")
    prep.add_argument("--expected", type=json.loads, required=True)
    conf = operations.add_parser("configure")
    conf.add_argument("tree", type=Path)
    conf.add_argument("go")
    args = parser.parse_args()
    try:
        if args.operation == "identity":
            print(json.dumps(snapshot_identity(args.snapshot), sort_keys=True))
        elif args.operation == "prepare":
            print(prepare(args.tree, args.snapshot, args.frozen, args.cache, warm=args.warm, expected=args.expected))
        else:
            configure(args.tree, args.go)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
