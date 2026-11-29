"""Cheap integration checks for the local WSL build entry points."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[2]
SCRIPTS = PROJECT / "scripts"


class LocalBuilderTests(unittest.TestCase):
    def test_local_build_and_package_hold_both_locks(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            shutil.copyfile(PROJECT / "Makefile", project / "Makefile")
            scripts = project / "scripts"
            scripts.mkdir()
            for name in ("bootstrap-source.sh", "prepare-feeds.sh"):
                (scripts / name).write_text("#!/bin/bash\nexit 0\n")
            shutil.copyfile(SCRIPTS / "local-space.sh", scripts / "local-space.sh")
            tree = project / "openwrt"
            tree.mkdir()
            (tree / "build_dir").mkdir()
            (tree / "tmp").mkdir()
            recipe = tree / "package/test"
            recipe.mkdir(parents=True)
            (recipe / "Makefile").touch()
            (tree / "tmp/.packageinfo").write_text(
                "Source-Makefile: package/test/Makefile\nPackage: demo\n"
            )
            (tree / ".config").write_text(
                "CONFIG_TARGET_DEVICE_qualcommbe_ipq95xx_DEVICE_jiorouter_ax6000-jidu6111=y\n"
                "CONFIG_PACKAGE_demo=m\n"
            )
            (tree / "Makefile").write_text(
                ".PHONY: all package/test/compile clean\n"
                "all package/test/compile:\n"
                "\t@test -d \"$(DL_DIR)\"\n"
                "\t@! flock -n .. true\n"
                "\t@! flock -n \"$(DL_DIR)\" true\n"
                "\t@echo \"$@ $(JIDU6111_NO_ROOTFS_CACHE)\" >> ../calls\n"
                "clean:\n\t@! flock -n .. true\n\t@echo clean >> ../calls\n"
            )
            cache = project / "cache"
            env = dict(os.environ, JIDU6111_BUILD_ROOT=str(project / "state"),
                       JIDU6111_DOWNLOAD_CACHE=str(cache))
            env.pop("CHANNEL", None)
            for args in (["build"], ["build", "ROOTFS_CACHE=1"],
                         ["package", "PACKAGE=demo"], ["clean-local"]):
                result = subprocess.run(["make", *args], cwd=project, env=env,
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((project / "calls").read_text().splitlines(),
                             ["all 1", "all ", "package/test/compile ", "clean"])

    def test_bootstrap_reuses_exact_local_merge_and_preserves_edits(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = root / "reference"
            reference.mkdir()

            def git(*args):
                return subprocess.check_output(["git", "-C", str(reference), *args],
                                               stderr=subprocess.DEVNULL)

            git("init", "-b", "main")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            (reference / "base").write_text("old\n")
            git("add", ".")
            git("commit", "-m", "base")
            git("switch", "-c", "side")
            (reference / "side").write_text("side\n")
            git("add", ".")
            git("commit", "-m", "side")
            git("switch", "main")
            (reference / "main").write_text("main\n")
            git("add", ".")
            git("commit", "-m", "main")
            git("merge", "--no-ff", "-m", "merge", "side")
            pin = git("rev-parse", "HEAD").decode().strip()
            project = root / "project"
            sources = project / "sources"
            (sources / "openwrt").mkdir(parents=True)
            (sources / "openwrt.commit").write_bytes(git("cat-file", "commit", pin))
            (sources / "openwrt.patch").write_text(
                "diff --git a/base b/base\n--- a/base\n+++ b/base\n@@ -1 +1 @@\n-old\n+new\n"
            )
            (sources / "openwrt/overlay").write_text("overlay\n")
            env = dict(os.environ, JIDU6111_OPENWRT_PROJECT=str(project),
                       JIDU6111_OPENWRT_REFERENCE=str(reference))
            command = ["bash", str(SCRIPTS / "bootstrap-source.sh")]
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            tree = project / "openwrt"
            self.assertEqual((tree / "base").read_text(), "new\n")
            self.assertEqual((tree / "overlay").read_text(), "overlay\n")
            self.assertEqual(subprocess.check_output(
                ["git", "-C", str(tree), "rev-parse", "HEAD"], text=True).strip(), pin)
            (tree / "base").write_text("developer edit\n")
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((tree / "base").read_text(), "developer edit\n")
            (sources / "openwrt/overlay").write_text("changed\n")
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((tree / "base").read_text(), "developer edit\n")
            self.assertEqual((tree / "overlay").read_text(), "overlay\n")
