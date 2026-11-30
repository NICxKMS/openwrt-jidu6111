import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


REPO = "NICxKMS/openwrt-jidu6111"
MANIFEST = "release-manifest.json"
SHA256 = re.compile(r"[0-9a-f]{64}")
GITHUB_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
APK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~@-]*\.apk")
FEED_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*\.tar\.gz")
METADATA_LIMIT = 4 * 1024 * 1024
DOWNLOAD_LIMIT = 512 * 1024 * 1024
FEED_LIMIT = 1024 * 1024 * 1024
FILE_LIMIT = 8192


@dataclass(frozen=True)
class RouterIdentity:
    board: str
    target: str
    architecture: str
    kernel: str
    key_fingerprints: frozenset[str]
    source: str | None
    build_id: str | None
    radio: str | None = None


@dataclass(frozen=True)
class SelectedFeed:
    channel: str
    tag: str
    asset: str
    size: int
    sha256: str


class GitHubRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        host = url.hostname or ""
        if (
            url.scheme != "https" or url.port not in (None, 443) or url.username is not None
            or not (host in ("api.github.com", "github.com") or host.endswith(".githubusercontent.com"))
        ):
            raise RuntimeError("GitHub returned an unexpected release download address.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


urlopen = build_opener(GitHubRedirects()).open


def read_json(url, *, expected_digest=None):
    request = Request(url, headers={"User-Agent": "JIDU6111-Firmware"})
    with urlopen(request, timeout=30) as response:
        data = response.read(METADATA_LIMIT + 1)
    if len(data) > METADATA_LIMIT:
        raise RuntimeError("GitHub release metadata is too large.")
    if expected_digest is not None and expected_digest != "sha256:" + hashlib.sha256(data).hexdigest():
        raise RuntimeError("Release manifest checksum verification failed.")
    return json.loads(data)


def asset_url(tag, filename):
    return f"https://github.com/{REPO}/releases/download/{quote(tag, safe='')}/{quote(filename, safe='')}"


def active_releases():
    from release_workflow import eligible, version_key

    api = f"https://api.github.com/repos/{REPO}/releases"
    latest_url = f"{api}/latest"
    try:
        latest = read_json(latest_url)
    except HTTPError as error:
        if error.code != 404:
            raise
        latest = None
    if not isinstance(latest, (dict, type(None))):
        raise RuntimeError("GitHub returned an invalid Latest release.")
    batch = read_json(f"{api}?per_page=100")
    if not isinstance(batch, list):
        raise RuntimeError("GitHub returned an invalid release list.")
    channels = {}
    if latest and eligible(latest, "stable"):
        channels["stable"] = latest
    candidates = [entry for entry in batch if eligible(entry, "development")]
    if candidates:
        channels["development"] = max(candidates, key=lambda entry: version_key(entry["tag_name"]))
    return channels


def release_manifest(release):
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise RuntimeError("GitHub release is missing its asset list.")
    matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == MANIFEST]
    if len(matches) != 1:
        raise RuntimeError(f"Release {release['tag_name']} is missing its manifest asset.")
    digest = matches[0].get("digest")
    if not isinstance(digest, str) or not GITHUB_DIGEST.fullmatch(digest):
        raise RuntimeError(f"Release {release['tag_name']} is missing the GitHub manifest digest.")
    manifest = read_json(asset_url(release["tag_name"], MANIFEST), expected_digest=digest)
    if (
        not isinstance(manifest, dict) or type(manifest.get("schema")) is not int or manifest["schema"] != 1
        or not isinstance(manifest.get("assets"), dict) or not isinstance(manifest.get("build"), dict)
    ):
        raise RuntimeError(f"Release {release['tag_name']} has an unsupported manifest.")
    return manifest


