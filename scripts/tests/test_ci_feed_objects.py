from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ci_feed_objects import git, pins, restore, save


class FeedObjectTests(unittest.TestCase):
    def test_shallow_cache_keeps_pin_not_worktree_or_repository_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, tree, cache, restored = (root / n for n in ("source", "tree", "cache", "restored"))
            for path in (source, tree, cache, restored):
                path.mkdir()
            git(source, "init", "-q")
            git(source, "config", "user.email", "fixture@example.invalid")
            git(source, "config", "user.name", "Fixture")
            (source / "recipe").write_text("first")
            git(source, "add", ".")
            git(source, "commit", "-qm", "first")
            (source / "recipe").write_text("pinned")
            git(source, "commit", "-qam", "pin")
            pin = git(source, "rev-parse", "HEAD").decode().strip()
            feed = tree / "feeds/packages"
            feed.parent.mkdir()
            git(tree, "clone", "--quiet", "--depth=1", source.as_uri(), str(feed))
            (feed / "recipe").write_text("uncommitted patch")
            git(feed, "config", "fixture.secret", "not cached")
            self.assertTrue(save(tree, cache, "packages", pin))
            self.assertTrue(restore(restored, cache, "packages", "https://example.invalid/feed", pin))
            checkout = restored / "feeds/packages"
            self.assertEqual((checkout / "recipe").read_text(), "pinned")
            self.assertEqual(git(checkout, "rev-parse", "HEAD").decode().strip(), pin)
            self.assertEqual(git(checkout, "remote", "get-url", "origin").strip(),
                             b"https://example.invalid/feed")
            self.assertNotIn("fixture.secret", (checkout / ".git/config").read_text())
            corrupt = root / "corrupt"
            corrupt.mkdir()
            (cache / "packages.pack").write_bytes(b"not a Git pack")
            with self.assertRaises(subprocess.CalledProcessError):
                restore(corrupt, cache, "packages", "https://example.invalid/feed", pin)
            self.assertFalse((corrupt / "feeds/packages").exists())

    def test_pin_parser_rejects_duplicates_and_non_https(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "feeds.conf"
            line = "src-git packages https://example.invalid/feed^" + "1" * 40
            path.write_text(line + "\n")
            self.assertEqual(pins(path)["packages"], ("https://example.invalid/feed", "1" * 40))
            for text in (line + "\n" + line, line.replace("https://", "file://")):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    pins(path)


if __name__ == "__main__":
    unittest.main()
