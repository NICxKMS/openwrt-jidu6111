"""Profile build order and fallback policy without running a native build."""
import importlib.util
import os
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
    def test_materialized_profile_ignores_only_the_top_level_guide(self):
        materializer = SCRIPT.with_name("materialize-adguardhome.py")
        spec = importlib.util.spec_from_file_location("profile_materialize", materializer)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            (source / "files").mkdir(parents=True)
            (source / "Makefile").write_text("PKG_NAME:=adguardhome")
            (source / "README.md").write_text("first guide")
            (source / "files/README.md").write_text("native fixture payload")
            with patch.object(module, "SOURCE", source):
                first = module.materialize("optimized", root / "first")
                (source / "README.md").write_text("revised guide")
                (source / "files").chmod(0o700)
                (source / "files/README.md").chmod(0o600)
                old_umask = os.umask(0o077)
                try:
                    second = module.materialize("optimized", root / "second")
                finally:
                    os.umask(old_umask)
            def inventory(folder):
                return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
            self.assertEqual(inventory(first), inventory(second))
            self.assertEqual({p.relative_to(first):p.stat().st_mode for p in first.rglob("*")},
                             {p.relative_to(second):p.stat().st_mode for p in second.rglob("*")})
            self.assertFalse((first / "README.md").exists())
            self.assertEqual((first / "Makefile").read_text(), "PKG_NAME:=adguardhome")
            self.assertEqual((first / "files/README.md").read_text(), "native fixture payload")
            self.assertEqual((first / "engine-profile").read_text(), "optimized\n")

    def test_recipe_profile_path_is_independent_of_make_cwd(self):
        recipe = SCRIPT.parents[1] / "sources/supplements/adguardhome/Makefile"
        prefix = recipe.read_text().split("PKG_SOURCE:=", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "rules.mk").touch()
            folder = root / "nested/recipe"
            folder.mkdir(parents=True)
            (folder / "Makefile").write_text(prefix + "\n.PHONY: show\nshow:\n\t@echo $(AGH_PACKAGE_VERSION) $(PKG_VERSION)\n")
            for profile, release in (("optimized", "1.0.1o-r6"), ("experimental", "1.0.1x-r6")):
                (folder / "engine-profile").write_text(profile + "\n")
                output = subprocess.check_output(
                    ["make", "-s", "-f", str(folder / "Makefile"), "TOPDIR=" + str(root), "show"],
                    cwd=root, text=True)
                self.assertEqual(output.strip(), release + " 1.0.1")

    def test_both_profiles_share_one_builder_invocation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = SimpleNamespace(output=root / "out", channel="development", tag="dev",
                                   qualification_public_key=root / "pub", key=root / "test")
            attempts = []
            def run(command, **kwargs):
                if "--jobs" in command:
                    attempts.append(command)
                    for profile in ("optimized", "experimental"):
                        dest = args.output / profile
                        dest.mkdir()
                        (dest / "qualification.json").touch()
                return SimpleNamespace(returncode=0)
            with patch.object(BUILD.subprocess, "run", side_effect=run):
                self.assertEqual(BUILD.build_profiles(args), 0)
            self.assertEqual(len(attempts), 1)
            command = attempts[0]
            self.assertEqual(command[command.index("--jobs") + 1], "8")
            self.assertEqual(command[command.index("--retry-jobs") + 1], "4")
            next_profile = command.index("--next-profile")
            self.assertEqual(command[next_profile + 1:next_profile + 3],
                             [str(args.output / "recipe-experimental"), str(args.output / "experimental")])
            self.assertEqual(command[command.index("--recipe") + 1], str(args.output / "recipe-optimized"))
            self.assertEqual(command[command.index("--output") + 1], str(args.output / "optimized"))
            self.assertEqual(command[command.index("--qualification-public-key") + 1],
                             str(args.qualification_public_key.absolute()))
            self.assertEqual(command[command.index("--key") + 1], str(args.key.absolute()))
            self.assertIn("--exact-base", command)
            self.assertEqual((args.output / "optimized-exit-status").read_text(), "0\n")
            self.assertEqual((args.output / "experimental-exit-status").read_text(), "0\n")


    def test_partial_profile_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = SimpleNamespace(output=root / "out", channel="development", tag="dev",
                                   qualification_public_key=root / "pub", key=root / "test")
            def run(command, **kwargs):
                if "--jobs" in command:
                    dest = args.output / "optimized"
                    dest.mkdir()
                    (dest / "qualification.json").touch()
                    return SimpleNamespace(returncode=1)
                return SimpleNamespace(returncode=0)
            with patch.object(BUILD.subprocess, "run", side_effect=run):
                self.assertEqual(BUILD.build_profiles(args), 1)
            self.assertEqual((args.output / "optimized-exit-status").read_text(), "0\n")
            self.assertEqual((args.output / "experimental-exit-status").read_text(), "1\n")
