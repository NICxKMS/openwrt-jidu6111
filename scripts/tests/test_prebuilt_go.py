"""Qualification guards for the optional official Go host import."""
import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import package_build as pb


class PrebuiltGoTests(unittest.TestCase):
    def test_archive_and_extracted_tree_are_verified_before_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            folder = cache / "prebuilt-go"
            folder.mkdir(mode=0o700)
            archive = folder / pb.prebuilt_go_pin()["archive"]
            with tarfile.open(archive, "w:gz") as tar:
                for name, data, mode in (
                    ("go/bin/go", b"fixture executable", 0o755),
                    ("go/src/runtime.go", b"fixture source", 0o644),
                    ("go/pkg/tool/linux_amd64/compile", b"fixture compiler", 0o755),
                ):
                    member = tarfile.TarInfo(name)
                    member.size = len(data)
                    member.mode = mode
                    tar.addfile(member, io.BytesIO(data))
            pin = pb.prebuilt_go_pin() | {
                "size": archive.stat().st_size,
                "sha256": pb.digest(archive),
            }
            root = folder / pin["version"]
            result = {"root": str(root), "version": "go version go1.27.4 linux/amd64",
                      "tree_sha256": "fixture"}
            with patch.object(pb, "prebuilt_go_pin", return_value=pin), \
                    patch.object(pb.os, "uname", return_value=os.uname()), \
                    patch.object(pb, "external_go_bootstrap", return_value=result) as version:
                first = pb.prepare_prebuilt_go(cache)
                self.assertEqual(first["mode"], "official-prebuilt-final")
                self.assertEqual(first["archive_sha256"], pin["sha256"])
                self.assertEqual(first, pb.prepare_prebuilt_go(cache))
                self.assertEqual(version.call_count, 2)
                (root / "bin/go").write_bytes(b"changed executable")
                with self.assertRaisesRegex(ValueError, "content mismatch|distribution file"):
                    pb.prepare_prebuilt_go(cache)
                self.assertEqual(version.call_count, 2)

    def test_invalid_replacement_archive_does_not_replace_cached_file(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            folder = cache / "prebuilt-go"
            folder.mkdir(mode=0o700)
            archive = folder / pb.prebuilt_go_pin()["archive"]
            archive.write_bytes(b"old corrupt archive")
            def download(argv, **kwargs):
                candidate = Path(argv[argv.index("--output") + 1])
                candidate.write_bytes(b"wrong downloaded content")
            with patch.object(pb.subprocess, "run", side_effect=download), \
                    patch.object(pb, "external_go_bootstrap") as executable:
                with self.assertRaisesRegex(ValueError, "checksum or size mismatch"):
                    pb.prepare_prebuilt_go(cache)
                executable.assert_not_called()
            self.assertEqual(archive.read_bytes(), b"old corrupt archive")
            self.assertEqual(list(folder.iterdir()), [archive])

    def test_symlink_archive_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            folder = cache / "prebuilt-go"
            folder.mkdir(mode=0o700)
            target = cache / "untrusted"
            target.write_bytes(b"untrusted archive")
            (folder / pb.prebuilt_go_pin()["archive"]).symlink_to(target)
            with patch.object(pb, "external_go_bootstrap") as executable:
                with self.assertRaisesRegex(ValueError, "Unexpected Go archive"):
                    pb.prepare_prebuilt_go(cache)
                executable.assert_not_called()

    def test_recipe_transition_is_exact_and_native_install_is_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            recipes = Path(directory)
            root = recipes / "feeds/packages/lang/golang"
            (root / "golang1.27").mkdir(parents=True)
            (root / "golang-bootstrap").mkdir()
            recipe = root / "golang1.27/Makefile"
            bootstrap = root / "golang-bootstrap/Makefile"
            version = root / "golang-version.mk"
            recipe.write_text("include ../golang-version.mk\n\n$(eval $(call HostBuild))\n")
            bootstrap.write_text("native bootstrap")
            version.write_text("define Host/Install\nnative install\nendef\n")
            pin = pb.prebuilt_go_pin() | {"recipe": pb.digest(recipe),
                                   "bootstrap_recipe": pb.digest(bootstrap),
                                   "version_mk": pb.digest(version), "helpers": {}}
            with patch.object(pb, "prebuilt_go_pin", return_value=pin):
                pb.prebuilt_go_recipe(recipes, {}, warm=False)
                text = recipe.read_text()
                self.assertIn("Using verified official prebuilt Go", text)
                self.assertIn("$(eval $(call HostBuild))", text)
                self.assertEqual(pb.digest(version), pin["version_mk"])
                pb.prebuilt_go_recipe(recipes, {}, warm=True)
                recipe.write_text(text + "\n# unexpected mutation\n")
                with self.assertRaisesRegex(ValueError, "Cached prebuilt Go recipe changed"):
                    pb.prebuilt_go_recipe(recipes, {}, warm=True)
                recipe.write_text("include ../golang-version.mk\n")
                with self.assertRaisesRegex(ValueError, "contract changed"):
                    pb.prebuilt_go_recipe(recipes, {}, warm=False)


if __name__ == "__main__":
    unittest.main()
