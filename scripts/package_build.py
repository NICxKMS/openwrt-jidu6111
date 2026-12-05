"""Build a supplemental APK feed with the SDK for one published firmware build."""

import argparse
from contextlib import contextmanager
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
from release_feed import extract_feed
from release_storage import build_root, cleanup
from release_workflow import (GitHub, MANIFEST, MANIFEST_LIMIT, REPO, TAGS, active_release,
                              channel_of, digest, eligible, remote_assets, verify_local, version_key)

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
    config = json.loads(info.read_text())["resolved_config"]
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
        source = translations = "$(if $(PKG_RELEASE),$(PKG_VERSION)-r$(PKG_RELEASE),$(PKG_VERSION))"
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
            feeds = [f"feeds/{line.split()[1]}" for line in (openwrt / "feeds.conf").read_text().splitlines()
                     if line.strip() and not line.lstrip().startswith("#")]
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


def download_asset(github, release, directory, name, expected):
    github.download(release, directory, name)
    path = safe_file(directory, name)
    if path.stat().st_size != expected["size"] or digest(path) != expected["sha256"]:
        raise ValueError(f"Release asset differs from its GitHub digest: {name}")
    return path


def resolve_release(github, channel, tag, directory, *, key_sha256=None):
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
    download_asset(github, release, directory, manifest.name, assets[manifest.name])
    document = json.loads(manifest.read_text())
    if document["schema"] != 1 or document["source_commit"] != commit:
        raise ValueError("Release manifest differs from its source tag")
    expected = identity(document)
    if key_sha256 is not None and key_sha256 != expected["key_sha256"]:
        raise ValueError("Signing key differs from the selected firmware's APK trust")
    buildinfo = document["build"]["buildinfo"]
    if document["assets"][buildinfo] != assets[buildinfo]:
        raise ValueError("Build information differs from the published manifest")
    download_asset(github, release, directory, buildinfo, assets[buildinfo])
    feed = document["build"]["feed"]
    if document["assets"][feed] != assets[feed]:
        raise ValueError("Canonical feed differs from the published manifest")
    return tag, manifest, document, download_asset(github, release, directory, feed, assets[feed])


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


