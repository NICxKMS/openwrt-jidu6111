"""A downstream feed must survive native SDK export and restore."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import package_build as pb


class NativeFeedArchiveTests(unittest.TestCase):
    def test_linked_feed_is_archived_as_physical_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree, scratch, local = root/"openwrt", root/"scratch", root/"downstream"
            (tree/"feeds/packages").mkdir(parents=True)
            (local/"demo").mkdir(parents=True)
            scratch.mkdir()
            (local/"demo/Makefile").write_text("native recipe")
            (tree/"feeds/jidu").symlink_to(local)
            (tree/"feeds.conf").write_text(f"src-link jidu {local}\nsrc-git packages https://example.invalid/repo\n")
            paths = pb.archive_feed_paths(tree, scratch)
            archive = root/"recipes.tar"
            subprocess.run(["tar","-C",tree,"-cf",archive,*paths],check=True)
            unpack = root/"unpack"
            unpack.mkdir()
            subprocess.run(["tar","-xf",archive,"-C",unpack],check=True)
            self.assertFalse((unpack/"feeds/jidu").is_symlink())
            self.assertEqual(pb.recipe_tree_digest(local),pb.recipe_tree_digest(unpack/"feeds/jidu"))
            (tree/"feeds.conf").write_text(f"src-link other {local}\n")
            (tree/"feeds/other").symlink_to(local)
            with self.assertRaisesRegex(ValueError,"Unexpected linked"):
                pb.archive_feed_paths(tree, scratch)

    def test_archived_go_defaults_do_not_reuse_old_host_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "Config-build.in"
            config.write_text('config GOLANG_EXTERNAL_BOOTSTRAP_ROOT\n\tstring\n\tdefault "/old/host/go"\n\n'
                              'config GOLANG_BUILD_BOOTSTRAP\n\tbool\n\tdefault n\n')
            pb.restore_go_defaults(root)
            self.assertIn('default ""', config.read_text())
            self.assertIn('default y', config.read_text())
            before = config.read_bytes()
            pb.restore_go_defaults(root)
            self.assertEqual(config.read_bytes(), before)

    def test_local_luci_version_is_captured_and_restored(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            (tree/"package").mkdir()
            local = tree/"feeds/jidu/demo"
            local.mkdir(parents=True)
            (tree/"feeds/luci").mkdir()
            (tree/"feeds/luci/luci.mk").write_text(
                "PKG_SRC_VERSION:=1.2-r1\nPKG_PO_VERSION:=1.2-r1\nPKG_GITBRANCH:=LuCI local recipe\n")
            makefile=local/"Makefile"
            makefile.write_text(f"TOPDIR:={tree}\ninclude $(TOPDIR)/feeds/luci/luci.mk\n")
            subprocess.run(["git","init","-q",tree],check=True)
            # The helper is not itself a package recipe.
            records=tree/pb.LUCI_VERSION_RECORD
            pb.capture_luci_versions(tree,records)
            self.assertEqual(json.loads(records.read_text())["feeds/jidu/demo/Makefile"]["source"],"1.2-r1")
            pb.restore_luci_versions(tree)
            self.assertIn("PKG_SRC_VERSION?",makefile.read_text())


if __name__ == "__main__":
    unittest.main()
