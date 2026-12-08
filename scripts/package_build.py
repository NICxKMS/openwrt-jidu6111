"""Build a supplemental APK feed with the SDK for one published firmware build."""

import argparse
from contextlib import contextmanager
from copy import copy
from concurrent.futures import ThreadPoolExecutor
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

from firmware_artifacts import command, output_json, safe_file, verify_simulated_inventory
from prebuilt_go import acquire_go
from release_feed import extract_feed
from release_storage import atomic_text, build_root, cleanup, prepare_download_cache as package_download_cache, prune_package_cache
from release_workflow import (GitHub, MANIFEST, MANIFEST_LIMIT, REPO, TAGS, active_release,
                              channel_of, checked_file, digest, eligible, remote_assets, verify_local, version_key)

# Native workspace compatibility epoch. The shared-download default and
# host-side reuse/retry changes do not change compiled inputs. Preserve the
# previously qualified group identity; bump this on incompatible native
# preparation, toolchain, configuration or compilation changes. Receipts
# continue to bind the actual complete builder SHA-256.
NATIVE_CACHE_CONTRACT = "cffd604b03f8986e6ce532c43fa4751b194ff0e7901a3037d968624f425f8c61"


def identity(document):
    if document.get("schema") != 1:
        raise ValueError("A current release manifest is required for package builds")
    build = document["build"]
    if (build["board"], build["target"], build["architecture"]) != (
        "jiorouter,ax6000-jidu6111", "qualcommbe/ipq95xx", "aarch64_cortex-a53"
    ):
        raise ValueError("Unexpected JIDU6111 package build target")
    if not re.fullmatch(r"[0-9a-f]{32}", build["build_id"]):
        raise ValueError("Invalid firmware build ID")
    return {name: build[name] for name in ("build_id", "board", "target", "architecture",
                                          "kernel", "key_sha256", "firmware_revision")} | {
        "source_commit": document["source_commit"],
        "config_sha256": build["config_sha256"],
    }


def configure(metadata, openwrt):
    document = json.loads(metadata.read_text())
    identity(document)
    info = safe_file(metadata.parent, document["build"]["buildinfo"])
    saved = json.loads(info.read_text())
    if saved.get("native_feed"):
        raise ValueError("Native-feed firmware requires its exact retained SDK; historical reconstruction is not yet supported")
    config = saved["resolved_config"]
    if sha256(config.encode()).hexdigest() != document["build"]["config_sha256"]:
        raise ValueError("Saved OpenWrt configuration fingerprint differs from the release")
    config = config.replace("${OPENWRT_DIR}", str(openwrt))
    (openwrt / ".config").write_text(config)
    subprocess.run(["make", "-C", openwrt, "defconfig"], check=True)


def verify_kernel(openwrt, expected, kernel_config=None):
    configs = list(openwrt.glob("build_dir/target-*/linux-qualcommbe_ipq95xx/linux-*/.vermagic"))
    if (len(configs) != 1 or configs[0].parent.name != "linux-" + expected.split("~", 1)[0]
            or configs[0].read_text().strip() != expected.split("~")[1].rsplit("-r", 1)[0]):
        raise ValueError("Prepared kernel ABI differs from the release")
    receipts = list(openwrt.glob("staging_dir/target-*/kernel.version"))
    if len(receipts) != 1 or receipts[0].read_text().strip() != expected:
        raise ValueError("Prepared kernel ABI differs from the release (full kernel package version)")
    if kernel_config is not None and configs[0].with_name(".config").read_text().replace(
        str(openwrt), "${OPENWRT_DIR}"
    ) != kernel_config:
        raise ValueError("Prepared kernel configuration differs from the release")


@contextmanager
def sdk_lock(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Use a private SDK directory (chmod 700)")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not os.path.samestat(info, root.stat()):
            raise ValueError("SDK directory changed while acquiring its lock")
        yield
    finally:
        os.close(fd)


def archive(openwrt, metadata, root):
    document = json.loads(metadata.read_text())
    expected = identity(document)
    info = json.loads(safe_file(metadata.parent, document["build"]["buildinfo"]).read_text())
    kernel_config = info["resolved_kernel_config"]
    verify_kernel(openwrt, expected["kernel"], kernel_config)
    if command(openwrt / "scripts/getver.sh", cwd=openwrt, text=True).strip() != expected["firmware_revision"]:
        raise ValueError("Prepared OpenWrt revision differs from the release")
    with sdk_lock(root):
        archive_locked(openwrt, expected, root)


LUCI_INCLUDE = re.compile(r"^include[ \t]+[^\n]*luci\.mk[ \t]*(?:#.*)?$", re.MULTILINE)
LUCI_VERSION_RECORD = "luci-versions.json"


def capture_luci_versions(openwrt, output, *, workers=4):
    """Capture native LuCI version variables without archiving Git history."""
    records = {}
    paths_to_probe = []
    roots = [openwrt, *(p for p in (openwrt / "feeds").iterdir() if (p / ".git").exists())]
    env = native_environment()
    for key in ("MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "DUMP",
                "PKG_SRC_VERSION", "PKG_PO_VERSION", "PKG_GITBRANCH"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="luci-version-", dir=output.parent) as temp:
        probe = Path(temp) / "probe.mk"
        probe.write_text(
            ".PHONY: jidu-sdk-versions\njidu-sdk-versions:\n"
            "\t$(info JIDU_source=$(PKG_SRC_VERSION))\n"
            "\t$(info JIDU_translations=$(PKG_PO_VERSION))\n"
            "\t$(info JIDU_branch=$(PKG_GITBRANCH))\n\t@:\n"
        )
        for root in roots:
            scope = ("package",) if root == openwrt else (".",)
            paths = command("git", "-C", root, "ls-files", "-z", "--cached",
                            "--others", "--exclude-standard", "--", *scope)
            for raw in sorted(set(paths.split(b"\0"))):
                if not raw or Path(os.fsdecode(raw)).name != "Makefile":
                    continue
                path = root / os.fsdecode(raw)
                if not path.is_file() or path.is_symlink() or not LUCI_INCLUDE.search(path.read_text(errors="replace")):
                    continue
                paths_to_probe.append(path)
        # The managed downstream feed is materialized rather than cloned.
        # Native LuCI helpers still calculate version variables for its recipes.
        local = openwrt / "feeds/jidu"
        if local.is_dir() and local not in roots:
            recipe_tree_digest(local)
            paths_to_probe.extend(path for path in sorted(local.rglob("Makefile"))
                                  if LUCI_INCLUDE.search(path.read_text(errors="replace")))

        def probe_version(path):
            native = command("make", "-s", "--no-print-directory", "-C", path.parent,
                             f"TOPDIR={openwrt}", "-f", "Makefile", "-f", probe,
                             "jidu-sdk-versions", env=env, text=True)
            values = dict(re.findall(r"^JIDU_(source|translations|branch)=(.*)$", native, re.MULTILINE))
            if values.keys() != {"source", "translations", "branch"}:
                raise ValueError(f"Cannot capture native LuCI versions from {path}")
            validate_luci_versions(values)
            return path.relative_to(openwrt).as_posix(), values

        # Native Make still computes each recipe's exact version. Run a small
        # bounded set of independent probes after compilation, without changing
        # recipe definitions, Git history, or the deterministic archive metadata.
        with ThreadPoolExecutor(max_workers=min(workers, os.cpu_count() or 1)) as executor:
            records.update(executor.map(probe_version, paths_to_probe))
    if not records:
        raise ValueError("No pinned LuCI recipes found for SDK version metadata")
    output_json(output, records)


def validate_luci_versions(record):
    for version in (record["source"], record["translations"]):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+~-]*", version):
            raise ValueError("Invalid frozen LuCI version")
    if not re.fullmatch(r"LuCI(?: [A-Za-z0-9_./+@() -]+)?", record["branch"]):
        raise ValueError("Invalid frozen LuCI branch")


LOCAL_LUCI_VERSION = "$(if $(PKG_RELEASE),$(PKG_VERSION)-r$(PKG_RELEASE),$(PKG_VERSION))"
LOCAL_LUCI_PREFIX = (f"PKG_SRC_VERSION?=$(if $(DUMP),x,{LOCAL_LUCI_VERSION})\n"
                     f"PKG_PO_VERSION?=$(if $(DUMP),x,{LOCAL_LUCI_VERSION})\n"
                     "PKG_GITBRANCH?=$(if $(DUMP),x,LuCI local recipe)\n")


def local_luci_original(text):
    """Reverse only our exact SDK insertion immediately before the LuCI include."""
    includes = list(LUCI_INCLUDE.finditer(text))
    if len(includes) != 1 or text.count(LOCAL_LUCI_PREFIX) != 1:
        return None
    position = includes[0].start()
    start = position - len(LOCAL_LUCI_PREFIX)
    if start < 0 or text[start:position] != LOCAL_LUCI_PREFIX:
        return None
    return text[:start] + text[position:]


def sdk_recipe_matches(directory, expected):
    if recipe_tree_digest(directory) == expected:
        return True
    original = local_luci_original((directory/"Makefile").read_text())
    return original is not None and recipe_tree_digest(directory, makefile_text=original) == expected


def set_luci_versions(makefile, record=None):
    text = makefile.read_text()
    matches = list(LUCI_INCLUDE.finditer(text))
    if len(matches) != 1:
        raise ValueError(f"Expected one LuCI include in {makefile}")
    if record is None:
        # A changed recipe cannot use the pinned Git version. An explicit
        # version is necessary because the caller may have uncommitted edits.
        if not re.search(r"^PKG_VERSION[ \t]*[:?+]?=[ \t]*[^#\s]", text, re.MULTILINE):
            raise ValueError("Updated LuCI RECIPE requires an explicit PKG_VERSION")
        source = translations = LOCAL_LUCI_VERSION
        branch = "LuCI local recipe"
    else:
        source, translations, branch = (record[k] for k in ("source", "translations", "branch"))
        validate_luci_versions(record)
    # Only fill variables which the recipe itself did not specify. Preserve
    # upstream DUMP behavior so metadata discovery doesn't expand versions.
    prefix = (f"PKG_SRC_VERSION?=$(if $(DUMP),x,{source})\n"
              f"PKG_PO_VERSION?=$(if $(DUMP),x,{translations})\n"
              f"PKG_GITBRANCH?=$(if $(DUMP),x,{branch})\n")
    pos = matches[0].start()
    makefile.write_text(text[:pos] + prefix + text[pos:])


def restore_luci_versions(recipes):
    metadata = recipes / LUCI_VERSION_RECORD
    if not metadata.is_file():
        raise ValueError("SDK recipe archive lacks exact LuCI versions; move this old SDK aside and reconstruct from the pinned release")
    records = json.loads(metadata.read_text())
    actual = {path.relative_to(recipes).as_posix()
              for folder in ("package", "feeds")
              for path in (recipes / folder).rglob("Makefile")
              if path.is_file() and not path.is_symlink()
              and LUCI_INCLUDE.search(path.read_text(errors="replace"))}
    if not actual or set(records) != actual:
        raise ValueError("Frozen LuCI version metadata does not cover the archived recipes")
    for name, record in records.items():
        path = recipes / name
        if (not path.resolve().is_relative_to(recipes.resolve())
                or path.is_symlink() or path.name != "Makefile" or not path.is_file()):
            raise ValueError("Invalid frozen LuCI recipe path")
        set_luci_versions(path, record)


EXTERNAL_TOOLCHAIN_RECORD = "external-toolchain.json"


def external_toolchain_archive(openwrt, scratch):
    config = (openwrt / ".config").read_text()
    if "CONFIG_EXTERNAL_TOOLCHAIN=y" not in config.splitlines():
        return []
    match = re.search(r'^CONFIG_TOOLCHAIN_ROOT="(/[^"\n]+)"$', config, re.MULTILINE)
    if not match:
        raise ValueError("External toolchain root is missing")
    root = Path(match[1])
    if (not re.fullmatch(r"[A-Za-z0-9_.+-]+", root.name)
            or not (root / "info.mk").is_file()
            or not (root / "bin/aarch64-openwrt-linux-musl-gcc").is_file()):
        raise ValueError("Unexpected external OpenWrt toolchain")
    output_json(scratch / EXTERNAL_TOOLCHAIN_RECORD, {"root": str(root), "name": root.name})
    return ["-C", scratch, EXTERNAL_TOOLCHAIN_RECORD, "-C", root.parent, root.name]