def compile_package(args):
    args.builder_sha256 = digest(Path(__file__))
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", args.package):
        raise ValueError("Select a valid OpenWrt package name")
    overrides = recipe_overrides(args.package, args.recipe, args.dependency_recipe)
    args.recipe_provenance = {name: recipe_provenance(path) for name, path in sorted(overrides.items())}
    if not re.fullmatch(r"[1-9][0-9]{0,2}", args.jobs):
        raise ValueError("JOBS must be a positive integer below 1000")
    args.output = args.output.parent.resolve(strict=True) / args.output.name
    if args.output.exists() or args.output.is_symlink() or not args.output.parent.is_dir():
        raise ValueError("OUTPUT must name a new directory under an existing parent")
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
    args.canonical_public = canonical_public
    root = build_root()
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("The build root must be private (chmod 700)")
    if not re.fullmatch(r"/[A-Za-z0-9_./+-]+", str(root)):
        raise ValueError("Choose a simple Linux path for the package workspace")
    for path in (key, args.output):
        if path.is_relative_to(root):
            relative = path.relative_to(root).parts
            if relative and (relative[0] == "current" or relative[0].startswith(("build.", "package."))):
                raise ValueError("Signing keys and supplemental output must stay outside disposable build workspaces")
    with (root / "package.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not getattr(args, "exact_base", False):
            cleanup(root, apply=True, automatic=True)
        with package_workspace(root) as staging:
            tag, manifest, document, feed = resolve_release(
                GitHub(REPO), args.channel, args.tag, staging, key_sha256=sha256(canonical_public).hexdigest())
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
            args.sdk_artifacts = json.loads(safe_file(sdk, "identity.json").read_text())["artifacts"]
            archive_bytes = sum((sdk / name).stat().st_size for name in ("sdk.tar.zst", "recipes.tar.zst"))
            if shutil.disk_usage(staging).free < 2 * 1024**3 + archive_bytes:
                print("Space advisory: SDK extraction may require additional disk space; live reserve protection remains active.",
                      file=sys.stderr)
            buildinfo = json.loads(safe_file(manifest.parent, document["build"]["buildinfo"]).read_text())
            installed = buildinfo["installed_packages"]
            if installed["dual-band"] != installed["wcss-off"]:
                raise ValueError("The release radio profiles have different package inventories")
            if getattr(args, "exact_base", False) and args.package in installed["dual-band"]:
                raise ValueError("Exact-base qualification cannot replace an installed base package")
            build_supplement(args, sdk, staging, tag, expected, feed, key, public,
                             installed=installed["dual-band"])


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


def build_supplement(args, sdk, staging, tag, expected, feed, key, public, *, installed):
    source = staging / "openwrt"
    source.mkdir()
    recipes = staging / "recipes"
    recipes.mkdir()
    for name, directory, options in (("sdk.tar.zst", source, ["--strip-components=1"]),
                                     ("recipes.tar.zst", recipes, [])):
        subprocess.run(["python3", "-B", Path(__file__).with_name("build-space.py"),
                        "--path", directory, "--", "tar", "--zstd", "-xf", sdk / name,
                        "-C", directory, *options], check=True)
    restore_luci_versions(recipes)
    restore_external_toolchain(source, recipes)
    if getattr(args, "exact_base", False):
        normalize_sdk_origins(source)
    # The native SDK ships modules.builtin but the virtual kernel recipe also reads modinfo.
    for builtin in recipes.glob("build_dir/target-*/linux-qualcommbe_ipq95xx/linux-*/modules.builtin.modinfo"):
        shutil.move(builtin, source / builtin.relative_to(recipes))
    feeds = [f"src-link base {recipes / 'package'}"]
    feeds += [f"src-link {path.name} {path}" for path in sorted((recipes / "feeds").iterdir())]
    (source / "feeds.conf").write_text("\n".join(feeds) + "\n")
    root = build_root()
    cache = Path(os.environ.get("JIDU6111_DOWNLOAD_CACHE") or root / "downloads").resolve()
    if cache.is_relative_to(root):
        parts = cache.relative_to(root).parts
        if parts and (parts[0] == "current" or parts[0].startswith(("build.", "package."))):
            raise ValueError("Shared downloads must stay outside disposable build workspaces")
    cache.mkdir(parents=True, exist_ok=True)
    if not re.fullmatch(r"/[A-Za-z0-9_./+-]+", str(cache)) or cache.stat().st_uid != os.getuid():
        raise ValueError("Use a simple download-cache path owned by your account")
    (source / "dl").rmdir()
    (source / "dl").symlink_to(cache, target_is_directory=True)
    (source / "private-key.pem").symlink_to(key)
    (source / "public-key.pem").write_bytes(public)

    env = native_environment()

    def run(*arguments):
        subprocess.run(arguments, cwd=source, env=env, umask=0o022, check=True)

    def prepare_feeds():
        run("./scripts/feeds", "update", "-a")
        run("./scripts/feeds", "install", "-a")
        run("bash", Path(__file__).with_name("prepare-feeds.sh"), "--exclude-conflicts", source)

    prepare_feeds()
    external_recipes = recipe_overrides(args.package, args.recipe, args.dependency_recipe)
    if getattr(args, "recipe_provenance", {}) != {name: recipe_provenance(path) for name, path in sorted(external_recipes.items())}:
        raise ValueError("Recipe provenance changed before SDK compilation")
    if external_recipes:
        run("make", "prepare-tmpinfo")
        overrides = unique_recipe_overrides(source, external_recipes)
        # New local recipes are discovered by native defconfig below. Only
        # replacements of known recipes can invalidate the linked feed indexes.
        refresh = any(package_recipe(source, name, allow_missing=True)
                      for name in overrides)
        for name, path in overrides.items():
            replace_recipe(source, recipes, name, path, expected_digest=args.recipe_provenance[name]["tree_sha256"])
        if refresh:
            prepare_feeds()
    symbol = f"CONFIG_PACKAGE_{args.package}"
    with (source / ".config").open("w") as config:
        config.write(f"# CONFIG_ALL is not set\n# CONFIG_ALL_KMODS is not set\n"
                     f"# CONFIG_ALL_NONSHARED is not set\nCONFIG_SIGNED_PACKAGES=y\n"
                     f"CONFIG_SIGN_EACH_PACKAGE=y\n{symbol}=m\n")
    run("make", "defconfig")
    config = (source / ".config").read_text().splitlines()
    if not ({f"{symbol}=m", f"{symbol}=y"} & set(config)):
        raise ValueError(f"{args.package} cannot be selected with this SDK's kernel and package configuration")
    for name in external_recipes:
        package_recipe(source, name)
    recipe = package_recipe(source, args.package)
    run("flock", "-n", cache, "python3", "-B", Path(__file__).with_name("build-space.py"),
        "--path", source, "--path", cache, "--", "make", f"-j{args.jobs}", f"V={args.verbosity}", f"{recipe}/compile")
    files = sorted((source / "bin").rglob("*.apk"))
    if not files:
        raise ValueError("The package build did not produce any APKs")
    build_feed(args, source, staging, tag, expected, feed, key, public, files, installed=installed)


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


def recipe_tree_digest(directory):
    """Bind regular recipe files, names and executable bits; no external links."""
    records = []
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        if ".git" in relative.parts:
            continue
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode):
            raise ValueError("RECIPE may contain only regular files and directories")
        records.append([relative.as_posix(), mode & 0o111, digest(path)])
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
        shutil.rmtree(destination)
    elif destination.exists() or destination.is_symlink():
        raise ValueError(f"External recipe destination already exists for {name}")
    shutil.copytree(replacement, destination, symlinks=True, ignore=shutil.ignore_patterns(".git"))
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


