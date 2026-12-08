import os
import json
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ci_scope import ALL_GROUPS, CONFIG_GROUPS, classify, git_scope, git_groups, verification_groups


class ScopeTests(unittest.TestCase):
    def test_known_classes(self):
        self.assertEqual(classify([("M", "docs/building.md")]), "docs")
        self.assertEqual(classify([("M", "scripts/install-packages.py")]), "host")
        self.assertEqual(classify([("M", "scripts/package_build.py")]), "config")
        self.assertEqual(classify([("M", "scripts/native_firmware.py")]), "config")
        self.assertEqual(classify([("M", "sources/prebuilt-go.json")]), "config")
        self.assertEqual(classify([("M", "scripts/update-package.py")]), "host")
        self.assertEqual(classify([("M", "config/jidu6111.diffconfig")]), "config")
        self.assertEqual(classify([("M", "sources/openwrt.patch")]), "full")
        self.assertEqual(classify([("M", "scripts/unknown.py")]), "full")

    def test_conservative_changes(self):
        for changes in [
            [("D", "docs/old.md")],
            [("R100", "docs/new.md")],
            [("M", "sources/openwrt/README.md")],
            [("M", "docs/readme.md"), ("M", "Makefile")],
            [("M", ".github/workflows/firmware-release.yml")],
        ]:
            self.assertEqual(classify(changes), "full")

    def test_verification_groups(self):
        cases = [
            ([("M", "docs/ci-roadmap.md")], []),
            ([("M", "scripts/tests/test_status_leds.py")], []),
            ([("M", "sources/supplements/status-leds/README.md")], []),
            ([("M", "sources/supplements/status-leds/files/status-leds")], ["config", "native"]),
            ([("M", "scripts/native_firmware.py")], ["config", "native"]),
            ([("M", "sources/openwrt/package/kernel/mac80211/patches/ath11k/999-fix.patch")], ["config", "native", "mac80211"]),
            ([("A", "sources/openwrt/target/linux/qualcommbe/patches-6.18/999-fix.patch")], ["config", "native", "kernel", "mac80211"]),
            ([("M", "sources/openwrt/package/network/services/hostapd/patches/999-fix.patch"),
              ("M", "sources/openwrt/package/libs/libubox/patches/999-fix.patch")],
             ["config", "native", "hostapd", "networking"]),
            ([("M", "sources/openwrt/package/system/procd/patches/999-fix.patch")], ["config", "native", "system"]),
            ([("M", "sources/openwrt/package/system/procd/Makefile")], list(ALL_GROUPS)),
            ([("D", "sources/openwrt/package/system/procd/patches/999-fix.patch")], list(ALL_GROUPS)),
            ([("M", "sources/openwrt.commit")], list(ALL_GROUPS)),
            ([("M", "scripts/prepare-feeds.sh")], list(ALL_GROUPS)),
            ([("M", "scripts/ci_archives.py")], list(ALL_GROUPS)),
            ([("M", ".github/workflows/firmware-checks.yml")], list(ALL_GROUPS)),
        ]
        for changes, expected in cases:
            with self.subTest(changes=changes):
                self.assertEqual(verification_groups(changes), expected)

    def test_matrix_covers_original_targets_and_prepared_tests(self):
        workflow = (Path(__file__).resolve().parents[2] /
                    ".github/workflows/firmware-checks.yml").read_text()
        self.assertIn("fail-fast: false", workflow)
        self.assertIn("fromJSON(needs.scope.outputs.groups)", workflow)
        for target in ("target/linux", "package/kernel/mac80211",
                       "package/network/services/hostapd", "package/network/services/dnsmasq",
                       "package/network/utils/iw", "package/network/utils/iwinfo",
                       "package/libs/libubox", "package/system/procd"):
            self.assertIn(target, workflow)
        for test in ("test_dhcp_renew.py", "test_dnsmasq_lease_identity.py",
                     "test_dnsmasq_lease_reply.py", "test_ath11k_ce_recovery.py", "test_hostapd_csa.py"):
            self.assertIn(test, workflow)
        self.assertIn("needs: [scope, repository-tests, verify-feed]", workflow)
        import re
        for label in ("Restore exact native patch source archives",
                      "Verify and prepare selected native patch targets",
                      "Save verified patch source archives"):
            self.assertRegex(workflow, r"(?m)^      - if: matrix.group != 'config' && matrix.group != 'native'[^\n]*\n        name: " + re.escape(label))
        for label in ("Restore exact official Go archive",
                      "Verify default native optional feed configuration",
                      "Save exact official Go archive"):
            self.assertRegex(workflow, r"(?m)^      - if: matrix.group == 'native'[^\n]*\n        name: " + re.escape(label))
        for label in ("Verify canonical GCC and radio configurations",
                      "Test prepared DHCP renewal hook"):
            self.assertRegex(workflow, r"(?m)^      - if: matrix.group == 'config'[^\n]*\n        name: " + re.escape(label))


    def test_gate(self):
        workflow = (Path(__file__).resolve().parents[2] /
                    ".github/workflows/firmware-checks.yml").read_text()
        gate = workflow.split("  required:", 1)[1].split("      - run: |\n", 1)[1]
        command = "\n".join(line[10:] for line in gate.splitlines())
        for scope in ("success", "failure", "cancelled", "skipped"):
            for tests in ("success", "failure", "cancelled", "skipped"):
                for feed in ("success", "failure", "cancelled", "skipped"):
                    for expected in ("true", "false", ""):
                        wanted = scope == tests == "success" and (
                            (feed, expected) in {("success", "true"), ("skipped", "false")})
                        env = dict(os.environ, SCOPE=scope, TESTS=tests, FEED=feed,
                                   EXPECT_FEED=expected, VERIFY_GROUPS=json.dumps(["config", "native"] if expected == "true" else []))
                        result = subprocess.run(["bash", "-e", "-c", command], env=env,
                                                capture_output=True)
                        self.assertEqual(result.returncode == 0, wanted)

    def test_gate_rejects_invalid_matrix_plan(self):
        workflow = (Path(__file__).resolve().parents[2] /
                    ".github/workflows/firmware-checks.yml").read_text()
        gate = workflow.split("  required:", 1)[1].split("      - run: |\n", 1)[1]
        command = "\n".join(line[10:] for line in gate.splitlines())
        for groups in ('[]', '["config"]', '["native"]', '["kernel"]', '["config","unknown"]',
                       '["config","config"]', '["config","hostapd","kernel"]', 'null', ''):
            result = subprocess.run(["bash", "-e", "-c", command],
                                    env=dict(os.environ, SCOPE="success", TESTS="success",
                                             FEED="success", EXPECT_FEED="true", VERIFY_GROUPS=groups),
                                    capture_output=True)
            self.assertNotEqual(result.returncode, 0, groups)

    def test_git_diff(self):
        with tempfile.TemporaryDirectory() as root:
            before = os.getcwd()
            try:
                os.chdir(root)
                def git(*args):
                    return subprocess.check_output(["git", *args], stderr=subprocess.PIPE)
                git("init", "-q")
                git("config", "user.email", "ci@example.invalid")
                git("config", "user.name", "CI fixture")
                git("commit", "--allow-empty", "-qm", "base")
                base = git("rev-parse", "HEAD").decode().strip()
                Path("README.md").write_text("docs")
                git("add", ".")
                git("commit", "-qm", "docs")
                self.assertEqual(git_scope(base, "push", False), "docs")
                self.assertEqual(git_groups(base, "push", False), [])
                self.assertEqual(git_groups("0"*40, "push", False), list(ALL_GROUPS))
                self.assertEqual(git_groups(base, "push", False, "full"), [])
                self.assertEqual(git_groups(None, "workflow_dispatch", False, "config"), ["config", "native"])
                self.assertEqual(git_groups(None, "workflow_dispatch", False, "full"), list(ALL_GROUPS))
                self.assertEqual(git_groups(None, "workflow_dispatch", True, "config"), list(ALL_GROUPS))
                self.assertEqual(git_scope(base, "push", True), "full")
                self.assertEqual(git_scope("0"*40, "push", False), "full")
                self.assertEqual(git_scope(None, "workflow_dispatch", False), "config")
                for scope in ("docs", "host", "config", "full"):
                    self.assertEqual(git_scope(None, "workflow_dispatch", False, scope), scope)
                    self.assertEqual(git_scope(base, "push", False, scope), "docs")
                    self.assertEqual(git_scope(None, "workflow_dispatch", True, scope), "full")
                self.assertEqual(git_scope(None, "workflow_dispatch", False, "bad"), "full")
                git("rm", "README.md")
                git("commit", "-qm", "delete")
                self.assertEqual(git_scope("HEAD^", "push", False), "full")
            finally:
                os.chdir(before)
