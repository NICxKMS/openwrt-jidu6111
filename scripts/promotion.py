import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from firmware_artifacts import RADIOS, TARGET, output_json
from release_workflow import (
    REPO, GitHub, HEX40, HEX64, MANIFEST, TAGS, asset_receipt, digest, eligible, get_managed, verify_local,
)

EVIDENCE = "hardware-evidence.json"
FUNCTIONS = {"boot", "reboot", "memory", "wifi", "network", "packages", "recovery"}


def git_file(commit: str, path: str) -> str:
    return subprocess.check_output(["git", "show", f"{commit}:{path}"], text=True)


def verify_candidate(directory: Path, manifest: dict, key_fingerprint: str) -> None:
    commit = manifest["source_commit"]
    feeds = {
        name: url.rsplit("^", 1)[-1]
        for method, name, url in (line.split() for line in git_file(commit, "sources/feeds.conf").splitlines()
                                  if line.strip() and not line.lstrip().startswith("#"))
        if method == "src-git"
    }
    if not {"packages", "luci", "routing"}.issubset(feeds) or not all(HEX40.fullmatch(pin) for pin in feeds.values()):
        raise ValueError("Firmware release requires immutable feed pins")
    openwrt = subprocess.check_output(
        ["git", "hash-object", "-t", "commit", "--stdin"],
        input=git_file(commit, "sources/openwrt.commit"), text=True).strip()
    build = manifest["build"]
    if (set(manifest) - {"schema", "source_commit", "build", "assets", "promotion"}
            or not HEX64.fullmatch(key_fingerprint) or build["key_sha256"] != key_fingerprint):
        raise ValueError("Unexpected release fields or untrusted firmware package signing key")
    if (build["buildinfo"] != "jidu6111-buildinfo.json" or build["feed"] != "jidu6111-feed.tar.gz"
            or not re.fullmatch(r"[a-f0-9]{32}", build["build_id"])):
        raise ValueError("Unexpected firmware build ID or feed filenames")
    files = {build["buildinfo"], build["feed"]}
    images = build["images"]
    if len(images) != len(RADIOS) or {image["radio"] for image in images} != set(RADIOS):
        raise ValueError("Both radio variants are required")
    for image in images:
        radio = image["radio"]
        if (image["file"] != f"jidu6111-{radio}-sysupgrade.bin" or image["type"] != "sysupgrade"
                or image["recovery_file"] != f"jidu6111-{radio}-initramfs.itb"):
            raise ValueError("Firmware filenames must identify the radio and image type")
        files.update((image["file"], image["recovery_file"]))
    if "promotion" in manifest:
        files.add(EVIDENCE)
    if files != manifest["assets"].keys():
        raise ValueError("Unexpected or missing release assets")
    info = json.loads((directory / build["buildinfo"]).read_text())
    config_hash = hashlib.sha256(info["resolved_config"].encode()).hexdigest()
    abi = build["kernel"].split("~")[1].rsplit("-r", 1)[0]
    source_paths = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", commit, "--", "config", "sources"], text=True
    ).splitlines()
    inputs = {path: hashlib.sha256(subprocess.check_output(["git", "show", f"{commit}:{path}"])).hexdigest()
              for path in source_paths}
    if (build["target"] != TARGET or build["config_sha256"] != config_hash or build["kernel_abi"] != abi
            or not HEX64.fullmatch(info["kernel_source_sha256"]) or info["kernel"]["vermagic"] != abi
            or info["kernel"]["version"] != build["kernel"].split("~")[0]
            or info["source_inputs_sha256"] != inputs or not info["resolved_kernel_config"]
            or not info["tool_versions"] or not info["build_host"]):
        raise ValueError("Invalid firmware configuration, kernel or source provenance")
    if info["source_commit"] != commit or info["openwrt_commit"] != openwrt or info["feed_revisions"] != feeds:
        raise ValueError("Build information does not match the pinned firmware source")


def timestamp(value: str) -> datetime:
    moment = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if moment.utcoffset() != timedelta(0):
        raise ValueError("Hardware evidence timestamps must use UTC")
    return moment


def verify_hardware(evidence: dict, manifest: dict) -> dict:
    build = manifest["build"]
    production = evidence["production"]
    radio = production["radio"]
    images = {image["radio"]: image["file"] for image in build["images"]}
    start, end = timestamp(production["started_at"]), timestamp(production["ended_at"])
    if (evidence["source_commit"] != manifest["source_commit"] or production.get("confirmed_installed") is not True
            or production["build_id"] != build["build_id"] or production["installed_kernel"] != build["kernel"]
            or radio not in images or production["installed_radio"] != radio
            or production["image_sha256"] != manifest["assets"][images[radio]]["sha256"]
            or production["level"] not in {"functionally-tested", "stability-tested"}
            or not start < end <= datetime.now(timezone.utc)
            or set(production["checks"]) != FUNCTIONS or set(production["checks"].values()) != {"pass"}
            or not all(production.get(key, "").strip() for key in ("configuration", "workload", "observations"))):
        raise ValueError("Incomplete production hardware evidence for this exact installed build and radio")
    return production


