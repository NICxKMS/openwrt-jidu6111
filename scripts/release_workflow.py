"""Stage and publish verified firmware assets using native GitHub Releases."""

import argparse
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

REPO = "NICxKMS/openwrt-jidu6111"
MANIFEST = "release-manifest.json"
MANIFEST_LIMIT = 1024 * 1024
MANAGED = "<!-- jidu6111-managed -->"
PENDING = "<!-- jidu6111-publication-pending -->"
BOARD = "jiorouter,ax6000-jidu6111"
HEX40 = re.compile(r"[a-f0-9]{40}")
HEX64 = re.compile(r"[a-f0-9]{64}")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")
NUMBER = r"(?:0|[1-9][0-9]*)"
VERSION = rf"v{NUMBER}\.{NUMBER}\.{NUMBER}"
TAGS = {
    "stable": re.compile(VERSION),
    "development": re.compile(rf"{VERSION}-dev\.[1-9][0-9]*"),
}


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def checked_file(name):
    if not isinstance(name, str) or not NAME.fullmatch(name) or name in {".", ".."}:
        raise ValueError(f"Invalid asset filename: {name!r}")
    return name


def verify_local(directory, commit=None):
    manifest_file = directory / MANIFEST
    if manifest_file.is_symlink() or not manifest_file.is_file():
        raise ValueError("Invalid release manifest file")
    with manifest_file.open("rb") as source:
        data = source.read(MANIFEST_LIMIT + 1)
    if len(data) > MANIFEST_LIMIT:
        raise ValueError("Release manifest exceeds the size limit")
    manifest = json.loads(data)
    if (not isinstance(manifest, dict) or type(manifest.get("schema")) is not int
            or manifest["schema"] != 1 or not isinstance(manifest.get("source_commit"), str)
            or not HEX40.fullmatch(manifest["source_commit"])
            or (commit is not None and manifest["source_commit"] != commit)):
        raise ValueError("Release manifest has the wrong schema or source commit")
    assets, build = manifest.get("assets"), manifest.get("build")
    if not isinstance(assets, dict) or not assets or not isinstance(build, dict):
        raise ValueError("Release manifest requires build information and assets")
    for name, expected in assets.items():
        path = directory / checked_file(name)
        if name == MANIFEST or path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or invalid asset: {name}")
        if (not isinstance(expected, dict) or path.stat().st_size < 1
                or path.stat().st_size != expected.get("size") or digest(path) != expected.get("sha256")):
            raise ValueError(f"Asset size or checksum mismatch: {name}")
    if {path.name for path in directory.iterdir()} != {MANIFEST, *assets}:
        raise ValueError("Staging directory must contain only manifest assets")
    if (build.get("board") != BOARD or build.get("architecture") != "aarch64_cortex-a53"
            or not re.fullmatch(r"[0-9][0-9.]+~[0-9a-f]{32}-r[0-9]+", str(build.get("kernel")))
            or not HEX64.fullmatch(str(build.get("key_sha256", "")))):
        raise ValueError("Invalid firmware compatibility information")
    return manifest


def channel_of(entry):
    body = (entry.get("body") or "").splitlines()
    channel = "development" if entry.get("prerelease") else "stable"
    if MANAGED in body and TAGS[channel].fullmatch(entry.get("tag_name", "")):
        return channel
    return None


def is_pending(entry):
    return entry["draft"] or PENDING in (entry.get("body") or "").splitlines()


def version_key(tag: str) -> tuple[int, ...]:
    return tuple(map(int, re.findall(r"[0-9]+", tag)))


def eligible(entry, channel: str) -> bool:
    return channel_of(entry) == channel and entry.get("immutable") is True and not is_pending(entry)


def active_release(entries, channel):
    return max((entry for entry in entries if eligible(entry, channel)),
               key=lambda entry: version_key(entry["tag_name"]), default=None)


def current_release(github, entries, channel):
    current = active_release(entries, channel)
    if channel == "stable" and any(not item.get("draft") and not item.get("prerelease") for item in entries):
        try:
            latest = github.api("releases/latest")
        except subprocess.CalledProcessError as error:
            if "HTTP 404" in (error.stderr or ""):
                return current
            raise
        if not TAGS["stable"].fullmatch(latest["tag_name"]):
            raise ValueError("GitHub Latest has an unrecognized Stable version")
        if current is None or version_key(latest["tag_name"]) > version_key(current["tag_name"]):
            current = latest
    return current


def json_pages(output):
    decoder = json.JSONDecoder()
    position = 0
    pages = []
    while remainder := output[position:].lstrip():
        skipped = len(output) - position - len(remainder)
        page, end = decoder.raw_decode(output, position + skipped)
        pages.append(page)
        position = end
    return pages


