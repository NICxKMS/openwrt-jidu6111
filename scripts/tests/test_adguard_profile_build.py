"""Profile build order and fallback policy without running a native build."""
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "build-adguardhome-profiles.py"
SPEC = importlib.util.spec_from_file_location("profile_build", SCRIPT)
BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILD)


class ProfileBuildTests(unittest.TestCase):
    def test_eight_first_four_only_after_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = SimpleNamespace(output=root / "out", channel="development", tag="dev",
                                   qualification_public_key=root / "pub", key=root / "test")
            attempts = []
            codes = iter([1, 0, 0])

            def run(command, **kwargs):
                if "--jobs" not in command:
                    return SimpleNamespace(returncode=0)
                attempts.append(command[command.index("--jobs") + 1])
                self.assertIn("--qualification-public-key", command)
                self.assertIn("--exact-base", command)
                return SimpleNamespace(returncode=next(codes))

            with patch.object(BUILD.subprocess, "run", side_effect=run):
                self.assertEqual(BUILD.build_profiles(args), 0)
            self.assertEqual(attempts, ["8", "4", "8"])
            self.assertEqual((args.output / "optimized-exit-status").read_text(), "0\n")
            self.assertFalse((args.output / "experimental-4jobs.log").exists())
