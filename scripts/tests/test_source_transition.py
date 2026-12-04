"""Offline integration tests of exact upstream pin transitions."""

import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from source_transition import cleanup_level


class TransitionTests(unittest.TestCase):
    def setUp(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        clean_env = patch.dict(os.environ, env, clear=True)
        clean_env.start()
        self.addCleanup(clean_env.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.upstream = self.root / "upstream"
        self.project = self.root / "project"
        for repo in (self.upstream, self.project):
            repo.mkdir()
            self.git(repo, "init", "-b", "main")
            self.git(repo, "config", "user.name", "Fixture")
            self.git(repo, "config", "user.email", "fixture@example.invalid")
        self.write(self.upstream, ".gitignore", "/build_dir/\n/staging_dir/\n/bin/\n/.config\n/dl/\n")
        self.write(self.upstream, "Makefile",
                   "clean:\n\trm -rf build_dir/target-test bin\n\t@echo clean >> ../calls\n"
                   "targetclean: clean\n\trm -rf build_dir/toolchain-test\n\t@echo targetclean >> ../calls\n"
                   "dirclean: targetclean\n\trm -rf staging_dir\n\t@echo dirclean >> ../calls\n")
        self.write(self.upstream, "README.md", "old\n")
        self.write(self.upstream, "package/base-files/files/etc/test", "old\n")
        self.commit(self.upstream)
        self.git(self.upstream, "switch", "-c", "board")
        self.write(self.upstream, "board", "fixture\n")
        self.commit(self.upstream)
        self.git(self.upstream, "switch", "main")
        self.write(self.upstream, "base", "fixture\n")
        self.commit(self.upstream)
        self.git(self.upstream, "merge", "--no-ff", "-m", "first pin", "board")
        self.write(self.project, ".gitignore", "/openwrt/\n/calls\n")
        self.write(self.project, "sources/openwrt.commit",
                   self.git(self.upstream, "cat-file", "commit", "HEAD"))
        self.write(self.project, "sources/openwrt.patch", "")
        self.overlay = "target/linux/qualcommbe/patches-6.18/100-test.patch"
        self.write(self.project, "sources/openwrt/" + self.overlay, "downstream patch\n")
        self.write(self.project, "sources/openwrt/package/base-files/files/etc/test2", "x\n")
        self.write(self.project, "config/jidu6111.diffconfig", "CONFIG_TEST=y\n")
        self.commit(self.project)
        self.tree = self.project / "openwrt"
        (self.project / "scripts").mkdir()
        for name in ("bootstrap-source.sh", "source_transition.py"):
            shutil.copyfile(SCRIPTS / name, self.project / "scripts" / name)
        self.command = ["bash", str(self.project / "scripts/bootstrap-source.sh")]
        self.env = dict(os.environ, JIDU6111_OPENWRT_REFERENCE=str(self.upstream))
        self.run_source()

    def test_immutable_bundle_reuses_exact_merge_and_reapplies_overlays(self):
        bundle = self.root / "source.bundle"
        original = self.root / "original-tree"
        self.tree.rename(original)
        self.env["JIDU6111_OPENWRT_BUNDLE"] = str(bundle)
        self.run_source()
        self.assertTrue(bundle.is_file())
        expected = self.git(self.tree, "rev-parse", "HEAD")
        self.assertEqual(expected, self.git(original, "rev-parse", "HEAD"))
        self.tree.rename(self.root / "cold-tree")
        del self.env["JIDU6111_OPENWRT_REFERENCE"]
        self.run_source()
        self.assertEqual(self.git(self.tree, "rev-parse", "HEAD"), expected)
        self.assertEqual((self.tree / self.overlay).read_text(), "downstream patch\n")
        self.assertEqual((self.tree / ".git/jidu6111-inputs").read_bytes(),
                         (original / ".git/jidu6111-inputs").read_bytes())
        self.tree.rename(self.root / "warm-tree")
        bundle.write_bytes(b"corrupt bundle")
        # The normal origin fallback is redirected to the local fixture; no
        # network is required to exercise exact pinned parent reconstruction.
        self.env.update(GIT_CONFIG_COUNT="1",
                        GIT_CONFIG_KEY_0=f"url.{self.upstream.as_uri()}.insteadOf",
                        GIT_CONFIG_VALUE_0="https://github.com/openwrt/openwrt.git")
        result = self.run_source()
        self.assertIn("Ignoring invalid OpenWrt bundle", result.stderr)
        self.assertEqual(self.git(self.tree, "rev-parse", "HEAD"), expected)
        self.assertEqual((self.tree / self.overlay).read_text(), "downstream patch\n")
        self.assertEqual(bundle.read_bytes(), b"corrupt bundle")
        self.tree.rename(self.root / "fallback-tree")
        self.git(self.upstream, "commit", "--allow-empty", "-m", "wrong bundle pin")
        bundle.unlink()
        self.git(self.upstream, "bundle", "create", str(bundle), "HEAD")
        result = self.run_source()
        self.assertIn("Ignoring invalid OpenWrt bundle", result.stderr)
        self.assertEqual(self.git(self.tree, "rev-parse", "HEAD"), expected)
        self.assertEqual((self.tree / ".git/jidu6111-inputs").read_bytes(),
                         (original / ".git/jidu6111-inputs").read_bytes())
        self.assertFalse(list(self.project.glob(".openwrt-source.*")))

    def git(self, repo, *args):
        return subprocess.check_output(["git", "-C", str(repo), *args],
                                       stderr=subprocess.DEVNULL)

    def write(self, root, name, contents):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents if isinstance(contents, bytes) else contents.encode())

    def commit(self, repo):
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-m", "fixture")

    def generated(self):
        for name in ("build_dir/target-test", "build_dir/toolchain-test", "staging_dir/host", "dl", "bin"):
            (self.tree / name).mkdir(parents=True, exist_ok=True)
            (self.tree / name / "sentinel").touch()
        (self.tree / ".config").touch()

    def run_source(self, *args, success=True):
        result = subprocess.run([*self.command, *args], env=self.env, capture_output=True, text=True)
        if success:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def update_pin(self, changes, *, retire_overlay=False, config_change=False):
        # Construct an actual two-parent merge with no unrelated file changes.
        self.git(self.upstream, "switch", "board")
        for name, contents in changes.items():
            self.write(self.upstream, name, contents)
        self.commit(self.upstream)
        self.git(self.upstream, "switch", "main")
        self.git(self.upstream, "merge", "--no-ff", "-m", "next pin", "board")
        pin = self.git(self.upstream, "rev-parse", "HEAD").decode().strip()
        self.git(self.tree, "fetch", "--no-tags", str(self.upstream), pin)
        self.write(self.project, "sources/openwrt.commit",
                   self.git(self.upstream, "cat-file", "commit", pin))
        if retire_overlay:
            (self.project / "sources/openwrt" / self.overlay).unlink()
            # Keep the overlay directory represented in Git.
            self.write(self.project, "sources/openwrt/package/base-files/files/etc/other", "other\n")
        if config_change:
            self.write(self.project, "config/jidu6111.diffconfig", "CONFIG_TEST=n\n")
        self.commit(self.project)
        return pin

    def test_cleanup_policy_is_conservative(self):
        for paths, expected in (
            ([], "none"), (["README.md"], "none"),
            (["target/linux/qualcommbe/dts/demo.dts"], "clean"),
            (["target/linux/mediatek/patches-6.18/test.patch"], "dirclean"),
            (["package/base-files/files/etc/config"], "clean"),
            (["target/linux/generic/kernel-6.18"], "targetclean"),
            (["target/linux/generic/hack-6.18/test.patch"], "targetclean"),
            (["target/linux/qualcommbe/Makefile"], "dirclean"),
            (["package/libs/openssl/Makefile"], "dirclean"),
            (["toolchain/gcc/Makefile"], "targetclean"),
            (["tools/cmake/Makefile"], "dirclean"),
            (["include/package.mk"], "dirclean"),
            (["README.md", "rules.mk"], "dirclean"),
        ):
            with self.subTest(paths=paths):
                self.assertEqual(cleanup_level(paths), expected)

    def test_new_upstream_pin_uses_effective_tree_not_pin_hash(self):
        self.generated()
        pin = self.update_pin({"README.md": "new\n", "package/libs/demo/Makefile": "new recipe\n"})
        result = self.run_source()
        self.assertIn("native cleanup: dirclean", result.stdout)
        self.assertEqual(self.git(self.tree, "rev-parse", "HEAD").decode().strip(), pin)
        self.assertEqual((self.tree / "README.md").read_text(), "new\n")
        self.assertTrue((self.tree / "dl/sentinel").exists())
        self.assertFalse((self.tree / "build_dir/toolchain-test").exists())
        self.assertFalse((self.tree / "staging_dir").exists())
        self.assertTrue((self.tree / ".git/jidu6111-config-required").exists())
        self.run_source()

    def test_upstream_absorbs_overlay_without_duplicate_or_rebuild(self):
        self.generated()
        # Use a merge with identical first-parent tree, and absorb the
        # downstream file into its upstream location.
        self.git(self.upstream, "switch", "board")
        self.write(self.upstream, self.overlay, "downstream patch\n")
        self.commit(self.upstream)
        self.git(self.upstream, "switch", "main")
        self.git(self.upstream, "merge", "--no-ff", "-m", "absorb overlay", "board")
        pin = self.git(self.upstream, "rev-parse", "HEAD").decode().strip()
        self.git(self.tree, "fetch", "--no-tags", str(self.upstream), pin)
        self.write(self.project, "sources/openwrt.commit",
                   self.git(self.upstream, "cat-file", "commit", pin))
        (self.project / "sources/openwrt" / self.overlay).unlink()
        self.commit(self.project)
        result = self.run_source()
        self.assertIn("Effective source changes: 0 paths; native cleanup: none", result.stdout)
        self.assertEqual(self.git(self.tree, "rev-parse", "HEAD").decode().strip(), pin)
        self.assertEqual((self.tree / self.overlay).read_text(), "downstream patch\n")
        self.assertEqual(self.git(self.tree, "ls-files", self.overlay).decode().strip(), self.overlay)
        self.assertTrue((self.tree / "build_dir/target-test/sentinel").exists())
        self.assertTrue((self.tree / "build_dir/toolchain-test/sentinel").exists())
        self.assertTrue((self.tree / "dl/sentinel").exists())

    def test_other_target_local_data_preserves_all_compiled_state(self):
        self.generated()
        self.update_pin({"target/linux/mediatek/patches-6.18/001-test.patch": "patch\n"})
        result = self.run_source()
        self.assertIn("native cleanup: none", result.stdout)
        self.assertTrue((self.tree / "build_dir/target-test/sentinel").exists())
        self.assertTrue((self.tree / "build_dir/toolchain-test/sentinel").exists())
        self.assertTrue((self.tree / "staging_dir/host/sentinel").exists())

    def test_unrelated_image_reference_does_not_invalidate_other_target_patches(self):
        self.generated()
        self.update_pin({"target/linux/mediatek/image/fixture.txt": "fixture\n",
                         "target/linux/mediatek/patches-6.18/001-test.patch": "patch\n"})
        # Unknown image content changes still take the conservative fallback.
        self.assertIn("native cleanup: dirclean", self.run_source().stdout)
        self.generated()
        # Establish an unrelated shared reference in the preceding pin, then
        # change only the other target's independent data.
        self.update_pin({"include/fixture.mk": "# target/linux/mediatek/image/*.mk\n"})
        self.run_source()
        self.generated()
        self.update_pin({"target/linux/mediatek/patches-6.18/001-test.patch": "updated patch\n"})
        self.assertIn("native cleanup: none", self.run_source().stdout)
        self.assertTrue((self.tree / "build_dir/target-test/sentinel").exists())

    def test_cross_target_reference_prevents_assuming_independence(self):
        self.generated()
        self.update_pin({"target/linux/mediatek/dts/shared.dtsi": "device data\n",
                         "target/linux/qualcommbe/dts/demo.dts": '#include "../../mediatek/dts/shared.dtsi"\n'})
        result = self.run_source()
        self.assertIn("native cleanup: dirclean", result.stdout)
        self.assertFalse((self.tree / "staging_dir").exists())
        self.assertTrue((self.tree / "dl/sentinel").exists())

    def test_make_expression_reference_prevents_isolation(self):
        self.generated()
        self.update_pin({"include/fixture.mk": "DATA:=$(shell cat $(TOPDIR)/target/linux/mediatek/config-6.18)\n",
                         "target/linux/mediatek/config-6.18": "old\n"})
        self.run_source()
        self.generated()
        self.update_pin({"target/linux/mediatek/config-6.18": "new\n"})
        self.assertIn("native cleanup: dirclean", self.run_source().stdout)

    def test_symlink_into_other_target_prevents_no_clean_reuse(self):
        self.generated()
        self.git(self.upstream, "switch", "board")
        target = self.upstream / "target/linux/qualcommbe/dts"
        target.mkdir(parents=True)
        (target / "shared.dtsi").symlink_to("../../mediatek/dts/shared.dtsi")
        self.git(self.upstream, "add", "-A")
        self.git(self.upstream, "commit", "-m", "cross-target symlink")
        self.git(self.upstream, "switch", "main")
        self.update_pin({"target/linux/mediatek/dts/shared.dtsi": "device data\n"})
        self.assertIn("native cleanup: dirclean", self.run_source().stdout)

    def test_other_target_makefile_is_not_assumed_independent(self):
        self.generated()
        self.update_pin({"target/linux/mediatek/Makefile": "BOARD:=mediatek\n"})
        self.assertIn("native cleanup: dirclean", self.run_source().stdout)

    def test_documentation_pin_uses_no_explicit_clean(self):
        self.generated()
        self.update_pin({"README.md": "updated docs\n"})
        result = self.run_source()
        self.assertIn("native cleanup: none", result.stdout)
        self.assertTrue((self.tree / "build_dir/target-test/sentinel").exists())
        self.assertFalse((self.project / "calls").exists())

    def test_generic_kernel_change_invalidates_cross_toolchain(self):
        self.generated()
        self.update_pin({"target/linux/generic/kernel-6.18": "LINUX_VERSION=.66\n"})
        result = self.run_source()
        self.assertIn("native cleanup: targetclean", result.stdout)
        self.assertFalse((self.tree / "build_dir/toolchain-test").exists())
        self.assertTrue((self.tree / "staging_dir/host/sentinel").exists())
        self.assertTrue((self.tree / "dl/sentinel").exists())

    def test_combined_source_and_config_changes_use_full_native_clean(self):
        self.generated()
        self.update_pin({"README.md": "new\n"}, config_change=True)
        result = self.run_source()
        self.assertIn("native cleanup: dirclean", result.stdout)
        self.assertFalse((self.tree / "staging_dir").exists())
        self.assertTrue((self.tree / "dl/sentinel").exists())

    def test_missing_config_refuses_preflight_without_marker_and_is_retryable(self):
        self.generated()
        self.update_pin({"package/libs/demo/Makefile": "new recipe\n"})
        (self.tree / ".config").unlink()
        commit = self.git(self.project, "rev-parse", "HEAD").decode().strip()
        for args in (("--check-refresh", commit), ()):
            result = self.run_source(*args, success=False)
            self.assertIn("Missing configuration for native cleanup", result.stderr)
            self.assertFalse((self.tree / ".git/jidu6111-refreshing").exists())
            self.assertTrue((self.tree / "build_dir/target-test/sentinel").exists())
        (self.tree / ".config").touch()
        self.run_source("--check-refresh", commit)
        self.run_source()
        self.assertFalse((self.tree / "build_dir/target-test/sentinel").exists())

    def test_project_environment_cannot_redirect_bootstrap(self):
        # A different project must never be modified under this checkout's lock.
        other = self.root / "other"
        other.mkdir()
        self.env["JIDU6111_OPENWRT_PROJECT"] = str(other)
        self.run_source()
        self.assertFalse((other / "openwrt").exists())

    def test_dirty_source_blocks_new_pin_before_cleanup(self):
        self.generated()
        self.update_pin({"README.md": "new\n"})
        self.write(self.tree, "README.md", "private edit\n")
        self.run_source(success=False)
        self.assertEqual((self.tree / "README.md").read_text(), "private edit\n")
        self.assertTrue((self.tree / "build_dir/target-test/sentinel").exists())
        self.assertFalse((self.tree / ".git/jidu6111-refreshing").exists())
