import json
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package_build import check_sdk, compatible_entries, identity, verify_kernel
from release_workflow import digest


def manifest_fixture():
    return {
        "schema": 1,
        "source_commit": "1" * 40,
        "build": {
            "build_id": "2" * 32,
            "board": "jiorouter,ax6000-jidu6111",
            "target": "qualcommbe/ipq95xx",
            "architecture": "aarch64_cortex-a53",
            "kernel": "6.18.60~eba97b3f0429a487f7b0fdcbc66d5e11-r1",
            "key_sha256": "3" * 64,
            "firmware_revision": "r0+12345-example",
            "config_sha256": "4" * 64,
            "feed": "feed.tar.gz",
        },
    }


class PackageBuildTests(unittest.TestCase):
    def setUp(self):
        self.stable = identity(manifest_fixture())
        self.dev = {**self.stable, "build_id": "a" * 32}
        self.package = {"name": "new-package", "version": "1.0-r1", "arch": "aarch64_cortex-a53"}

    def test_shared_profile_recipe_contract(self):
        from package_build import profile_variants
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for profile in ("optimized", "experimental"):
                recipe = root / profile
                recipe.mkdir()
                (recipe / "Makefile").write_text("PKG_NAME:=adguardhome")
                (recipe / "engine-profile").write_text(profile + "\n")
            args = SimpleNamespace(package="adguardhome", exact_base=True,
                                   recipe=str(root / "optimized"), dependency_recipe=[],
                                   next_profile=[str(root / "experimental"), str(root / "out")])
            self.assertEqual(len(profile_variants(args)), 2)
            for profile in ("optimized", "experimental"):
                nested = root / profile / "files"
                nested.mkdir()
                nested.chmod(0o755)
            (root / "experimental/files").chmod(0o700)
            with self.assertRaisesRegex(ValueError, "differ only"):
                profile_variants(args)
            (root / "experimental/files").chmod(0o755)
            self.assertEqual(len(profile_variants(args)), 2)
            (root / "experimental/Makefile").write_text("different dependency graph")
            with self.assertRaisesRegex(ValueError, "differ only"):
                profile_variants(args)

    def test_shared_adguard_marker_transfer_preserves_bytes_and_file_modes(self):
        import stat
        from package_build import copy_adguard_profile_marker, recipe_tree_digest
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            before, after = root / "current", root / "incoming"
            for recipe in (before, after):
                recipe.mkdir()
                (recipe / "Makefile").write_text("PKG_NAME:=adguardhome\n")
                (recipe / "Makefile").chmod(0o644)
            existing = before / "engine-profile"
            incoming = after / "engine-profile"
            existing.write_text("optimized\n")
            existing.chmod(0o644)
            incoming.write_text("experimental\n")
            incoming.chmod(0o600)
            self.assertNotEqual(recipe_tree_digest(before), recipe_tree_digest(after))
            copy_adguard_profile_marker(before, after)
            self.assertEqual(existing.read_bytes(), incoming.read_bytes())
            self.assertEqual(stat.S_IMODE(existing.stat().st_mode), 0o600)
            self.assertEqual(recipe_tree_digest(before), recipe_tree_digest(after))
            # The reverse transition must work even with restrictive umask.
            incoming.write_text("optimized\n")
            incoming.chmod(0o644)
            copy_adguard_profile_marker(before, after)
            self.assertEqual(stat.S_IMODE(existing.stat().st_mode), 0o644)
            self.assertEqual(recipe_tree_digest(before), recipe_tree_digest(after))
            incoming.chmod(0o444)
            copy_adguard_profile_marker(before, after)
            self.assertEqual(stat.S_IMODE(existing.stat().st_mode), 0o444)
            incoming.chmod(0o644)
            incoming.write_text("experimental\n")
            copy_adguard_profile_marker(before, after)
            self.assertEqual(recipe_tree_digest(before), recipe_tree_digest(after))
            self.assertEqual(stat.S_IMODE(existing.stat().st_mode), 0o644)

    def test_readonly_marker_temporary_engine_switch_and_restore(self):
        from package_build import write_adguard_profile_marker
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "engine-profile"
            marker.write_bytes(b"optimized\n")
            marker.chmod(0o444)
            original = marker.read_bytes()
            mode = marker.stat().st_mode
            for value in (b"experimental\n", b"optimized\n", original):
                write_adguard_profile_marker(marker, value, mode)
                self.assertEqual(marker.read_bytes(), value)
                self.assertEqual(marker.stat().st_mode & 0o777, 0o444)
            self.assertEqual(list(marker.parent.iterdir()), [marker])
            with patch("pathlib.Path.replace", side_effect=OSError("fixture replacement failure")):
                with self.assertRaisesRegex(OSError, "replacement failure"):
                    write_adguard_profile_marker(marker, b"experimental\n", mode)
            self.assertEqual(marker.read_bytes(), original)
            self.assertEqual(list(marker.parent.iterdir()), [marker])

    def test_readonly_recipe_root_is_writable_only_in_private_sdk_copy(self):
        from package_build import replace_recipe, copy_adguard_profile_marker, recipe_tree_digest
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, recipes = root / "sdk", root / "recipes"
            (source / "tmp").mkdir(parents=True)
            (source / "tmp/.packageinfo").write_text("")
            (source / "package").mkdir()
            recipes.mkdir()
            incoming = root / "incoming"
            incoming.mkdir()
            (incoming / "Makefile").write_text("PKG_NAME:=adguardhome\n")
            (incoming / "engine-profile").write_text("optimized\n")
            (incoming / "engine-profile").chmod(0o444)
            (incoming / "files").mkdir()
            (incoming / "files").chmod(0o755)
            incoming.chmod(0o555)
            try:
                replace_recipe(source, recipes, "adguardhome", incoming)
                copied = source / "package/jidu6111-local/adguardhome"
                self.assertEqual(copied.stat().st_mode & 0o777, 0o755)
                self.assertEqual(recipe_tree_digest(copied), recipe_tree_digest(incoming))
                # Simulate a previously cached copy with a read-only root.
                copied.chmod(0o555)
                copy_adguard_profile_marker(copied, incoming)
                self.assertEqual(copied.stat().st_mode & 0o777, 0o755)
                self.assertEqual((copied / "engine-profile").stat().st_mode & 0o777, 0o444)
                self.assertEqual(incoming.stat().st_mode & 0o777, 0o555)
                self.assertEqual(recipe_tree_digest(copied), recipe_tree_digest(incoming))
            finally:
                incoming.chmod(0o755)

    def test_recipe_subdirectory_mode_affects_both_digests(self):
        from package_build import recipe_tree_digest, adguard_common_digest
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Makefile").write_text("PKG_NAME:=adguardhome\n")
            nested = root / "files"
            nested.mkdir(mode=0o755)
            nested.chmod(0o755)
            (nested / "asset").write_bytes(b"payload")
            hashes = lambda: (recipe_tree_digest(root), adguard_common_digest(root))
            original = hashes()
            nested.chmod(0o700)
            self.assertTrue(all(a != b for a, b in zip(original, hashes())))
            nested.chmod(0o755)
            self.assertEqual(hashes(), original)

    @patch.dict("os.environ", {"KEEP_FAILED": "0"})
    def test_shared_native_cache_reused_invalidated_and_discarded(self):
        from package_build import reusable_profile_workspace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scratch = root / "scratch"
            with reusable_profile_workspace(root, scratch, "sdk-one", reuse=True) as cache:
                (cache / "openwrt").mkdir()
                (cache / "openwrt/private-key.pem").symlink_to(root / "key")
                (cache / "compiled").touch()
            self.assertFalse((cache / "openwrt/private-key.pem").is_symlink())
            with reusable_profile_workspace(root, scratch, "sdk-one", reuse=True) as same:
                self.assertEqual(cache, same)
                self.assertTrue((same / "compiled").is_file())
            with reusable_profile_workspace(root, scratch, "sdk-two", reuse=True) as new:
                self.assertFalse((new / "compiled").exists())
            with self.assertRaisesRegex(RuntimeError, "fixture failure"):
                with reusable_profile_workspace(root, scratch, "sdk-two", reuse=True):
                    raise RuntimeError("fixture failure")
            self.assertFalse(cache.exists())

    def test_failed_native_cache_retains_diagnostics_only_on_request(self):
        from package_build import reusable_profile_workspace
        import os
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staging = root / "staging"
            staging.mkdir()
            with patch.dict(os.environ, {"KEEP_FAILED": "1"}):
                with self.assertRaisesRegex(RuntimeError, "fixture failure"):
                    with reusable_profile_workspace(root, staging, "fingerprint", reuse=True) as native:
                        (native / "openwrt").mkdir()
                        (native / "openwrt/private-key.pem").symlink_to(root / "external.pem")
                        (native / "compiled.o").write_text("diagnostic")
                        raise RuntimeError("fixture failure")
            self.assertFalse(native.exists())
            failed = staging / "failed-native"
            self.assertTrue((failed / "compiled.o").is_file())
            self.assertFalse((failed / "ready.json").exists())
            self.assertFalse((failed / "openwrt/private-key.pem").is_symlink())

    def test_independent_build_roots_share_account_download_cache(self):
        from package_build import package_download_cache
        import os
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.dict(os.environ, {"XDG_STATE_HOME": str(root / "state"),
                                         "JIDU6111_DOWNLOAD_CACHE": ""}):
                expected = root / "state/jidu6111/builds/downloads"
                self.assertEqual(package_download_cache(root / "test-build"), expected)
                self.assertEqual(package_download_cache(root / "release-build"), expected)
                self.assertTrue(expected.is_dir())
                self.assertEqual(expected.parent.stat().st_mode & 0o777, 0o700)
            with patch.dict(os.environ, {"JIDU6111_DOWNLOAD_CACHE": str(root / "custom")}):
                self.assertEqual(package_download_cache(root / "test-build"), root / "custom")
                for mode in (0o755, 0o600, 0o000, 0o500):
                    (root / "custom").chmod(mode)
                    try:
                        with self.assertRaisesRegex(ValueError, "Shared download cache must be private"):
                            package_download_cache(root / "test-build")
                        self.assertEqual((root / "custom").stat().st_mode & 0o777, mode)
                    finally:
                        (root / "custom").chmod(0o700)
            with patch.dict(os.environ, {"XDG_STATE_HOME": str(root / "state"),
                                         "JIDU6111_DOWNLOAD_CACHE": ""}):
                for mode in (0o755, 0o600, 0o000, 0o500):
                    expected.parent.chmod(mode)
                    try:
                        with self.assertRaisesRegex(ValueError, "Default build root must be private"):
                            package_download_cache(root / "test-build")
                        self.assertEqual(expected.parent.stat().st_mode & 0o777, mode)
                    finally:
                        expected.parent.chmod(0o700)

    @patch("package_build.command", return_value="fixture-tool-version")
    def test_native_cache_group_ignores_signing_and_adguard_profile_only(self, command):
        from package_build import native_cache_group
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = root / "recipe"
            recipe.mkdir()
            (recipe / "Makefile").write_text("PKG_NAME:=adguardhome")
            (recipe / "Makefile").chmod(0o644)
            marker = recipe / "engine-profile"
            marker.write_text("optimized\n")
            args = SimpleNamespace(package="adguardhome", recipe=str(recipe), dependency_recipe=[],
                                   builder_sha256="fixture", sdk_artifacts={"sdk": "fixture"},
                                   key=root / "test-key", exact_base=True)
            first = native_cache_group(args, self.dev, None, root / "downloads")
            marker.write_text("experimental\n")
            args.key = root / "release-key"
            args.exact_base = False
            self.assertEqual(first, native_cache_group(args, self.dev, None, root / "downloads"))
            self.assertNotEqual(first, native_cache_group(args, self.stable, None, root / "downloads"))
            # AdGuard's common application cache still must account for
            # permission-only changes in its packaged Makefile/files.
            makefile = recipe / "Makefile"
            makefile.chmod(0o600)
            self.assertNotEqual(first, native_cache_group(args, self.dev, None, root / "downloads"))
            makefile.chmod(0o644)
            self.assertEqual(first, native_cache_group(args, self.dev, None, root / "downloads"))
            makefile.write_text("PKG_NAME:=adguardhome\nPKG_VERSION:=2")
            self.assertNotEqual(first, native_cache_group(args, self.dev, None, root / "downloads"))

    @patch("package_build.command", return_value="fixture-tool-version")
    def test_native_application_transition_keeps_original_sdk_path(self, command):
        from package_build import (native_cache_group, select_native_cache,
                                   reusable_profile_workspace, NATIVE_CACHE_CONTRACT)
        from types import SimpleNamespace
        import json
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "old"
            new = root / "new"
            for path, release in ((old, 5), (new, 6)):
                (path / "patches").mkdir(parents=True)
                (path / "Makefile").write_text(f"PKG_NAME:=adguardhome\nPKG_RELEASE:={release}\nDEPENDS:=+libc\n")
                (path / "engine-profile").write_text("optimized\n")
                (path / "patches/app.patch").write_text(f"application-{release}")
            args = SimpleNamespace(package="adguardhome", recipe=str(old), dependency_recipe=[],
                                   builder_sha256="old-builder", sdk_artifacts={"sdk": "fixture"},
                                   native_cache_contract=NATIVE_CACHE_CONTRACT)
            previous, name = native_cache_group(args, self.dev, None, root / "downloads")
            folder = root / name
            folder.parent.mkdir(mode=0o700)
            folder.mkdir(mode=0o700)
            (folder / ".jidu6111-owned").touch()
            (folder / "ready.json").write_text(previous)
            (folder / "selected-package").write_text("adguardhome")
            source = folder / "openwrt"
            (source / "tmp").mkdir(parents=True)
            (source / "package").mkdir()
            (folder / "recipes").mkdir()
            import shutil
            shutil.copytree(old, source / "package/adguardhome")
            (source / "tmp/.packageinfo").write_text(
                "Source-Makefile: package/adguardhome/Makefile\nPackage: adguardhome\n")
            object_file = source / "dependency.o"
            object_file.touch()
            # A wrapper-only builder revision must not change native identity.
            args.builder_sha256 = "new-builder"
            self.assertEqual((previous, name), native_cache_group(args, self.dev, None, root / "downloads"))
            args.recipe = str(new)
            wanted, new_name = native_cache_group(args, self.dev, None, root / "downloads")
            self.assertNotEqual(name, new_name)
            self.assertEqual(select_native_cache(root, wanted, new_name, args), (new_name, None))
            self.assertEqual(select_native_cache(root, wanted, new_name, args, paired=True), (name, previous))
            with reusable_profile_workspace(root, root, wanted, reuse=True, directory=name, previous=previous):
                self.assertFalse((folder / "ready.json").exists())
                self.assertTrue(object_file.exists())
                shutil.rmtree(source / "package/adguardhome")
                shutil.copytree(new, source / "package/adguardhome")
            self.assertEqual(select_native_cache(root, wanted, new_name, args), (name, wanted))
            # Dependency graph changes and SDK/host identity changes isolate.
            (new / "Makefile").write_text("PKG_NAME:=adguardhome\nPKG_RELEASE:=7\nDEPENDS:=+other\n")
            changed, other = native_cache_group(args, self.dev, None, root / "downloads")
            self.assertEqual(select_native_cache(root, changed, other, args), (other, None))
            args.recipe = str(old)
            self.assertEqual(select_native_cache(root, *native_cache_group(args, self.stable, None, root / "downloads"), args)[1], None)
            # A tampered retained recipe cannot serve as a compatibility witness.
            (source / "package/adguardhome/patches/app.patch").write_text("unrecorded edit")
            self.assertEqual(select_native_cache(root, previous, name, args), (name, None))

    def test_retire_only_older_matching_verified_application_groups(self):
        import fcntl
        import os
        from types import SimpleNamespace
        from package_build import retire_superseded_package_groups, recipe_tree_digest
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            parent = root / "package-sdk-cache"
            parent.mkdir(mode=0o700)
            package = "demo"
            base = {"sdk": self.dev, "archives": {"sdk": "fixture"},
                    "host": ["Linux", "x86_64"], "builder": "fixture"}
            def group(letter, version, *, identity=base, name=package, tamper=False):
                folder = parent / (letter * 24)
                folder.mkdir(mode=0o700)
                (folder / ".jidu6111-owned").touch()
                (folder / "selected-package").write_text(name)
                recipe = folder / "openwrt/package/demo"
                recipe.mkdir(parents=True)
                (recipe / "Makefile").write_text(f"PKG_VERSION:={version}\n")
                old = {**identity, "recipes": {name: recipe_tree_digest(recipe)}}
                (folder / "ready.json").write_text(json.dumps(old))
                (folder / "openwrt/tmp").mkdir()
                (folder / "openwrt/tmp/.packageinfo").write_text(
                    f"Source-Makefile: package/demo/Makefile\nPackage: {name}\nVersion: {version}\n")
                if tamper:
                    (recipe / "Makefile").write_text("unexpected edit")
                return folder
            old = group("a", "1")
            current = group("b", "2")
            newer = group("c", "3")
            other_sdk = group("d", "1", identity={**base, "sdk": self.stable})
            other_package = group("e", "1", name="other")
            modified = group("f", "1", tamper=True)
            busy = group("0", "1")
            output = root / "signed-feed"
            output.mkdir()
            (output / "firmware.json").write_text(json.dumps({"assets": {"demo-2.apk": "fixture", "demo-tools-2.apk": "fixture"}}))
            (output / "demo-2.apk").touch()
            sdk = root / "sdk"
            sdk.mkdir()
            downloads = root / "downloads"
            downloads.mkdir()
            args = SimpleNamespace(package=package, recipe="explicit", output=output, verified_version="2")
            def compare(*argv, **kwargs):
                a, b = map(int, argv[-2:])
                return "<" if a < b else ">" if a > b else "="
            fingerprint = (current / "ready.json").read_text()
            fd = os.open(busy, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                with (root / "package.lock").open("a") as lock, patch("package_build.command", side_effect=compare):
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    args.qualification_public_key = "test-only"
                    retire_superseded_package_groups(root, current, fingerprint, args, [args], lock.fileno())
                    self.assertTrue(old.exists())
                    args.qualification_public_key = None
                    retire_superseded_package_groups(root, current, fingerprint, args, [args], lock.fileno())
            finally:
                os.close(fd)
            self.assertFalse(old.exists())
            for path in (current, newer, other_sdk, other_package, modified, busy, output, sdk, downloads):
                self.assertTrue(path.exists(), path)

    def test_download_lock_precedes_workspace_invalidation(self):
        import fcntl
        import os
        from package_build import locked_downloads, reusable_profile_workspace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "downloads"
            cache.mkdir()
            with reusable_profile_workspace(root, root, "ready", reuse=True) as native:
                (native / "compiled.o").touch()
            fd = os.open(cache, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    with locked_downloads(cache), reusable_profile_workspace(root, root, "ready", reuse=True):
                        self.fail("busy download lock admitted workspace")
                self.assertEqual((native / "ready.json").read_text(), "ready")
                self.assertTrue((native / "compiled.o").exists())
            finally:
                os.close(fd)

    def test_adguard_retirement_requires_both_verified_older_profiles(self):
        import fcntl
        from types import SimpleNamespace
        from package_build import adguard_common_digest, retire_superseded_package_groups
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            parent = root / "package-sdk-cache"
            parent.mkdir(mode=0o700)
            def group(letter, profiles):
                folder = parent / (letter * 24)
                folder.mkdir(mode=0o700)
                (folder / ".jidu6111-owned").touch()
                (folder / "selected-package").write_text("adguardhome")
                recipe = folder / "openwrt/package/adguardhome"
                recipe.mkdir(parents=True)
                (recipe / "Makefile").write_text("PKG_RELEASE:=5")
                (recipe / "engine-profile").write_text("experimental")
                (folder / "openwrt/tmp").mkdir()
                (folder / "openwrt/tmp/.packageinfo").write_text(
                    "Source-Makefile: package/adguardhome/Makefile\nPackage: adguardhome\nVersion: 1.0.1x-r5\n")
                fp = json.dumps({"sdk": self.dev, "recipes": {"adguardhome": adguard_common_digest(recipe)}})
                (folder / "ready.json").write_text(fp)
                if profiles is not None:
                    (folder / "verified-profiles.json").write_text(json.dumps(profiles))
                return folder, fp
            current, fingerprint = group("a", {"o": "1.0.1o-r7", "x": "1.0.1x-r6"})
            older, _ = group("b", {"o": "1.0.1o-r5", "x": "1.0.1x-r5"})
            mixed, _ = group("c", {"o": "1.0.1o-r8", "x": "1.0.1x-r5"})
            unknown, _ = group("d", None)
            args = SimpleNamespace(package="adguardhome", recipe="explicit", verified_version="1.0.1o-r7")
            other = SimpleNamespace(verified_version="1.0.1x-r6")
            def compare(*argv, **kwargs):
                a, b = (int(v.rsplit("-r", 1)[1]) for v in argv[-2:])
                return "<" if a < b else ">" if a > b else "="
            with (root / "package.lock").open("a") as lock, patch("package_build.command", side_effect=compare):
                fcntl.flock(lock, fcntl.LOCK_EX)
                retire_superseded_package_groups(root, current, fingerprint, args, [args, other], lock.fileno())
            self.assertFalse(older.exists())
            for folder in (current, mixed, unknown):
                self.assertTrue(folder.exists())

    @patch("package_build.command", return_value="fixture-tool-version")
    def test_pinned_packages_share_native_cache_but_external_graphs_do_not(self, command):
        from package_build import native_cache_group, native_selection_changed, clear_packaged_outputs
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = SimpleNamespace(package="coreutils-stat", recipe=None, dependency_recipe=[],
                                   builder_sha256="fixture", sdk_artifacts={"sdk": "fixture"})
            first = native_cache_group(args, self.dev, None, root / "downloads")
            args.package = "coreutils-stty"
            self.assertEqual(first, native_cache_group(args, self.dev, None, root / "downloads"))
            recipe = root / "recipe"
            recipe.mkdir()
            (recipe / "Makefile").write_text("PKG_NAME:=coreutils")
            args.recipe = str(recipe)
            self.assertNotEqual(first, native_cache_group(args, self.dev, None, root / "downloads"))
            source = root / "openwrt"
            (source / "bin").mkdir(parents=True)
            obj = source / "compiled.o"
            obj.touch()
            (source / "bin/old.apk").touch()
            (source / "bin/packages.adb").touch()
            self.assertTrue(native_selection_changed(root, "coreutils-stat"))
            (root / "selected-package").write_text("coreutils-stat")
            self.assertFalse(native_selection_changed(root, "coreutils-stat"))
            self.assertTrue(native_selection_changed(root, "coreutils-stty"))
            clear_packaged_outputs(source)
            self.assertTrue(obj.exists())
            self.assertEqual(list((source / "bin").iterdir()), [])

    def test_signer_change_invalidates_only_native_signed_outputs(self):
        from package_build import reset_signed_outputs
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "openwrt"
            (source / "bin").mkdir(parents=True)
            native_object = source / "compiled.o"
            native_object.write_bytes(b"retained object")
            public = []
            for _ in range(2):
                key = subprocess.check_output(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout"])
                public.append(subprocess.check_output(["openssl", "pkey", "-pubout"], input=key))
            reset_signed_outputs(source, public[0])
            apk = source / "bin/demo-1-r1.apk"
            index = source / "bin/packages.adb"
            apk.touch()
            index.touch()
            reset_signed_outputs(source, public[0])
            self.assertTrue(apk.exists() and index.exists())
            reset_signed_outputs(source, public[1])
            self.assertFalse(apk.exists() or index.exists())
            self.assertEqual(native_object.read_bytes(), b"retained object")

    def test_native_compile_eight_then_clean_and_four_only_after_oom(self):
        from package_build import build_supplement
        from types import SimpleNamespace
        from unittest.mock import patch
        import os
        import subprocess
        for failures, oom, success, expected in (
                ([0], [0], True, ["8"]),
                ([2, 0], [0, 1], True, ["8", "clean", "4"]),
                ([2, 2], [0, 1], False, ["8", "clean", "4"]),
                ([2], [0, 0], False, ["8"]),
                ([1], [0, 1], False, ["8"]),
                ([2], [None, None], False, ["8"]),
                ([-15], [0, 1], False, ["8"])):
            with self.subTest(failures=failures), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                native = root / "native"
                source = native / "openwrt"
                (source / "bin").mkdir(parents=True)
                (native / "recipes").mkdir()
                cache = root / "downloads"
                cache.mkdir(mode=0o700)
                (source / "dl").symlink_to(cache)
                scratch = root / "scratch"
                scratch.mkdir()
                args = SimpleNamespace(package="adguardhome", recipe=None, dependency_recipe=[],
                                       recipe_provenance={}, builder_sha256="fixture",
                                       bootstrap_provenance=None, exact_base=True, jobs="8",
                                       retry_jobs="4", verbosity="w")
                events = []
                codes = iter(failures)
                def run(argv, **kwargs):
                    if argv[0] == "python3" and any(str(x).endswith("build-space.py") for x in argv):
                        events.append(next(x[2:] for x in argv if isinstance(x, str) and x.startswith("-j")))
                        rc = next(codes)
                        if rc:
                            raise subprocess.CalledProcessError(rc, argv)
                        (source / "bin/adguardhome-1.0.1o-r3.apk").touch()
                    elif str(argv[-1]).endswith("/clean"):
                        events.append("clean")
                    return subprocess.CompletedProcess(argv, 0)
                with patch.dict(os.environ, {"JIDU6111_DOWNLOAD_CACHE": str(cache)}), \
                     patch("package_build.build_root", return_value=root), \
                     patch("package_build.package_recipe", return_value="package/adguardhome"), \
                     patch("package_build.extract_feed"), patch("package_build.verify_builder_digest"), \
                     patch("package_build.oom_kill_count", side_effect=oom), \
                     patch("package_build.subprocess.run", side_effect=run), \
                     patch("package_build.build_feed") as publish:
                    def build():
                        build_supplement(args, root, scratch, "tag", self.dev, root / "feed",
                                         root / "key", b"public", installed={}, native=native)
                    if success:
                        build()
                        publish.assert_called_once()
                    else:
                        with self.assertRaises(subprocess.CalledProcessError):
                            build()
                        publish.assert_not_called()
                # The retained workspace first cleans its previous package.
                self.assertEqual(events, ["clean", *expected])

    def test_sdk_cli_verbosity_defaults_to_warnings_and_accepts_explicit_verbose(self):
        from unittest.mock import patch
        from package_build import main
        base = ["package_build.py", "build", "--channel", "development",
                "--key", "/nonexistent", "--output", "/nonexistent", "demo"]
        for expected, extra in (("w", []), ("s", ["--verbosity", "s"])):
            with patch.object(sys, "argv", base + extra), patch("package_build.compile_package") as build:
                self.assertEqual(main(), 0)
                self.assertEqual(build.call_args.args[0].verbosity, expected)

    def test_sdk_origin_normalization_is_scoped_and_fails_closed(self):
        from package_build import normalize_sdk_origins
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            include = root / "include"
            include.mkdir()
            defaults = include / "package-defaults.mk"
            defaults.write_text("  SOURCE:=/original/recipe\n")
            path = include / "package-pack.mk"
            path.write_text('  --info "origin:$(SOURCE)"\n')
            normalize_sdk_origins(root)
            self.assertEqual(defaults.read_text(), "  SOURCE:=/original/recipe\n")
            self.assertIn("$(abspath $(TOPDIR)/../recipes)/%,recipes/%", path.read_text())
            with self.assertRaisesRegex(ValueError, "Unsupported SDK"):
                normalize_sdk_origins(root)

    def test_strict_base_pins_every_concrete_version(self):
        from package_build import base_package_constraints
        kernel = self.dev["kernel"]
        installed = {"kernel": [kernel, "aarch64_cortex-a53"], "libc": ["1.2.6-r5", "aarch64_cortex-a53"]}
        self.assertEqual(base_package_constraints(installed, kernel, exact=True),
                         (f"kernel={kernel}", "libc=1.2.6-r5"))

    def test_recipe_tree_binds_contents_mode_and_rejects_nested_links(self):
        from package_build import recipe_tree_digest, recipe_provenance
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Makefile").write_text("PKG_VERSION:=1\n")
            script = root / "script"
            script.write_text("hello")
            script.chmod(0o644)
            before = recipe_tree_digest(root)
            self.assertEqual(recipe_provenance(root), {"tree_sha256": before})
            # Preserve real packaged permission semantics. LuCI's cp -pR
            # propagates private 0600 vs browser-readable 0644 into the APK;
            # a mode-only correction must not reuse a stale SDK recipe group.
            script.chmod(0o600)
            self.assertNotEqual(recipe_tree_digest(root), before)
            script.chmod(0o644)
            self.assertEqual(recipe_tree_digest(root), before)
            script.chmod(0o755)
            executable = recipe_tree_digest(root)
            self.assertNotEqual(executable, before)
            script.chmod(0o655)
            self.assertNotEqual(recipe_tree_digest(root), executable)
            script.chmod(0o755)
            self.assertEqual(recipe_tree_digest(root), executable)
            script.write_text("changed")
            changed = recipe_tree_digest(root)
            self.assertNotEqual(changed, before)
            (root / "bad").symlink_to("/etc/passwd")
            with self.assertRaisesRegex(ValueError, "regular files"):
                recipe_tree_digest(root)

    def test_recipe_commit_is_not_claimed_for_ignored_inputs(self):
        from unittest.mock import patch
        from package_build import recipe_provenance
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            recipe = project / "sources/supplements/demo"
            recipe.mkdir(parents=True)
            (recipe / "Makefile").write_text("PKG_VERSION:=1\n")
            (project / ".gitignore").write_text("ignored.txt\n")
            subprocess.run(["git", "init", "-q", project], check=True)
            subprocess.run(["git", "-C", project, "add", "."], check=True)
            subprocess.run(["git", "-C", project, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"], check=True)
            with patch("package_build.__file__", str(project / "scripts/package_build.py")):
                self.assertIn("source_commit", recipe_provenance(recipe))
                (recipe / "ignored.txt").write_text("local-only")
                self.assertNotIn("source_commit", recipe_provenance(recipe))

    def test_qualification_key_identity_is_independent_of_pem_encoding(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from package_build import compile_package, ec_public_identity
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / "fixture-key.pem"
            subprocess.run(["openssl", "ecparam", "-name", "prime256v1",
                            "-genkey", "-noout", "-out", key], check=True)
            key.chmod(0o600)
            public = subprocess.check_output(["openssl", "pkey", "-in", key, "-pubout"])
            compressed = subprocess.check_output(
                ["openssl", "ec", "-in", key, "-pubout", "-conv_form", "compressed"],
                stderr=subprocess.PIPE)
            self.assertNotEqual(public, compressed)
            self.assertEqual(ec_public_identity(public), ec_public_identity(compressed))
            canonical = root / "public.pem"
            for variant in (public.replace(b"\n", b"\r\n"), compressed):
                canonical.write_bytes(variant)
                args = SimpleNamespace(package="controller", recipe=None, dependency_recipe=[],
                                       jobs="1", key=key, output=root / "output",
                                       exact_base=True, qualification_public_key=canonical)
                with patch("package_build.build_root") as workspace:
                    with self.assertRaisesRegex(ValueError, "distinct test signing key"):
                        compile_package(args)
                    workspace.assert_not_called()
            other = subprocess.check_output(
                ["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout"])
            other_public = subprocess.check_output(["openssl", "pkey", "-pubout"], input=other)
            self.assertNotEqual(ec_public_identity(public), ec_public_identity(other_public))

    def test_builder_digest_rejects_changes(self):
        from unittest.mock import patch
        from package_build import verify_builder_digest
        with tempfile.TemporaryDirectory() as directory:
            builder = Path(directory) / "package_build.py"
            builder.write_text("initial builder")
            captured = digest(builder)
            with patch("package_build.__file__", str(builder)):
                verify_builder_digest(captured)
                builder.write_text("changed builder")
                with self.assertRaisesRegex(ValueError, "builder changed"):
                    verify_builder_digest(captured)

    def test_qualification_options_are_explicit(self):
        from unittest.mock import patch
        from package_build import main
        argv = ["package_build.py", "build", "--channel", "development", "--key", "/test/key",
                "--output", "/test/out", "--exact-base", "--qualification-public-key", "/test/public", "demo"]
        with patch.object(sys, "argv", argv), patch("package_build.compile_package") as build:
            self.assertEqual(main(), 0)
            self.assertTrue(build.call_args.args[0].exact_base)
            self.assertEqual(build.call_args.args[0].qualification_public_key, Path("/test/public"))

    def test_external_sdk_compiler_is_relocated_without_original_tree(self):
        from package_build import external_toolchain_archive, restore_external_toolchain
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "old" / "compiler"
            (old / "bin").mkdir(parents=True)
            (old / "info.mk").write_text("GCC_VERSION=15.3.0\n")
            gcc = old / "bin/aarch64-openwrt-linux-musl-gcc"
            gcc.write_text("#!/bin/sh\necho aarch64-openwrt-linux-musl\n")
            gcc.chmod(0o755)
            tree = root / "build"
            tree.mkdir()
            (tree / ".config").write_text(f'CONFIG_EXTERNAL_TOOLCHAIN=y\nCONFIG_TOOLCHAIN_ROOT="{old}"\n')
            recipes = root / "recipes"
            recipes.mkdir()
            external_toolchain_archive(tree, recipes)
            old.rename(recipes / old.name)
            source = root / "sdk"
            wrappers = source / "staging_dir/toolchain-fixture/bin"
            wrappers.mkdir(parents=True)
            wrapper = wrappers / "aarch64-openwrt-linux-musl-gcc"
            wrapper.write_text(f'#!/bin/sh\nexec "{old}/bin/aarch64-openwrt-linux-musl-gcc" "$@"\n')
            config = source / "Config-build.in"
            config.write_text(f'config TOOLCHAIN_ROOT\n string\n default "{old}"\n')
            restore_external_toolchain(source, recipes)
            new = source / "staging_dir/jidu6111-external-toolchain"
            self.assertFalse(old.exists())
            self.assertTrue((new / "bin/aarch64-openwrt-linux-musl-gcc").is_file())
            self.assertIn(str(new), config.read_text())
            self.assertNotIn(str(old), wrapper.read_text())
            self.assertIn(str(new), wrapper.read_text())

    def test_external_sdk_missing_compiler_fails_closed(self):
        from package_build import restore_external_toolchain
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Config-build.in").write_text("config EXTERNAL_TOOLCHAIN\n bool\n default y\n")
            with self.assertRaisesRegex(ValueError, "lacks its compiler"):
                restore_external_toolchain(root, root)

    def test_rejects_an_incompatible_kernel_abi_even_for_userspace(self):
        mismatched = {**self.package, "depends": ["kernel=6.18.60~bad-r1"]}
        with self.assertRaisesRegex(ValueError, "kernel dependency does not match"):
            list(compatible_entries([mismatched], [], self.dev))

    def test_matching_kernel_abi_is_accepted(self):
        module = {**self.package, "name": "kmod-test", "depends": [f'kernel={self.stable["kernel"]}']}
        self.assertEqual(list(compatible_entries([module], [], self.dev)), [module])

    def test_requires_current_build_manifest(self):
        document = manifest_fixture()
        del document["schema"]
        with self.assertRaisesRegex(ValueError, "current release manifest"):
            identity(document)
        document = manifest_fixture()
        document["build"]["build_id"] = "old-build"
        with self.assertRaisesRegex(ValueError, "Invalid firmware build ID"):
            identity(document)

    def test_verified_release_asset_reused_and_corruption_refetched(self):
        from package_build import download_asset
        from unittest.mock import Mock
        payload = b"exact immutable release asset"
        expected = {"size": len(payload), "sha256": sha256(payload).hexdigest()}
        github = Mock()
        github.download.side_effect = lambda release, directory, name: (directory / name).write_bytes(payload)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            for number in range(3):
                target = root / str(number)
                target.mkdir()
                path = download_asset(github, {}, target, "feed.tar.gz", expected, cache=cache)
                self.assertEqual(path.read_bytes(), payload)
                self.assertEqual(github.download.call_count, 1 if number < 2 else 2)
                if number == 1:
                    (cache / expected["sha256"]).write_bytes(b"corrupt")
            self.assertEqual((cache / expected["sha256"]).read_bytes(), payload)

    def test_unmanaged_stable_cannot_trigger_sdk_reconstruction(self):
        from unittest.mock import Mock
        from package_build import resolve_release
        github = Mock()
        github.api.return_value = {"tag_name": "v1.0.0", "immutable": True,
                                   "draft": False, "prerelease": False, "body": ""}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "managed immutable release"):
                resolve_release(github, "stable", None, Path(directory))
        github.download.assert_not_called()

    def test_invalid_signing_key_stops_before_buildinfo_and_feed_download(self):
        from unittest.mock import Mock, patch
        from package_build import resolve_release
        github = Mock()
        document = manifest_fixture()
        github.tag_commit.return_value = document["source_commit"]
        github.api.return_value = {"tag_name": "v1.0.0", "immutable": True,
                                   "draft": False, "prerelease": False,
                                   "body": "<!-- jidu6111-managed -->"}
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            def fetch(_github, _release, target, name, _expected):
                self.assertEqual(name, "release-manifest.json")
                path = target / name
                path.write_text(json.dumps(document))
                return path
            with patch("package_build.remote_assets", return_value={"release-manifest.json": {}}), \
                 patch("package_build.download_asset", side_effect=fetch) as download:
                with self.assertRaisesRegex(ValueError, "Signing key differs"):
                    resolve_release(github, "stable", None, folder, key_sha256="0" * 64)
                self.assertEqual(download.call_count, 1)

    def test_preflight_failure_preserves_ready_native_workspace(self):
        from types import SimpleNamespace
        from contextlib import ExitStack
        import subprocess
        from package_build import compile_package, reusable_profile_workspace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / "test-key"
            subprocess.run(["openssl", "ecparam", "-name", "prime256v1",
                            "-genkey", "-noout", "-out", key], check=True)
            key.chmod(0o600)
            document = manifest_fixture()
            document["build"]["buildinfo"] = "buildinfo.json"
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps(document))
            (root / "buildinfo.json").write_text(json.dumps({"installed_packages": {
                "dual-band": {}, "wcss-off": {}}}))
            sdk = root / "sdk" / identity(document)["build_id"]
            sdk.mkdir(parents=True)
            (sdk / "identity.json").write_text(json.dumps({"artifacts": {}}))
            for name in ("sdk.tar.zst", "recipes.tar.zst"):
                (sdk / name).touch()
            cache = root / "downloads"
            cache.mkdir(mode=0o700)
            with reusable_profile_workspace(root, root, "fingerprint", reuse=True) as native:
                (native / "compiled.o").write_bytes(b"keep")
            args = SimpleNamespace(package="demo", recipe=None, dependency_recipe=[],
                                   jobs="8", key=key, output=root / "output",
                                   channel="stable", tag=None, exact_base=True)
            for failure in ("reserve", "feed", "post-extraction reserve"):
                with self.subTest(failure=failure), ExitStack() as stack:
                    stack.enter_context(patch.dict("os.environ", {"JIDU6111_DOWNLOAD_CACHE": str(cache)}))
                    stack.enter_context(patch("package_build.build_root", return_value=root))
                    stack.enter_context(patch("package_build.resolve_release",
                                              return_value=("tag", manifest, document, root / "feed")))
                    stack.enter_context(patch("package_build.check_sdk"))
                    stack.enter_context(patch("package_build.native_cache_group",
                                              return_value=("fingerprint", "adguard-sdk-cache")))
                    stack.enter_context(patch("package_build.select_native_cache",
                                              return_value=("adguard-sdk-cache", None)))
                    mutation = stack.enter_context(patch("package_build.build_supplement"))
                    if failure != "feed":
                        original_run = subprocess.run
                        events = []
                        def run(argv, **kwargs):
                            if "--check" in argv:
                                events.append("check")
                                if failure == "reserve" or events == ["check", "extract", "check"]:
                                    raise subprocess.CalledProcessError(1, argv)
                                return subprocess.CompletedProcess(argv, 0)
                            return original_run(argv, **kwargs)
                        def extract(*args):
                            events.append("extract")
                        stack.enter_context(patch("package_build.subprocess.run", side_effect=run))
                        stack.enter_context(patch("package_build.extract_feed", side_effect=extract))
                        with self.assertRaises(subprocess.CalledProcessError) as raised:
                            compile_package(args)
                        self.assertIn("--check", raised.exception.cmd)
                        self.assertEqual(events, ["check"] if failure == "reserve"
                                         else ["check", "extract", "check"])
                    else:
                        extract = stack.enter_context(patch("package_build.extract_feed", side_effect=ValueError("bad feed")))
                        with self.assertRaisesRegex(ValueError, "bad feed"):
                            compile_package(args)
                        extract.assert_called_once()
                    mutation.assert_not_called()
                    self.assertEqual((native / "ready.json").read_text(), "fingerprint")
                    self.assertEqual((native / "compiled.o").read_bytes(), b"keep")

    def test_invalid_external_inputs_fail_before_workspace_setup(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from package_build import compile_package
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = SimpleNamespace(package="controller", recipe=str(root / "missing"),
                                   dependency_recipe=[], jobs="8", key=root / "missing-key",
                                   output=root / "output")
            with patch("package_build.build_root") as workspace:
                with self.assertRaises(FileNotFoundError):
                    compile_package(args)
                args.recipe = None
                args.output.mkdir()
                with self.assertRaisesRegex(ValueError, "OUTPUT must name"):
                    compile_package(args)
                workspace.assert_not_called()

    def test_never_republishes_existing_identity(self):
        new = {**self.package, "version": "1.0-r2"}
        self.assertEqual(list(compatible_entries([self.package, new], [self.package], self.dev)), [new])
        with self.assertRaisesRegex(ValueError, "architecture"):
            list(compatible_entries([{**new, "arch": "x86_64"}], [], self.dev))

    def test_architecture_change_cannot_overwrite_an_existing_version(self):
        prior = {**self.package, "arch": "noarch"}
        self.assertEqual(list(compatible_entries([self.package], [prior], self.dev)), [])

    def test_dependency_simulation_initializes_private_user_database_first(self):
        from unittest.mock import patch
        from package_build import simulate_install
        apk = ("apk", "--root", "/private/fixture", "--keys-dir", "etc/apk/keys")
        baseline = Path("/private/canonical/packages.adb")
        supplement = Path("/private/supplement/packages.adb")
        with patch("package_build.command") as command:
            simulate_install(apk, self.dev["architecture"], baseline, supplement, "htop=1.0-r2")
        first, second = [call.args for call in command.call_args_list]
        self.assertEqual(first[-2:], ("add", "--initdb"))
        self.assertNotIn("--simulate", first)
        self.assertNotIn("--repository", first)
        self.assertNotIn("--initdb", second)
        self.assertEqual(second[-3:], ("add", "--simulate", "htop=1.0-r2"))
        for args in (first, second):
            self.assertEqual(args[:len(apk)], apk)
            for flag in ("--usermode", "--no-network", "--no-scripts"):
                self.assertIn(flag, args)
        self.assertIn(baseline.as_uri(), second)
        self.assertIn(supplement.as_uri(), second)

    def test_supplement_can_coexist_with_base_without_replacing_kernel(self):
        from unittest.mock import patch
        from package_build import base_package_constraints, simulate_install
        kernel = self.dev["kernel"]
        installed = {"kernel": [kernel, self.dev["architecture"]],
                     "libc": ["1.2.6-r5", self.dev["architecture"]],
                     "dnsmasq": ["2.93-r13", self.dev["architecture"]]}
        constraints = base_package_constraints(installed, kernel)
        self.assertEqual(constraints, ("dnsmasq", f"kernel={kernel}", "libc"))
        with self.assertRaisesRegex(ValueError, "inventory"):
            base_package_constraints(installed, "wrong")
        with patch("package_build.command") as command:
            simulate_install(("apk", "--root", "/private/root"), self.dev["architecture"],
                             Path("/private/base.adb"), Path("/private/extra.adb"),
                             "sqm-autorate=1", initialize=False, constraints=constraints)
        self.assertEqual(command.call_count, 1)
        self.assertEqual(command.call_args.args[-5:], ("--simulate", *constraints, "sqm-autorate=1"))
        self.assertIn("--no-network", command.call_args.args)
        self.assertIn("--no-scripts", command.call_args.args)

    def test_native_solver_returns_concrete_selected_versions(self):
        from unittest.mock import patch
        from package_build import resolved_packages
        apk = ("apk", "--root", "/private/fixture")
        baseline = Path("/private/canonical/packages.adb")
        supplement = Path("/private/supplement/packages.adb")
        packages = [{"name": "luci-base", "version": "26.329", "arch": "aarch64_cortex-a53"},
                    {"name": "luci-app-adguardhome", "version": "1", "arch": "noarch"}]
        with patch("package_build.command", return_value=json.dumps(packages)) as command:
            result = resolved_packages(apk, self.dev["architecture"], baseline, supplement, "luci-app-adguardhome=1")
        self.assertIn(("luci-base", "26.329", "aarch64_cortex-a53"), result)
        self.assertIn(("luci-app-adguardhome", "1", "noarch"), result)
        self.assertIn("--recursive", command.call_args.args)
        self.assertIn("--no-network", command.call_args.args)

    def test_luci_versions_preserve_native_values_without_git_history(self):
        import shutil
        import subprocess
        from package_build import capture_luci_versions, restore_luci_versions
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree = root / "openwrt"
            feed = tree / "feeds/luci"
            recipe = feed / "applications/luci-app-demo"
            recipe.mkdir(parents=True)
            (tree / "package").mkdir()
            (recipe / "Makefile").write_text("include ../../luci.mk\n")
            companion = feed / "applications/luci-app-companion"
            companion.mkdir()
            (companion / "Makefile").write_text(
                "PKG_SRC_VERSION:=custom-2\ninclude ../../luci.mk\n")
            (feed / "luci.mk").write_text(
                "PKG_SRC_VERSION?=$(shell git log -1 --format=%h --abbrev=7)\n"
                "PKG_PO_VERSION?=26.100.12345~abcdef0\n"
                "PKG_GITBRANCH?=LuCI (no branch) branch\n"
            )
            for repo in (tree, feed):
                subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run(["git", "-C", feed, "add", "."], check=True)
            subprocess.run(["git", "-C", feed, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                            "commit", "-qm", "test"], check=True)
            # Git output is a native package version here, not a timestamp.
            metadata = root / "luci-versions.json"
            capture_luci_versions(tree, metadata, workers=4)
            serial = root / "serial.json"
            capture_luci_versions(tree, serial, workers=1)
            self.assertEqual(metadata.read_bytes(), serial.read_bytes())
            records = json.loads(metadata.read_text())
            self.assertEqual(len(records), 2)
            self.assertEqual(records["feeds/luci/applications/luci-app-companion/Makefile"]["source"],
                             "custom-2")
            relative = "feeds/luci/applications/luci-app-demo/Makefile"
            expected = records[relative]
            self.assertRegex(expected["source"], r"^[a-f0-9]{7}$")
            scratch = root / "recipes"
            shutil.copytree(tree, scratch, ignore=shutil.ignore_patterns(".git"))
            shutil.copyfile(metadata, scratch / metadata.name)
            restore_luci_versions(scratch)
            probe = root / "probe.mk"
            probe.write_text("show:\n\t@printf '%s\\n' '$(PKG_SRC_VERSION)' '$(PKG_PO_VERSION)' '$(PKG_GITBRANCH)'\n")
            command = ["make", "-s", "--no-print-directory", "-C", str(scratch / Path(relative).parent),
                       "-f", "Makefile", "-f", str(probe), "show"]
            self.assertEqual(subprocess.check_output(command, text=True).splitlines(),
                             [expected[k] for k in ("source", "translations", "branch")])
            self.assertEqual(subprocess.check_output(command + ["DUMP=1"], text=True).splitlines(), ["x"] * 3)
            self.assertEqual((recipe / "Makefile").read_text(), "include ../../luci.mk\n")

    def test_local_luci_recipe_requires_new_explicit_version(self):
        from package_build import set_luci_versions
        with tempfile.TemporaryDirectory() as directory:
            makefile = Path(directory) / "Makefile"
            makefile.write_text("include ../../luci.mk\n")
            with self.assertRaisesRegex(ValueError, "explicit PKG_VERSION"):
                set_luci_versions(makefile)
            makefile.write_text("PKG_VERSION:=2.0\ninclude ../../luci.mk\n")
            set_luci_versions(makefile)
            self.assertIn("PKG_SRC_VERSION?=$(if $(DUMP),x,$(if $(PKG_RELEASE),$(PKG_VERSION)-r$(PKG_RELEASE),$(PKG_VERSION)))", makefile.read_text())

    def test_older_sdk_without_version_record_fails_closed(self):
        from package_build import restore_luci_versions
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "lacks exact LuCI versions"):
                restore_luci_versions(Path(directory))

    def test_sdk_binds_exact_release_and_archive_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archives = ("sdk.tar.zst", "recipes.tar.zst")
            for name in archives:
                (root / name).write_text(name)
            (root / "identity.json").write_text(json.dumps({
                "build": self.dev, "artifacts": {name: digest(root / name) for name in archives},
            }))
            check_sdk(root, self.dev)
            with self.assertRaisesRegex(ValueError, "different firmware build"):
                check_sdk(root, self.stable)
            (root / archives[0]).write_text("truncated")
            with self.assertRaisesRegex(ValueError, "SDK check failed"):
                check_sdk(root, self.dev)

    def test_kernel_release_number_must_match_even_with_same_vermagic(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            kernel = root / "build_dir/target-test/linux-qualcommbe_ipq95xx/linux-6.18.60"
            kernel.mkdir(parents=True)
            (kernel / ".vermagic").write_text("eba97b3f0429a487f7b0fdcbc66d5e11")
            receipt = root / "staging_dir/target-test/kernel.version"
            receipt.parent.mkdir(parents=True)
            receipt.write_text(self.stable["kernel"].replace("-r1", "-r2"))
            with self.assertRaisesRegex(ValueError, "full kernel package version"):
                verify_kernel(root, self.stable["kernel"])
            receipt.write_text(self.stable["kernel"])
            verify_kernel(root, self.stable["kernel"])

    def test_sdk_native_environment_filters_windows_and_shell_metacharacters(self):
        import os
        from unittest.mock import patch
        from package_build import native_environment
        path = "/usr/bin:/home/test/@npmcli/bin:/mnt/c/Program Files (x86)/bin:/tmp/(bad):.:relative::/tmp/unsafe;echo:/bin"
        with patch.dict(os.environ, {"PATH": path}):
            env = native_environment()
            self.assertEqual(env["PATH"], "/usr/bin:/home/test/@npmcli/bin:/bin")
            self.assertEqual(os.environ["PATH"], path)
        with patch.dict(os.environ, {"PATH": ".:/tmp/has spaces"}):
            with self.assertRaisesRegex(ValueError, "No usable"):
                native_environment()

    def test_failed_package_diagnostics_are_opt_in_and_keep_external_key(self):
        import os
        from unittest.mock import patch
        from package_build import package_workspace
        from release_storage import cleanup
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / "test-key"
            key.write_text("fixture")
            for keep in ("0", "1"):
                with self.subTest(keep=keep), patch.dict(os.environ, {"KEEP_FAILED": keep}):
                    with self.assertRaisesRegex(RuntimeError, "compile failed"):
                        with package_workspace(root) as staging:
                            (staging / "openwrt").mkdir()
                            (staging / "openwrt/private-key.pem").symlink_to(key)
                            raise RuntimeError("compile failed")
                    self.assertEqual(staging.exists(), keep == "1")
                    self.assertEqual(key.read_text(), "fixture")
                    if keep == "1":
                        self.assertFalse((staging / "openwrt/private-key.pem").is_symlink())
                        self.assertEqual(cleanup(root, apply=True, automatic=True), [])
                        self.assertEqual(cleanup(root, apply=False), [staging])
                        cleanup(root, apply=True)
            with patch.dict(os.environ, {"KEEP_FAILED": "1"}):
                with package_workspace(root) as staging:
                    pass
                self.assertFalse(staging.exists())

    def test_external_dependency_recipe_arguments(self):
        from package_build import recipe_overrides
        self.assertEqual(recipe_overrides("sqm-autorate", "/tmp/controller",
                         ["lua-vstruct=/tmp/vstruct"]),
                         {"sqm-autorate": Path("/tmp/controller"), "lua-vstruct": Path("/tmp/vstruct")})
        for entries in (["invalid"], ["../escape=/tmp/x"], ["sqm-autorate=/tmp/x"],
                        ["dep=/tmp/x", "dep=/tmp/y"], ["dep="]):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                recipe_overrides("sqm-autorate", "/tmp/controller", entries)

    def test_split_package_recipe_overrides_are_deduplicated_or_rejected(self):
        from package_build import unique_recipe_overrides
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sdk"
            recipe = source / "package/network/utils/curl"
            recipe.mkdir(parents=True)
            (recipe / "Makefile").touch()
            (source / "tmp").mkdir()
            (source / "tmp/.packageinfo").write_text(
                "Source-Makefile: package/network/utils/curl/Makefile\n"
                "Package: curl\nPackage: libcurl\n")
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            with self.assertRaisesRegex(ValueError, "Conflicting overrides"):
                unique_recipe_overrides(source, {"curl": a, "libcurl": b})
            self.assertEqual(unique_recipe_overrides(source, {"curl": a, "libcurl": a, "new-tool": b}),
                             {"curl": a, "new-tool": b})

    def test_new_split_packages_share_one_replacement(self):
        from package_build import unique_recipe_overrides
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sdk"
            (source / "tmp").mkdir(parents=True)
            (source / "tmp/.packageinfo").write_text("")
            a, b = root / "a", root / "b"
            a.mkdir()
            b.mkdir()
            self.assertEqual(unique_recipe_overrides(source, {"suite": a, "helper": a, "other": b}),
                             {"suite": a, "other": b})
            (source / "package/suite").mkdir(parents=True)
            (source / "package/suite/Makefile").touch()
            (source / "tmp/.packageinfo").write_text(
                "Source-Makefile: package/suite/Makefile\nPackage: suite\n")
            self.assertEqual(unique_recipe_overrides(source, {"helper": a, "suite": a}),
                             {"suite": a})

    def test_multiple_new_recipes_have_distinct_sdk_paths(self):
        from package_build import replace_recipe
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, recipes = root / "sdk", root / "recipes"
            (source / "tmp").mkdir(parents=True)
            (source / "tmp/.packageinfo").write_text("")
            (source / "package").mkdir()
            recipes.mkdir()
            for name in ("sqm-autorate", "lua-vstruct"):
                replacement = root / name
                replacement.mkdir()
                (replacement / "Makefile").write_text(f"PKG_NAME:={name}\n")
                replace_recipe(source, recipes, name, replacement)
                self.assertEqual((source / "package/jidu6111-local" / name / "Makefile").read_text(),
                                 f"PKG_NAME:={name}\n")
            # The initial metadata snapshot is deliberately unchanged while
            # external recipes are copied. Do not overwrite an unindexed path.
            self.assertEqual((source / "tmp/.packageinfo").read_text(), "")
            with self.assertRaisesRegex(ValueError, "already exists"):
                replace_recipe(source, recipes, "lua-vstruct", root / "lua-vstruct")
            # Once native metadata is regenerated, this is an ordinary
            # replacement of a discovered recipe, not a new-path collision.
            (source / "tmp/.packageinfo").write_text(
                "Source-Makefile: package/jidu6111-local/lua-vstruct/Makefile\n"
                "Package: lua-vstruct\n")
            replacement = root / "lua-vstruct"
            (replacement / "Makefile").write_text("PKG_NAME:=lua-vstruct\nPKG_RELEASE:=2\n")
            replace_recipe(source, recipes, "lua-vstruct", replacement)
            self.assertEqual((source / "package/jidu6111-local/lua-vstruct/Makefile").read_text(),
                             (replacement / "Makefile").read_text())

    def test_recipe_symlink_is_refused_before_replacement(self):
        from package_build import replace_recipe
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recipe = root / "recipe"
            recipe.mkdir()
            external = root / "external"
            external.write_text("keep")
            (recipe / "Makefile").symlink_to(external)
            with self.assertRaisesRegex(ValueError, "regular"):
                replace_recipe(root / "sdk", root / "recipes", "demo", recipe)
            self.assertEqual(external.read_text(), "keep")

    def test_recipe_update_replaces_existing_feed_recipe_without_duplicates(self):
        from package_build import replace_recipe
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, recipes, replacement = root / "sdk", root / "recipes", root / "updated"
            old = recipes / "feeds/packages/net/demo"
            old.mkdir(parents=True)
            (old / "Makefile").write_text("old")
            (old / "obsolete.patch").touch()
            replacement.mkdir()
            (replacement / "Makefile").write_text("new")
            link = source / "package/feeds/packages/demo"
            link.parent.mkdir(parents=True)
            link.symlink_to(old, target_is_directory=True)
            (source / "tmp").mkdir()
            (source / "tmp/.packageinfo").write_text("Source-Makefile: package/feeds/packages/demo/Makefile\nPackage: demo\n")
            replace_recipe(source, recipes, "demo", replacement)
            self.assertEqual((link / "Makefile").read_text(), "new")
            self.assertFalse((link / "obsolete.patch").exists())
            self.assertFalse((source / "package/jidu6111-local").exists())
            self.assertEqual((replacement / "Makefile").read_text(), "new")


class SDKRetentionTests(unittest.TestCase):
    def test_pruning_preserves_active_promotions_drafts_current_and_unknown_sdks(self):
        from copy import deepcopy
        from unittest.mock import Mock
        from package_build import prune_retired_sdks
        from release_workflow import MANAGED, MANIFEST

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sdk_root = root / "sdk"
            sdk_root.mkdir(mode=0o700)
            recovery = root / "recovery"
            recovery.mkdir()
            current = root / "current/source/openwrt/files/etc"
            current.mkdir(parents=True)
            old_id, promoted_id, draft_id, current_id, unknown_id = (
                char * 32 for char in "abcde"
            )
            (current / "jidu6111-build").write_text("build_id=" + current_id + "\n")
            (root / "current/completed-build").write_text(current_id)
            documents = {}

            def document(build_id, commit):
                result = manifest_fixture()
                result["schema"] = 1
                result["source_commit"] = commit
                result["build"]["build_id"] = build_id
                result["assets"] = {"firmware.bin": {
                    "size": 8, "sha256": sha256(b"firmware").hexdigest()
                }}
                return result

            def sdk(build_id, commit, tag=None):
                doc = document(build_id, commit)
                folder = sdk_root / build_id
                folder.mkdir()
                archives = ("sdk.tar.zst", "recipes.tar.zst")
                for name in archives:
                    (folder / name).write_text(name)
                (folder / "identity.json").write_text(json.dumps({
                    "build": identity(doc),
                    "artifacts": {name: digest(folder / name) for name in archives},
                }))
                if tag:
                    archive = recovery / tag
                    archive.mkdir()
                    (archive / MANIFEST).write_text(json.dumps(doc))
                    (archive / "firmware.bin").write_bytes(b"firmware")
                    documents[tag] = doc
                return doc

            sdk(old_id, "a" * 40, "v1.1.0-dev.1")
            promoted = sdk(promoted_id, "b" * 40, "v1.1.0-dev.2")
            staged = sdk(draft_id, "c" * 40, "v1.1.0-dev.3")
            sdk(current_id, "d" * 40, "v1.1.0-dev.4")
            sdk(unknown_id, "e" * 40)

            def release(doc, tag, number, *, draft=False, development=False):
                documents[tag] = doc
                data = json.dumps(doc).encode()
                return {
                    "id": number, "tag_name": tag, "target_commitish": doc["source_commit"],
                    "draft": draft, "prerelease": development, "immutable": not draft,
                    "body": MANAGED,
                    "assets": [{"id": number, "name": MANIFEST, "state": "uploaded",
                                "size": len(data), "digest": "sha256:" + sha256(data).hexdigest(),
                                "download_count": 0}],
                }

            entries = [
                {"id": 99, "tag_name": "v1.0.0", "target_commitish": "main",
                 "draft": False, "prerelease": False, "immutable": True,
                 "body": "Archived recovery release", "assets": []},
                release(promoted, "v1.1.0", 1),
                release(staged, "v1.2.0-dev.1", 2, draft=True, development=True),
                release(document("f" * 32, "f" * 40), "v1.1.0-dev.5", 3, development=True),
            ]
            github = Mock()
            github.releases.side_effect = lambda: deepcopy(entries)
            github.tag_commit.side_effect = lambda tag: documents[tag]["source_commit"]

            def download(entry, folder, pattern):
                (folder / MANIFEST).write_text(json.dumps(documents[entry["tag_name"]]))
                # Reading immutable assets can change counters but not their identity.
                next(item for item in entries if item["id"] == entry["id"])["assets"][0]["download_count"] += 1
            github.download.side_effect = download

            self.assertEqual(prune_retired_sdks(root, github), [sdk_root / old_id])
            self.assertTrue((sdk_root / old_id).is_dir())
            self.assertEqual(prune_retired_sdks(root, github, apply=True), [sdk_root / old_id])
            self.assertFalse((sdk_root / old_id).exists())
            self.assertEqual({path.name for path in sdk_root.iterdir()},
                             {promoted_id, draft_id, current_id, unknown_id})
            self.assertTrue((recovery / "v1.1.0-dev.1/firmware.bin").is_file())
