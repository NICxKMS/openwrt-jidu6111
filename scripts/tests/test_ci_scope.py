import os
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ci_scope import classify, git_scope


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
                                   EXPECT_FEED=expected)
                        result = subprocess.run(["bash", "-e", "-c", command], env=env,
                                                capture_output=True)
                        self.assertEqual(result.returncode == 0, wanted)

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
