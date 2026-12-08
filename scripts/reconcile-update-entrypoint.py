#!/usr/bin/env python3
"""One narrowly reviewed host-only Makefile transition, without rebuilding.

Reproduce the legacy release identities before changing them. This is not a
general cache override: native feed changes, compiler changes, and changes to
any firmware rule are rejected.
"""
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import package_build as pb
from native_firmware import snapshot_identity
from release_storage import atomic_text, verify_primary
from release_workflow import verify_local

PROJECT = Path(__file__).resolve().parents[1]
TREE_INPUTS = ("Makefile", "sources/feeds.conf", "sources/feeds",
               "scripts/bootstrap-source.sh", "scripts/source_transition.py",
               "scripts/prepare-feeds.sh", "scripts/configure.sh",
               "scripts/prebuilt.py", "sources/prebuilt.json", ".gitignore", ".gitattributes")
NATIVE_INPUTS = ("scripts/native_firmware.py", "scripts/package_build.py",
                 "scripts/prebuilt_go.py", "sources/prebuilt-go.json")
LAUNCHER_INPUTS = tuple("scripts/" + name for name in (
    "build-firmware.sh", "bootstrap-source.sh", "source_transition.py",
    "prepare-feeds.sh", "configure.sh", "release_storage.py"))
SOURCE_INPUTS = ("config/jidu6111.diffconfig", "sources/openwrt.commit",
                 "sources/openwrt.patch", "sources/openwrt")
OLD_HELP = b"Update against the verified local firmware SDK (PACKAGE_BASE overrides default)."
NEW_HELP = b"Prefer native compatible updates; fall back to the exact SDK (PACKAGE_BASE overrides default)."
OLD_RULE = b"\n".join((
    b"# Exact local-base updates do not rebuild firmware. The retained SDK remains",
    b"# the safe fallback until in-place recipe transitions are qualified.",
    b".PHONY: update-package",
    b"update-package:",
    b"\t@set -eu; set -- --ccache; \\",
    b'\t  case "$$JIDU_OP_PACKAGE" in adguardhome|tailscale) set -- "$$@" --prebuilt-go ;; esac; \\',
    b'\t  if [ -n "$$JIDU_OP_RECIPE" ]; then set -- "$$@" --recipe "$$JIDU_OP_RECIPE"; fi; \\',
    b'\t  python3 -B scripts/package_build.py build --local-base "$$JIDU_OP_PACKAGE_BASE" \\',
    b'\t    --exact-base --jobs "$(JOBS)" --retry-jobs 4 --verbosity "$(V)" \\',
    b'\t    --key "$$JIDU_OP_SIGNING_KEY" --output "$$JIDU_OP_OUTPUT" "$$@" "$$JIDU_OP_PACKAGE"',
))
NEW_RULE = b"\n".join((
    b"# Exact local-base updates prefer the qualified native path; otherwise use the SDK.",
    b".PHONY: update-package",
    b"update-package:",
    b"\t@set -eu; set --; \\",
    b'\t  if [ -n "$$JIDU_OP_RECIPE" ]; then set -- "$$@" --recipe "$$JIDU_OP_RECIPE"; fi; \\',
    b'\t  python3 -B scripts/update-package.py --local-base "$$JIDU_OP_PACKAGE_BASE" \\',
    b'\t    --jobs "$(JOBS)" --verbosity "$(V)" \\',
    b'\t    --key "$$JIDU_OP_SIGNING_KEY" --output "$$JIDU_OP_OUTPUT" "$$@" "$$JIDU_OP_PACKAGE"',
))


def run(*args):
    return subprocess.check_output(args, cwd=PROJECT)


def git(*args):
    return run("git", *args)


def sha(value):
    return hashlib.sha256(value).hexdigest().encode()


def expected_makefile(old):
    if old.count(OLD_HELP) != 1 or old.count(OLD_RULE) != 1:
        raise ValueError("Unrecognized old package update entrypoint")
    return old.replace(OLD_HELP, NEW_HELP).replace(OLD_RULE, NEW_RULE)


def identities(commit, signer, snapshot):
    """The exact legacy shell fingerprint, including host and full launcher bytes."""
    data = signer.encode() + b"\n" + run("uname", "-sm") + run("getconf", "GNU_LIBC_VERSION")
    data += git("ls-tree", commit, "--", *TREE_INPUTS)
    data += json.dumps(snapshot, sort_keys=True).encode() + b"\n"
    for path in NATIVE_INPUTS:
        data += sha(git("show", commit + ":" + path)) + b"  -\n"
    data += run("sha256sum", "/etc/os-release")
    for tool in ("gcc", "ld", "make"):
        data += run(tool, "--version")
    for path in LAUNCHER_INPUTS:
        data += sha(git("show", commit + ":" + path)) + b"  -\n"
    base = sha(data.rstrip(b"\n") + b"\n")
    full = sha(base + b"\n" + git("ls-tree", commit, "--", *SOURCE_INPUTS))
    return {"base-inputs":base.decode(), "inputs":full.decode()}


