import fcntl
import io
from contextlib import redirect_stdout
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release_storage import build_root, cleanup


class ScratchCleanupTests(unittest.TestCase):
    def test_atomic_text_syncs_file_before_rename_and_directory_after(self):
        from release_storage import atomic_text
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);target=root/"record"
            target.write_text("old")
            seen=[]
            def sync(fd):
                import stat
                seen.append(("directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file",target.read_text()))
            with patch("release_storage.os.fsync",side_effect=sync):
                atomic_text(target,"new",mode=0o644)
            self.assertEqual(seen,[("file","old"),("directory","new")])
            self.assertEqual(target.stat().st_mode&0o777,0o644)

    def test_shared_download_path_rejects_disposable_and_protected_roots(self):
        from release_storage import prepare_download_cache
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "custom"
            default = root / "state/jidu6111/builds"
            with patch.dict(os.environ, {"XDG_STATE_HOME": str(root / "state")}):
                for invalid in (root, workspace, workspace / "current/dl",
                                workspace / "sdk/assets", workspace / "recovery/dl",
                                workspace / "package.12345678/dl",
                                default / "current/dl", default / "package-sdk-cache/dl"):
                    with self.subTest(path=invalid), patch.dict(os.environ, {"JIDU6111_DOWNLOAD_CACHE": str(invalid)}):
                        with self.assertRaisesRegex(ValueError, "outside disposable"):
                            prepare_download_cache(workspace)
                        if invalid != root:
                            self.assertFalse(invalid.exists())
                with patch.dict(os.environ, {"JIDU6111_DOWNLOAD_CACHE": ""}):
                    self.assertEqual(prepare_download_cache(workspace), default / "downloads")
                with patch.dict(os.environ, {"JIDU6111_DOWNLOAD_CACHE": str(root / "custom-downloads")}):
                    self.assertEqual(prepare_download_cache(workspace), root / "custom-downloads")

    def test_report_labels_nested_storage_and_advises_without_pruning(self):
        from release_storage import report
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = root / "current/source/openwrt/staging_dir/jidu6111-external-toolchain"
            compiler.mkdir(parents=True)
            group = root / "package-sdk-cache" / ("a" * 24)
            group.mkdir(parents=True)
            (group / "ready.json").write_text("fixture")
            with patch("release_storage.shutil.disk_usage", return_value=SimpleNamespace(free=10 * 1024**3)), \
                 patch("release_storage.cleanup", return_value=[]) as cleanup_call, \
                 patch("release_storage.subprocess.run") as du, redirect_stdout(io.StringIO()) as out:
                report(root, False)
            self.assertIn("less than 20 GiB free", out.getvalue())
            self.assertIn("nested subdivisions overlap", out.getvalue())
            self.assertIn("ready marker present", out.getvalue())
            self.assertTrue(any(str(compiler) in call.args[0] for call in du.call_args_list))
            cleanup_call.assert_called_once_with(root, apply=False)
            self.assertTrue(group.exists())

    def test_package_cache_prunes_only_explicit_owned_group_and_respects_lock(self):
        from release_storage import prune_package_cache
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            namespace = root / "package-sdk-cache"
            namespace.mkdir(mode=0o700)
            first, second, foreign = [namespace / (letter * 24) for letter in "abc"]
            for item in (first, second, foreign):
                item.mkdir(mode=0o700)
            for item in (first, second):
                (item / ".jidu6111-owned").touch()
            (namespace / ("d" * 24)).symlink_to(foreign)
            archives = root / "sdk"
            archives.mkdir()
            self.assertEqual(prune_package_cache(root), [("a" * 24, first), ("b" * 24, second)])
            with self.assertRaisesRegex(ValueError, "Select one"):
                prune_package_cache(root, apply=True)
            with (root / "package.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    prune_package_cache(root, group="a" * 24, apply=True)
            self.assertEqual(prune_package_cache(root, group="a" * 24, apply=True),
                             [("a" * 24, first)])
            self.assertFalse(first.exists())
            self.assertTrue(second.exists() and foreign.exists() and archives.exists())
            self.assertTrue((namespace / ("d" * 24)).is_symlink())

    def test_automatic_prune_rechecks_ready_under_existing_package_lock(self):
        from release_storage import prune_package_cache
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            group = root / "package-sdk-cache" / ("a" * 24)
            group.parent.mkdir(mode=0o700)
            group.mkdir(mode=0o700)
            (group / ".jidu6111-owned").touch()
            (group / "ready.json").write_text("current")
            with (root / "package.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                with self.assertRaisesRegex(ValueError, "missing, unowned or busy"):
                    prune_package_cache(root, apply=True, group=group.name,
                                        held_lock=lock.fileno(), expected_ready="stale")
                self.assertTrue(group.exists())
                prune_package_cache(root, apply=True, group=group.name,
                                    held_lock=lock.fileno(), expected_ready="current")
                self.assertFalse(group.exists())
                # The duplicated descriptor must not release the caller's lock.
                with (root / "package.lock").open("a") as other:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_interrupted_native_cache_prune_invalidates_ready_record(self):
        from release_storage import prune_package_cache
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            group = root / "package-sdk-cache" / ("a" * 24)
            group.mkdir(mode=0o700, parents=True)
            group.parent.chmod(0o700)
            (group / ".jidu6111-owned").touch()
            ready = group / "ready.json"
            ready.write_text("fingerprint")
            (group / "openwrt").mkdir()
            self.assertEqual(prune_package_cache(root), [("a" * 24, group)])
            self.assertTrue(ready.is_file())
            with patch("release_storage.remove_workspace", side_effect=OSError("interrupted")):
                with self.assertRaisesRegex(OSError, "interrupted"):
                    prune_package_cache(root, group="a" * 24, apply=True)
            self.assertFalse(ready.exists())
            self.assertTrue((group / "openwrt").is_dir())
            self.assertTrue((group / ".jidu6111-owned").is_file())

    def test_prune_removes_cache_with_invalid_ready_directory(self):
        from release_storage import prune_package_cache
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            group = root / "package-sdk-cache" / ("a" * 24)
            group.mkdir(mode=0o700, parents=True)
            group.parent.chmod(0o700)
            (group / ".jidu6111-owned").touch()
            (group / "ready.json").mkdir()
            (group / "ready.json" / "invalid").touch()
            self.assertEqual(prune_package_cache(root, group="a" * 24, apply=True),
                             [("a" * 24, group)])
            self.assertFalse(group.exists())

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

    def test_rejects_cleanup_of_local_only_commits(self):
        import subprocess
        from release_storage import verify_source_history
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            source = Path(directory) / "source"
            def git(path, *args):
                return subprocess.check_output(["git", "-C", path, *args], stderr=subprocess.DEVNULL)
            git(project, "init", "-b", "main")
            git(project, "config", "user.name", "Fixture")
            git(project, "config", "user.email", "fixture@example.invalid")
            (project / "file").write_text("base")
            git(project, "add", ".")
            git(project, "commit", "-m", "base")
            git(project, "clone", "--shared", ".", str(source))
            verify_source_history(source, project)
            git(source, "config", "user.name", "Fixture")
            git(source, "config", "user.email", "fixture@example.invalid")
            git(source, "switch", "-c", "local")
            (source / "file").write_text("private change")
            git(source, "commit", "-am", "private")
            git(source, "switch", "main")
            with self.assertRaisesRegex(ValueError, "local-only Git history"):
                verify_source_history(source, project)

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


class ConfigurationRefreshTests(unittest.TestCase):
    def test_failed_source_refresh_compares_previous_seal_not_project_head(self):
        import subprocess
        from release_storage import refresh_overlay
        for changed in (False, True):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as directory:
                workspace = Path(directory)
                tree = workspace / "source/openwrt"
                (tree / ".git").mkdir(parents=True)
                record = tree / ".git/jidu6111-source-commit"
                record.write_text("a" * 40)
                (workspace / "prepared").write_text("snapshot\n")
                def fail_bootstrap(*args, **kwargs):
                    if args[0][0] == "git":
                        return subprocess.CompletedProcess(args[0], 0)
                    if changed:
                        record.write_text("c" * 40)
                    raise subprocess.CalledProcessError(1, args[0])
                with patch("release_storage.verify_primary"), patch("release_storage.verify_completed_sdk"), \
                     patch("release_storage.subprocess.check_output", side_effect=["b" * 40, "snapshot\n"]), \
                     patch("release_storage.subprocess.run", side_effect=fail_bootstrap):
                    with self.assertRaises(subprocess.CalledProcessError):
                        refresh_overlay(workspace, "c" * 40, "d" * 64)
                self.assertEqual((workspace / "source-refresh").exists(), changed)

    def test_only_known_additive_userspace_packages_reuse_target_objects(self):
        from release_storage import config_transition, package_config_metadata
        packages, kernel = package_config_metadata(
            "Package: demo\nPackage: driver\nKernel-Config: CONFIG_DRIVER=y\nPackage: kmod-test\n"
        )
        old = 'CONFIG_GCC_VERSION="14"\n# CONFIG_PACKAGE_demo is not set\n'
        self.assertEqual(config_transition(old, old.replace("# CONFIG_PACKAGE_demo is not set", "CONFIG_PACKAGE_demo=m"), packages, kernel), "incremental")
        self.assertEqual(config_transition(old, old + "CONFIG_PACKAGE_driver=m\n", packages, kernel), "clean")
        self.assertEqual(config_transition(old, old + "CONFIG_PACKAGE_kmod-test=m\n", packages, kernel), "clean")
        self.assertEqual(config_transition(old + "CONFIG_PACKAGE_demo=y\n", old, packages, kernel), "clean")
        with self.assertRaisesRegex(ValueError, "non-package"):
            config_transition(old, old.replace('"14"', '"15"'), packages, kernel)
        with self.assertRaisesRegex(ValueError, "non-package"):
            config_transition(old, old + "CONFIG_PACKAGE_demo_SPECIAL=y\n", packages, kernel)

    @patch("release_storage.verify_source_history")
    def test_refresh_resumes_after_interrupted_clean_and_keeps_toolchain(self, history):
        import subprocess
        from release_storage import refresh_configuration
        from release_workflow import digest

        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "current"
            source = workspace / "source"
            tree = source / "openwrt"
            (tree / "tmp").mkdir(parents=True)
            (tree / "build_dir/toolchain").mkdir(parents=True)
            (tree / "build_dir/toolchain/compiler").touch()
            (tree / "bin").mkdir()
            (tree / "bin/stale.apk").touch()
            (tree / "tmp/.packageinfo").write_text("Package: demo\n")
            config = tree / ".config"
            old = "CONFIG_GCC_VERSION=14\nCONFIG_PACKAGE_demo=m\n"
            new = "CONFIG_GCC_VERSION=14\n# CONFIG_PACKAGE_demo is not set\n"
            config.write_text(old)
            (workspace / "inputs").write_text("a" * 64 + "\n")
            (workspace / "config.sha256").write_text(digest(config) + "\n")
            (source / "config").mkdir()
            (source / "scripts").mkdir()
            (source / ".gitignore").write_text("/openwrt\n")
            (source / "scripts/configure.sh").write_text('#!/bin/bash\ncp "$2" "$3"\n')
            seed = source / "config/jidu6111.diffconfig"
            seed.write_text(old)
            def git(*args):
                return subprocess.check_output(["git", "-C", source, *args], stderr=subprocess.DEVNULL)
            git("init", "-b", "main")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            git("add", ".")
            git("commit", "-m", "old")
            old_commit = git("rev-parse", "HEAD").decode().strip()
            seed.write_text(new)
            git("add", "config")
            git("commit", "-m", "new")
            commit = git("rev-parse", "HEAD").decode().strip()
            git("switch", "--detach", old_commit)
            # Native clean fixture fails once, then succeeds on retry.
            (tree / "Makefile").write_text(
                "clean:\n\t@if [ ! -e tmp/failed ]; then touch tmp/failed; exit 1; fi\n"
                "\t@rm -f bin/stale.apk\n"
            )
            (tree / ".gitignore").write_text("/tmp\n/build_dir\n/bin\n/.config\n/files\n/feeds.conf\n/package/feeds\n")
            (tree / "feeds.conf").touch()
            (tree / "package/feeds").mkdir(parents=True)
            (tree / "files/etc").mkdir(parents=True)
            (tree / "files/etc/jidu6111-build").write_text("fixture")
            def inner_git(*args):
                return subprocess.check_output(["git", "-C", tree, *args], stderr=subprocess.DEVNULL)
            inner_git("init", "-b", "main")
            inner_git("config", "user.name", "Fixture")
            inner_git("config", "user.email", "fixture@example.invalid")
            inner_git("add", ".")
            inner_git("commit", "-m", "pinned OpenWrt")
            script = Path(__file__).resolve().parents[1] / "prepare-feeds.sh"
            snapshot = subprocess.check_output(["bash", script, "--snapshot", tree], text=True)
            (workspace / "prepared").write_text(snapshot)
            with self.assertRaises(subprocess.CalledProcessError):
                refresh_configuration(workspace, commit, "b" * 64)
            self.assertTrue((workspace / "config-refresh.json").exists())
            self.assertEqual(config.read_text(), old)
            self.assertTrue((tree / "bin/stale.apk").exists())
            refresh_configuration(workspace, commit, "b" * 64)
            self.assertEqual(config.read_text(), new)
            self.assertEqual((workspace / "inputs").read_text().strip(), "b" * 64)
            self.assertEqual((workspace / "config.sha256").read_text().strip(), digest(config))
            self.assertFalse((workspace / "config-refresh.json").exists())
            self.assertFalse((tree / "bin/stale.apk").exists())
            self.assertTrue((tree / "build_dir/toolchain/compiler").exists())
            self.assertEqual(git("rev-parse", "HEAD").decode().strip(), commit)

            # An additive userspace change must not run native clean again.
            (tree / "bin/keep.apk").touch()
            seed.write_text(old)
            git("add", "config")
            git("commit", "-m", "add userspace package")
            next_commit = git("rev-parse", "HEAD").decode().strip()
            git("switch", "--detach", commit)
            (tree / "tmp/failed").unlink()
            refresh_configuration(workspace, next_commit, "c" * 64)
            self.assertFalse((tree / "tmp/failed").exists())
            self.assertTrue((tree / "bin/keep.apk").exists())
            self.assertEqual(config.read_text(), old)

            seed.write_text(old.replace("VERSION=14", "VERSION=15"))
            git("add", "config")
            git("commit", "-m", "incompatible compiler config")
            incompatible = git("rev-parse", "HEAD").decode().strip()
            git("switch", "--detach", next_commit)
            with self.assertRaisesRegex(ValueError, "non-package"):
                refresh_configuration(workspace, incompatible, "d" * 64)
            self.assertEqual(config.read_text(), old)
            self.assertTrue((tree / "bin/keep.apk").exists())
            self.assertFalse((workspace / "config-refresh.json").exists())