def restore_external_toolchain(source, recipes):
    config = source / "Config-build.in"
    text = config.read_text()
    metadata = recipes / EXTERNAL_TOOLCHAIN_RECORD
    if not metadata.exists():
        if re.search(r'config EXTERNAL_TOOLCHAIN\n\s*bool\n\s*default y\b', text):
            raise ValueError("External-toolchain SDK lacks its compiler")
        return
    record = json.loads(metadata.read_text())
    name, old = record["name"], record["root"]
    if (not re.fullmatch(r"[A-Za-z0-9_.+-]+", name) or name in {".", ".."}
            or not re.fullmatch(r"/[A-Za-z0-9_./+-]+", old)
            or Path(old).name != name or old not in text):
        raise ValueError("Invalid external-toolchain SDK metadata")
    original = recipes / name
    target = source / "staging_dir" / "jidu6111-external-toolchain"
    if original.is_symlink() or not original.is_dir() or target.exists():
        raise ValueError("Missing or unexpected archived external compiler")
    shutil.move(original, target)
    config.write_text(text.replace(old, str(target)))
    # Native ext-toolchain wrappers embed their compiler and include paths.
    for wrapper in source.glob("staging_dir/toolchain-*/bin/*"):
        if wrapper.is_file() and not wrapper.is_symlink():
            with wrapper.open("rb") as file:
                if file.read(2) != b"#!":
                    continue
            wrapper.write_text(wrapper.read_text().replace(old, str(target)))
    compiler = target / "bin/aarch64-openwrt-linux-musl-gcc"
    if not compiler.is_file() or command(compiler, "-dumpmachine", text=True).strip() != "aarch64-openwrt-linux-musl":
        raise ValueError("Archived external compiler is not usable")


def restore_go_defaults(source):
    """Do not inherit a firmware host's absolute external bootstrap path."""
    config = source / "Config-build.in"
    text = config.read_text()
    external = re.compile(r'(?m)^(config GOLANG_EXTERNAL_BOOTSTRAP_ROOT\n\s*string\n\s*default )"([^"\n]*)"$')
    match = external.search(text)
    if not match or not match[2]:
        return
    bootstrap = re.compile(r'(?m)^(config GOLANG_BUILD_BOOTSTRAP\n\s*bool\n\s*default )n$')
    if len(external.findall(text)) != 1 or len(bootstrap.findall(text)) != 1:
        raise ValueError("Unexpected archived external Go bootstrap configuration")
    text = external.sub(r'\g<1>""', text)
    config.write_text(bootstrap.sub(r'\g<1>y', text))


def archive_feed_paths(openwrt, scratch):
    """Archive physical feed contents, never an external src-link pointer."""
    paths, copied = [], []
    for line in (openwrt / "feeds.conf").read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        kind, name, location = line.split()
        if not re.fullmatch(r"[A-Za-z0-9_]+", name) or name in paths or name in copied:
            raise ValueError("Invalid or duplicate SDK feed name")
        feed = openwrt / "feeds" / name
        if not feed.is_dir():
            raise ValueError(f"Missing SDK feed {name}")
        if feed.is_symlink():
            if name != "jidu" or kind != "src-link" or feed.resolve() != Path(location).resolve(strict=True):
                raise ValueError(f"Unexpected linked SDK feed {name}")
            before = recipe_tree_digest(feed)
            dest = scratch / "feeds" / name
            shutil.copytree(feed, dest)
            if recipe_tree_digest(dest) != before or recipe_tree_digest(feed) != before:
                raise ValueError("Downstream feed changed during SDK archive")
            copied.append(name)
        else:
            paths.append(name)
    return [*(f"feeds/{name}" for name in paths),
            *(["-C", scratch, *(f"feeds/{name}" for name in copied)] if copied else [])]


def archive_locked(openwrt, expected, root):
    # All archive writers serialize on the directory inode. Reap only staging
    # from interrupted operations that this builder explicitly marked.
    for path in root.glob(".sdk-*"):
        if not re.fullmatch(r"\.sdk-[a-z0-9_]{8}", path.name) or path.is_symlink() or not path.is_dir():
            continue
        marker = path / ".jidu6111-owned"
        if marker.is_file() and not marker.is_symlink() and marker.stat().st_uid == os.getuid():
            shutil.rmtree(path)
    destination = root / expected["build_id"]
    if destination.exists():
        check_sdk(destination, expected)
        subprocess.run(["make", "-C", openwrt, "target/sdk/clean"], check=True)
        return
    sdk_dir = openwrt / "bin/targets" / expected["target"]
    with tempfile.TemporaryDirectory(prefix=".sdk-", dir=root) as scratch:
        (Path(scratch) / ".jidu6111-owned").touch()
        staging = Path(scratch) / "sdk"
        staging.mkdir()
        try:
            subprocess.run(["make", "-C", openwrt, "JIDU6111_SDK_ZSTD=-T2 -8", "target/sdk/compile"], check=True)
            sdk, = sdk_dir.glob("*-sdk-*.tar.zst")
            shutil.move(sdk, staging / "sdk.tar.zst")
            kernel_dir, = openwrt.glob("build_dir/target-*/linux-qualcommbe_ipq95xx/linux-*/.vermagic")
            builtin = kernel_dir.with_name("modules.builtin.modinfo").relative_to(openwrt)
            feeds = archive_feed_paths(openwrt, Path(scratch))
            capture_luci_versions(openwrt, Path(scratch) / LUCI_VERSION_RECORD)
            external = external_toolchain_archive(openwrt, Path(scratch))
            subprocess.run(["tar", "-C", openwrt, "--exclude=.git", "--exclude=package/feeds",
                            "-I", "zstd -T2 -3", "-cf", staging / "recipes.tar.zst", "package", builtin, *feeds,
                            "-C", scratch, LUCI_VERSION_RECORD, *external], check=True)
            artifacts = {name: digest(staging / name) for name in ("sdk.tar.zst", "recipes.tar.zst")}
            output_json(staging / "identity.json", {"build": expected, "artifacts": artifacts})
            staging.rename(destination)
        finally:
            # Removes only the native SDK staging copy, after the archive is moved or on a failed attempt.
            subprocess.run(["make", "-C", openwrt, "target/sdk/clean"], check=True)


def check_sdk(directory, expected):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Invalid SDK directory")
    record = json.loads(safe_file(directory, "identity.json").read_text())
    if record["build"] != expected or set(record["artifacts"]) != {"sdk.tar.zst", "recipes.tar.zst"}:
        raise ValueError("Local SDK belongs to a different firmware build")
    for name, checksum in record["artifacts"].items():
        if digest(safe_file(directory, name)) != checksum:
            raise ValueError(f"Local SDK check failed: {name}")


def download_asset(github, release, directory, name, expected, *, cache=None):
    """Reuse only bytes matching the freshly obtained immutable GitHub digest."""
    name = checked_file(name)
    checksum = expected["sha256"]
    if not re.fullmatch(r"[a-f0-9]{64}", checksum):
        raise ValueError("Invalid release asset digest")
    def matches(path):
        return (not path.is_symlink() and path.is_file()
                and path.stat().st_size == expected["size"] and digest(path) == checksum)
    if cache is not None:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        if cache.is_symlink() or cache.stat().st_uid != os.getuid() or cache.stat().st_mode & 0o077:
            raise ValueError("Release asset cache must be private and owned")
        cached = cache / checksum
        if matches(cached):
            path = directory / name
            # Copy rather than link: disposable work never mutates the cache.
            with path.open("xb") as output, cached.open("rb") as source:
                shutil.copyfileobj(source, output)
            if not matches(path):
                raise ValueError(f"Cached release asset changed during copying: {name}")
            print(f"Reusing verified release asset: {name}", flush=True)
            return path
    github.download(release, directory, name)
    path = safe_file(directory, name)
    if not matches(path):
        raise ValueError(f"Release asset differs from its GitHub digest: {name}")
    if cache is not None:
        with tempfile.TemporaryDirectory(prefix=".asset-", dir=cache) as temp:
            candidate = Path(temp) / checksum
            shutil.copyfile(path, candidate)
            if not matches(candidate):
                raise ValueError(f"Release asset changed during cache population: {name}")
            os.replace(candidate, cached)
    return path


def resolve_release(github, channel, tag, directory, *, key_sha256=None, asset_cache=None):
    if tag:
        if not TAGS[channel].fullmatch(tag):
            raise ValueError("TAG belongs to a different release channel")
        release = next((entry for entry in github.releases() if entry["tag_name"] == tag), None)
    elif channel == "stable":
        release = github.api("releases/latest")
    else:
        release = active_release(github.releases(), channel)
    if not release or release.get("immutable") is not True or release.get("draft"):
        raise ValueError(f"No verified immutable {channel} release")
    tag = release["tag_name"]
    commit = github.tag_commit(tag)
    manifest = directory / "release-manifest.json"
    if not eligible(release, channel):
        raise ValueError("Package builds require a managed immutable release with a current manifest. Use the existing signed feed until you upgrade.")
    assets = remote_assets(release)
    if MANIFEST not in assets:
        raise ValueError("Release has no current build manifest")
    def fetch(name):
        options = {"cache": asset_cache} if asset_cache is not None else {}
        return download_asset(github, release, directory, name, assets[name], **options)
    fetch(manifest.name)
    document = json.loads(manifest.read_text())
    if document["schema"] != 1 or document["source_commit"] != commit:
        raise ValueError("Release manifest differs from its source tag")
    expected = identity(document)
    if key_sha256 is not None and key_sha256 != expected["key_sha256"]:
        raise ValueError("Signing key differs from the selected firmware's APK trust")
    buildinfo = document["build"]["buildinfo"]
    if document["assets"][buildinfo] != assets[buildinfo]:
        raise ValueError("Build information differs from the published manifest")
    fetch(buildinfo)
    feed = document["build"]["feed"]
    if document["assets"][feed] != assets[feed]:
        raise ValueError("Canonical feed differs from the published manifest")
    return tag, manifest, document, fetch(feed)


def package_entries(apk, path):
    return json.loads(command(*apk, "adbdump", "--format", "json", path))["packages"]


def compatible_entries(packages, canonical, expected):
    baseline = {(entry["name"], entry["version"]) for entry in canonical}
    for entry in packages:
        name, version, arch = (entry[k] for k in ("name", "version", "arch"))
        if arch not in {expected["architecture"], "noarch", "all"}:
            raise ValueError(f"APK architecture does not match the release: {name}")
        abi = [dep for dep in entry.get("depends", []) if re.match(r"^!?kernel(?:$|[<>=~])", dep)]
        if (abi or name.startswith("kmod-")) and abi != [f'kernel={expected["kernel"]}']:
            raise ValueError(f"APK kernel dependency does not match the release: {name}")
        if name != "kernel" and (name, version) not in baseline:
            yield entry


@contextmanager
def package_workspace(root):
    staging = Path(tempfile.mkdtemp(prefix="package.", dir=root))
    fd = os.open(staging, os.O_RDONLY | os.O_DIRECTORY)
    retain = False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (staging / ".jidu6111-owned").touch()
        (staging / ".jidu6111-transient").touch()
        try:
            yield staging
        except BaseException:
            if os.environ.get("KEEP_FAILED") == "1":
                (staging / ".jidu6111-transient").unlink()
                # Only a symlink to the external signing key was created.
                link = staging / "openwrt/private-key.pem"
                if link.is_symlink():
                    link.unlink()
                retain = True
                print(f"Failed package workspace retained at {staging}", file=sys.stderr)
            raise
    finally:
        try:
            if not retain:
                shutil.rmtree(staging)
        finally:
            os.close(fd)


def ec_public_identity(public):
    """Normalize EC public keys for identity comparison, not release fingerprints."""
    return subprocess.check_output(
        ["openssl", "ec", "-pubin", "-inform", "PEM", "-pubout",
         "-conv_form", "uncompressed", "-param_enc", "named_curve", "-outform", "DER"],
        input=public, stderr=subprocess.PIPE)


def verify_builder_digest(expected):
    if digest(Path(__file__)) != expected:
        raise ValueError("Package builder changed during the build")


def profile_variants(args):
    """One exact SDK, one package, two independently published recipes."""
    next_profile = getattr(args, "next_profile", None)
    if next_profile and getattr(args, "also_package", None):
        raise ValueError("Build one AdGuard profile per multi-package collection")
    if not next_profile:
        return [args]
    if (args.package != "adguardhome" or not args.exact_base
            or not args.recipe):
        raise ValueError("Shared profile builds require exact-base AdGuard Home recipes")
    other = copy(args)
    other.recipe, output = next_profile
    other.output = Path(output).absolute()
    other.next_profile = None
    other.also_package = []
    # The shared native dependency configuration must be identical. Only
    # the engine marker may differ between the two materialized snapshots.
    left, right = (validate_external_recipe(Path(path)) for path in (args.recipe, other.recipe))
    if (adguard_common_digest(left) != adguard_common_digest(right)
            or {(left / "engine-profile").read_text().strip(),
                (right / "engine-profile").read_text().strip()} != {"optimized", "experimental"}):
        raise ValueError("Profile recipes must differ only in their engine marker")
    return [args, other]