class GitHub:
    def __init__(self, repo):
        self.repo = repo
        self.base = f"repos/{repo}"

    def api(self, path, *, data=None, method=None, paginate=False):
        command = ["gh", "api", f"{self.base}/{path}"]
        if method:
            command += ["--method", method]
        if data is not None:
            command += ["--input", "-"]
        if paginate:
            command += ["--paginate"]
        result = subprocess.run(command, check=True, capture_output=True, text=True,
                                input=json.dumps(data) if data is not None else None)
        if paginate:
            return json_pages(result.stdout)
        return json.loads(result.stdout) if result.stdout else None

    def releases(self):
        return [release for page in self.api("releases?per_page=100", paginate=True) for release in page]

    def tag_commit(self, tag, *, missing_ok=False):
        try:
            target = self.api(f"git/ref/tags/{tag}")["object"]
        except subprocess.CalledProcessError as error:
            if missing_ok and "HTTP 404" in error.stderr:
                return None
            raise
        if target["type"] == "tag":
            target = self.api(f"git/tags/{target['sha']}")["object"]
        if target["type"] != "commit":
            raise ValueError("Release tag does not resolve to a source commit")
        return target["sha"]

    def patch(self, entry, **data):
        return self.api(f"releases/{entry['id']}", data=data, method="PATCH")

    def create(self, channel, tag, commit, notes):
        body = f"{MANAGED}\n{PENDING}\n\n{notes.strip()}"
        label = "Development" if channel == "development" else "Stable"
        return self.api("releases", method="POST", data={
            "tag_name": tag, "target_commitish": commit, "draft": True,
            "prerelease": channel == "development", "name": f"JIDU6111 {label} {tag}",
            "body": body, "make_latest": "false",
        })

    def upload(self, tag, path):
        subprocess.run(["gh", "release", "upload", tag, path.name, "--repo", self.repo], cwd=path.parent, check=True)

    def download(self, entry, directory, pattern="*"):
        subprocess.run(["gh", "release", "download", entry["tag_name"], "--repo", self.repo,
                        "--dir", str(directory), "--pattern", pattern], check=True, stdout=sys.stderr)

    def verify_public(self, entry, assets):
        tag = entry["tag_name"]
        headers = {"User-Agent": "JIDU6111-release-verifier"}
        for name, expected in assets.items():
            url = f"https://github.com/{self.repo}/releases/download/{tag}/{name}"
            for retry in range(3):
                try:
                    checksum = hashlib.sha256()
                    request = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(request, timeout=120) as remote:
                        remaining = expected["size"]
                        while block := remote.read(min(1024 * 1024, remaining + 1)):
                            remaining -= len(block)
                            if remaining < 0:
                                raise ValueError(f"Public asset exceeds declared size: {name}")
                            checksum.update(block)
                    break
                except OSError:
                    if retry == 2:
                        raise
                    time.sleep(2 ** retry)
            if remaining or checksum.hexdigest() != expected["sha256"]:
                raise ValueError(f"Public asset checksum mismatch: {name}")


def get_managed(entries, channel, tag):
    for entry in entries:
        if entry.get("tag_name") == tag:
            if channel_of(entry) != channel:
                raise ValueError(f"{tag} belongs to a release outside this channel")
            return entry
    return None


def stage(github, channel: str, tag: str, commit: str, directory: pathlib.Path, notes: str) -> None:
    manifest = verify_local(directory, commit)
    if github.api("immutable-releases").get("enabled") is not True:
        raise ValueError("Enable immutable GitHub releases before staging")
    releases = github.releases()
    entry = get_managed(releases, channel, tag)
    current = current_release(github, releases, channel)
    if current and version_key(current["tag_name"]) > version_key(tag):
        raise ValueError(f"{tag} has already been superseded by {current['tag_name']}")
    if entry and (not entry["draft"] or entry["target_commitish"] != commit):
        raise ValueError("Choose a new tag for different or published content")
    tagged_commit = github.tag_commit(tag, missing_ok=True)
    if tagged_commit is not None and (entry is None or tagged_commit != commit):
        raise ValueError("This version tag already exists")
    if entry is None:
        entry = github.create(channel, tag, commit, notes)
    uploaded = {asset["name"]: asset for asset in entry["assets"]}
    names = [*sorted(manifest["assets"]), MANIFEST]
    if uploaded.keys() - set(names):
        raise ValueError("The draft already contains undeclared assets")
    for name in names:
        path = directory / name
        asset = uploaded.get(name)
        if asset and asset["state"] == "starter" and asset["size"] == 0:
            github.api(f"releases/assets/{asset['id']}", method="DELETE")
            asset = None
        if asset is None:
            github.upload(tag, path)
        elif (asset["state"] != "uploaded" or asset["size"] != path.stat().st_size
              or asset.get("digest") != f"sha256:{digest(path)}"):
            raise ValueError(f"Draft asset differs from the candidate: {name}")
    tagged_commit = github.tag_commit(tag, missing_ok=True)
    if tagged_commit is None:
        github.api("git/refs", method="POST", data={"ref": f"refs/tags/{tag}", "sha": commit})
    elif tagged_commit != commit:
        raise ValueError("The draft tag differs from the verified source commit")


