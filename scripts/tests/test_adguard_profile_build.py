"""Profile build order and fallback policy without running a native build."""
import importlib.util
from pathlib import Path
import tempfile
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "build-adguardhome-profiles.py"
SPEC = importlib.util.spec_from_file_location("profile_build", SCRIPT)
BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILD)


class ProfileBuildTests(unittest.TestCase):
    def test_recipe_profile_path_is_independent_of_make_cwd(self):
        recipe = SCRIPT.parents[1] / "sources/supplements/adguardhome/Makefile"
        prefix = recipe.read_text().split("PKG_SOURCE:=", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "rules.mk").touch()
            folder = root / "nested/recipe"
            folder.mkdir(parents=True)
            (folder / "Makefile").write_text(prefix + "\n.PHONY: show\nshow:\n\t@echo $(AGH_PACKAGE_VERSION) $(PKG_VERSION)\n")
            for profile, release in (("optimized", "1.0.1o-r3"), ("experimental", "1.0.1x-r3")):
                (folder / "engine-profile").write_text(profile + "\n")
                output = subprocess.check_output(
                    ["make", "-s", "-f", str(folder / "Makefile"), "TOPDIR=" + str(root), "show"],
                    cwd=root, text=True)
                self.assertEqual(output.strip(), release + " 1.0.1")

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
                self.assertEqual(command[command.index("--qualification-public-key") + 1],
                                 str(args.qualification_public_key.absolute()))
                self.assertEqual(command[command.index("--key") + 1], str(args.key.absolute()))
                self.assertIn("--exact-base", command)
                return SimpleNamespace(returncode=next(codes))

            with patch.object(BUILD.subprocess, "run", side_effect=run):
                self.assertEqual(BUILD.build_profiles(args), 0)
            self.assertEqual(attempts, ["8", "4", "8"])
            self.assertEqual((args.output / "optimized-exit-status").read_text(), "0\n")
            self.assertEqual((args.output / "experimental-exit-status").read_text(), "0\n")
            self.assertFalse((args.output / "experimental-4jobs.log").exists())
