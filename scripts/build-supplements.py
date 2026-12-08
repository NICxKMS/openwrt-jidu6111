#!/usr/bin/env python3
"""Build the maintained optional package collection for one exact firmware."""
import argparse
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile

from release_storage import build_root

ROOT = Path(__file__).resolve().parents[1]
VANTAGE = ("luci-theme-vantage", "luci-app-vantage", "luci-app-vantage-aps",
           "luci-app-vantage-traffic", "luci-app-vantage-tailscale")


def run(script, *args, env=None):
    subprocess.run([sys.executable, "-B", ROOT / script, *args], cwd=ROOT, env=env, check=True)


def native_feed(result, overrides, selected):
    """Export only the selected daemon and compatible optional recipes."""
    feed = result / "feed"
    feed.mkdir()
    for name, recipe in sorted(dict(overrides, adguardhome=selected).items()):
        shutil.copytree(recipe, feed / name, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    # Both recipes normally live in the upstream feed hierarchy. Keep
    # their native helpers, but address them from the downstream feed root.
    for name, relative, native in (
        ("luci-app-adguardhome", "../../luci.mk", "luci/luci.mk"),
        ("adguardhome", "../../lang/golang/golang-package.mk", "packages/lang/golang/golang-package.mk"),
    ):
        makefile = feed / name / "Makefile"
        text = makefile.read_text()
        include = "include " + relative + "\n"
        if text.count(include) != 1:
            raise ValueError(f"Unreviewed native helper include layout: {name}")
        makefile.write_text(text.replace(include, "include $(TOPDIR)/feeds/" + native + "\n"))


def build(args):
    target = args.output.parent.resolve(strict=True) / args.output.name
    if target.exists() or target.is_symlink():
        raise ValueError("Select a new collection output directory")
    root = build_root().resolve()
    if target.is_relative_to(root):
        raise ValueError("Collection output must stay outside the managed build root")
    luci = args.luci_checkout.resolve(strict=True) if args.luci_checkout else root / "current/source/openwrt/feeds/luci"
    if not args.luci_checkout and not luci.is_dir() and os.environ.get("JIDU6111_OPENWRT_REFERENCE"):
        reference = Path(os.environ["JIDU6111_OPENWRT_REFERENCE"]) / "feeds/luci"
        if reference.is_dir():
            luci = reference.resolve()
    with tempfile.TemporaryDirectory(prefix=".jidu-supplements-", dir=target.parent) as directory:
        result = Path(directory) / "collection"
        result.mkdir(mode=0o700)
        recipes = result / "recipes"
        recipes.mkdir()
        profile = getattr(args, "adguard_profile", "experimental")
        selected = recipes / ("adguard-" + profile)
        luci_recipe = recipes / "luci-app-adguardhome"
        vantage = recipes / "vantage"
        run("scripts/materialize-adguardhome.py", profile, selected)
        # Cold build/CI: fetch only the pinned revision needed by the
        # materializer. A retained checkout is useful only if it has that pin.
        from importlib.util import spec_from_file_location, module_from_spec
        spec = spec_from_file_location("luci_recipe_materializer", ROOT / "scripts/materialize-luci-adguardhome.py")
        materializer = module_from_spec(spec)
        spec.loader.exec_module(materializer)
        if not args.luci_checkout and (not luci.is_dir() or subprocess.run(
                ["git", "-C", luci, "cat-file", "-e", materializer.PIN + "^{commit}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode):
            luci = Path(directory) / "luci"
            subprocess.run(["git", "init", "-q", luci], check=True)
            subprocess.run(["git", "-C", luci, "fetch", "--no-tags", "--depth=1",
                            "https://github.com/openwrt/luci.git", materializer.PIN], check=True)
        run("scripts/materialize-luci-adguardhome.py", luci, luci_recipe)
        run("sources/supplements/vantage/materialize.py", vantage,
            *(["--approved-only"] if getattr(args, "approved_vantage_only", False) else []))
        feeds = result / "feeds"
        overrides = {name: vantage / name for name in VANTAGE}
        overrides.update({"luci-app-status-leds": ROOT / "sources/supplements/status-leds",
                          "cake-autorate": ROOT / "sources/supplements/cake-autorate",
                          "luci-app-adguardhome": luci_recipe})
        if getattr(args, "prepare_feed_only", False):
            native_feed(result, overrides, selected)
            subprocess.run(["mv", "-nT", "--", result, target], check=True)
            if result.exists():
                raise ValueError("Feed output appeared during preparation")
            print(f"Native downstream feed snapshot: {target / 'feed'}")
            return
        command = ["build", "--exact-base", "--jobs", args.jobs, "--retry-jobs", "4",
                   "--key", args.key.resolve(strict=True), "--collection-output", feeds,
                   "--recipe", selected, "--output", feeds / ("adguardhome-" + profile)]
        if args.local_base:
            command += ["--local-base", args.local_base.resolve(strict=True)]
        else:
            command += ["--channel", args.channel]
            if args.tag:
                command += ["--tag", args.tag]
        if args.qualification_public_key:
            command += ["--qualification-public-key", args.qualification_public_key.resolve(strict=True)]
        if not args.source_go:
            command += ["--prebuilt-go"]
        if not args.no_ccache:
            command += ["--ccache"]
        for name, path in sorted(overrides.items()):
            command += ["--dependency-recipe", f"{name}={path}"]
        for name in sorted((*overrides, "tailscale", "luci-app-tailscale-community")):
            command += ["--also-package", name, feeds / name]
        env = os.environ.copy()
        if args.source_go:
            env.pop("JIDU6111_PREBUILT_GO", None)
        run("scripts/package_build.py", *command, "adguardhome", env=env)
        # Retain the resolved upstream revision and materialized recipes for
        # inspection/reproduction. No signing key is copied into the result.
        subprocess.run(["mv", "-nT", "--", result, target], check=True)
        if result.exists():
            raise ValueError("Collection output appeared during build")
    print(f"Verified optional package collection: {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    base = parser.add_mutually_exclusive_group(required=True)
    base.add_argument("--local-base", type=Path)
    base.add_argument("--channel", choices=("stable", "development"))
    base.add_argument("--prepare-feed-only", action="store_true", help="Materialize a native src-link feed without building firmware or APKs")
    parser.add_argument("--tag")
    parser.add_argument("--key", type=Path)
    parser.add_argument("--qualification-public-key", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--luci-checkout", type=Path)
    parser.add_argument("--approved-vantage-only", action="store_true",
                        help="Verify the approved Vantage source without rolling API discovery")
    parser.add_argument("--adguard-profile", choices=("experimental", "optimized"), default="experimental",
                        help="Select one engine for preparation or compilation (default: experimental)")
    parser.add_argument("--jobs", default="8")
    parser.add_argument("--source-go", action="store_true")
    parser.add_argument("--no-ccache", action="store_true")
    args = parser.parse_args()
    if args.tag and not args.channel:
        parser.error("--tag is only valid with --channel")
    if args.prepare_feed_only:
        if args.key or args.qualification_public_key:
            parser.error("Native feed preparation does not need signing keys")
    elif not args.key:
        parser.error("--key is required for APK compilation")
    os.umask(0o022)
    try:
        build(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
