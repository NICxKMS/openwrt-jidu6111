#!/usr/bin/env python3
"""Prefer the sealed native buildroot for qualified asset-only updates."""
import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
from types import SimpleNamespace

import package_build as pb
from release_storage import build_root, prepare_download_cache, verify_primary
from release_workflow import verify_local

PROJECT = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"jidu6111"


@contextmanager
def locked(root):
    with ExitStack() as stack:
        lock = stack.enter_context((root/"package.lock").open("a"))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        workspace = root/"current"
        cache = prepare_download_cache(root)
        descriptors = [lock.fileno()]
        for path in (workspace, cache):
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077 or not os.path.samestat(info, path.stat()):
                raise ValueError("Invalid native workspace or download cache")
            descriptors.append(fd)
        yield workspace, cache, tuple(descriptors)


def apk_hashes(tree):
    return {f.relative_to(tree/"bin").as_posix(): pb.digest(f)
            for f in (tree/"bin").rglob("*.apk")}


def environment(workspace):
    env = pb.native_environment()
    env.update(MAKEFLAGS="", MFLAGS="", TMPDIR=str(workspace/"tmp"),
               XDG_CACHE_HOME=str(workspace/"cache"),
               JIDU6111_PREBUILT_GO_ROOT=(workspace/"native-input/go-root").read_text().strip())
    env.pop("CCACHE_DISABLE", None)
    return env


def run_native(command, env, descriptors):
    # Keep the locks alive even if the parent is killed. Do not restore the
    # source until the child and its build-space guard have stopped.
    process = subprocess.Popen(command, env=env, pass_fds=descriptors,
                               start_new_session=True)
    try:
        status = process.wait()
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        process.wait()
        raise
    if status:
        raise subprocess.CalledProcessError(status, command)


def restore(workspace, transaction, descriptors=()):
    """Restore only the recorded recipe; never discard unrecognized edits."""
    record = json.loads((transaction/"transaction.json").read_text())
    name = record["package"]
    if name not in pb.VANTAGE_ASSET_PACKAGES:
        raise ValueError("Invalid native update journal")
    if record["build_id"] != (workspace/"completed-build").read_text().strip():
        raise ValueError("Native update belongs to another build")
    tree = workspace/"source/openwrt"
    recipe = tree/"feeds/jidu"/name
    backup = transaction/"original"
    if backup.exists():
        if not backup.is_dir() or backup.is_symlink() or pb.recipe_tree_digest(backup) != record["before"]:
            raise ValueError("Original recipe backup changed; preserve the journal")
        if recipe.exists():
            if recipe.is_symlink() or pb.recipe_tree_digest(recipe) != record["incoming"]:
                raise ValueError("Unexpected recipe edits; preserve both versions")
            shutil.rmtree(recipe)
        backup.rename(recipe)
    if not recipe.is_dir() or recipe.is_symlink() or pb.recipe_tree_digest(recipe) != record["before"]:
        raise ValueError("Cannot verify restored original recipe")
    (recipe/"Makefile").touch()
    run_native(["make","-C",tree,"prepare-tmpinfo"],environment(workspace),descriptors)
    verify_primary(workspace)
    if apk_hashes(tree) != record["apks"]:
        raise ValueError("Canonical APK output changed; preserve the journal")


def recover(root):
    with locked(root) as (workspace, _, descriptors):
        transaction = workspace/"native-update"
        if not transaction.is_dir() or transaction.is_symlink():
            raise ValueError("No native update journal to recover")
        restore(workspace, transaction, descriptors)
        shutil.rmtree(transaction)
        print("Native source, configuration and canonical APKs restored.")


