"""Pinned recipe materialization accepts ordinary archives on Python 3.10+."""
import importlib.util
import io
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