@contextmanager
def reusable_profile_workspace(root, staging, fingerprint, *, reuse, directory="adguard-sdk-cache", previous=None):
    """Retain one native workspace, not copied compiler trees or fake stamps.

    An incomplete build or changed native inputs invalidates this
    owned cache. Signing identity is handled separately. The package lock serializes all access.
    """
    if not reuse:
        yield staging
        return
    folder = root / directory
    if folder.parent != root:
        folder.parent.mkdir(mode=0o700, exist_ok=True)
        if (folder.parent.is_symlink() or not folder.parent.is_dir()
                or folder.parent.stat().st_uid != os.getuid()
                or folder.parent.stat().st_mode & 0o077):
            raise ValueError("Unrecognized native SDK cache directory")
    owner = folder / ".jidu6111-owned"
    ready = folder / "ready.json"
    if folder.exists() or folder.is_symlink():
        if (folder.is_symlink() or not folder.is_dir() or folder.stat().st_uid != os.getuid()
                or folder.stat().st_mode & 0o077 or not owner.is_file() or owner.is_symlink()):
            raise ValueError("Unrecognized shared native SDK cache")
        if not ready.is_file() or ready.is_symlink() or ready.read_text() != (previous or fingerprint):
            if previous is not None:
                raise ValueError("Selected compatible native SDK changed before reuse")
            shutil.rmtree(folder)
    if not folder.exists():
        folder.mkdir(mode=0o700, parents=True)
        owner.touch()
    else:
        print("Reusing native SDK and compiled dependencies", flush=True)
    ready.unlink(missing_ok=True)
    try:
        yield folder
    except BaseException:
        if os.environ.get("KEEP_FAILED") == "1":
            key_link = folder / "openwrt/private-key.pem"
            if key_link.is_symlink():
                key_link.unlink()
            # Move failed state out of the reusable cache namespace. The
            # outer package workspace retains it for explicit diagnostics.
            folder.rename(staging / "failed-native")
        else:
            shutil.rmtree(folder)
        raise
    else:
        key_link = folder / "openwrt/private-key.pem"
        if key_link.is_symlink():
            key_link.unlink()
        ready.write_text(fingerprint)


def adguard_common_digest(directory, *, application_update=False):
    """Bind the paired recipe except its engine marker.

    For an application-only transition, also ignore numeric APK releases and
    application source patches. All dependencies, source pins, module patches,
    build commands, flags and other recipe files must be identical.
    """
    recipe_tree_digest(directory)
    records = []
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        if ".git" in relative.parts or relative.as_posix() == "engine-profile":
            continue
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            records.append([relative.as_posix(), stat.S_IMODE(mode), None])
            continue
        if application_update and relative.parts[0] == "patches" and path.suffix == ".patch":
            continue
        checksum = digest(path)
        if application_update and relative.as_posix() == "Makefile":
            text = re.sub(r"(?m)^([ \t]*PKG_RELEASE[ \t]*:=[ \t]*)[0-9]+[ \t]*$", r"\g<1>RELEASE", path.read_text())
            checksum = sha256(text.encode()).hexdigest()
        records.append([relative.as_posix(), stat.S_IMODE(path.stat().st_mode), checksum])
    return sha256(json.dumps(records, separators=(",", ":")).encode()).hexdigest()


def writable_recipe_root(directory):
    """The private SDK recipe root is work space, not a packaged directory."""
    mode = stat.S_IMODE(directory.stat().st_mode)
    if mode & 0o700 != 0o700:
        directory.chmod(mode | 0o700)


def write_adguard_profile_marker(target, data, mode):
    """Replace a regular marker atomically, including a read-only marker."""
    # Older cached copies may have inherited a read-only recipe root.
    writable_recipe_root(target.parent)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".engine-profile-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            temporary.chmod(stat.S_IMODE(mode))
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def copy_adguard_profile_marker(destination, incoming):
    """Transfer both bytes and permission mode into a shared SDK recipe.

    Mode-only profile differences must not leave a stale marker and fail the
    strict incoming recipe tree digest after the shared profile transition.
    """
    source = incoming / "engine-profile"
    target = destination / "engine-profile"
    write_adguard_profile_marker(target, source.read_bytes(), source.stat().st_mode)


def adguard_application_update(before, after):
    return (all((path / "engine-profile").is_file()
                and (path / "engine-profile").read_text().strip() in {"optimized", "experimental"}
                for path in (before, after))
            and adguard_common_digest(before, application_update=True)
            == adguard_common_digest(after, application_update=True))


VANTAGE_ASSET_PACKAGES = frozenset({
    "luci-theme-vantage", "luci-app-vantage", "luci-app-vantage-aps",
    "luci-app-vantage-traffic", "luci-app-vantage-tailscale",
})


def vantage_native_contract(name, path, *, sdk=False):
    if name not in VANTAGE_ASSET_PACKAGES:
        return None
    allowed = {"Makefile", "NOTICE", "root", "htdocs", "po", "ucode"}
    recipe_tree_digest(path)
    if any(entry.name not in allowed for entry in path.iterdir()):
        return None
    text = (path / "Makefile").read_text()
    if sdk:
        text = local_luci_original(text) or text
    if not re.search(r"(?m)^PKG_NAME:=" + re.escape(name) + "$", text):
        return None
    if len(re.findall(r"(?m)^PKG_VERSION:=[0-9]+(?:\.[0-9]+)+$", text)) != 1:
        return None
    if len(re.findall(r"(?m)^PKG_RELEASE:=[0-9]+$", text)) != 1:
        return None
    return re.sub(r"(?m)^(PKG_VERSION|PKG_RELEASE):=[0-9.]+$", r"\1:=VERSION", text)


def vantage_asset_update(name, before, after, *, sdk=False):
    left = vantage_native_contract(name, before, sdk=sdk)
    right = vantage_native_contract(name, after)
    return left is not None and left == right


def go_cache_namespace(args, expected):
    """Do not key Go actions on output order or reviewed LuCI asset bytes."""
    inputs = {}
    for name, path in sorted(recipe_overrides(args.package, args.recipe, args.dependency_recipe).items()):
        path = validate_external_recipe(path)
        contract = vantage_native_contract(name, path)
        if contract is not None:
            inputs[name] = sha256(contract.encode()).hexdigest()
        elif name == "adguardhome" and (path / "engine-profile").is_file():
            inputs[name] = adguard_common_digest(path)
        else:
            inputs[name] = recipe_tree_digest(path)
    # The exact base and compiler provenance isolate CGO/host toolchain inputs.
    # Unknown external recipes remain conservatively included, even the primary.
    identity = {"sdk": expected, "recipes": inputs,
                "go": getattr(args, "bootstrap_provenance", None)}
    return expected["build_id"] + "-native-" + sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:24]



def native_cache_group(args, expected, bootstrap, cache):
    """Share the SDK when the complete recipe graph matches.

    The requested package is a native configuration selection, not an SDK
    identity. Different external recipe graphs remain isolated.
    """
    recipes = {}
    for name, path in sorted(recipe_overrides(args.package, args.recipe, args.dependency_recipe).items()):
        directory = validate_external_recipe(path)
        if name == "adguardhome" and (directory / "engine-profile").is_file():
            recipes[name] = adguard_common_digest(directory)
        else:
            recipes[name] = recipe_tree_digest(directory)
    inputs = {"sdk": expected, "archives": args.sdk_artifacts,
              "builder": getattr(args, "native_cache_contract", args.builder_sha256), "host": [os.uname().sysname, os.uname().machine],
              "host_tools": {tool: command(tool, "--version", text=True, env=native_environment())
                             for tool in ("gcc", "ld", "make")},
              "libc": command("getconf", "GNU_LIBC_VERSION", text=True, env=native_environment()),
              "os": digest(Path("/etc/os-release")),
              "preparation": {name: digest(Path(__file__).with_name(name))
                              for name in ("prepare-feeds.sh", "build-space.py")},
              "go_bootstrap": bootstrap, "recipes": recipes,
              "downloads": str(cache)}
    fingerprint = json.dumps(inputs, sort_keys=True)
    group = sha256(fingerprint.encode()).hexdigest()[:24]
    return fingerprint, f"package-sdk-cache/{group}"


def select_native_cache(root, fingerprint, directory, args, *, paired=False):
    """Find an exact or narrowly compatible AdGuard group without moving it.

    Native tools embed absolute workspace paths. Keep the original directory
    and invalidate its readiness before any native package-only transition.
    Called only while the package-root lock is held.
    """
    parent = root / "package-sdk-cache"
    if not parent.is_dir() or parent.is_symlink():
        return directory, None
    wanted = json.loads(fingerprint)
    application = (paired and args.package == "adguardhome" and args.recipe
                   and set(wanted["recipes"]) == {"adguardhome"})
    exact = []
    compatible = []
    for folder in sorted(parent.iterdir()):
        if (not re.fullmatch(r"[a-f0-9]{24}", folder.name) or folder.is_symlink()
                or not folder.is_dir() or folder.stat().st_uid != os.getuid()
                or folder.stat().st_mode & 0o077):
            continue
        owner, ready = folder / ".jidu6111-owned", folder / "ready.json"
        if any(p.is_symlink() or not p.is_file() or p.stat().st_uid != os.getuid()
               for p in (owner, ready)):
            continue
        try:
            previous = ready.read_text()
            if previous == fingerprint:
                exact.append((str(folder.relative_to(root)), previous))
                continue
            old = json.loads(previous)
            if not isinstance(old, dict):
                continue
            old_recipes = old.get("recipes", {})
            new_recipes = wanted["recipes"]
            if ("adguardhome" in old_recipes and "adguardhome" in new_recipes
                    and {k: v for k, v in old.items() if k != "recipes"}
                    == {k: v for k, v in wanted.items() if k != "recipes"}
                    and {k: v for k, v in old_recipes.items() if k != "adguardhome"}
                    == {k: v for k, v in new_recipes.items() if k != "adguardhome"}):
                source = folder / "openwrt"
                existing = (source / package_recipe(source, "adguardhome")).resolve(strict=True)
                if (existing.is_relative_to((folder / "recipes").resolve())
                        or existing.is_relative_to((source / "package").resolve())):
                    if ((existing / "engine-profile").is_file()
                            and recipe_tree_digest(existing) == old_recipes["adguardhome"]
                            and adguard_common_digest(existing) == new_recipes["adguardhome"]):
                        compatible.append((str(folder.relative_to(root)), previous))
                        continue
            changed = {name for name in new_recipes if old_recipes.get(name) != new_recipes[name]}
            if (changed and changed <= VANTAGE_ASSET_PACKAGES
                    and set(old_recipes) == set(new_recipes)
                    and {k: v for k, v in old.items() if k != "recipes"}
                    == {k: v for k, v in wanted.items() if k != "recipes"}):
                source = folder / "openwrt"
                overrides = recipe_overrides(args.package, getattr(args, "recipe", None),
                                             getattr(args, "dependency_recipe", []))
                def eligible(name):
                    existing = (source / package_recipe(source, name)).resolve(strict=True)
                    incoming = overrides[name]
                    return ((existing.is_relative_to((folder / "recipes").resolve())
                             or existing.is_relative_to((source / "package").resolve()))
                            and sdk_recipe_matches(existing, old_recipes[name])
                            and recipe_tree_digest(incoming) == new_recipes[name]
                            and vantage_asset_update(name, existing, incoming, sdk=True))
                if all(eligible(name) for name in changed):
                    compatible.append((str(folder.relative_to(root)), previous))
                    continue
            if not application:
                continue
            if (not isinstance(old, dict) or set(old.get("recipes", {})) != {"adguardhome"}
                    or {k: v for k, v in old.items() if k != "recipes"}
                    != {k: v for k, v in wanted.items() if k != "recipes"}):
                continue
            marker = folder / "selected-package"
            if marker.is_symlink() or marker.read_text() != "adguardhome":
                continue
            source = folder / "openwrt"
            existing = (source / package_recipe(source, "adguardhome")).resolve(strict=True)
            if not (existing.is_relative_to((folder / "recipes").resolve())
                    or existing.is_relative_to((source / "package").resolve())):
                continue
            if adguard_common_digest(existing) != old["recipes"]["adguardhome"]:
                continue
            if adguard_application_update(existing, Path(args.recipe)):
                compatible.append((str(folder.relative_to(root)), previous))
        except (OSError, ValueError, KeyError):
            # Unrecognized or incomplete groups are not compatibility witnesses.
            continue
    if exact:
        return next((item for item in exact if item[0] == directory), exact[0])
    if compatible:
        # Never rename a populated SDK or forge native preparation stamps.
        selected = max(compatible, key=lambda item: (root / item[0] / "ready.json").stat().st_mtime_ns)
        print("Reusing native SDK for a verified application recipe transition", flush=True)
        return selected
    return directory, None