def verify_transition(old, new):
    if git("show", new + ":Makefile") != expected_makefile(git("show", old + ":Makefile")):
        raise ValueError("Makefile contains changes beyond the reviewed dispatcher rule")
    paths = (*TREE_INPUTS[1:], *NATIVE_INPUTS, *LAUNCHER_INPUTS, *SOURCE_INPUTS)
    if git("ls-tree", old, "--", *paths) != git("ls-tree", new, "--", *paths):
        raise ValueError("Firmware compilation inputs changed")
    for path in ("Makefile", *NATIVE_INPUTS, *LAUNCHER_INPUTS):
        if (PROJECT/path).read_bytes() != git("show", new + ":" + path):
            raise ValueError("Live launcher differs from committed input: " + path)


def reconcile(base, apply=False):
    root=pb.build_root()
    workspace=root/"current"
    with ExitStack() as stack:
        lock=stack.enter_context((root/"package.lock").open("a"))
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for path in (workspace,pb.package_download_cache(root)):
            fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            stack.callback(os.close,fd)
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            info=os.fstat(fd)
            if info.st_uid!=os.getuid() or info.st_mode&0o077 or not os.path.samestat(info,path.stat()):
                raise ValueError("Invalid managed build directory")
        for marker in ("native-update","source-refresh","config-refresh.json",".jidu6111-cleaning"):
            if (workspace/marker).exists():
                raise ValueError("Recover unfinished operation: "+marker)
        if git("status","--porcelain","--untracked-files=all"):
            raise ValueError("Commit reviewed changes before reconciliation")
        doc=verify_local(base)
        expected=pb.identity(doc)
        old=expected["source_commit"]
        new=git("rev-parse","HEAD").decode().strip()
        if run("git","-C",workspace/"source","rev-parse","HEAD").decode().strip()!=old:
            raise ValueError("Workspace source differs from completed firmware")
        subprocess.run(["git","merge-base","--is-ancestor",old,new],cwd=PROJECT,check=True)
        if (workspace/"completed-build").read_text().strip()!=expected["build_id"]:
            raise ValueError("Workspace completed build differs from manifest")
        verify_primary(workspace)
        tree=workspace/"source/openwrt"
        info=json.loads((base/doc["build"]["buildinfo"]).read_text())
        pb.verify_kernel(tree,expected["kernel"],info["resolved_kernel_config"])
        pb.check_sdk(root/"sdk"/expected["build_id"],expected)
        frozen=workspace/"native-input"
        snapshot=snapshot_identity(frozen)
        if snapshot!=info["native_feed"]["snapshot"] or snapshot!=json.loads((frozen/"native-inputs.json").read_text())["snapshot"]:
            raise ValueError("Frozen native feed differs from completed firmware")
        verify_transition(old,new)
        before=identities(old,expected["key_sha256"],snapshot)
        after=identities(new,expected["key_sha256"],snapshot)
        receipt={"old_commit":old,"new_commit":new,"build_id":expected["build_id"],
                 "snapshot":snapshot,"before":before,"after":after}
        journal=workspace/"host-entrypoint-transition.json"
        if journal.exists() and json.loads(journal.read_text())!=receipt:
            raise ValueError("Existing transition journal differs")
        for name,previous in before.items():
            actual=(workspace/name).read_text().strip()
            if actual!=previous and (not journal.is_file() or actual!=after[name]):
                raise ValueError("Original identity cannot be reproduced: "+name)
        if apply:
            # Durable intent precedes the two atomic replacements. An interrupted
            # invocation may be rerun only with exactly the same verified inputs.
            atomic_text(journal,json.dumps(receipt,indent=2,sort_keys=True)+"\n")
            for name,value in after.items():
                atomic_text(workspace/name,value+"\n")
            verify_primary(workspace)
        print(json.dumps(receipt,indent=2,sort_keys=True))
        print("Reconciled host-only entrypoint" if apply else "Verified transition; no changes applied")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base",type=Path,default=Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"jidu6111/outputs/firmware")
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    try:
        reconcile(args.base.resolve(strict=True),args.apply)
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError) as error:
        parser.exit(1,f"{error}\n")


if __name__=="__main__":
    main()
