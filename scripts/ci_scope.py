#!/usr/bin/env python3
"""Conservative firmware-check classification and required-job contract."""
import argparse
import json
import os
import subprocess
from pathlib import Path

HOST_FILES = {
    "scripts/install-packages.py", "scripts/package_dashboard.py",
    "scripts/package_transactions.py", "scripts/release-operator.sh",
    "scripts/release_feed.py", "scripts/update-package.py",
    "scripts/reconcile-update-entrypoint.py",
    "scripts/promotion.py", "scripts/release_workflow.py",
}
HOST_TESTS = {
    "test_install_packages.py", "test_package_dashboard.py",
    "test_package_build.py", "test_release_feed.py",
    "test_release_workflow.py", "test_firmware_channels.py",
    "test_hardware_evidence.py", "test_native_update.py",
    "test_reconcile_update_entrypoint.py", "test_status_leds.py",
}

# These helpers now participate in normal firmware preparation, rather
# than only running host-side supplemental package commands.
NATIVE_CONFIG_FILES = {
    "scripts/package_build.py", "scripts/native_firmware.py",
    "scripts/prebuilt_go.py", "sources/prebuilt-go.json",
    "scripts/build-supplements.py", "scripts/resolve-native-feed.py",
    "scripts/materialize-adguardhome.py", "scripts/materialize-luci-adguardhome.py",
    "sources/supplements/vantage/materialize.py",
    "scripts/tests/test_adguard_profile_build.py", "scripts/tests/test_native_batch.py",
    "scripts/tests/test_native_feed_archive.py", "scripts/tests/test_native_firmware.py",
    "scripts/tests/test_prebuilt_go.py", "scripts/tests/test_resolve_native_feed.py",
    "scripts/tests/test_supplement_collection.py", "scripts/tests/test_vantage_materialize.py",
}


PATCH_GROUPS = ("kernel", "mac80211", "hostapd", "networking", "system")
CONFIG_GROUPS = ("config", "native")
ALL_GROUPS = (*CONFIG_GROUPS, *PATCH_GROUPS)
PATCH_PATHS = {
    "sources/openwrt/target/linux/generic/": ("kernel", "mac80211"),
    "sources/openwrt/target/linux/qualcommbe/": ("kernel", "mac80211"),
    "sources/openwrt/package/kernel/mac80211/patches/": ("mac80211",),
    "sources/openwrt/package/network/services/hostapd/patches/": ("hostapd",),
    "sources/openwrt/package/network/services/dnsmasq/patches/": ("networking",),
    "sources/openwrt/package/network/utils/iw/patches/": ("networking",),
    "sources/openwrt/package/network/utils/iwinfo/patches/": ("networking",),
    "sources/openwrt/package/libs/libubox/patches/": ("networking",),
    "sources/openwrt/package/system/procd/patches/": ("system",),
}
SUPPLEMENTS = {"adguardhome", "cake-autorate", "luci-adguardhome", "status-leds", "vantage"}


def classify(changes):
    """Only known host/docs/config paths may avoid full patch preparation."""
    scope = "docs"
    for status, path in changes:
        if status not in {"A", "M"}:
            return "full"
        if path.endswith(".md") and (
                path in {"README.md", "AGENTS.md", "sources/jidu6111-driver-audit.md",
                         ".github/PULL_REQUEST_TEMPLATE.md"}
                or path.startswith(("docs/", ".coderabbit/instructions/"))
                or path in {f"sources/supplements/{name}/README.md" for name in SUPPLEMENTS}):
            continue
        if (path in HOST_FILES or path.startswith("scripts/package-dashboard/")
                or path in {"scripts/tests/" + t for t in HOST_TESTS}):
            if scope == "docs":
                scope = "host"
        elif (path.startswith("config/") or path == "sources/prebuilt.json" or path in NATIVE_CONFIG_FILES
              or any(path.startswith(f"sources/supplements/{name}/") for name in SUPPLEMENTS)):
            scope = "config"
        else:
            return "full"
    return scope


def verification_groups(changes):
    groups = set()
    for status, path in changes:
        matched = next((selected for prefix, selected in PATCH_PATHS.items()
                        if status in {"A", "M"} and path.startswith(prefix)
                        and path.endswith(".patch")), None)
        if matched:
            groups.update((*CONFIG_GROUPS, *matched))
            continue
        kind = classify([(status, path)])
        if kind == "full":
            return list(ALL_GROUPS)
        if kind == "config":
            groups.update(CONFIG_GROUPS)
    return [group for group in ALL_GROUPS if group in groups]


def git_changes(base):
    if not base or subprocess.run(["git", "cat-file", "-e", base + "^{commit}"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        return None
    result = subprocess.run(["git", "diff", "--no-renames", "--name-status", "-z",
                             base, "HEAD", "--"], capture_output=True, check=True)
    fields = result.stdout.split(bytes([0]))
    if fields[-1] != b"" or len(fields) % 2 != 1:
        return None
    return [(os.fsdecode(fields[i]), os.fsdecode(fields[i+1])) for i in range(0,len(fields)-1,2)]


def git_groups(base, event, full, manual_scope="config"):
    if full:
        return list(ALL_GROUPS)
    if event == "workflow_dispatch":
        return {"docs": [], "host": [], "config": list(CONFIG_GROUPS)}.get(manual_scope, list(ALL_GROUPS))
    changes = git_changes(base)
    return list(ALL_GROUPS) if changes is None else verification_groups(changes)

def git_scope(base, event, full, manual_scope="config"):
    if full:
        return "full"
    if event == "workflow_dispatch":
        return manual_scope if manual_scope in {"docs", "host", "config", "full"} else "full"
    changes = git_changes(base)
    return "full" if changes is None else classify(changes)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["classify"])
    args = parser.parse_args()
    scope = git_scope(os.environ.get("BASE"), os.environ.get("EVENT"),
                      os.environ.get("FULL") == "true",
                      os.environ.get("MANUAL_SCOPE") or "config")
    groups = git_groups(os.environ.get("BASE"), os.environ.get("EVENT"),
                        os.environ.get("FULL") == "true",
                        os.environ.get("MANUAL_SCOPE") or "config")
    values = {"kind": scope, "feed": bool(groups),
              "patches": any(group in PATCH_GROUPS for group in groups),
              "prebuilt": bool(groups), "native": scope != "docs",
              "groups": json.dumps(groups, separators=(",", ":"))}
    output = "\n".join(f"{k}={str(v).lower()}" for k, v in values.items()) + "\n"
    print(output, end="")
    if os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
            stream.write(output)

if __name__ == "__main__":
    main()
