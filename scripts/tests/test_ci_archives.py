import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ci_archives import transfer


class ArchiveCacheTests(unittest.TestCase):
    def test_verified_restore_save_and_reject_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree, cache, downloads = (root / name for name in ("tree", "cache", "dl"))
            for path in (tree, cache, downloads):
                path.mkdir()
            payload = b"fixture source archive"
            digest = hashlib.sha256(payload).hexdigest()
            entries = [["source.tar.xz", digest, "Makefile", "PKG_HASH"]]
            recipe = tree / "Makefile"
            recipe.write_text("PKG_HASH:=" + digest + "\n")
            archive = cache / "source.tar.xz"
            archive.write_bytes(payload)
            (cache / "unrecognized.tar.xz").write_bytes(b"untrusted")
            self.assertEqual(transfer("restore", tree, cache, downloads, entries), (1, len(payload)))
            self.assertFalse((downloads / "unrecognized.tar.xz").exists())
            archive.unlink()
            self.assertEqual(transfer("save", tree, cache, downloads, entries), (1, len(payload)))
            self.assertEqual(archive.read_bytes(), payload)
            (downloads / archive.name).unlink()
            archive.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                transfer("restore", tree, cache, downloads, entries)
            self.assertFalse((downloads / archive.name).exists())
            recipe.write_text("PKG_HASH:=" + "0" * 64 + "\n")
            self.assertEqual(transfer("restore", tree, cache, downloads, entries), (0, 0))
            recipe.write_text("PKG_HASH:=" + digest + "\n")
            archive.unlink()
            archive.symlink_to(recipe)
            with self.assertRaisesRegex(ValueError, "symlink"):
                transfer("restore", tree, cache, downloads, entries)


if __name__ == "__main__":
    unittest.main()
