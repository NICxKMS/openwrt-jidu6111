import io
import json
from pathlib import Path
import subprocess
import sys
import threading
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prebuilt


class PrebuiltTests(unittest.TestCase):
    def test_exact_cache_hit_and_verified_corruption_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = b"official layer"
            f = root / "fixture"
            f.write_bytes(payload)
            rec = {"sha256": prebuilt.digest(f), "size": f.stat().st_size}
            pinned = root / (rec["sha256"] + ".tar.gz")
            f.rename(pinned)
            partial = pinned.with_suffix(".part")
            with patch("prebuilt.urllib.request.urlopen") as request:
                self.assertEqual(prebuilt.blob(root, "tools", rec), pinned)
                request.assert_not_called()
            pinned.write_bytes(b"corrupted layer")
            partial.write_bytes(b"old")
            def download(argv, **kwargs):
                self.assertEqual(pinned.read_bytes(), b"corrupted layer")
                self.assertFalse(partial.exists())
                partial.write_bytes(payload)
            with patch("prebuilt.urllib.request.urlopen",
                       return_value=io.BytesIO(b'{"token":"fixture"}')), \
                 patch("prebuilt.subprocess.run", side_effect=download) as curl:
                self.assertEqual(prebuilt.blob(root, "tools", rec), pinned)
                curl.assert_called_once()
            self.assertEqual(pinned.read_bytes(), payload)
            self.assertFalse(partial.exists())

    def test_corrupt_replacement_never_becomes_a_cache_hit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rec = {"sha256": "a" * 64, "size": 4}
            pinned = root / (rec["sha256"] + ".tar.gz")
            pinned.write_bytes(b"old")
            partial = pinned.with_suffix(".part")
            def download(argv, **kwargs):
                partial.write_bytes(b"bad!")
            with patch("prebuilt.urllib.request.urlopen",
                       return_value=io.BytesIO(b'{"token":"fixture"}')), \
                 patch("prebuilt.subprocess.run", side_effect=download) as curl:
                with self.assertRaisesRegex(ValueError, "incorrect official layer"):
                    prebuilt.blob(root, "tools", rec)
                curl.assert_called_once()
            self.assertEqual(pinned.read_bytes(), b"old")
            self.assertFalse(partial.exists())

    def test_unexpected_cache_entries_are_not_replaced(self):
        for entry in ("final", "partial"):
            for kind in ("symlink", "directory", "hardlink"):
                with self.subTest(entry=entry, kind=kind), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    rec = {"sha256": "a" * 64, "size": 4}
                    pinned = root / (rec["sha256"] + ".tar.gz")
                    path = pinned if entry == "final" else pinned.with_suffix(".part")
                    sentinel = root / "sentinel"
                    sentinel.write_bytes(b"keep")
                    if kind == "symlink":
                        path.symlink_to(sentinel)
                    elif kind == "directory":
                        path.mkdir()
                    else:
                        path.hardlink_to(sentinel)
                    with patch("prebuilt.urllib.request.urlopen") as request:
                        with self.assertRaisesRegex(ValueError, "Unexpected prebuilt cache entry"):
                            prebuilt.blob(root, "tools", rec)
                        request.assert_not_called()
                    self.assertEqual(sentinel.read_bytes(), b"keep")
                    self.assertTrue(path.exists())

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

    def test_fresh_layers_overlap_without_changing_order(self):
        pin = {"toolchain": {"sha256": "1" * 64},
               "tools": [{"sha256": "2" * 64}, {"sha256": "3" * 64}]}
        barrier = threading.Barrier(3, timeout=5)
        def fake_blob(cache, repository, record):
            barrier.wait()  # Serial downloads would fail this fixture.
            return repository + ":" + record["sha256"]
        with patch("prebuilt.blob", side_effect=fake_blob):
            self.assertEqual(prebuilt.acquire_fresh_layers(Path("unused"), pin),
                             ["toolchain:" + "1" * 64, "tools:" + "2" * 64, "tools:" + "3" * 64])
        pin["tools"][1] = pin["toolchain"]
        with patch("prebuilt.blob") as download:
            with self.assertRaisesRegex(ValueError, "Duplicate official layer"):
                prebuilt.acquire_fresh_layers(Path("unused"), pin)
            download.assert_not_called()

    def test_prepare_only_prefetches_when_both_imports_are_fresh(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree, cache = root / "openwrt", root / "downloads"
            tree.mkdir()
            cache.mkdir(mode=0o700)
            pin = {"gcc": "15.3.0", "toolchain": {"sha256": "1" * 64},
                   "tools": [{"sha256": "2" * 64}, {"sha256": "3" * 64}]}
            pin_file = root / "pin.json"
            pin_file.write_text(json.dumps(pin))
            (tree / ".config").write_text("\n".join([
                "CONFIG_EXTERNAL_TOOLCHAIN=y", f'CONFIG_TOOLCHAIN_ROOT="{tree / prebuilt.TOOLCHAIN}"',
                "CONFIG_AUTOREMOVE=y", 'CONFIG_EXTERNAL_GCC_VERSION="15.3.0"',
                "CONFIG_TARGET_qualcommbe_ipq95xx=y", "CONFIG_EXTERNAL_TOOLCHAIN_LIBC_USE_MUSL=y",
            ]) + "\n")
            paths = [root / name for name in ("compiler", "tools1", "tools2")]
            with (patch("prebuilt.platform.system", return_value="Linux"),
                  patch("prebuilt.platform.machine", return_value="x86_64"),
                  patch("prebuilt.check_toolchain") as check,
                  patch("prebuilt.acquire_fresh_layers", return_value=paths) as acquire,
                  patch("prebuilt.import_compiler") as compiler,
                  patch("prebuilt.import_tools") as tools):
                prebuilt.prepare(tree, cache, pin_file)
                private = cache / ".jidu6111-prebuilt"
                check.assert_called_once_with(tree, pin)
                acquire.assert_called_once_with(private, pin)
                compiler.assert_called_once_with(tree, private, pin, paths[0])
                tools.assert_called_once_with(tree, private, pin, paths[1:])
                acquire.reset_mock()
                compiler.reset_mock()
                tools.reset_mock()
                (tree / prebuilt.TOOLCHAIN).mkdir(parents=True)
                prebuilt.prepare(tree, cache, pin_file)
                acquire.assert_not_called()
                compiler.assert_called_once_with(tree, private, pin)
                tools.assert_called_once_with(tree, private, pin)

    def test_native_configuration_does_not_download(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".config").write_text("# CONFIG_EXTERNAL_TOOLCHAIN is not set\n")
            with patch("prebuilt.blob") as download:
                prebuilt.prepare(root, root, root / "absent.json")
                download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
