"""Frozen optional feeds use the native firmware graph without changing base selections."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native_firmware as nf


class NativeFirmwareTests(unittest.TestCase):
    def snapshot(self, root):
        feed = root / "feed"
        feed.mkdir(parents=True)
        for name in nf.LOCAL:
            recipe = feed / name
            recipe.mkdir()
            (recipe / "Makefile").write_text(f"PKG_NAME:={name}\n")
        (feed / "adguardhome/engine-profile").write_text("experimental\n")
        provenance = root / nf.PROVENANCE
        provenance.parent.mkdir(parents=True)
        provenance.write_text(json.dumps({"commit": "1" * 40}))
        return root

    def test_frozen_input_identity_and_warm_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            snapshot = self.snapshot(root / "snapshot")
            tree = root / "openwrt"
            (tree / "feeds").mkdir(parents=True)
            (tree / "feeds.conf").write_text("src-git packages https://example.invalid/packages\n")
            frozen = root / "frozen"
            expected = nf.snapshot_identity(snapshot)
            with patch.object(nf, "native_command") as command, \
                    patch.object(nf, "base_source_seal", return_value="base"), \
                    patch.object(nf, "prebuilt_go_recipe"), \
                    patch.object(nf, "prepare_prebuilt_go", return_value={"root": "/verified/go", "mode": "test"}), \
                    patch.dict(nf.os.environ, {}, clear=False):
                self.assertEqual(nf.prepare(tree, snapshot, frozen, root / "dl", expected=expected), "/verified/go")
                calls = command.call_count
                sequence = [call.args[1:] for call in command.call_args_list]
                self.assertLess(sequence.index(("./scripts/feeds", "uninstall",
                                               "adguardhome", "luci-app-adguardhome")),
                                sequence.index(("./scripts/feeds", "install", "-a", "-p", "jidu")))
                self.assertEqual(nf.prepare(tree, snapshot, frozen, root / "dl", warm=True, expected=expected), "/verified/go")
                self.assertEqual(command.call_count, calls)
                (tree / "feeds/jidu/adguardhome/Makefile").write_text("changed")
                with self.assertRaisesRegex(ValueError, "differs from frozen"):
                    nf.prepare(tree, snapshot, frozen, root / "dl", warm=True, expected=expected)
                (snapshot / nf.PROVENANCE).write_text(json.dumps({"commit": "2" * 40}))
                with self.assertRaisesRegex(ValueError, "changed after input"):
                    nf.prepare(tree, snapshot, frozen, root / "dl", warm=True, expected=expected)

    def test_go_download_failure_does_not_create_frozen_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            snapshot = self.snapshot(root/"snapshot")
            tree = root/"openwrt"
            (tree/"feeds").mkdir(parents=True)
            (tree/"feeds.conf").write_text("src-git packages fixture\n")
            frozen = root/"frozen"
            with patch.object(nf,"prepare_prebuilt_go",side_effect=OSError("temporary download failure")), \
                 patch.object(nf,"prebuilt_go_recipe") as recipe, \
                 patch.object(nf,"native_command") as command:
                with self.assertRaisesRegex(OSError,"temporary download"):
                    nf.prepare(tree,snapshot,frozen,root/"downloads")
                self.assertFalse(frozen.exists())
                self.assertFalse((tree/"feeds/jidu").exists())
                self.assertEqual((tree/"feeds.conf").read_text(),"src-git packages fixture\n")
                recipe.assert_not_called()
                command.assert_not_called()

    def test_interrupted_preparation_resumes_only_with_same_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            snapshot=self.snapshot(root/"snapshot")
            tree=root/"openwrt";(tree/"feeds").mkdir(parents=True)
            (tree/"feeds.conf").write_text("src-git packages fixture\n")
            frozen=root/"frozen"
            go={"root":"/verified/go","mode":"test"}
            with patch.object(nf,"base_source_seal",return_value="base") as base, \
                 patch.object(nf,"prepare_prebuilt_go",return_value=go), \
                 patch.object(nf,"prebuilt_go_recipe"), \
                 patch.object(nf,"native_command",side_effect=OSError("interrupted indexing")) as command:
                with self.assertRaisesRegex(OSError,"interrupted indexing"):
                    nf.prepare(tree,snapshot,frozen,root/"downloads")
                self.assertTrue((frozen/"preparation.json").is_file())
                self.assertEqual(nf.recipe_tree_digest(tree/"feeds/jidu"),
                                 nf.recipe_tree_digest(snapshot/"feed"))
                command.side_effect=None
                base.return_value="changed upstream"
                with self.assertRaisesRegex(ValueError,"upstream sources changed"):
                    nf.prepare(tree,snapshot,frozen,root/"downloads")
                base.return_value="base"
                recipe=tree/"feeds/jidu/adguardhome/Makefile"
                original=recipe.read_bytes();recipe.write_text("unrecognized edit")
                with self.assertRaisesRegex(ValueError,"unrelated source edits"):
                    nf.prepare(tree,snapshot,frozen,root/"downloads")
                recipe.write_bytes(original)
                self.assertEqual(nf.prepare(tree,snapshot,frozen,root/"downloads"),go["root"])
                self.assertEqual((tree/"feeds.conf").read_text().count("src-cpy jidu "),1)
                self.assertTrue((frozen/"native-inputs.json").is_file())

    def test_retry_accepts_only_exact_temporary_conflict_links(self):
        with tempfile.TemporaryDirectory() as directory:
            tree=Path(directory)
            link=tree/"package/feeds/packages/fwknop"
            link.parent.mkdir(parents=True)
            target=tree/"feeds/packages/net/fwknop";target.mkdir(parents=True)
            link.symlink_to(target)
            nf.check_preparation_links(tree,{},resuming=True)
            with self.assertRaisesRegex(ValueError,"Unexpected new feed link"):
                nf.check_preparation_links(tree,{})
            link.unlink();link.symlink_to(tree/"unrelated")
            with self.assertRaisesRegex(ValueError,"Unexpected new feed link"):
                nf.check_preparation_links(tree,{},resuming=True)

    def test_config_preserves_base_and_checks_origins(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            config = tree / ".config"
            base = "CONFIG_PACKAGE_base=y\nCONFIG_PACKAGE_old=m\nCONFIG_KERNEL_FEATURE=y\n"
            config.write_text(base)
            def recipe(tree, name):
                feed = "jidu" if name in nf.LOCAL else "packages" if name == "tailscale" else "luci"
                return f"package/feeds/{feed}/{name}"
            with patch.object(nf, "native_command"), patch.object(nf, "package_recipe", side_effect=recipe):
                nf.configure(tree, "/verified/go")
                self.assertIn("CONFIG_PACKAGE_base=y", config.read_text())
                self.assertIn("CONFIG_PACKAGE_tailscale=m", config.read_text())
            for old, new in (("CONFIG_PACKAGE_base=y", "CONFIG_PACKAGE_base=m"),
                             ("CONFIG_PACKAGE_old=m", "# CONFIG_PACKAGE_old is not set"),
                             ("CONFIG_KERNEL_FEATURE=y", "# CONFIG_KERNEL_FEATURE is not set")):
                config.write_text(base)
                def mutate(*args):
                    config.write_text(config.read_text().replace(old, new))
                with patch.object(nf, "native_command", side_effect=mutate), \
                        self.assertRaisesRegex(ValueError, "unexpectedly changed"):
                    nf.configure(tree, "/verified/go")

    def test_prepared_seal_binds_native_recipe_bytes_and_modes(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            (tree/"package/feeds").mkdir(parents=True)
            feed = tree/"feeds/jidu"
            feed.mkdir(parents=True)
            (tree/"feeds.conf").write_text("src-cpy jidu /fixture/feed\n")
            recipe = feed/"Makefile"
            recipe.write_text("fixture\n")
            (tree/".gitignore").write_text("/feeds/\n/feeds.conf\n/package/feeds/\n")
            subprocess.run(["git","init","-q",tree],check=True)
            subprocess.run(["git","-C",tree,"add",".gitignore"],check=True)
            subprocess.run(["git","-C",tree,"-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm","fixture"],check=True)
            script = Path(nf.__file__).with_name("prepare-feeds.sh")
            def seal():
                return subprocess.check_output(["bash",script,"--snapshot",tree])
            recipe.chmod(0o644)
            first = seal()
            recipe.chmod(0o600)
            self.assertNotEqual(first,seal())
            recipe.chmod(0o644)
            self.assertEqual(first,seal())
            recipe.write_text("changed\n")
            self.assertNotEqual(first,seal())

    def test_both_engine_snapshots_are_admitted_but_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.snapshot(Path(directory)/"snapshot")
            experimental = nf.snapshot_identity(root)
            marker = root/"feed/adguardhome/engine-profile"
            marker.write_text("optimized\n")
            self.assertNotEqual(experimental, nf.snapshot_identity(root))
            marker.write_text("invalid\n")
            with self.assertRaisesRegex(ValueError, "Unknown canonical"):
                nf.snapshot_identity(root)

    def test_linked_recipe_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.snapshot(Path(directory)/"snapshot")
            (root/"feed/adguardhome/linked").symlink_to(root/nf.PROVENANCE)
            with self.assertRaisesRegex(ValueError,"plain materialized"):
                nf.snapshot_identity(root)


if __name__ == "__main__":
    unittest.main()
