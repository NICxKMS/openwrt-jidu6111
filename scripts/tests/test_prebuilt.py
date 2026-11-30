import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prebuilt


class PrebuiltTests(unittest.TestCase):
    def test_exact_cache_hit_and_corruption_refusal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            f = root / "fixture"
            f.write_bytes(b"official layer")
            rec = {"sha256": prebuilt.digest(f), "size": f.stat().st_size}
            pinned = root / (rec["sha256"] + ".tar.gz")
            f.rename(pinned)
            with patch("prebuilt.urllib.request.urlopen") as request:
                self.assertEqual(prebuilt.blob(root, "tools", rec), pinned)
                pinned.write_bytes(b"corrupted layer")
                with self.assertRaisesRegex(ValueError, "Corrupt cached"):
                    prebuilt.blob(root, "tools", rec)
                request.assert_not_called()

    def test_tools_import_never_replaces_initialized_native_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            host = root / "staging_dir/host"
            (host / "bin").mkdir(parents=True)
            (host / "bin/custom-tool").write_text("keep me")
            with patch("prebuilt.blob") as download:
                prebuilt.import_tools(root, root, {})
                download.assert_not_called()
            self.assertEqual((host / "bin/custom-tool").read_text(), "keep me")

    def test_prerequisite_links_allow_import_but_custom_links_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            host = root / "staging_dir/host"
            bin_dir = host / "bin"
            bin_dir.mkdir(parents=True)
            (bin_dir / "gcc").symlink_to("/usr/bin/cc")
            (bin_dir / "xxd").symlink_to(root / "scripts/xxdi.pl")
            (bin_dir / "mkhash").touch()
            (host / ".prereq-build").touch()
            self.assertTrue(prebuilt.prereq_only(host))
            custom = bin_dir / "custom-helper"
            custom.symlink_to(root / "custom-script")
            self.assertFalse(prebuilt.prereq_only(host))
            with patch("prebuilt.blob") as download:
                prebuilt.import_tools(root, root, {})
                download.assert_not_called()
            self.assertTrue(custom.is_symlink())
            self.assertEqual(custom.readlink(), root / "custom-script")

    def test_import_rejects_recipe_changes_even_with_same_compiler_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", root], check=True)
            (root / "toolchain").mkdir()
            recipe = root / "toolchain/Makefile"
            recipe.write_text("version=15.3.0\n")
            subprocess.run(["git", "-C", root, "add", "."], check=True)
            subprocess.run(["git", "-C", root, "-c", "user.name=Test", "-c",
                            "user.email=test@example.invalid", "commit", "-qm", "fixture"], check=True)
            tree = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD:toolchain"],
                                           text=True).strip()
            prebuilt.check_toolchain(root, {"toolchain_tree": tree})
            recipe.write_text("version=15.3.0\nchanged=1\n")
            with self.assertRaisesRegex(ValueError, "recipes changed"):
                prebuilt.check_toolchain(root, {"toolchain_tree": tree})

    def test_native_configuration_does_not_download(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".config").write_text("# CONFIG_EXTERNAL_TOOLCHAIN is not set\n")
            with patch("prebuilt.blob") as download:
                prebuilt.prepare(root, root, root / "absent.json")
                download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