def select_feed(router: RouterIdentity, channel: str = "auto") -> SelectedFeed:
    if not router.source or not router.build_id:
        raise RuntimeError("No exact release build marker. Use the known matching local feed.")
    channels = ("stable", "development") if channel == "auto" else (channel,)
    releases = active_releases()
    for current in channels:
        release = releases.get(current)
        if release is None:
            continue
        manifest = release_manifest(release)
        build = manifest["build"]
        if (
            manifest.get("source_commit") != router.source or build.get("build_id") != router.build_id
            or build.get("board") != router.board or build.get("target") != router.target
            or build.get("architecture") != router.architecture or build.get("kernel") != router.kernel
            or not isinstance(build.get("key_sha256"), str) or build["key_sha256"] not in router.key_fingerprints
        ):
            continue
        filename = build.get("feed")
        if not isinstance(filename, str) or FEED_NAME.fullmatch(filename) is None:
            raise RuntimeError(f"Release {release['tag_name']} has an invalid package feed asset name.")
        files = [
            asset for asset in release["assets"] if isinstance(asset, dict) and asset.get("name") == filename
        ]
        metadata = manifest["assets"].get(filename)
        if len(files) != 1 or not isinstance(metadata, dict):
            raise RuntimeError(f"Release {release['tag_name']} is missing its {filename} asset.")
        size, digest = metadata.get("size"), metadata.get("sha256")
        if (
            type(size) is not int or not 0 < size <= DOWNLOAD_LIMIT
            or not isinstance(digest, str) or SHA256.fullmatch(digest) is None
            or files[0].get("size") != size or files[0].get("digest") != f"sha256:{digest}"
        ):
            raise RuntimeError(f"Release {release['tag_name']} has inconsistent package feed asset metadata.")
        return SelectedFeed(current, release["tag_name"], filename, size, digest)

    raise RuntimeError(
        "No exact active release feed matches the installed build, board, target, architecture, "
        "full kernel package version and trust key. Use the verified local feed for that build."
    )


def extract_feed(archive, destination, *, prefix=""):
    destination.mkdir()
    seen = set()
    total = 0
    free = shutil.disk_usage(destination).free
    try:
        with tarfile.open(archive, "r|gz") as files:
            for count, member in enumerate(files, start=1):
                name = member.name.removeprefix("./")
                if count > FILE_LIMIT:
                    raise RuntimeError("Package feed archive contains too many entries.")
                if count == 1 and name in ("", ".", prefix.rstrip("/")) and member.isdir():
                    continue
                if prefix:
                    if not name.startswith(prefix):
                        raise RuntimeError(f"Unexpected archive member {member.name!r}.")
                    name = name.removeprefix(prefix)
                if (
                    member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or name in seen
                    or (name != "packages.adb" and APK_NAME.fullmatch(name) is None)
                    or member.size <= 0 or member.sparse is not None
                ):
                    raise RuntimeError(f"Package feed archive contains an invalid entry {member.name!r}.")
                total += member.size
                if total > min(free, FEED_LIMIT):
                    raise RuntimeError("The package feed is too large for this computer's temporary workspace.")
                source = files.extractfile(member)
                if source is None:
                    raise RuntimeError(f"Cannot read package feed entry {name!r}.")
                with source, (destination / name).open("xb") as target:
                    shutil.copyfileobj(source, target)
                seen.add(name)
    except (tarfile.TarError, EOFError) as error:
        raise RuntimeError("The package feed archive is damaged.") from error
    if "packages.adb" not in seen or len(seen) < 2:
        raise RuntimeError("The package feed archive needs packages.adb and at least one APK.")