def development_manifest(github: GitHub, directory: Path, tag: str, commit: str) -> dict:
    if not TAGS["development"].fullmatch(tag):
        raise ValueError("Promotion requires a versioned Development tag")
    release = get_managed(github.releases(), "development", tag)
    if release is None or not eligible(release, "development") or github.tag_commit(tag) != commit:
        raise ValueError("Promotion requires a verified immutable Development at the exact source commit")
    asset_receipt(release)
    github.download(release, directory, MANIFEST)
    path = directory / MANIFEST
    digests = [asset["digest"] for asset in release["assets"] if asset["name"] == MANIFEST]
    if digests != [f"sha256:{digest(path)}"]:
        raise ValueError("Development manifest does not match its published checksum")
    manifest = json.loads(path.read_text())
    published = {asset["name"]: {"sha256": asset["digest"][7:], "size": asset["size"]}
                 for asset in release["assets"] if asset["name"] != MANIFEST}
    if manifest["assets"] != published:
        raise ValueError("Published Development assets differ from its verified manifest")
    return manifest


def verify_promotion(directory: Path, manifest: dict, candidate: dict) -> None:
    promotion = manifest["promotion"]
    if promotion["development_tag"].split("-dev.")[0] != promotion["stable_tag"]:
        raise ValueError("Stable must use the same base version as its Development candidate")
    production = verify_hardware(json.loads((directory / EVIDENCE).read_text()), manifest)
    if promotion["production_radio"] != production["radio"]:
        raise ValueError("Production radio differs from the hardware evidence")
    original = {key: value for key, value in manifest.items() if key != "promotion"}
    original["assets"] = {key: value for key, value in manifest["assets"].items() if key != EVIDENCE}
    images = []
    for image in manifest["build"]["images"]:
        status = production["level"] if image["radio"] == production["radio"] else "not-tested"
        if image["hardware_verification"] != status:
            raise ValueError("Published hardware status differs from the observed production radio")
        images.append({**image, "hardware_verification": "not-tested"})
    original["build"] = {**manifest["build"], "images": images}
    if original != candidate:
        raise ValueError("Stable firmware, signed feed and build provenance must match Development exactly")


def prepare(directory, manifest, tag, dev, evidence_path):
    if not TAGS["stable"].fullmatch(tag) or not TAGS["development"].fullmatch(dev) or dev.split("-dev.")[0] != tag:
        raise ValueError("Choose the Stable tag corresponding to the Development candidate")
    if "promotion" in manifest or EVIDENCE in manifest["assets"]:
        raise ValueError("Provide the original Development asset directory")
    evidence = evidence_path.read_bytes()
    production = verify_hardware(json.loads(evidence), manifest)
    promotion = {"development_tag": dev, "stable_tag": tag, "production_radio": production["radio"]}
    stable = {**manifest, "promotion": promotion, "assets": {**manifest["assets"], EVIDENCE: {
        "size": len(evidence), "sha256": hashlib.sha256(evidence).hexdigest(),
    }}}
    stable["build"] = {**manifest["build"], "images": [
        {**image, "hardware_verification": production["level"] if image["radio"] == production["radio"] else "not-tested"}
        for image in manifest["build"]["images"]
    ]}
    output = directory.resolve().with_name(f"{directory.resolve().name}-{tag}")
    if output.exists():
        if verify_local(output, manifest["source_commit"]) != stable:
            raise ValueError("Existing Stable staging directory differs from the requested promotion")
        return output
    with TemporaryDirectory(dir=output.parent, prefix=".jidu-promotion-") as temporary:
        stage = Path(temporary) / tag
        stage.mkdir()
        for name in manifest["assets"]:
            shutil.copyfile(directory / name, stage / name)
        (stage / EVIDENCE).write_bytes(evidence)
        output_json(stage / MANIFEST, stable)
        verify_local(stage, manifest["source_commit"])
        stage.rename(output)
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description='Verify firmware provenance and Stable hardware evidence.')
    parser.add_argument("operation", choices=("prepare", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--dev")
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    if not HEX40.fullmatch(args.commit):
        parser.error("Use an exact source commit")
    try:
        manifest = verify_local(args.directory, args.commit)
        if args.operation == "prepare":
            if not args.dev or not args.evidence:
                parser.error("Prepare requires --dev and --evidence")
            print(prepare(args.directory, manifest, args.tag, args.dev, args.evidence))
            return 0

        verify_candidate(args.directory, manifest, os.environ.get("FIRMWARE_KEY_SHA256", ""))
        if TAGS["development"].fullmatch(args.tag) and "promotion" not in manifest:
            if any(image.get("hardware_verification") != "not-tested"
                   for image in manifest["build"]["images"]):
                raise ValueError("Attribute Development hardware observations in the release notes")
            return 0
        if not TAGS["stable"].fullmatch(args.tag) or manifest["promotion"]["stable_tag"] != args.tag:
            raise ValueError("Release tag and promotion metadata differ")
        with TemporaryDirectory(prefix="jidu6111-dev-") as temporary:
            candidate = development_manifest(GitHub(os.environ.get("GITHUB_REPOSITORY", REPO)), Path(temporary),
                                 manifest["promotion"]["development_tag"], args.commit)
        verify_promotion(args.directory, manifest, candidate)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(getattr(error, "stderr", None) or str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
