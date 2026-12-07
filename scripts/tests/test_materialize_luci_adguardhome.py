"""Pinned recipe materialization accepts ordinary archives on Python 3.10+."""
import importlib.util
import io
import os
import stat
import subprocess
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "materialize-luci-adguardhome.py"
SPEC = importlib.util.spec_from_file_location("materialize_agh_luci", SCRIPT)
MATERIALIZE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MATERIALIZE)


class LuCIMaterializationTests(unittest.TestCase):
    def archive(self, name, *, kind=tarfile.REGTYPE):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as archive:
            member = tarfile.TarInfo(name)
            member.type = kind
            if kind == tarfile.REGTYPE:
                content = b"PKG_NAME:=luci-app-adguardhome\n"
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
            else:
                member.linkname = "Makefile"
                archive.addfile(member)
        return data.getvalue()

    def test_regular_recipe_uses_legacy_compatible_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "out"
            with patch.object(MATERIALIZE.subprocess, "check_output",
                              return_value=self.archive(MATERIALIZE.SUBDIR + "/Makefile")), \
                 patch.object(MATERIALIZE.subprocess, "run") as apply:
                self.assertEqual(MATERIALIZE.materialize(root, output), output)
            self.assertEqual([c.args[0] for c in apply.call_args_list], [
                ["git", "apply", "--no-index", "--check", str(MATERIALIZE.PATCH)],
                ["git", "apply", "--no-index", str(MATERIALIZE.PATCH)],
            ])
            self.assertTrue(all(c.kwargs["check"] for c in apply.call_args_list))
            self.assertTrue(all(c.kwargs["cwd"].name == "luci-app-adguardhome" for c in apply.call_args_list))
            self.assertEqual((output / "Makefile").read_text(), "PKG_NAME:=luci-app-adguardhome\n")

    def test_real_patch_preserves_public_mode_under_private_caller_umask(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            patch_file = root / "fixture.patch"
            patch_file.write_text(
                "diff --git a/Makefile b/Makefile\n"
                "--- a/Makefile\n+++ b/Makefile\n"
                "@@ -1 +1 @@\n-PKG_NAME:=luci-app-adguardhome\n+PKG_NAME:=patched\n")
            previous = os.umask(0o077)
            try:
                with patch.object(MATERIALIZE.subprocess, "check_output",
                                  return_value=self.archive(MATERIALIZE.SUBDIR + "/Makefile")), \
                     patch.object(MATERIALIZE, "PATCH", patch_file):
                    output = MATERIALIZE.materialize(root, root / "out")
                self.assertEqual((output / "Makefile").read_text(), "PKG_NAME:=patched\n")
                self.assertEqual(stat.S_IMODE((output / "Makefile").stat().st_mode), 0o644)
                self.assertEqual(os.umask(0o077), 0o077)
            finally:
                os.umask(previous)

    def test_real_archive_overrides_private_git_tar_umask(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = root / "repo"
            checkout.mkdir()
            subprocess.run(["git", "init", "-q", checkout], check=True)
            recipe = checkout / MATERIALIZE.SUBDIR
            recipe.mkdir(parents=True)
            (recipe / "Makefile").write_text("PKG_NAME:=luci-app-adguardhome\n")
            (recipe / "asset.js").write_text("public asset\n")
            executable = recipe / "script"
            executable.write_text("#!/bin/sh\n")
            executable.chmod(0o755)
            subprocess.run(["git", "-C", checkout, "add", "."], check=True)
            subprocess.run(["git", "-C", checkout, "-c", "user.name=Test",
                            "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture"], check=True)
            subprocess.run(["git", "-C", checkout, "config", "tar.umask", "0077"], check=True)
            pin = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
            fixture_patch = root / "fixture.patch"
            fixture_patch.write_text("diff --git a/Makefile b/Makefile\n--- a/Makefile\n+++ b/Makefile\n"
                                     "@@ -1 +1 @@\n-PKG_NAME:=luci-app-adguardhome\n+PKG_NAME:=patched\n")
            with patch.object(MATERIALIZE, "PIN", pin), patch.object(MATERIALIZE, "PATCH", fixture_patch):
                output = MATERIALIZE.materialize(checkout, root / "out")
            self.assertEqual(stat.S_IMODE((output / "asset.js").stat().st_mode), 0o644)
            self.assertEqual(stat.S_IMODE((output / "script").stat().st_mode), 0o755)

    def test_non_recipe_members_and_links_rejected(self):
        for name, kind in (("../outside", tarfile.REGTYPE),
                           ("applications/other/Makefile", tarfile.REGTYPE),
                           (MATERIALIZE.SUBDIR + "/link", tarfile.SYMTYPE)):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with patch.object(MATERIALIZE.subprocess, "check_output",
                                  return_value=self.archive(name, kind=kind)), \
                     patch.object(MATERIALIZE.subprocess, "run") as apply:
                    with self.assertRaisesRegex(ValueError, "Unexpected file"):
                        MATERIALIZE.materialize(root, root / "out")
                    apply.assert_not_called()
                self.assertFalse((root / "out").exists())