def asset_receipt(entry) -> str:
    assets = {}
    for asset in entry["assets"]:
        name = checked_file(asset["name"])
        sha256 = asset.get("digest") or ""
        if (name in assets or asset["state"] != "uploaded" or asset["size"] <= 0
                or not sha256.startswith("sha256:") or not HEX64.fullmatch(sha256[7:])):
            raise ValueError("GitHub draft asset is incomplete")
        assets[name] = (asset["id"], asset["size"], sha256)
    if MANIFEST not in assets:
        raise ValueError("Missing GitHub manifest asset")
    payload = json.dumps([entry["id"], entry["target_commitish"], assets], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def match_download(entry, directory: pathlib.Path, manifest: dict) -> str:
    receipt = asset_receipt(entry)
    wanted = {MANIFEST: {"size": (directory / MANIFEST).stat().st_size, "sha256": digest(directory / MANIFEST)},
              **manifest["assets"]}
    actual = {asset["name"]: {"size": asset["size"], "sha256": asset["digest"][7:]} for asset in entry["assets"]}
    if wanted != actual:
        raise ValueError("Downloaded files differ from the GitHub asset digests")
    return receipt


def publish(github, channel: str, tag: str, commit: str, receipt: str) -> None:
    entries = github.releases()
    target = get_managed(entries, channel, tag)
    if not target or target["target_commitish"] != commit or asset_receipt(target) != receipt:
        raise ValueError("Release changed after independent artifact verification")
    if github.tag_commit(tag, missing_ok=True) != commit:
        raise ValueError("Release tag differs from the verified source")
    current = current_release(github, entries, channel)
    if current and version_key(current["tag_name"]) > version_key(tag):
        raise ValueError(f"{tag} has already been superseded by {current['tag_name']}")
    if target["draft"]:
        body = target.get("body") or ""
        if PENDING not in body.splitlines():
            body = f"{PENDING}\n{body}"
        target = github.patch(target, draft=False, make_latest="false", body=body)
    if asset_receipt(target) != receipt:
        raise ValueError("Published assets differ from the independently verified draft")
    if target.get("immutable") is not True or github.tag_commit(tag) != commit:
        raise ValueError("GitHub release is not immutable at the verified commit")
    if is_pending(target):
        assets = remote_assets(target)
        github.verify_public(target, assets)
        body = "\n".join(line for line in (target.get("body") or "").splitlines() if line != PENDING)
        target = github.patch(target, body=body, make_latest="true" if channel == "stable" else "false")
    if not eligible(target, channel) or (channel == "stable" and github.api("releases/latest")["id"] != target["id"]):
        raise ValueError("Published release has not become active; check GitHub before retiring any recovery copy")


def remote_assets(entry):
    asset_receipt(entry)
    return {asset["name"]: {"size": asset["size"], "sha256": asset["digest"][7:]} for asset in entry["assets"]}


def retirement_target(github, channel, tag, replacement):
    entries = github.releases()
    old = get_managed(entries, channel, tag)
    new_channel = "development" if TAGS["development"].fullmatch(replacement) else "stable"
    new = get_managed(entries, new_channel, replacement)
    if not new or not eligible(new, new_channel) or new != active_release(entries, new_channel):
        raise ValueError("Replacement must be the active verified immutable release")
    if github.tag_commit(replacement) != new["target_commitish"]:
        raise ValueError("Replacement release must resolve to its verified source commit")
    if new_channel == "stable" and github.api("releases/latest")["id"] != new["id"]:
        raise ValueError("Replacement Stable must be GitHub Latest")
    if channel == new_channel:
        if version_key(tag) >= version_key(replacement):
            raise ValueError("Retirement requires a newer replacement")
    elif channel != "development" or new_channel != "stable":
        raise ValueError("Only a promoted candidate may be retired against another channel")
    elif old is not None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = pathlib.Path(temporary)
            github.download(new, folder, MANIFEST)
            if (digest(folder / MANIFEST) != remote_assets(new)[MANIFEST]["sha256"]
                    or json.loads((folder / MANIFEST).read_text())["promotion"]["development_tag"] != tag):
                raise ValueError("Stable does not name this promoted Development release")
    if old is not None and (not eligible(old, channel) or github.tag_commit(tag) != old["target_commitish"]):
        raise ValueError("Only an eligible managed release at its original source may be retired")
    return old, new


def retire(github, channel, tag, replacement, *, directory, apply=False):
    old, new = retirement_target(github, channel, tag, replacement)
    if old is None:
        print(f"{tag} already retired")
        return
    expected = asset_receipt(old)
    backup_receipt = match_download(old, directory, verify_local(directory, old["target_commitish"]))
    if expected != backup_receipt:
        raise ValueError("Retirement requires a verified local copy of the exact superseded release")
    if apply:
        delete_archived(github, channel, tag, replacement, expected)
    else:
        github.verify_public(new, remote_assets(new))
        print(f"Would retire {tag} (release {old['id']}); source tag retained")


def delete_archived(github, channel, tag, replacement, expected):
    old, new = retirement_target(github, channel, tag, replacement)
    if old is None:
        print(f"{tag} already retired")
        return
    if asset_receipt(old) != expected:
        raise ValueError("The superseded release differs from its verified local recovery copy")
    github.verify_public(new, remote_assets(new))
    github.api(f"releases/{old['id']}", method="DELETE")
    if github.tag_commit(tag) != old["target_commitish"]:
        raise ValueError("The release is retired but its source tag could not be verified")
    print(f"Retired {tag} (release {old['id']}); source tag retained")


def archive_development(github, new_tag, root):
    old = active_release(github.releases(), "development")
    if old is None or version_key(old["tag_name"]) >= version_key(new_tag):
        return
    tag = old["tag_name"]
    if github.tag_commit(tag) != old["target_commitish"]:
        raise ValueError("Superseded candidate tag differs from its release source")
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    folder = root / tag
    if not folder.exists():
        with tempfile.TemporaryDirectory(prefix=".recovery-", dir=root) as temporary:
            staging = pathlib.Path(temporary) / tag
            staging.mkdir()
            github.download(old, staging)
            match_download(old, staging, verify_local(staging, old["target_commitish"]))
            staging.rename(folder)
    receipt = match_download(old, folder, verify_local(folder, old["target_commitish"]))
    print(f"Recovery copy verified at {folder}", file=sys.stderr)
    print(f"{tag} {receipt}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=REPO)
    parser.add_argument("operation", choices=("stage", "fetch", "publish", "retire", "archive-development", "retire-archived"))
    parser.add_argument("--channel", choices=TAGS, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--commit")
    parser.add_argument("--directory", type=pathlib.Path)
    parser.add_argument("--receipt")
    parser.add_argument("--notes-file", type=pathlib.Path)
    parser.add_argument("--replacement")
    parser.add_argument("--retire-tag")
    parser.add_argument("--retire-receipt")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repo):
        parser.error("Repository must be owner/name")
    if not TAGS[args.channel].fullmatch(args.tag) or (args.operation in {"stage", "fetch", "publish"} and not HEX40.fullmatch(args.commit or "")):
        parser.error("Use an exact source SHA and a versioned Stable or Development tag")
    if args.operation in {"stage", "fetch", "retire", "archive-development"} and args.directory is None:
        parser.error("--directory is required")
    if args.operation == "publish" and not HEX64.fullmatch(args.receipt or ""):
        parser.error("Publication requires the receipt from independent verification")

    if args.operation == "retire" and not any(pattern.fullmatch(args.replacement or "") for pattern in TAGS.values()):
        parser.error("Retirement requires an exact versioned --replacement tag")
    if args.operation in {"archive-development", "retire-archived"} and args.channel != "development":
        parser.error("Automatic replacement applies to Development")
    if args.operation == "retire-archived" and (
        not TAGS["development"].fullmatch(args.retire_tag or "") or not HEX64.fullmatch(args.retire_receipt or "")
    ):
        parser.error("Supply the exact archived tag and receipt")
    github = GitHub(args.repo)
    try:
        if args.operation == "stage":
            notes = args.notes_file.read_text() if args.notes_file else (
                "Firmware and its matching signed APK feed. See the manifest and repository documentation."
            )
            stage(github, args.channel, args.tag, args.commit, args.directory, notes)
        elif args.operation == "fetch":
            entry = get_managed(github.releases(), args.channel, args.tag)
            if not entry or entry["target_commitish"] != args.commit:
                raise ValueError("No managed release for the requested commit")
            github.download(entry, args.directory)
            print(match_download(entry, args.directory, verify_local(args.directory, args.commit)))
        elif args.operation == "archive-development":
            archive_development(github, args.tag, args.directory)
        elif args.operation == "retire-archived":
            delete_archived(github, args.channel, args.retire_tag, args.tag, args.retire_receipt)
        elif args.operation == "retire":
            retire(github, args.channel, args.tag, args.replacement, directory=args.directory, apply=args.apply)
        else:
            publish(github, args.channel, args.tag, args.commit, args.receipt)
    except subprocess.CalledProcessError as error:
        print(error.stderr or str(error), file=sys.stderr)
        return 1
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