def native_update(args, root, expected, document, base, incoming):
    if args.package not in pb.VANTAGE_ASSET_PACKAGES or incoming is None:
        return False
    workspace = root/"current"
    if not (workspace/"completed-build").is_file() or (
            workspace/"completed-build").read_text().strip() != expected["build_id"]:
        return False
    with locked(root) as (workspace, cache, descriptors):
        if (workspace/"completed-build").read_text().strip() != expected["build_id"]:
            raise ValueError("Current firmware changed while acquiring lock")
        transaction = workspace/"native-update"
        if transaction.exists() or transaction.is_symlink():
            raise ValueError("Interrupted native update: run scripts/update-package.py --recover")
        verify_primary(workspace)
        if pb.command("git","-C",workspace/"source","rev-parse","HEAD",text=True).strip()!=expected["source_commit"]:
            raise ValueError("Current native source does not match the firmware manifest")
        tree = workspace/"source/openwrt"
        recipe = tree/"feeds/jidu"/args.package
        target = pb.package_recipe(tree, args.package)
        if recipe.is_symlink() or target != "package/feeds/jidu/"+args.package or not pb.vantage_asset_update(args.package,recipe,incoming):
            return False
        info = json.loads(pb.safe_file(base,document["build"]["buildinfo"]).read_text())
        installed = info["installed_packages"]["dual-band"]
        if args.package in installed or f"CONFIG_PACKAGE_{args.package}=m" not in (tree/".config").read_text().splitlines():
            return False
        pb.verify_kernel(tree,expected["kernel"],info["resolved_kernel_config"])
        public = pb.command("openssl","pkey","-in",args.key,"-passin","pass:","-pubout")
        if pb.sha256(public).hexdigest() != expected["key_sha256"]:
            raise ValueError("Signing key does not match the exact firmware")
        sdk = root/"sdk"/expected["build_id"]
        pb.check_sdk(sdk,expected)
        hashes = apk_hashes(tree)
        provenance = pb.recipe_provenance(incoming)
        transaction.mkdir(mode=0o700)
        record = {"package":args.package,"build_id":expected["build_id"],
                  "before":pb.recipe_tree_digest(recipe),"incoming":provenance["tree_sha256"],"apks":hashes}
        pb.output_json(transaction/"transaction.json",record)
        try:
            out = transaction/"bin"
            for relative in hashes:
                dest=out/relative;dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(tree/"bin"/relative,dest)
            replacement = transaction/"incoming"
            shutil.copytree(incoming,replacement)
            if pb.recipe_tree_digest(replacement) != record["incoming"]:
                raise ValueError("Incoming recipe changed while copying")
            feed = pb.safe_file(base,document["build"]["feed"])
            canonical=transaction/"canonical";pb.extract_feed(feed,canonical)
            apk=(tree/"staging_dir/host/bin/apk",)
            prior=[e for e in pb.package_entries(apk,canonical/"packages.adb") if e["name"]==args.package]
            if len(prior)!=1:
                raise ValueError("No unique canonical package version")
            text=(replacement/"Makefile").read_text()
            version=re.search(r"(?m)^PKG_VERSION:=(.+)$",text)[1]+"-r"+re.search(r"(?m)^PKG_RELEASE:=(.+)$",text)[1]
            if pb.command(*apk,"version","-t",version,prior[0]["version"],text=True).strip()!=">":
                raise ValueError("Native asset update requires a newer package version or release")
            env=environment(workspace)
            recipe.rename(transaction/"original")
            replacement.rename(recipe)
            (recipe/"Makefile").touch()
            go=pb.command("bash",PROJECT/"scripts/go-cache.sh",tree,cache,
                          (workspace/"prepared").read_text().strip(),text=True).strip()
            compiler_cache=Path(os.environ.get("JIDU6111_CCACHE_DIR") or STATE/"ccache").resolve()
            command=["make","-C",tree,f"-j{args.jobs}",f"V={args.verbosity}",f"OUTPUT_DIR={out}",
                     f"BUILD_KEY_APK_SEC={args.key}",f"GO_BUILD_CACHE_DIR={go}",
                     "CONFIG_CCACHE=y",f"CONFIG_CCACHE_DIR={compiler_cache}","CCACHE_BASEDIR=",
                     "CCACHE_MAXSIZE="+os.environ.get("CCACHE_MAXSIZE","4Gi")]
            run_native([*command,"prepare-tmpinfo"],env,descriptors)
            run_native([sys.executable,"-B",PROJECT/"scripts/build-space.py","--path",workspace,
                        "--path",cache,"--path",compiler_cache,"--",*command,target+"/compile"],env,descriptors)
            files=list(out.rglob(f"{args.package}-{version}.apk"))
            if len(files)!=1 or pb.recipe_provenance(incoming)!=provenance:
                raise ValueError("Native package or source identity differs")
            stage=transaction/"verification";stage.mkdir()
            result=transaction/"verified"
            request=SimpleNamespace(package=args.package,exact_base=True,output=result,
                     builder_sha256=pb.digest(Path(pb.__file__)),recipe_provenance={args.package:provenance},
                     sdk_artifacts=json.loads((sdk/"identity.json").read_text())["artifacts"])
            pb.build_feed(request,tree,stage,"local-unpublished-"+expected["build_id"],expected,feed,
                          args.key,public,files,installed=installed,canonical=canonical)
            receipt=json.loads((result/"firmware.json").read_text())
            receipt["native_update"]={"source_seal":(workspace/"prepared").read_text().strip(),
                                      "updater_sha256":pb.digest(Path(__file__))}
            pb.output_json(result/"firmware.json",receipt)
        finally:
            # A killed process may leave a durable journal. Never delete the
            # original backup before all restoration checks pass.
            restore(workspace,transaction,descriptors)
        pb.publish_collection([(result,args.output)])
        shutil.rmtree(transaction)
        print("Verified native package update:",args.output)
        return True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recover",action="store_true")
    parser.add_argument("--local-base",type=Path,default=STATE/"outputs/firmware")
    parser.add_argument("--recipe",type=Path)
    parser.add_argument("--key",type=Path)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--jobs",default="8")
    parser.add_argument("--verbosity",choices=("w","s"),default="w")
    parser.add_argument("--sdk",action="store_true",help="Use the exact retained SDK explicitly")
    parser.add_argument("package",nargs="?")
    args=parser.parse_args()
    root=build_root()
    try:
        if args.recover:
            recover(root);return
        if not args.package or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*",args.package) or not args.key or not args.output:
            raise ValueError("Package name, private signing key and new output required")
        if not re.fullmatch(r"[1-9][0-9]{0,2}",args.jobs):
            raise ValueError("Invalid native job count")
        args.key=args.key.resolve(strict=True)
        if not args.key.is_file() or args.key.stat().st_uid!=os.getuid() or args.key.stat().st_mode&0o077:
            raise ValueError("Use an account-owned private signing key")
        args.output=args.output.parent.resolve(strict=True)/args.output.name
        if args.output.exists() or args.output.is_symlink():
            raise ValueError("Choose a new output directory")
        base=args.local_base.resolve(strict=True)
        incoming=pb.validate_external_recipe(args.recipe) if args.recipe else None
        if any(path.is_relative_to(root) for path in (base,args.output,args.key,*([incoming] if incoming else []))):
            raise ValueError("Keep input recipes, key and release outputs outside the managed build root")
        document=verify_local(base);expected=pb.identity(document)
        if not args.sdk and native_update(args,root,expected,document,base,incoming):
            return
        print("Using exact-base SDK for this recipe/build contract",flush=True)
        command=[sys.executable,"-B",PROJECT/"scripts/package_build.py","build","--local-base",base,
                 "--exact-base","--ccache","--jobs",args.jobs,"--retry-jobs","4","--verbosity",args.verbosity,
                 "--key",args.key,"--output",args.output]
        if args.package in {"adguardhome","tailscale"}:command.append("--prebuilt-go")
        if incoming:command.extend(("--recipe",incoming))
        subprocess.run([*command,args.package],check=True)
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError) as error:
        parser.exit(1,f"{error}\n")


if __name__=="__main__":
    main()