def selected_native_version(source, name):
    """Read the selected package's version from native OpenWrt metadata."""
    text = (source / "tmp/.packageinfo").read_text()
    versions = []
    active = False
    for line in text.splitlines():
        if line.startswith(("Source-Makefile: ", "Package: ")):
            active = line == f"Package: {name}"
        elif active and line.startswith("Version: "):
            versions.append(line.removeprefix("Version: "))
    if len(versions) != 1:
        raise ValueError("Ambiguous native package version")
    return versions[0]


def retire_superseded_package_groups(root, native, fingerprint, args, variants, lock_fd):
    """Retire older generated groups only after a verified replacement feed.

    Scope this to one explicitly overridden application on the same exact
    SDK and host graph. Qualification, downgrades, other packages, different
    firmware bases and signed output feeds are not cleanup candidates.
    """
    if getattr(args, "qualification_public_key", None) or os.environ.get("KEEP_SUPERSEDED") == "1":
        return
    wanted = json.loads(fingerprint)
    if set(wanted["recipes"]) != {args.package} or not args.recipe:
        return
    if args.package == "adguardhome" and len(variants) != 2:
        return
    versions = [variant.verified_version for variant in variants]
    for folder in sorted((root / "package-sdk-cache").iterdir()):
        if (folder == native or folder.is_symlink() or not folder.is_dir()
                or not re.fullmatch(r"[a-f0-9]{24}", folder.name)
                or folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077):
            continue
        try:
            ready = folder / "ready.json"
            marker = folder / "selected-package"
            if any(p.is_symlink() or not p.is_file() for p in (ready, marker, folder / ".jidu6111-owned")):
                continue
            previous = ready.read_text()
            old = json.loads(previous)
            if (not isinstance(old, dict) or set(old.get("recipes", {})) != {args.package}
                    or {k: v for k, v in old.items() if k != "recipes"}
                    != {k: v for k, v in wanted.items() if k != "recipes"}
                    or marker.read_text() != args.package):
                continue
            source = folder / "openwrt"
            existing = (source / package_recipe(source, args.package)).resolve(strict=True)
            if not (existing.is_relative_to((folder / "recipes").resolve())
                    or existing.is_relative_to((source / "package").resolve())):
                continue
            actual = (adguard_common_digest(existing) if args.package == "adguardhome"
                      and (existing / "engine-profile").is_file() else recipe_tree_digest(existing))
            if actual != old["recipes"][args.package]:
                continue
            apk = native / "openwrt/staging_dir/host/bin/apk"
            if args.package == "adguardhome":
                # A single selected native version cannot describe both retained
                # engine trees. Unknown or incomplete paired state stays intact.
                record = folder / "verified-profiles.json"
                if record.is_symlink() or not record.is_file():
                    continue
                old_versions = json.loads(record.read_text())
                if not isinstance(old_versions, dict) or set(old_versions) != {"o", "x"}:
                    continue
                pairs = []
                for engine in ("o", "x"):
                    old_version = old_versions[engine]
                    targets = [v for v in versions if re.fullmatch(r".+" + engine + r"-r[0-9]+", v)]
                    if not isinstance(old_version, str) or not re.fullmatch(r".+" + engine + r"-r[0-9]+", old_version) or len(targets) != 1:
                        break
                    pairs.append((old_version, targets[0]))
                if len(pairs) != 2:
                    continue
            else:
                pairs = [(selected_native_version(source, args.package), versions[0])]
            if any(command(apk, "version", "-t", before, after, text=True).strip() != "<"
                   for before, after in pairs):
                continue
            prune_package_cache(root, apply=True, group=folder.name, held_lock=lock_fd,
                                expected_ready=previous)
            print(f"Retired superseded native {args.package} cache: {folder.name}", flush=True)
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
            print(f"Keeping native cache {folder.name}: {error}", file=sys.stderr)



def clear_packaged_outputs(source):
    for pattern in ("*.apk", "packages.adb"):
        for path in (source / "bin").rglob(pattern):
            path.unlink()


def native_selection_changed(native, package):
    marker = native / "selected-package"
    if marker.is_symlink():
        raise ValueError("Invalid native package selection marker")
    return not marker.is_file() or marker.read_text() != package


def reset_signed_outputs(source, public):
    """A new output signer requires native repackaging, not recompilation."""
    marker = source.parent / "apk-signer"
    identity = sha256(ec_public_identity(public)).hexdigest()
    if marker.is_symlink():
        raise ValueError("Invalid APK signer cache marker")
    if not marker.is_file() or marker.read_text() != identity:
        clear_packaged_outputs(source)
        marker.write_text(identity)
        print("Packaging for the requested signer; compiled SDK state retained", flush=True)


def external_go_bootstrap(path):
    """Use OpenWrt's native external-bootstrap option, not forged host stamps."""
    if path is None:
        return None
    root = Path(path).resolve(strict=True)
    if (not re.fullmatch(r"/[A-Za-z0-9_./+@-]+", str(root))
            or not (root / "src").is_dir() or not (root / "pkg").is_dir()):
        raise ValueError("Select a complete Linux Go bootstrap tree")
    binary = root / "bin/go"
    env = dict(native_environment(), GOENV="off", GOTOOLCHAIN="local", GOROOT=str(root))
    version = subprocess.check_output([binary, "version"], env=env, text=True).strip()
    if not re.fullmatch(r"go version go[0-9.]+ linux/(amd64|arm64)", version):
        raise ValueError("Select a working precompiled Linux Go distribution")
    # Include the compiler, its sources and tool executables in the cache
    # identity, using the same content+mode hashing as recipe provenance.
    records = []
    for file in sorted(root.rglob("*")):
        if file.is_symlink():
            raise ValueError("Go bootstrap tree must not contain symlinks")
        if file.is_file():
            records.append((file.relative_to(root).as_posix(), file.stat().st_mode & 0o777, digest(file)))
    return {"root": str(root), "version": version,
            "tree_sha256": sha256(json.dumps(records, separators=(",", ":")).encode()).hexdigest()}


# Exact official host archive and reviewed native recipe revision. Do not
# silently substitute a newer Go release or bypass an unknown patched recipe.
def prebuilt_go_pin():
    return json.loads((Path(__file__).resolve().parents[1] / "sources/prebuilt-go.json").read_text())


PREBUILT_GO_RECIPE_ADDITION = """
# JIDU6111: verified official host distribution, native installation retained.
ifneq ($(JIDU6111_PREBUILT_GO_ROOT),)
$(eval $(call GoCompiler/AddProfile,$(HOST_GO_PROFILE_ID),$(JIDU6111_PREBUILT_GO_ROOT),$(HOST_GO_PREFIX),$(HOST_GO_VERSION_ID),$(GO_HOST_OS_ARCH)))
define Host/Prepare
\t@test -x $(JIDU6111_PREBUILT_GO_ROOT)/bin/go
endef
define Host/Compile
\t$(JIDU6111_PREBUILT_GO_ROOT)/bin/go version
\t@echo "Using verified official prebuilt Go 1.27.4 (no host compiler bootstrap)"
endef
endif
"""


def prepare_prebuilt_go(cache):
    """Bind the verified host distribution and the native recipe contract."""
    pin = prebuilt_go_pin()
    root = acquire_go(cache, pin)
    provenance = external_go_bootstrap(root)
    if provenance["version"] != "go version " + pin["version"] + " linux/amd64":
        raise ValueError("Official Go binary version mismatch")
    return provenance | {"mode": "official-prebuilt-final", "archive_sha256": pin["sha256"],
                         "recipe_sha256": pin["recipe"], "version_mk_sha256": pin["version_mk"],
                         "bootstrap_recipe_sha256": pin["bootstrap_recipe"],
                         "helper_sha256": pin["helpers"],
                         "integration_sha256": sha256(PREBUILT_GO_RECIPE_ADDITION.encode()).hexdigest()}


def prebuilt_go_recipe(recipes, provenance, *, warm, temporary_dir=None):
    """Keep native preparation/installation, importing only the reviewed host Go."""
    root = recipes / "feeds/packages/lang/golang"
    pin = prebuilt_go_pin()
    recipe = root / "golang1.27/Makefile"
    bootstrap = root / "golang-bootstrap/Makefile"
    version = root / "golang-version.mk"
    if (digest(version) != pin["version_mk"] or digest(bootstrap) != pin["bootstrap_recipe"]
            or any(digest(root / name) != checksum for name, checksum in pin["helpers"].items())
            or any((root / name / "patches").exists() for name in ("golang1.27", "golang-bootstrap"))):
        raise ValueError("Prebuilt Go is not qualified for these native recipes")
    needle = "include ../golang-version.mk\n"
    addition = PREBUILT_GO_RECIPE_ADDITION
    original = recipe.read_text()
    if warm or addition in original:
        if original.count(addition) != 1 or sha256(original.replace(addition, "").encode()).hexdigest() != pin["recipe"]:
            raise ValueError("Cached prebuilt Go recipe changed")
    else:
        if digest(recipe) != pin["recipe"] or original.count(needle) != 1:
            raise ValueError("Prebuilt Go native install contract changed")
        atomic_text(recipe, original.replace(needle, needle + addition), mode=recipe.stat().st_mode & 0o777,
                    temporary_dir=temporary_dir)