def build_feed(args, source, staging, tag, expected, feed, key, public, files, *, installed):
    canonical = staging / "canonical"
    extract_feed(feed, canonical)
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

    with tempfile.TemporaryDirectory(prefix=".jidu6111-apk-", dir=args.output.parent) as output:
        result = Path(output) / "feed"
        result.mkdir()
        command(*verify_apk, "verify", *files)
        all_index = staging / "built.adb"
        command(*apk, "mkndx", "--sign", key, "--output", all_index, *files)
        entries = list(compatible_entries(package_entries(apk, all_index), canonical_entries, expected))
        exact = getattr(args, "exact_base", False)
        if exact:
            entries = [entry for entry in entries if entry["name"] not in installed]
            if any(not isinstance(entry.get("origin"), str) or entry["origin"].startswith("/") for entry in entries):
                raise ValueError("Supplement contains a non-portable package origin")
        selected = [entry for entry in entries if entry["name"] == args.package]
        if len(selected) != 1:
            raise ValueError("No new APK for the requested name. Keep the published APK or bump the recipe release.")
        built = {path.name: path for path in files}
        for entry in entries:
            name = f'{entry["name"]}-{entry["version"]}.apk'
            if name not in built:
                raise ValueError(f"Cannot match package metadata to {name}")
            shutil.copyfile(built[name], result / name)
        index = result / "packages.adb"
        command(*apk, "mkndx", "--sign", key, "--output", index, *sorted(result.glob("*.apk")))
        command(*verify_apk, "verify", index)
        constraint = f'{args.package}={selected[0]["version"]}'
        constraints = base_package_constraints(installed, expected["kernel"], exact=exact)
        if exact:
            simulation = simulate_install(apk, expected["architecture"], baseline, index, constraint,
                                          constraints=constraints)
            verify_simulated_inventory(simulation, {name: version for name, (version, _) in installed.items()} |
                                       {args.package: selected[0]["version"]})
            chosen = set(re.findall(r'^\(\s*\d+/\s*\d+\) Installing (\S+) \(([^)\n]+)\)$', simulation, re.MULTILINE))
            unused = [entry for entry in entries if (entry["name"], entry["version"]) not in chosen]
        else:
            simulate_install(apk, expected["architecture"], baseline, index, constraint)
            resolved = resolved_packages(apk, expected["architecture"], baseline, index, constraint)
            unused = [entry for entry in entries
                      if (entry["name"], entry["version"], entry["arch"]) not in resolved]
        if selected[0] in unused:
            raise ValueError("APK dependency solver omitted the requested package")
        if unused:
            for entry in unused:
                (result / f'{entry["name"]}-{entry["version"]}.apk').unlink()
            # Regenerate and reverify the actual published subset, not just the
            # larger temporary candidate index.
            command(*apk, "mkndx", "--sign", key, "--output", index, *sorted(result.glob("*.apk")))
            command(*verify_apk, "verify", index)
            if not exact:
                simulate_install(apk, expected["architecture"], baseline, index, constraint, initialize=False)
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
    build.add_argument("--channel", choices=("stable", "development"), required=True)
    build.add_argument("--tag")
    build.add_argument("--jobs", default="4")
    build.add_argument("--verbosity", choices=("w", "s"), default="w")
    build.add_argument("--key", type=Path, required=True)
    build.add_argument("--exact-base", action="store_true", help="Require all installed base versions and the retained exact SDK")
    build.add_argument("--qualification-public-key", type=Path, help="Test-key-only qualification against this canonical public key; no install receipt")
    build.add_argument("--recipe")
    build.add_argument("--dependency-recipe", action="append", default=[], metavar="NAME=PATH",
                       help="Additional trusted recipe for a dependency; repeat as needed")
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
            compile_package(args)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
