import fcntl
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release_storage import build_root, cleanup


class ScratchCleanupTests(unittest.TestCase):
    def test_refuses_to_clean_a_shared_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            root.chmod(0o770)
            marked = root / "build.abcd1234"
            marked.mkdir()
            (marked / ".jidu6111-owned").touch()
            with self.assertRaisesRegex(ValueError, "must be private"):
                cleanup(root, apply=True)
            self.assertTrue(marked.is_dir())

    def test_configured_build_root_resolves_symlinks_like_builder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            actual = root / "actual"
            actual.mkdir()
            link = root / "link"
            link.symlink_to(actual, target_is_directory=True)
            with patch.dict(os.environ, {"JIDU6111_BUILD_ROOT": str(link)}):
                self.assertEqual(build_root(), actual.resolve())

    def test_primary_is_opt_in_and_locked_primary_is_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "current"
            workspace.mkdir()
            (workspace / ".jidu6111-owned").touch()
            self.assertEqual(cleanup(root, apply=True), [])
            self.assertEqual(cleanup(root, apply=False, primary=True), [workspace])
            fd = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                self.assertEqual(cleanup(root, apply=True, primary=True), [])
            finally:
                os.close(fd)
            self.assertEqual(cleanup(root, apply=True, primary=True), [workspace])

    def test_only_removes_owned_unlocked_builds(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            active = root / "build.acd12345"
            abandoned = root / "build.12345a_d"
            unrelated = root / "build.aaaaaaaa"
            for path in (active, abandoned, unrelated):
                path.mkdir()
            for path in (active, abandoned):
                (path / ".jidu6111-owned").touch()
            trap = root / "build.bbbbbbbb"
            trap.symlink_to(unrelated, target_is_directory=True)
            fd = os.open(active, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(cleanup(root, apply=False), [abandoned])
                self.assertTrue(abandoned.exists())
                self.assertEqual(cleanup(root, apply=True), [abandoned])
                self.assertTrue(active.exists())
                self.assertTrue(unrelated.exists())
                self.assertTrue(trap.is_symlink())
                self.assertFalse(abandoned.exists())
            finally:
                os.close(fd)

    def test_partial_cleanup_keeps_marker_and_can_be_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "build.abcd1234"
            workspace.mkdir()
            marker = workspace / ".jidu6111-owned"
            marker.touch()
            (workspace / "a-output").touch()
            blocked = workspace / "b-source"
            blocked.mkdir()
            (blocked / "object.o").touch()

            with patch("release_storage.shutil.rmtree", side_effect=PermissionError("interrupted deletion")):
                with self.assertRaisesRegex(PermissionError, "interrupted deletion"):
                    cleanup(root, apply=True)

            self.assertFalse((workspace / "a-output").exists())
            self.assertTrue(marker.is_file())
            self.assertTrue((blocked / "object.o").is_file())
            self.assertEqual(cleanup(root, apply=False), [workspace])
            self.assertEqual(cleanup(root, apply=True), [workspace])
            self.assertFalse(workspace.exists())

    def test_interrupted_primary_cleanup_remembers_the_safety_check(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "current"
            workspace.mkdir()
            (workspace / ".jidu6111-owned").touch()
            (workspace / "source").mkdir()
            with patch("release_storage.verify_primary") as verify:
                with patch("release_storage.shutil.rmtree", side_effect=PermissionError("interrupted")):
                    with self.assertRaises(PermissionError):
                        cleanup(root, apply=True, primary=True)
                verify.assert_called_once_with(workspace)
            self.assertTrue((workspace / ".jidu6111-cleaning").is_file())
            with patch("release_storage.verify_primary", side_effect=AssertionError("already checked")):
                self.assertEqual(cleanup(root, apply=True, primary=True), [workspace])
            self.assertFalse(workspace.exists())

    def test_automatic_cleanup_only_reaps_marked_disposable_workspaces(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            primary = root / "current"
            abandoned = root / "build.abcdef12"
            retained = root / "build.1234abcd"
            active = root / "package.1234abcd"
            for path in (primary, abandoned, retained, active):
                path.mkdir()
                (path / ".jidu6111-owned").touch()
            for path in (abandoned, active):
                (path / ".jidu6111-transient").touch()
            fd = os.open(active, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                self.assertEqual(cleanup(root, apply=True, automatic=True), [abandoned])
                self.assertTrue(active.exists())
                self.assertTrue(primary.exists())
                self.assertTrue(retained.exists())
            finally:
                os.close(fd)