@contextmanager
def locked_downloads(cache):
    fd = os.open(cache, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


def batch_outputs(args):
    """Additional requested packages share the primary recipe graph."""
    if hasattr(args, "validated_outputs"):
        result = []
        for name, output in args.validated_outputs:
            item = copy(args)
            item.package, item.output = name, output
            result.append(item)
        return result
    extra = getattr(args, "also_package", None) or []
    if extra and not args.exact_base:
        raise ValueError("Batch selection requires exact-base")
    result = [args]
    for name, output in sorted(extra):
        item = copy(args)
        item.package = name
        path = Path(output).absolute()
        item.output = path.parent.resolve(strict=True) / path.name
        result.append(item)
    names = [item.package for item in result]
    if len(set(names)) != len(names) or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", name) for name in names):
        raise ValueError("Batch package names must be valid and distinct")
    return result


def supplemental_ccache(root, cache):
    """Use the same native Make overrides as the firmware build."""
    default = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "jidu6111/ccache"
    path = Path(os.environ.get("JIDU6111_CCACHE_DIR") or default).resolve()
    project = Path(__file__).resolve().parents[1]
    if (path == Path("/") or not re.fullmatch(r"/[A-Za-z0-9_./+-]+", str(path))
            or any(path.is_relative_to(other) or other.is_relative_to(path)
                   for other in (root.resolve(), cache.resolve(), project))):
        raise ValueError("Compiler cache must be separate from checkout, build root and downloads")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.is_dir() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
        raise ValueError("Compiler cache must be owned and not writable by other accounts")
    return path, ("CONFIG_CCACHE=y", f"CONFIG_CCACHE_DIR={path}", "CCACHE_BASEDIR=",
                  "CCACHE_MAXSIZE=" + os.environ.get("CCACHE_MAXSIZE", "4Gi"))


def compile_package(args):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", args.package):
        raise ValueError("Select a valid OpenWrt package name")
    variants = profile_variants(args)
    builder_sha256 = digest(Path(__file__))
    for variant in variants:
        variant.builder_sha256 = builder_sha256
        variant.native_cache_contract = NATIVE_CACHE_CONTRACT
        overrides = recipe_overrides(variant.package, variant.recipe, variant.dependency_recipe)
        variant.recipe_provenance = {name: recipe_provenance(path) for name, path in sorted(overrides.items())}
        if not re.fullmatch(r"[1-9][0-9]{0,2}", variant.jobs):
            raise ValueError("JOBS must be a positive integer below 1000")
        variant.output = variant.output.parent.resolve(strict=True) / variant.output.name
        if variant.output.exists() or variant.output.is_symlink() or not variant.output.parent.is_dir():
            raise ValueError("OUTPUT must name a new directory under an existing parent")
    outputs = []
    for variant in variants:
        resolved = batch_outputs(variant)
        for item in resolved:
            if item.output.exists() or item.output.is_symlink() or not item.output.parent.is_dir():
                raise ValueError("OUTPUT must name a new directory under an existing parent")
        variant.validated_outputs = tuple((item.package, item.output) for item in resolved)
        outputs.extend(resolved)
    if len({v.output for v in outputs}) != len(outputs):
        raise ValueError("Package outputs must be distinct")
    bootstrap = external_go_bootstrap(getattr(args, "go_bootstrap", None) or os.environ.get("JIDU6111_GO_BOOTSTRAP"))
    use_prebuilt = getattr(args, "prebuilt_go", False) or os.environ.get("JIDU6111_PREBUILT_GO") == "1"
    if use_prebuilt and bootstrap:
        raise ValueError("Choose either prebuilt final Go or external bootstrap")
    for variant in variants:
        variant.bootstrap_provenance = bootstrap
    key = args.key.resolve(strict=True)
    if not key.is_file() or key.stat().st_mode & 0o077:
        raise ValueError("Use a private EC signing key (chmod 600)")
    subprocess.run(["openssl", "ec", "-in", key, "-passin", "pass:", "-check", "-noout"],
                   check=True, capture_output=True)
    public = command("openssl", "pkey", "-in", key, "-passin", "pass:", "-pubout")
    qualification_key = getattr(args, "qualification_public_key", None)
    canonical_public = qualification_key.read_bytes() if qualification_key else public
    if qualification_key and (not args.exact_base or
                              ec_public_identity(canonical_public) == ec_public_identity(public)):
        raise ValueError("Qualification requires --exact-base and a distinct test signing key")
    for variant in variants:
        variant.canonical_public = canonical_public
    root = build_root()
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("The build root must be private (chmod 700)")
    if not re.fullmatch(r"/[A-Za-z0-9_./+-]+", str(root)):
        raise ValueError("Choose a simple Linux path for the package workspace")
    for path in (key, *(v.output for v in outputs), *(p.resolve() for v in variants for p in recipe_overrides(v.package, v.recipe, v.dependency_recipe).values())):
        if path.is_relative_to(root):
            relative = path.relative_to(root).parts
            if relative and (relative[0] in ("current", "adguard-sdk-cache", "package-sdk-cache") or relative[0].startswith(("build.", "package."))):
                raise ValueError("Signing keys and supplemental output must stay outside disposable build workspaces")
    with (root / "package.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not getattr(args, "exact_base", False):
            cleanup(root, apply=True, automatic=True)
        cache = package_download_cache(root)
        with package_workspace(root) as staging:
            local = getattr(args, "local_base", None)
            if local:
                if not args.exact_base or args.tag:
                    raise ValueError("Local unpublished builds require --exact-base and no --tag")
                local = local.resolve(strict=True)
                document = verify_local(local)
                if document["build"]["key_sha256"] != sha256(canonical_public).hexdigest():
                    raise ValueError("Local base signing identity differs from the requested key")
                manifest = local / MANIFEST
                feed = safe_file(local, document["build"]["feed"])
                tag = "local-unpublished-" + identity(document)["build_id"]
            else:
                tag, manifest, document, feed = resolve_release(
                    GitHub(REPO), args.channel, args.tag, staging, key_sha256=sha256(canonical_public).hexdigest(),
                    asset_cache=cache / "release-assets")
            expected = identity(document)
            if args.output.exists() or args.output.is_symlink() or not args.output.parent.is_dir():
                raise ValueError("OUTPUT must name a new directory under an existing parent")
            sdk = root / "sdk" / expected["build_id"]
            if not sdk.exists():
                if getattr(args, "exact_base", False):
                    raise ValueError("Exact-base qualification requires the retained matching SDK; no firmware reconstruction")
                launcher = Path(__file__).with_name("build-firmware.sh")
                project = launcher.resolve().parents[1]
                commit = expected["source_commit"]
                if not re.fullmatch(r"[0-9a-f]{40}", commit):
                    raise ValueError("Invalid release source commit")
                if subprocess.run(["git", "-C", project, "cat-file", "-e", f"{commit}^{{commit}}"],
                                  capture_output=True).returncode:
                    subprocess.run(["git", "-C", project, "fetch", "--no-tags",
                                    f"https://github.com/{REPO}.git", commit], check=True)
                reconstruction = staging / "reconstructed"
                subprocess.run(["bash", launcher, "--commit", expected["source_commit"], "--output", reconstruction,
                                "--signing-key", key, "--jobs", args.jobs, "--verbosity", args.verbosity, "--package-metadata", manifest], check=True)
                with sdk_lock(sdk.parent):
                    # A release build may have produced the same SDK meanwhile.
                    if not sdk.exists():
                        (reconstruction / expected["build_id"]).rename(sdk)
            check_sdk(sdk, expected)
            for variant in variants:
                variant.sdk_artifacts = json.loads(safe_file(sdk, "identity.json").read_text())["artifacts"]
            archive_bytes = sum((sdk / name).stat().st_size for name in ("sdk.tar.zst", "recipes.tar.zst"))
            if shutil.disk_usage(staging).free < 2 * 1024**3 + archive_bytes:
                print("Space advisory: SDK extraction may require additional disk space; live reserve protection remains active.",
                      file=sys.stderr)
            buildinfo = json.loads(safe_file(manifest.parent, document["build"]["buildinfo"]).read_text())
            installed = buildinfo["installed_packages"]
            if installed["dual-band"] != installed["wcss-off"]:
                raise ValueError("The release radio profiles have different package inventories")
            if getattr(args, "exact_base", False) and any(item.package in installed["dual-band"] for item in outputs):
                raise ValueError("Exact-base qualification cannot replace an installed base package")
            if use_prebuilt:
                with locked_downloads(cache):
                    bootstrap = prepare_prebuilt_go(cache)
                for variant in variants:
                    variant.bootstrap_provenance = bootstrap
            fingerprint, directory = native_cache_group(args, expected, bootstrap, cache)
            # Ordinary matching supplemental builds and isolated test builds
            # share native objects. Base-package upgrades remain disposable.
            reuse = args.package not in installed["dual-band"]
            previous = None
            if reuse:
                directory, previous = select_native_cache(root, fingerprint, directory, args, paired=len(variants) == 2)
            # Verify inputs outside the native cache transaction. A corrupt
            # feed, changed recipe or insufficient disk must not destroy a
            # still-ready native workspace before any mutation.
            canonical = preflight_supplement(variants, staging, feed, cache)
            with locked_downloads(cache) as download_fd, reusable_profile_workspace(
                    root, staging, fingerprint, reuse=reuse, directory=directory, previous=previous) as native:
                build_supplement(args, sdk, staging, tag, expected, feed, key, public,
                                 installed=installed["dual-band"], variants=variants, native=native,
                                 shared=reuse, download_fd=download_fd, canonical=canonical)
                if reuse and args.package == "adguardhome":
                    record = native / "verified-profiles.json"
                    record.unlink(missing_ok=True)
                    if len(variants) == 2:
                        record.write_text(json.dumps({
                            re.fullmatch(r".+([ox])-r[0-9]+", v.verified_version)[1]: v.verified_version
                            for v in variants}, sort_keys=True))
            if reuse and not getattr(args, "also_package", None):
                # The ready marker and verified output feeds now exist. Cleanup
                # cannot affect a failed build or an isolated qualification.
                try:
                    retire_superseded_package_groups(root, native, fingerprint, args, variants, lock.fileno())
                except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
                    print(f"Supplement built; cache retirement skipped: {error}", file=sys.stderr)


def compile_collection(args):
    """Publish a complete batch with a single same-filesystem rename."""
    target = args.collection_output
    target = target.parent.resolve(strict=True) / target.name
    if target.exists() or target.is_symlink():
        raise ValueError("Collection output must be a new directory")
    if not getattr(args, "also_package", None) or not args.exact_base:
        raise ValueError("Collection output requires an exact-base multi-package build")
    def child(path):
        path = Path(path).absolute()
        if path.parent != target or path.name in {"", ".", ".."}:
            raise ValueError("Each output must be an immediate child of the new collection")
        return path.name
    primary = child(args.output)
    extras = [(name, child(path)) for name, path in args.also_package]
    second = None if not args.next_profile else (args.next_profile[0], child(args.next_profile[1]))
    names = [primary, *(name for _, name in extras), *([second[1]] if second else [])]
    if len(set(names)) != len(names):
        raise ValueError("Collection output names must be distinct")
    root = build_root().resolve()
    if target.is_relative_to(root) and target.relative_to(root).parts[0] in {"current", "package-sdk-cache", "adguard-sdk-cache", "sdk"}:
        raise ValueError("Collection cannot be stored in native build state")
    with tempfile.TemporaryDirectory(prefix=".jidu-collection-", dir=target.parent) as directory:
        result = Path(directory) / "collection"
        result.mkdir(mode=0o700)
        build = copy(args)
        build.output = result / primary
        build.also_package = [(name, str(result / path)) for name, path in extras]
        if second:
            build.next_profile = (second[0], str(result / second[1]))
        compile_package(build)
        if set(p.name for p in result.iterdir()) != set(names):
            raise ValueError("Verified collection output inventory differs")
        subprocess.run(["mv", "-nT", "--", result, target], check=True)
        if result.exists():
            raise ValueError("Collection output appeared during build")
    print(f"Complete verified collection at {target}", flush=True)


def oom_kill_count(path=Path("/proc/vmstat")):
    """Linux cumulative OOM kills, or None when evidence is unavailable."""
    try:
        for line in path.read_text().splitlines():
            if line.startswith("oom_kill "):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def retry_after_oom(error, jobs, retry_jobs, before, after):
    # Make normally reports 2 when a compiler was killed; the space guard
    # also propagates SIGKILL as 137. Never retry ordinary deterministic,
    # lock, disk-reserve or interrupted-command errors without OOM evidence.
    return (retry_jobs is not None and int(retry_jobs) < int(jobs)
            and error.returncode in (2, 137)
            and before is not None and after is not None and after > before)


def native_environment():
    """Keep absolute shell-safe PATH entries for OpenWrt recipe expansion."""
    env = os.environ.copy()
    entries = env.get("PATH", os.defpath).split(os.pathsep)
    # In particular, WSL imports Windows paths with spaces and parentheses.
    # Some native package recipes interpolate PATH without shell quoting.
    env["PATH"] = os.pathsep.join(entry for entry in entries
                                 if re.fullmatch(r"/[A-Za-z0-9_./+@%=-]+", entry))
    if not env["PATH"]:
        raise ValueError("No usable absolute Linux directories in PATH")
    return env


def normalize_sdk_origins(source):
    """SDK linked-feed recipes live outside TOPDIR; keep APK origins portable."""
    # SOURCE is also used by native metadata/Kconfig and must stay untouched.
    path = source / "include/package-pack.mk"
    original = '--info "origin:$(SOURCE)"'
    replacement = '--info "origin:$(patsubst $(abspath $(TOPDIR)/../recipes)/%,recipes/%,$(SOURCE))"'
    text = path.read_text()
    if text.count(original) != 1:
        raise ValueError("Unsupported SDK package origin definition")
    path.write_text(text.replace(original, replacement))


def preflight_supplement(variants, staging, feed, cache):
    for variant in variants:
        verify_builder_digest(variant.builder_sha256)
        overrides = recipe_overrides(variant.package, variant.recipe, variant.dependency_recipe)
        if variant.recipe_provenance != {name: recipe_provenance(path) for name, path in sorted(overrides.items())}:
            raise ValueError("Recipe provenance changed before SDK compilation")
    check_space = ["python3", "-B", Path(__file__).with_name("build-space.py"),
                   "--path", staging, "--path", cache, "--check"]
    subprocess.run(check_space, check=True)
    canonical = staging / "canonical"
    extract_feed(feed, canonical)
    # Extraction consumes space too. Refuse before invalidating ready.json
    # if the feed has taken either filesystem below its live reserve.
    subprocess.run(check_space, check=True)
    return canonical


def build_supplement(args, sdk, staging, tag, expected, feed, key, public, *, installed, variants=None, native=None, shared=False, download_fd=None, canonical=None):
    variants = variants or [args]
    if len(variants) > 1 and getattr(args, "also_package", None):
        raise ValueError("Build one AdGuard profile per multi-package collection")
    native = native or staging
    source, recipes = native / "openwrt", native / "recipes"
    warm = source.is_dir()
    if warm:
        if not recipes.is_dir():
            raise ValueError("Incomplete native SDK cache")
    else:
        source.mkdir()
        recipes.mkdir()
        for name, directory, options in (("sdk.tar.zst", source, ["--strip-components=1"]),
                                         ("recipes.tar.zst", recipes, [])):
            subprocess.run(["python3", "-B", Path(__file__).with_name("build-space.py"),
                            "--path", directory, "--", "tar", "--zstd", "-xf", sdk / name,
                            "-C", directory, *options], check=True)
        restore_luci_versions(recipes)
        restore_external_toolchain(source, recipes)
        restore_go_defaults(source)
        if shared or getattr(args, "exact_base", False):
            normalize_sdk_origins(source)
        # The native SDK ships modules.builtin but the virtual kernel recipe also reads modinfo.
        for builtin in recipes.glob("build_dir/target-*/linux-qualcommbe_ipq95xx/linux-*/modules.builtin.modinfo"):
            shutil.move(builtin, source / builtin.relative_to(recipes))
        feeds = [f"src-link base {recipes / 'package'}"]
        feeds += [f"src-link {path.name} {path}" for path in sorted((recipes / "feeds").iterdir())]
        (source / "feeds.conf").write_text("\n".join(feeds) + "\n")
    root = build_root()
    cache = package_download_cache(root)
    if warm:
        if (source / "dl").resolve() != cache:
            raise ValueError("Cached SDK download path changed; rebuild the cache")
    else:
        (source / "dl").rmdir()
        (source / "dl").symlink_to(cache, target_is_directory=True)
    if (source / "private-key.pem").is_symlink():
        (source / "private-key.pem").unlink()
    (source / "private-key.pem").symlink_to(key)
    native_public = args.canonical_public if shared else public
    public_path = source / "public-key.pem"
    if not public_path.is_file() or public_path.read_bytes() != native_public:
        public_path.write_bytes(native_public)
    if shared:
        reset_signed_outputs(source, public)

    env = native_environment()
    env.pop("JIDU6111_PREBUILT_GO_ROOT", None)
    ccache_path, ccache_args = None, ()
    if getattr(args, "ccache", False):
        ccache_path, ccache_args = supplemental_ccache(root, cache)
        for key_name in tuple(env):
            if key_name.startswith("CCACHE_"):
                env.pop(key_name)

    def run(*arguments):
        subprocess.run(arguments, cwd=source, env=env, umask=0o022, check=True,
                       pass_fds=() if download_fd is None else (download_fd,))

    def prepare_feeds():
        # Archived native downstream recipes include native LuCI/Go helpers.
        # Make those feed links available before scanning jidu; keep the
        # downstream recipes authoritative over the stock overlapping names.
        if (recipes / "feeds/jidu").is_dir():
            run("./scripts/feeds", "update", "packages", "luci")
        run("./scripts/feeds", "update", "-a")
        if (recipes / "feeds/jidu").is_dir():
            run("./scripts/feeds", "install", "-a", "-p", "jidu")
        run("./scripts/feeds", "install", "-a")
        run("bash", Path(__file__).with_name("prepare-feeds.sh"), "--exclude-conflicts", source)

    prebuilt = (args.bootstrap_provenance or {}).get("mode") == "official-prebuilt-final"
    if prebuilt:
        if any(name.startswith("golang") for variant in variants for name in recipe_overrides(variant.package, variant.recipe, variant.dependency_recipe)):
            raise ValueError("Prebuilt Go cannot be combined with external Go compiler recipes")
        prebuilt_go_recipe(recipes, args.bootstrap_provenance, warm=warm)
        env["JIDU6111_PREBUILT_GO_ROOT"] = args.bootstrap_provenance["root"]
    if not warm:
        prepare_feeds()
    # Go already checks action content, compiler and flags. The exact SDK
    # identity isolates its CGO objects from other toolchains.
    go_namespace = go_cache_namespace(args, expected)
    go_cache = cache / "go-build" / go_namespace
    go_cache.mkdir(parents=True, exist_ok=True)
    cache_arg = f"GO_BUILD_CACHE_DIR={go_cache}"
    if canonical is None:
        canonical = staging / "canonical"
        extract_feed(feed, canonical)
    previous = warm
    batch = bool(getattr(args, "also_package", None))
    pending = []
    for i, variant in enumerate(variants):
        print(f"Building {variant.package} recipe {variant.recipe} in {source}", flush=True)
        verify_builder_digest(variant.builder_sha256)
        if previous and not shared:
            recipe = package_recipe(source, variant.package)
            run("make", cache_arg, f"{recipe}/clean")
            for path in (source / "bin").rglob(f"{variant.package}-*.apk"):
                # AdGuard Home has one output package; never remove unrelated
                # dependencies or publish the previous engine's artifact.
                path.unlink()
        external_recipes = recipe_overrides(variant.package, variant.recipe, variant.dependency_recipe)
        if variant.recipe_provenance != {name: recipe_provenance(path) for name, path in sorted(external_recipes.items())}:
            raise ValueError("Recipe provenance changed before SDK compilation")
        if external_recipes:
            run("make", "prepare-tmpinfo")
            overrides = unique_recipe_overrides(source, external_recipes)
            refresh = False
            for name, path in overrides.items():
                existing = package_recipe(source, name, allow_missing=True)
                destination = (source / existing).resolve() if existing else None
                # For the second profile the complete recipe differs only by
                # engine-profile. Native metadata is regenerated by defconfig;
                # the linked feed list/dependency graph has not changed.
                if shared and destination is not None and sdk_recipe_matches(destination, variant.recipe_provenance[name]["tree_sha256"]):
                    continue
                if shared and previous and name == "adguardhome" and destination is not None and (destination / "engine-profile").is_file():
                    if adguard_common_digest(destination) == adguard_common_digest(Path(path)):
                        copy_adguard_profile_marker(destination, Path(path))
                        (destination / "Makefile").touch()
                        if recipe_tree_digest(destination) != variant.recipe_provenance[name]["tree_sha256"]:
                            raise ValueError("Shared profile recipe mismatch")
                    elif adguard_application_update(destination, Path(path)):
                        # Native clean both old engine-specific application trees
                        # before replacing patches/release. Keep SDK, dependencies
                        # and Go's content-addressed action/module caches.
                        marker = destination / "engine-profile"
                        original = marker.read_bytes()
                        original_mode = marker.stat().st_mode
                        try:
                            for engine in ("optimized", "experimental"):
                                write_adguard_profile_marker(marker, (engine + "\n").encode(), original_mode)
                                (destination / "Makefile").touch()
                                run("make", cache_arg, f"{existing}/clean")
                        finally:
                            write_adguard_profile_marker(marker, original, original_mode)
                        replace_recipe(source, recipes, name, path,
                                       expected_digest=variant.recipe_provenance[name]["tree_sha256"])
                    else:
                        raise ValueError("Incompatible shared AdGuard recipe; use its own native cache group")
                    for old in (source / "bin").rglob("adguardhome-*.apk"):
                        old.unlink()
                else:
                    if shared and warm and destination is not None and vantage_asset_update(name, destination, Path(path), sdk=True):
                        run("make", cache_arg, f"{existing}/clean")
                        # Native package outputs can contain translations and
                        # split packages. Regenerate APKs, not unrelated objects.
                        clear_packaged_outputs(source)
                    refresh |= existing is not None
                    replace_recipe(source, recipes, name, path,
                                   expected_digest=variant.recipe_provenance[name]["tree_sha256"])
            if refresh:
                prepare_feeds()
        requested = batch_outputs(variant)
        # A paired batch keeps the first profile's complete configuration.
        # Only the second AdGuard application target is compiled/exported.
        configured = batch_outputs(args) if len(variants) == 2 else requested
        symbols = [f"CONFIG_PACKAGE_{item.package}" for item in configured]
        selection = "\n".join(sorted(item.package for item in configured))
        selection_changed = shared and native_selection_changed(native, selection)
        if selection_changed:
            # Reuse native objects, never APKs produced for a different
            # effective package configuration. Make decides which dependencies
            # need rebuilding or repackaging.
            clear_packaged_outputs(source)
        if not previous or (i == 0 and not shared) or selection_changed:
            (source / ".config").write_text(
                f"# CONFIG_ALL is not set\n# CONFIG_ALL_KMODS is not set\n"
                f"# CONFIG_ALL_NONSHARED is not set\nCONFIG_SIGNED_PACKAGES=y\n"
                "CONFIG_SIGN_EACH_PACKAGE=y\n" + "".join(f"{symbol}=m\n" for symbol in symbols)
                + ("# CONFIG_AUTOREMOVE is not set\n# CONFIG_AUTOREBUILD is not set\n" if shared else ""))
            if variant.bootstrap_provenance:
                with (source / ".config").open("a") as config_file:
                    config_file.write('# CONFIG_GOLANG_BUILD_BOOTSTRAP is not set\n'
                                      f'CONFIG_GOLANG_EXTERNAL_BOOTSTRAP_ROOT="{variant.bootstrap_provenance["root"]}"\n')
        run("make", "defconfig")
        config = (source / ".config").read_text().splitlines()
        if any(not ({f"{symbol}=m", f"{symbol}=y"} & set(config)) for symbol in symbols):
            raise ValueError("A requested package cannot be selected with this SDK")
        if variant.bootstrap_provenance and (
                "CONFIG_GOLANG_BUILD_BOOTSTRAP=y" in config or
                f'CONFIG_GOLANG_EXTERNAL_BOOTSTRAP_ROOT="{variant.bootstrap_provenance["root"]}"' not in config):
            raise ValueError("SDK rejected the requested external Go bootstrap")
        if shared and {"CONFIG_AUTOREMOVE=y", "CONFIG_AUTOREBUILD=y"} & set(config):
            raise ValueError("Reusable SDK must preserve compiled native package state")
        for name in external_recipes:
            package_recipe(source, name)
        targets = sorted({package_recipe(source, item.package) for item in requested})
        # The SDK's default configuration also selects many base packages.
        # Native subdir.mk accepts explicit root build directories; its
        # generated dependency edges still expand all required host/target deps.
        guard = ("--path", ccache_path) if ccache_path else ()
        def compile_jobs(jobs):
            run("python3", "-B", Path(__file__).with_name("build-space.py"),
                "--path", source, "--path", cache, *guard, "--", "make", cache_arg,
                *ccache_args, f"-j{jobs}", f"V={variant.verbosity}",
                *(("package/builddirs-compile=" + " ".join(target.removeprefix("package/") for target in targets),
                   "package/compile") if len(requested) > 1 else (f"{targets[0]}/compile",)))
        oom_before = oom_kill_count()
        try:
            compile_jobs(variant.jobs)
        except subprocess.CalledProcessError as error:
            if not retry_after_oom(error, variant.jobs, getattr(args, "retry_jobs", None),
                                   oom_before, oom_kill_count()):
                raise
            print(f"OOM observed during {variant.package}; retrying with {args.retry_jobs} jobs", flush=True)
            run("make", cache_arg, *(f"{target}/clean" for target in targets))
            compile_jobs(args.retry_jobs)
        files = sorted((source / "bin").rglob("*.apk"))
        if not files:
            raise ValueError("The package build did not produce any APKs")
        adguard_recipe = external_recipes.get("adguardhome")
        if adguard_recipe and (Path(adguard_recipe) / "engine-profile").is_file() and (
                any(item.package in ("adguardhome", "luci-app-adguardhome") for item in requested)):
            expected_profile = (Path(adguard_recipe) / "engine-profile").read_text().strip()
            suffix = {"optimized": "o", "experimental": "x"}[expected_profile]
            selected = [p for p in files if p.name.startswith("adguardhome-")]
            if len(selected) != 1 or not re.fullmatch(r"adguardhome-\d+(?:\.\d+)+"
                                                        + suffix + r"-r\d+\.apk", selected[0].name):
                raise ValueError("Native build did not produce the selected engine profile")
        if variant.recipe_provenance != {name: recipe_provenance(path) for name, path in sorted(external_recipes.items())}:
            raise ValueError("Recipe provenance changed during SDK compilation")
        if variant.bootstrap_provenance:
            observed = external_go_bootstrap(Path(variant.bootstrap_provenance["root"]))
            if any(variant.bootstrap_provenance.get(k) != v for k, v in observed.items()):
                raise ValueError("External Go toolchain changed during compilation")
        requested_outputs = batch_outputs(variant)
        candidates = None
        if batch:
            common = staging / f"candidates-{i}"
            common.mkdir()
            candidates = prepare_feed_candidates(variant, source, common, expected, key, public,
                                                 files, installed=installed, canonical=canonical)
        phase_feeds = []
        for j, item in enumerate(requested_outputs):
            result_staging = staging / (f"profile-{i}" if j == 0 else f"profile-{i}-package-{j}")
            result_staging.mkdir()
            if batch:
                target = item.output
                item = copy(item)
                item.output = result_staging / "verified"
            options = {"candidates": candidates} if batch else {}
            version = build_feed(item, source, result_staging, tag, expected, feed, key, public, files,
                       installed=installed, canonical=canonical, **options)
            if j == 0:
                variant.verified_version = version
            if batch:
                phase_feeds.append(item.output)
                pending.append((item.output, target))
        if batch:
            verify_collection(variant, source, staging / f"collection-{i}", expected, key, public,
                              phase_feeds, installed, canonical)
        if shared:
            (native / "selected-package").write_text(selection)
        previous = True
    if batch:
        publish_collection(pending)


def package_recipe(source, name, *, allow_missing=False):
    recipe = ""
    recipes = set()
    for line in (source / "tmp/.packageinfo").read_text().splitlines():
        if line.startswith("Source-Makefile: "):
            recipe = line.removeprefix("Source-Makefile: ")
        elif line == f"Package: {name}":
            recipes.add(recipe)
    if not recipes and allow_missing:
        return None
    if len(recipes) != 1:
        raise ValueError(f"Expected exactly one OpenWrt recipe for {name}")
    recipe, = recipes
    if (not re.fullmatch(r"package/(?:[A-Za-z0-9_.+-]+/)+Makefile", recipe)
            or {"..", "."} & set(Path(recipe).parts) or not (source / recipe).is_file()):
        raise ValueError(f"Invalid OpenWrt recipe path for {name}")
    return recipe.removesuffix("/Makefile")


def recipe_overrides(package, recipe, dependencies):
    """Allow a small set of explicit, trusted recipes in one disposable SDK."""
    result = {package: Path(recipe)} if recipe else {}
    for entry in dependencies:
        name, separator, path = entry.partition("=")
        if not separator or not path or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", name):
            raise ValueError("Dependency recipe must be NAME=PATH")
        if name == package or name in result:
            raise ValueError(f"Duplicate external recipe for {name}")
        result[name] = Path(path)
    return result


def unique_recipe_overrides(source, overrides):
    """One replacement per native recipe directory, even for split packages."""
    unique = {}
    destinations = {}
    known_replacements = set()
    pending = []
    for name, replacement in overrides.items():
        existing = package_recipe(source, name, allow_missing=True)
        replacement = replacement.resolve(strict=True)
        if not existing:
            pending.append((name, replacement))
            continue
        destination = (source / existing).resolve()
        if destination in destinations:
            if destinations[destination] != replacement:
                raise ValueError(f"Conflicting overrides for the same OpenWrt recipe: {name}")
            continue
        destinations[destination] = replacement
        known_replacements.add(replacement)
        unique[name] = replacement
    # New split packages sharing one external directory must be scanned once.
    # Prefer an existing native destination when a new split package shares it.
    for name, replacement in pending:
        if replacement in known_replacements:
            continue
        destination = (source / "package/jidu6111-local" / name).resolve()
        if destination in destinations and destinations[destination] != replacement:
            raise ValueError(f"Conflicting overrides for the same OpenWrt recipe: {name}")
        destinations[destination] = replacement
        known_replacements.add(replacement)
        unique[name] = replacement
    return unique


def validate_external_recipe(replacement):
    replacement = replacement.resolve(strict=True)
    makefile = replacement / "Makefile"
    if makefile.is_symlink() or not makefile.is_file():
        raise ValueError("RECIPE must be a directory containing a regular OpenWrt package Makefile")
    text = makefile.read_text()
    if LUCI_INCLUDE.search(text) and not re.search(r"^PKG_VERSION[ \t]*[:?+]?=[ \t]*[^#\s]", text, re.MULTILINE):
        raise ValueError("Updated LuCI RECIPE requires an explicit PKG_VERSION")
    recipe_tree_digest(replacement)
    return replacement


def recipe_tree_digest(directory, *, makefile_text=None):
    """Bind regular recipe bytes and full file/subdirectory modes; no external links.

    Non-executable permission changes (e.g. public LuCI assets 0600 -> 0644)
    affect the built APK via cp -pR. They must invalidate the native recipe
    cache just as changes to executable bits or file contents do.
    """
    records = []
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        if ".git" in relative.parts:
            continue
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            # copytree and native cp -pR preserve nested directory modes.
            records.append([relative.as_posix(), stat.S_IMODE(mode), None])
            continue
        if not stat.S_ISREG(mode):
            raise ValueError("RECIPE may contain only regular files and directories")
        checksum = (sha256(makefile_text.encode()).hexdigest()
                    if relative == Path("Makefile") and makefile_text is not None else digest(path))
        records.append([relative.as_posix(), stat.S_IMODE(mode), checksum])
    return sha256(json.dumps(records, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def recipe_provenance(path):
    directory = validate_external_recipe(path)
    result = {"tree_sha256": recipe_tree_digest(directory)}
    project = Path(__file__).resolve().parents[1]
    if directory.is_relative_to(project / "sources/supplements"):
        relative = directory.relative_to(project).as_posix()
        result["path"] = relative
        status = subprocess.check_output(["git", "-C", project, "status", "--porcelain", "--ignored", "--untracked-files=all", "--", relative], text=True)
        if not status:
            revision = subprocess.check_output(["git", "-C", project, "rev-parse", "HEAD"], text=True).strip()
            tracked = subprocess.check_output(["git", "-C", project, "ls-files", "--", relative], text=True)
            if tracked:
                result["source_commit"] = revision
    return result


def replace_recipe(source, recipes, name, replacement, *, expected_digest=None):
    """Replace an existing pinned recipe, or add one genuinely new recipe.

    The extracted SDK and recipe archive are private disposable scratch.
    Never write to the caller's source checkout or create duplicate names.
    """
    replacement = validate_external_recipe(replacement)
    existing = package_recipe(source, name, allow_missing=True)
    destination = (source / existing).resolve(strict=True) if existing else source / "package/jidu6111-local" / name
    if not (destination.is_relative_to(recipes.resolve()) or destination.is_relative_to((source / "package").resolve())):
        raise ValueError("Recipe destination is outside the disposable SDK")
    if destination == replacement or replacement.is_relative_to(destination) or destination.is_relative_to(replacement):
        raise ValueError("RECIPE overlaps the disposable SDK")
    captured = recipe_tree_digest(replacement)
    if expected_digest is not None and captured != expected_digest:
        raise ValueError("Recipe changed after provenance capture")
    local_luci = LUCI_INCLUDE.search((replacement / "Makefile").read_text())
    if existing:
        writable_recipe_root(destination)
        shutil.rmtree(destination)
    elif destination.exists() or destination.is_symlink():
        raise ValueError(f"External recipe destination already exists for {name}")
    shutil.copytree(replacement, destination, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    writable_recipe_root(destination)
    if recipe_tree_digest(destination) != captured:
        raise ValueError("Recipe changed during copying")
    if local_luci:
        set_luci_versions(destination / "Makefile")
    # Native metadata scanning checks recipe timestamps. A copied recipe may
    # have an older timestamp than the cached index.
    (destination / "Makefile").touch()


def simulate_install(apk, architecture, baseline, supplement, package, *, initialize=True, constraints=()):
    # APK's --simulate cannot create the initial database. Initialize a
    # private, empty user-mode root first, without repositories or scripts.
    # Then solve dependencies offline against the two signed indexes.
    options = (*apk, "--arch", architecture, "--repositories-file", "/dev/null",
               "--no-network", "--no-scripts", "--usermode", "--progress=no")
    if initialize:
        command(*options, "add", "--initdb")
    return command(*options, "--repository", baseline.as_uri(), "--repository", supplement.as_uri(),
                   "add", "--simulate", *constraints, package, text=True)


def resolved_packages(apk, architecture, baseline, supplement, package):
    # Ask the same native solver which concrete APK versions it needs.
    # Avoid distributing unrelated rebuilt dependencies, including older
    # packages which the existing canonical feed already satisfies.
    entries = json.loads(command(
        *apk, "--arch", architecture, "--repositories-file", "/dev/null",
        "--repository", baseline.as_uri(), "--repository", supplement.as_uri(),
        "--no-network", "query", "--recursive", "--fields", "name,version,arch",
        "--format", "json", package,
    ))
    return {(entry["name"], entry["version"], entry["arch"]) for entry in entries}


def base_package_constraints(installed, kernel, *, exact=False):
    if installed.get("kernel", [None])[0] != kernel:
        raise ValueError("Base package inventory differs from the selected release kernel")
    return tuple(f"{name}={installed[name][0]}" if exact or name == "kernel" else name
                 for name in sorted(installed))


def verify_collection(args, source, staging, expected, key, public, feeds, installed, canonical):
    staging.mkdir()
    keys = staging / "etc/apk/keys"
    keys.mkdir(parents=True)
    (keys / "public-key.pem").write_bytes(getattr(args, "canonical_public", public))
    qualification = bool(getattr(args, "qualification_public_key", None))
    if qualification:
        (keys / "qualification-key.pem").write_bytes(public)
    apk = (source / "staging_dir/host/bin/apk", "--root", staging, "--keys-dir", "etc/apk/keys")
    files = {}
    for folder in feeds:
        receipt = json.loads((folder / ("qualification.json" if qualification else "firmware.json")).read_text())
        if receipt["build"] != expected or not receipt["exact_base"]:
            raise ValueError("Collection receipt differs from exact base")
        for name, checksum in receipt["assets"].items():
            path = safe_file(folder, name)
            if digest(path) != checksum:
                raise ValueError("Collection asset changed")
            if not name.endswith(".apk"):
                continue
            if name in files and digest(files[name]) != checksum:
                raise ValueError("Conflicting bytes for a collection APK")
            files[name] = path
    index = staging / "packages.adb"
    command(*apk, "verify", *files.values())
    command(*apk, "mkndx", "--sign", key, "--output", index, *files.values())
    command(*apk, "verify", index)
    entries = list(package_entries(apk, index))
    selected = {entry["name"]: entry["version"] for entry in entries}
    if not selected or len(selected) != len(entries) or selected.keys() & installed.keys():
        raise ValueError("Collection includes conflicting or installed base packages")
    constraints = [f"{name}={version}" for name, version in sorted(selected.items())]
    base = base_package_constraints(installed, expected["kernel"], exact=True)
    result = simulate_install(apk, expected["architecture"], canonical / "packages.adb", index,
                              constraints[0], constraints=(*base, *constraints[1:]))
    verify_simulated_inventory(result, {name: version for name, (version, _) in installed.items()} | selected)
    print("Verified combined exact-base package collection", flush=True)


def publish_collection(pending):
    """Expose no individual output until every profile and collection verifies."""
    for _, target in pending:
        if target.exists() or target.is_symlink():
            raise ValueError("Collection output appeared during build")
    # Keep the legacy CLI, whose outputs may be in different parents or on
    # different filesystems. Stage adjacent to every destination before rename.
    with _collection_staging(pending) as staged:
        for result, target in staged:
            subprocess.run(["mv", "-nT", "--", result, target], check=True)
            if result.exists():
                raise ValueError("Collection output appeared during publication")


@contextmanager
def _collection_staging(pending):
    from contextlib import ExitStack
    with ExitStack() as stack:
        staged = []
        for source, target in pending:
            temp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=".jidu-collection-", dir=target.parent)))
            result = temp / "feed"
            shutil.copytree(source, result)
            staged.append((result, target))
        yield staged


def prepare_feed_candidates(args, source, staging, expected, key, public, files, *, installed, canonical):
    root = staging / "apk-root"
    keys = root / "etc/apk/keys"
    keys.mkdir(parents=True)
    canonical_public = getattr(args, "canonical_public", public)
    (keys / "public-key.pem").write_bytes(canonical_public)
    qualification = bool(getattr(args, "qualification_public_key", None))
    apk = (source / "staging_dir/host/bin/apk", "--root", root, "--keys-dir", "etc/apk/keys")
    baseline = canonical / "packages.adb"
    command(*apk, "verify", baseline)
    canonical_entries = package_entries(apk, baseline)
    verify_apk = apk
    if qualification:
        test_keys = root / "etc/apk/test-keys"
        test_keys.mkdir()
        (test_keys / "test-key.pem").write_bytes(public)
        verify_apk = (*apk[:-1], "etc/apk/test-keys")
        (keys / "qualification-key.pem").write_bytes(public)
    if {entry["version"] for entry in canonical_entries if entry["name"] == "kernel"} != {expected["kernel"]}:
        raise ValueError("The canonical index doesn't match the selected release's kernel")

    command(*verify_apk, "verify", *files)
    all_index = staging / "built.adb"
    command(*apk, "mkndx", "--sign", key, "--output", all_index, *files)
    entries = list(compatible_entries(package_entries(apk, all_index), canonical_entries, expected))
    exact = getattr(args, "exact_base", False)
    if exact:
        entries = [entry for entry in entries if entry["name"] not in installed]
        if any(not isinstance(entry.get("origin"), str) or entry["origin"].startswith("/") for entry in entries):
            raise ValueError("Supplement contains a non-portable package origin")
    # The native solver only needs the signed index. Keep one filtered
    # candidate index for the whole profile, not one copied APK collection
    # per requested output. Actual subset APKs are copied after resolution.
    built = {path.name: path for path in files}
    paths = []
    for entry in entries:
        name = f'{entry["name"]}-{entry["version"]}.apk'
        if name not in built:
            raise ValueError(f"Cannot match package metadata to {name}")
        paths.append(built[name])
    if not paths:
        raise ValueError("No new compatible APKs")
    candidate = staging / "candidates.adb"
    command(*apk, "mkndx", "--sign", key, "--output", candidate, *sorted(paths, key=lambda p: p.name))
    command(*verify_apk, "verify", candidate)
    return apk, verify_apk, baseline, entries, candidate


def build_feed(args, source, staging, tag, expected, feed, key, public, files, *, installed, canonical=None, candidates=None):
    if canonical is None:
        canonical = staging / "canonical"
        extract_feed(feed, canonical)
    apk, verify_apk, baseline, entries, candidate = candidates or prepare_feed_candidates(
        args, source, staging, expected, key, public, files, installed=installed, canonical=canonical)
    exact = getattr(args, "exact_base", False)
    qualification = bool(getattr(args, "qualification_public_key", None))
    with tempfile.TemporaryDirectory(prefix=".jidu6111-apk-", dir=args.output.parent) as output:
        result = Path(output) / "feed"
        result.mkdir()
        selected = [entry for entry in entries if entry["name"] == args.package]
        if len(selected) != 1:
            raise ValueError("No new APK for the requested name. Keep the published APK or bump the recipe release.")
        constraint = f'{args.package}={selected[0]["version"]}'
        constraints = base_package_constraints(installed, expected["kernel"], exact=exact)
        if exact:
            simulation = simulate_install(apk, expected["architecture"], baseline, candidate, constraint,
                                          constraints=constraints)
            verify_simulated_inventory(simulation, {name: version for name, (version, _) in installed.items()} |
                                       {args.package: selected[0]["version"]})
            chosen = set(re.findall(r'^\(\s*\d+/\s*\d+\) Installing (\S+) \(([^)\n]+)\)$', simulation, re.MULTILINE))
            subset = [entry for entry in entries if (entry["name"], entry["version"]) in chosen]
        else:
            simulate_install(apk, expected["architecture"], baseline, candidate, constraint)
            resolved = resolved_packages(apk, expected["architecture"], baseline, candidate, constraint)
            subset = [entry for entry in entries
                      if (entry["name"], entry["version"], entry["arch"]) in resolved]
        if selected[0] not in subset:
            raise ValueError("APK dependency solver omitted the requested package")
        built = {path.name: path for path in files}
        for entry in subset:
            name = f'{entry["name"]}-{entry["version"]}.apk'
            shutil.copyfile(built[name], result / name)
        index = result / "packages.adb"
        command(*apk, "mkndx", "--sign", key, "--output", index, *sorted(result.glob("*.apk")))
        command(*verify_apk, "verify", index)
        # The final subset must coexist with the entire base image, not just
        # resolve in an empty root. Allow compatible upgrades, but never a
        # different kernel or removal of a base package. A deliberate update
        # to a base package is still supported.
        output = simulate_install(apk, expected["architecture"], baseline, index, constraint,
                                  initialize=False, constraints=constraints)
        required = {name: version if exact else None for name, (version, _) in installed.items()}
        verify_simulated_inventory(output, required |
                                   {"kernel": expected["kernel"], args.package: selected[0]["version"]})
        verify_builder_digest(args.builder_sha256)
        receipt = {"tag": tag, "build": expected,
                   "assets": {path.name: digest(path) for path in result.iterdir()},
                   "recipes": getattr(args, "recipe_provenance", {}), "exact_base": exact,
                   "builder_sha256": args.builder_sha256,
                   "sdk_artifacts": getattr(args, "sdk_artifacts", {})}
        if getattr(args, "bootstrap_provenance", None):
            receipt["go_bootstrap"] = args.bootstrap_provenance
        if qualification:
            receipt["qualification_only"] = True
            receipt["test_key_sha256"] = sha256(public).hexdigest()
        output_json(result / ("qualification.json" if qualification else "firmware.json"), receipt)
        verify_builder_digest(args.builder_sha256)
        subprocess.run(["mv", "-nT", "--", result, args.output], check=True)
        if result.exists():
            raise ValueError("OUTPUT appeared during the build")
    if qualification:
        print(f"Test-key qualification only at {args.output}; NOT installable on the release trust.")
    else:
        print(f"Signed {tag} supplemental feed at {args.output}. Installation is a separate operation.")
    return selected[0]["version"]



def retained_release_ids(github, entries, scratch):
    """Protect every public or staged release, including exact-byte promotions."""
    retained = set()
    for entry in entries:
        tag = entry["tag_name"]
        # Unmanaged releases are outside the current SDK lifecycle. Do not
        # delete their assets or attempt to reconstruct historical SDKs.
        if channel_of(entry) is None:
            continue
        assets = remote_assets(entry)
        asset = assets[MANIFEST]
        if asset["size"] > MANIFEST_LIMIT:
            raise ValueError("Release manifest exceeds the size limit")
        directory = scratch / str(entry["id"])
        directory.mkdir()
        manifest = download_asset(github, entry, directory, MANIFEST, asset)
        document = json.loads(manifest.read_text())
        # A draft can have no tag yet; its exact source is recorded in the manifest.
        if document["schema"] != 1 or document["source_commit"] != entry["target_commitish"]:
            raise ValueError("Release manifest differs from its recorded source")
        if not entry.get("draft") and github.tag_commit(tag) != document["source_commit"]:
            raise ValueError("Release tag differs from the manifest")
        retained.add(identity(document)["build_id"])
    return retained



def release_state(entries):
    # Download counters and ordering can change while we read immutable assets.
    return {
        entry["id"]: (
            entry["tag_name"], entry["target_commitish"], entry.get("draft"),
            entry.get("prerelease"), entry.get("immutable"), entry.get("body"),
            sorted((asset["id"], asset["name"], asset["state"], asset["size"], asset.get("digest"))
                   for asset in entry["assets"]),
        )
        for entry in entries
    }

def prune_retired_sdks(root, github, *, apply=False):
    """Only remove a known retired Development SDK with verified offline assets.

    Unknown SDKs can be unpublished candidates. Never age them out by timestamp.
    A public release, staged candidate or current workspace protects its SDK.
    """
    sdk_root = root / "sdk"
    recovery = root / "recovery"
    if not sdk_root.is_dir() or not recovery.is_dir():
        return []
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("Use a private build root (chmod 700)")
    with (root / "package.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = root / "current"
        current_fd = None
        try:
            if current.exists():
                current_fd = os.open(current, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                fcntl.flock(current_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if not os.path.samestat(os.fstat(current_fd), current.stat()):
                    raise ValueError("Current workspace changed while acquiring its lock")
            with sdk_lock(sdk_root):
                candidates = []
                for folder in sorted(recovery.iterdir()):
                    if folder.is_symlink() or not folder.is_dir() or not TAGS["development"].fullmatch(folder.name):
                        continue
                    manifest = folder / MANIFEST
                    if not manifest.is_file() or manifest.is_symlink() or manifest.stat().st_size > MANIFEST_LIMIT:
                        continue
                    document = json.loads(manifest.read_text())
                    expected = identity(document)
                    sdk = sdk_root / expected["build_id"]
                    if sdk.is_dir() and not sdk.is_symlink():
                        candidates.append((folder, expected, sdk))
                if not candidates:
                    return []
                entries = github.releases()
                successor = active_release(entries, "development")
                if successor is None:
                    return []
                live_tags = {entry["tag_name"] for entry in entries}
                with tempfile.TemporaryDirectory(prefix="sdk-prune.", dir=root) as temporary:
                    retained = retained_release_ids(github, entries, Path(temporary))
                marker = current / "source/openwrt/files/etc/jidu6111-build"
                if marker.is_file():
                    retained.update(line.removeprefix("build_id=") for line in marker.read_text().splitlines()
                                    if line.startswith("build_id="))
                completed = current / "completed-build"
                if completed.is_file():
                    retained.add(completed.read_text().strip())
                removed = []
                for folder, expected, sdk in candidates:
                    if (folder.name in live_tags or expected["build_id"] in retained
                            or version_key(folder.name) >= version_key(successor["tag_name"])):
                        continue
                    if github.tag_commit(folder.name) != expected["source_commit"]:
                        raise ValueError("Retired tag differs from its recovery manifest")
                    # Check the offline recovery assets before removing a package-build archive.
                    if identity(verify_local(folder, expected["source_commit"])) != expected:
                        raise ValueError("Recovery identity changed")
                    check_sdk(sdk, expected)
                    if {path.name for path in sdk.iterdir()} != {"identity.json", "sdk.tar.zst", "recipes.tar.zst"}:
                        raise ValueError(f"SDK contains unexpected local files: {sdk}")
                    # A late draft/promotion must not turn this SDK into a live dependency.
                    if release_state(github.releases()) != release_state(entries):
                        raise ValueError("GitHub releases changed during SDK pruning; retry")
                    if apply:
                        # Move the exact SDK out of the active namespace before
                        # deleting it. The archive writer can reap interrupted scratch.
                        with tempfile.TemporaryDirectory(prefix=".sdk-", dir=sdk_root) as temporary:
                            disposable = Path(temporary)
                            (disposable / ".jidu6111-owned").touch()
                            sdk.rename(disposable / "sdk")
                    removed.append(sdk)
                    retained.add(expected["build_id"])
                return removed
        finally:
            if current_fd is not None:
                os.close(current_fd)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="operation", required=True)
    configure_parser = subs.add_parser("configure")
    configure_parser.add_argument("metadata", type=Path)
    configure_parser.add_argument("openwrt", type=Path)
    archive_parser = subs.add_parser("archive")
    for name in ("openwrt", "metadata", "root"):
        archive_parser.add_argument(name, type=Path)
    prune = subs.add_parser("prune-retired")
    prune.add_argument("--apply", action="store_true")
    build = subs.add_parser("build")
    base = build.add_mutually_exclusive_group(required=True)
    base.add_argument("--channel", choices=("stable", "development"))
    base.add_argument("--local-base", type=Path, help="Verified unpublished local firmware directory; exact-base only")
    build.add_argument("--tag")
    build.add_argument("--jobs", default="4")
    build.add_argument("--verbosity", choices=("w", "s"), default="w")
    build.add_argument("--key", type=Path, required=True)
    build.add_argument("--exact-base", action="store_true", help="Require all installed base versions and the retained exact SDK")
    build.add_argument("--qualification-public-key", type=Path, help="Test-key-only qualification against this canonical public key; no install receipt")
    build.add_argument("--recipe")
    build.add_argument("--dependency-recipe", action="append", default=[], metavar="NAME=PATH",
                       help="Additional trusted recipe for a dependency; repeat as needed")
    build.add_argument("--collection-output", type=lambda value: Path(value).absolute(),
                       help="Atomically publish all feeds under this new directory")
    build.add_argument("--also-package", action="append", nargs=2, metavar=("NAME", "OUTPUT"),
                       help="Select and compile another package in the same native batch; exact-base only")
    build.add_argument("--ccache", action="store_true", help="Enable shared native compiler cache")
    build.add_argument("--prebuilt-go", action="store_true", help="Opt in to verified official final host Go for the reviewed pinned recipe")
    build.add_argument("--go-bootstrap", type=Path, help="Use a trusted precompiled Go tree for native host bootstrap")
    build.add_argument("--next-profile", nargs=2, metavar=("RECIPE", "OUTPUT"), help="Build the other AdGuard profile in the same SDK")
    build.add_argument("--retry-jobs", choices=("4",), help="Retry native compilation with four jobs after an observed OOM kill")
    build.add_argument("--output", type=lambda value: Path(value).absolute(), required=True)
    build.add_argument("package")
    args = parser.parse_args()
    try:
        if args.operation == "configure":
            configure(args.metadata, args.openwrt)
        elif args.operation == "archive":
            archive(args.openwrt, args.metadata, args.root)
        elif args.operation == "prune-retired":
            for path in prune_retired_sdks(build_root(), GitHub(REPO), apply=args.apply):
                print(("Removed" if args.apply else "Would remove") + f" {path}")
        else:
            if args.collection_output:
                compile_collection(args)
            else:
                compile_package(args)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
