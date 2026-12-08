"""Managed collection launcher and native feed export contracts."""
import importlib.util
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
script = Path(__file__).resolve().parents[1] / "build-supplements.py"
spec = importlib.util.spec_from_file_location("collection_builder", script)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class CollectionLauncherTests(unittest.TestCase):
    def fixture(self, root):
        args = SimpleNamespace(output=root/"output", local_base=root/"base", channel=None, tag=None,
                               key=root/"key", qualification_public_key=None, luci_checkout=root/"luci",
                               jobs="8", source_go=False, no_ccache=False, prepare_feed_only=False)
        args.local_base.mkdir()
        args.key.touch()
        args.luci_checkout.mkdir()
        return args

    def mock_materializer(self, calls, args, *, fail=False):
        def run(script, *command, env=None):
            calls.append((script, command))
            if script.endswith("package_build.py"):
                self.assertFalse(args.output.exists())
                self.assertIn("--ccache", command)
                self.assertIn("--prebuilt-go", command)
                self.assertIn("--exact-base", command)
                self.assertNotIn("--next-profile", command)
                if fail:
                    raise ValueError("qualification failed")
                Path(command[command.index("--collection-output")+1]).mkdir()
                return
            destination = Path(command[-1])
            destination.mkdir()
            if script.endswith("vantage/materialize.py"):
                for name in builder.VANTAGE:
                    (destination/name).mkdir()
                    (destination/name/"Makefile").write_text("native fixture")
                (destination/"vantage-source.json").write_text("{}")
            else:
                if script.endswith("materialize-adguardhome.py"):
                    (destination/"engine-profile").write_text(str(command[0])+"\n")
                (destination/"Makefile").write_text(
                    "include ../../luci.mk\n" if "luci-" in script else
                    "include ../../lang/golang/golang-package.mk\n")
        return run

    def test_standard_collection_defaults_and_atomic_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            args=self.fixture(root)
            calls=[]
            with patch.object(builder,"build_root",return_value=root/"build"), \
                    patch.object(builder,"run",side_effect=self.mock_materializer(calls,args)):
                builder.build(args)
            self.assertEqual(sum(script.endswith("vantage/materialize.py") for script,_ in calls),1)
            self.assertTrue((args.output/"feeds").is_dir())
            self.assertEqual([command[0] for script,command in calls if script.endswith("materialize-adguardhome.py")],["experimental"])
            self.assertTrue((args.output/"recipes/vantage/vantage-source.json").is_file())

    def test_failed_build_does_not_publish_collection(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            args=self.fixture(root)
            with patch.object(builder,"build_root",return_value=root/"build"), \
                    patch.object(builder,"run",side_effect=self.mock_materializer([],args,fail=True)):
                with self.assertRaisesRegex(ValueError,"qualification failed"):
                    builder.build(args)
            self.assertFalse(args.output.exists())
            self.assertFalse(list(root.glob(".jidu-supplements-*")))

    def test_native_feed_uses_unique_experimental_recipe_and_native_luci_include(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            args=self.fixture(root)
            args.prepare_feed_only=True
            args.key=None
            args.local_base=None
            calls=[]
            with patch.object(builder,"build_root",return_value=root/"build"), \
                    patch.object(builder,"run",side_effect=self.mock_materializer(calls,args)):
                builder.build(args)
            self.assertFalse(any(script.endswith("package_build.py") for script,_ in calls))
            feed=args.output/"feed"
            self.assertTrue((feed/"adguardhome/Makefile").is_file())
            self.assertEqual((feed/"adguardhome/engine-profile").read_text(), "experimental\n")
            self.assertFalse((feed/"adguard-experimental").exists())
            self.assertTrue((args.output/"recipes/adguard-experimental/Makefile").is_file())
            self.assertEqual((feed/"luci-app-adguardhome/Makefile").read_text(),
                             "include $(TOPDIR)/feeds/luci/luci.mk\n")
            self.assertEqual((feed/"adguardhome/Makefile").read_text(),
                             "include $(TOPDIR)/feeds/packages/lang/golang/golang-package.mk\n")
            self.assertFalse((args.output/"recipes/adguard-optimized").exists())
            self.assertEqual((args.output/"recipes/adguard-experimental/Makefile").read_text(),
                             "include ../../lang/golang/golang-package.mk\n")


if __name__ == "__main__":
    unittest.main()