def download_feed(selection, directory):
    checksum = hashlib.sha256()
    remaining = selection.size
    if shutil.disk_usage(directory).free < remaining:
        raise RuntimeError("There is insufficient temporary storage to download this package feed.")
    request = Request(
        asset_url(selection.tag, selection.asset), headers={"User-Agent": "JIDU6111-Firmware"}
    )
    feed = directory / "feed"
    if feed.exists() or feed.is_symlink():
        raise FileExistsError(feed)
    with TemporaryDirectory(dir=directory, prefix=".feed-") as work:
        archive = Path(work) / selection.asset
        with urlopen(request, timeout=60) as response, archive.open("xb") as target:
            while chunk := response.read(min(1024 * 1024, remaining + 1)):
                remaining -= len(chunk)
                if remaining < 0:
                    raise RuntimeError("The package feed download exceeded its expected size.")
                checksum.update(chunk)
                target.write(chunk)
        if remaining or checksum.hexdigest() != selection.sha256:
            raise RuntimeError("The package feed download failed size or checksum verification.")
        extracted = Path(work) / "feed"
        extract_feed(archive, extracted)
        extracted.rename(feed)
    return feed


ROUTER_SEPARATOR = "__JIDU6111_SECTION__"
ROUTER_REPORT = rf"""set -e
ubus call system board
printf '\n{ROUTER_SEPARATOR}\n'
cat /etc/apk/arch
printf '\n{ROUTER_SEPARATOR}\n'
apk --repositories-file /dev/null info -e -v kernel
printf '\n{ROUTER_SEPARATOR}\n'
sha256sum /etc/apk/keys/*.pem
printf '\n{ROUTER_SEPARATOR}\n'
if [ -r /rom/etc/jidu6111-build ]; then cat /rom/etc/jidu6111-build; fi
printf '\n{ROUTER_SEPARATOR}\n'
radio=/sys/firmware/devicetree/base/soc@0/wifi@c000000/status
if [ -r "$radio" ]; then tr -d '\000' < "$radio"; fi
"""


def parse_router_report(output: str) -> RouterIdentity:
    board_json, architecture, kernel, keys, marker, radio_status = output.split(f"\n{ROUTER_SEPARATOR}\n")
    board = json.loads(board_json)
    kernel = kernel.strip()
    if not re.fullmatch(r"kernel-[0-9.]+~[a-f0-9]{32}-r[0-9]+", kernel):
        raise ValueError("Could not read a complete installed OpenWrt kernel APK version.")
    marker = marker.strip()
    identity = re.fullmatch(r"source_commit=([0-9a-f]{40})\nbuild_id=([0-9a-f]{32})", marker)
    if marker and identity is None:
        raise ValueError("Invalid firmware build marker in /rom.")
    return RouterIdentity(
        board["board_name"], board["release"]["target"], architecture.strip(),
        kernel.removeprefix("kernel-"), frozenset(re.findall(r"^([a-f0-9]{64})  ", keys, re.MULTILINE)),
        identity[1] if identity else None, identity[2] if identity else None,
        {"okay": "dual-band", "disabled": "wcss-off"}.get(radio_status.strip()),
    )


def inspect_router(host: str) -> RouterIdentity:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:%-]*", host):
        raise ValueError("Invalid router address.")
    report = subprocess.check_output([
        "ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ConnectTimeout=10", "--", f"root@{host}", ROUTER_REPORT,
    ], text=True)
    return parse_router_report(report)


def main() -> int:
    parser = argparse.ArgumentParser(description="Read router identity or download its exact signed APK feed")
    parser.add_argument("operation", choices=("identify", "download"))
    parser.add_argument("--router", default="192.168.50.1")
    parser.add_argument("--output", type=Path, help="Existing directory for the extracted feed")
    args = parser.parse_args()
    try:
        if args.operation == "download" and (args.output is None or not args.output.is_dir()):
            parser.error("download requires --output pointing to an existing directory")
        identity = inspect_router(args.router)
        if args.operation == "identify":
            print(json.dumps(asdict(identity) | {"key_fingerprints": sorted(identity.key_fingerprints)}, indent=2))
        else:
            selection = select_feed(identity)
            directory = download_feed(selection, args.output)
            print(f"{selection.tag}: {directory}")
    except (OSError, subprocess.CalledProcessError, RuntimeError, ValueError, KeyError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
