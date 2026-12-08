"""Retain content-addressed native feed input and verify canonical engine selection."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import native_firmware as nf
from firmware_artifacts import validate_native_engine

spec = importlib.util.spec_from_file_location("resolver", SCRIPTS/"resolve-native-feed.py")
resolver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(resolver)


class ResolveFeedTests(unittest.TestCase):
    def test_resolve_retains_same_snapshot_and_distinct_profiles(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/"snapshots"
            original = resolver.subprocess.run
            def materialize(command, **kwargs):
                if str(command[0]) == sys.executable:
                    target = Path(command[-1])
                    profile = command[command.index("--adguard-profile")+1]
                    (target/"feed").mkdir(parents=True)
                    for name in nf.LOCAL:
                        recipe = target/"feed"/name
                        recipe.mkdir()
                        (recipe/"Makefile").write_text("fixture\n")
                    (target/"feed/adguardhome/engine-profile").write_text(profile+"\n")
                    provenance = target/nf.PROVENANCE
                    provenance.parent.mkdir(parents=True)
                    provenance.write_text('{"commit":"'+'1'*40+'"}')
                    return
                return original(command, **kwargs)
            with patch.object(resolver.subprocess, "run", side_effect=materialize):
                experimental = resolver.resolve(root)
                self.assertEqual(experimental, resolver.resolve(root))
                optimized = resolver.resolve(root, "optimized")
                self.assertNotEqual(experimental, optimized)
                self.assertEqual(len(list(root.iterdir())), 2)
                (experimental/"feed/adguardhome/Makefile").write_text("tampered")
                with self.assertRaisesRegex(ValueError, "identity differs"):
                    resolver.resolve(root)

    def test_signed_feed_must_contain_only_selected_engine(self):
        opt = {"name":"adguardhome","version":"1.0.1o-r6"}
        exp = {"name":"adguardhome","version":"1.0.1x-r6"}
        validate_native_engine([exp], {}, "experimental")
        validate_native_engine([opt], {}, "optimized")
        for entries in ([], [opt], [opt,exp]):
            with self.assertRaisesRegex(ValueError,"differs from"):
                validate_native_engine(entries, {}, "experimental")
        with self.assertRaisesRegex(ValueError,"optional modules"):
            validate_native_engine([exp], {"adguardhome":None}, "experimental")


if __name__ == "__main__":
    unittest.main()
