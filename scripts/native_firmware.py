"""Prepare a frozen optional feed for the normal native firmware build."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from package_build import (digest, package_recipe, prebuilt_go_recipe,
                           prepare_prebuilt_go, recipe_tree_digest)
from firmware_artifacts import output_json
from release_storage import atomic_text, config_options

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


def base_source_seal(tree):
    return subprocess.check_output(["bash", Path(__file__).with_name("prepare-feeds.sh"),
                                    "--snapshot-native-base", tree], text=True).strip()


def feed_links(tree):
    root = tree / "package/feeds"
    links = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            links[path.relative_to(root).as_posix()] = os.readlink(path)
        elif not path.is_dir():
            raise ValueError("Unexpected local recipe in generated feed links")
    return links


def check_preparation_links(tree, original, *, resuming=False):
    # Existing upstream links must be unchanged, except the two overlapping
    # recipes and known conflict removals. Only exact new downstream links
    # are allowed; arbitrary edits or local recipe additions fail closed.
    current = feed_links(tree)
    optional_removals = {"adguardhome", "luci-app-adguardhome",
                         "fwknop", "luci-app-fwknopd", "qt5base", "qt6base"}
    for path, target in original.items():
        if current.get(path) != target and not (path not in current and Path(path).name in optional_removals):
            raise ValueError("Upstream generated feed links changed during native preparation")
    for path, target in current.items():
        if path in original:
            continue
        name = Path(path).name
        destination = (tree/"package/feeds"/path).resolve()
        # install -a temporarily re-adds these two excluded recipes before
        # --exclude-conflicts runs. Admit their exact pinned paths on retry only.
        conflicts = {"packages/fwknop": "packages/net/fwknop",
                     "luci/luci-app-fwknopd": "luci/applications/luci-app-fwknopd"}
        if resuming and path in conflicts and destination == (tree/"feeds"/conflicts[path]).resolve():
            continue
        if (path != "jidu/" + name or name not in LOCAL
                or destination != (tree/"feeds/jidu"/name).resolve()):
            raise ValueError("Unexpected new feed link during native preparation")


def prepare(tree, snapshot, frozen, cache, *, warm=False, expected=None):
    identity = snapshot_identity(snapshot)
    if expected is not None and identity != expected:
        raise ValueError("Native snapshot changed after input identity was calculated")
    feed = tree / "feeds/jidu"
    line = f"src-cpy jidu {frozen / 'feed'}\n"
    configuration = tree / "feeds.conf"
    journal = frozen / "preparation.json"
    if not warm and not journal.is_file():
        if frozen.exists() or frozen.is_symlink() or feed.exists() or feed.is_symlink():
            raise ValueError("Incomplete native feed preparation; inspect retained workspace")
    # Acquire Go before any persistent preparation changes.
    go = prepare_prebuilt_go(cache)
    if not warm:
        if not journal.is_file():
            if configuration.is_symlink() or configuration.read_text().startswith(line):
                raise ValueError("Unexpected upstream feed configuration")
            record = {"snapshot": identity, "go": go, "base": base_source_seal(tree),
                      "configuration": configuration.read_text(), "links": feed_links(tree)}
            # Stage the complete frozen input and its journal before exposing
            # either; no partial copy can be mistaken for prepared state.
            with tempfile.TemporaryDirectory(prefix=".native-prepare-", dir=frozen.parent) as tmp:
                candidate = Path(tmp)/"input"
                candidate.mkdir(mode=0o700)
                shutil.copytree(snapshot/"feed", candidate/"feed")
                (candidate/PROVENANCE).parent.mkdir(parents=True)
                shutil.copyfile(snapshot/PROVENANCE, candidate/PROVENANCE)
                if snapshot_identity(candidate) != identity:
                    raise ValueError("Native snapshot changed during freezing")
                atomic_text(candidate/"preparation.json", json.dumps(record, sort_keys=True)+"\n")
                candidate.rename(frozen)
        if frozen.is_symlink() or journal.is_symlink():
            raise ValueError("Invalid native preparation journal")
        record = json.loads(journal.read_text())
        if (record["snapshot"] != identity or record["go"] != go
                or record["base"] != base_source_seal(tree)
                or configuration.is_symlink()
                or configuration.read_text() not in (record["configuration"], line + record["configuration"])):
            raise ValueError("Native preparation inputs or upstream sources changed")
        check_preparation_links(tree, record["links"], resuming=True)
        if feed.exists() or feed.is_symlink():
            if feed.is_symlink() or not feed.is_dir() or recipe_tree_digest(feed) != identity["feed_sha256"]:
                raise ValueError("Native feed contains unrelated source edits")
    if snapshot_identity(frozen) != identity:
        raise ValueError("Frozen native feed differs from requested snapshot")
    prebuilt_go_recipe(tree, go, warm=warm, temporary_dir=frozen)
    os.environ["JIDU6111_PREBUILT_GO_ROOT"] = go["root"]
    if not warm:
        atomic_text(configuration, line + record["configuration"], mode=configuration.stat().st_mode & 0o777, temporary_dir=frozen)
        # Publish a complete copy by rename, then ask native feeds to index
        # it. An interrupted cp can no longer leave a partial live tree.
        if not feed.exists():
            with tempfile.TemporaryDirectory(prefix=".native-feed-copy-", dir=frozen) as tmp:
                candidate = Path(tmp)/"feed"
                shutil.copytree(frozen/"feed", candidate)
                if recipe_tree_digest(candidate) != identity["feed_sha256"]:
                    raise ValueError("Native feed changed during copy")
                candidate.rename(feed)
        if recipe_tree_digest(feed) != identity["feed_sha256"]:
            raise ValueError("Partial native feed differs from frozen source")
        native_command(tree, "./scripts/feeds", "update", "-i", "jidu")
        native_command(tree, "./scripts/feeds", "uninstall",
                       "adguardhome", "luci-app-adguardhome")
        native_command(tree, "./scripts/feeds", "install", "-a", "-p", "jidu")
        native_command(tree, "./scripts/feeds", "install", "-a")
        native_command(tree, "bash", Path(__file__).with_name("prepare-feeds.sh"),
                       "--exclude-conflicts", tree)
        check_preparation_links(tree, record["links"])
        if record["base"] != base_source_seal(tree):
            raise ValueError("Upstream sources changed during native preparation")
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
