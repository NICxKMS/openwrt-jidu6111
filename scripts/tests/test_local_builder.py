"""Cheap integration checks for the local WSL build entry points."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[2]
SCRIPTS = PROJECT / "scripts"


class LocalBuilderTests(unittest.TestCase):
    def setUp(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        clean_env = patch.dict(os.environ, env, clear=True)
        clean_env.start()
        self.addCleanup(clean_env.stop)

    def test_shared_download_default_matches_across_make_build_roots(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = dict(os.environ, XDG_STATE_HOME=str(root / "state"))
            env.pop("JIDU6111_DOWNLOAD_CACHE", None)
            expected = str(root / "state/jidu6111/builds/downloads")
            target = "show-cache:\n\t@printf '%s\\n' \"$(JIDU6111_DOWNLOAD_CACHE)\"\n"
            for name in ("test", "release"):
                env["JIDU6111_BUILD_ROOT"] = str(root / name)
                for override in (None, "", str(root / "custom")):
                    if override is None:
                        env.pop("JIDU6111_DOWNLOAD_CACHE", None)
                    else:
                        env["JIDU6111_DOWNLOAD_CACHE"] = override
                    result = subprocess.check_output(
                        ["make", "-s", "-f", str(PROJECT / "Makefile"), "-f", "-", "show-cache"],
                        input=target, text=True, env=env, cwd=PROJECT).strip()
                    self.assertEqual(result, override or expected)

    def test_local_build_and_package_hold_both_locks(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            shutil.copyfile(PROJECT / "Makefile", project / "Makefile")
            scripts = project / "scripts"
            scripts.mkdir()
            for name in ("bootstrap-source.sh", "prepare-feeds.sh"):
                (scripts / name).write_text("#!/bin/bash\nexit 0\n")
            (scripts / "local-space.sh").write_text("exit 0\n")
            (scripts / "go-cache.sh").write_text('#!/bin/sh\nmkdir -p "$2/go-build/fixture"\nprintf "%s\\n" "$2/go-build/fixture"\n')
            for name in ("prebuilt.py", "release_storage.py", "release_workflow.py"):
                shutil.copyfile(SCRIPTS / name, scripts / name)
            (scripts / "build-space.py").write_text(
                "import os, sys\nargs=sys.argv[sys.argv.index('--')+1:]\nos.execvp(args[0], args)\n")

            tree = project / "openwrt"
            tree.mkdir()
            kernel = tree / "build_dir/target-fixture/linux-qualcommbe_ipq95xx/linux-6.18.65"
            kernel.mkdir(parents=True)
            (kernel / "vmlinux").touch()
            compiler = tree / "staging_dir/toolchain-fixture/bin/aarch64-openwrt-linux-musl-gcc"
            compiler.parent.mkdir(parents=True)
            compiler.touch(mode=0o755)
            profile = tree / "bin/targets/qualcommbe/ipq95xx/profiles.json"
            profile.parent.mkdir(parents=True)
            profile.touch()
            (tree / "tmp").mkdir()
            recipe = tree / "package/test"
            recipe.mkdir(parents=True)
            (recipe / "Makefile").touch()
            (tree / "tmp/.packageinfo").write_text(
                "Source-Makefile: package/test/Makefile\nPackage: demo\n"
            )
            (tree / ".config").write_text(
                "CONFIG_TARGET_DEVICE_qualcommbe_ipq95xx_DEVICE_jiorouter_ax6000-jidu6111=y\n"
                "CONFIG_PACKAGE_demo=m\n"
            )
            (tree / "Makefile").write_text(
                ".PHONY: all package/test/compile clean\n"
                "all package/test/compile:\n"
                "\t@test -d \"$(DL_DIR)\"\n"
                "\t@test -d \"$(GO_BUILD_CACHE_DIR)\"\n"
                "\t@! flock -n .. true\n"
                "\t@! flock -n \"$(DL_DIR)\" true\n"
                "\t@echo \"$@ $(JIDU6111_NO_ROOTFS_CACHE)\" >> ../calls\n"
                "\t@echo \"$(V)\" >> ../verbosity\n"
                "clean:\n\t@! flock -n .. true\n\t@echo clean >> ../calls\n"
            )
            cache = project / "cache"
            env = dict(os.environ, JIDU6111_BUILD_ROOT=str(project / "state"),
                       JIDU6111_DOWNLOAD_CACHE=str(cache))
            env.pop("CHANNEL", None)
            env.pop("V", None)
            for args in (["build"], ["build", "ROOTFS_CACHE=1", "V=s"],
                         ["package", "PACKAGE=demo"], ["clean-local"]):
                result = subprocess.run(["make", *args], cwd=project, env=env,
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((project / "calls").read_text().splitlines(),
                             ["all 1", "all ", "package/test/compile ", "clean"])
            self.assertEqual((project / "verbosity").read_text().splitlines(),
                             ["w", "s", "w"])
            for mode in (0o755, 0o600, 0o000, 0o500):
                cache.chmod(mode)
                try:
                    for args in (["build"], ["package", "PACKAGE=demo"], ["download"]):
                        result = subprocess.run(["make", *args], cwd=project, env=env,
                                                text=True, capture_output=True)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn("Shared download cache must be private", result.stderr)
                        self.assertEqual(cache.stat().st_mode & 0o777, mode)
                finally:
                    cache.chmod(0o700)

    def test_go_cache_matches_disposable_and_persistent_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            downloads = root / "downloads"
            downloads.mkdir()
            paths = []
            for name in ("current", "disposable"):
                tree = root / name / "openwrt"
                tree.mkdir(parents=True)
                (tree / ".config").write_text(f'CONFIG_TOOLCHAIN_ROOT="{tree}/staging_dir/compiler"\nCONFIG_USE_APK=y\n')
                paths.append(tree)
            def cache(tree, seal="1" * 64):
                return subprocess.check_output(["bash", SCRIPTS / "go-cache.sh", tree, downloads, seal],
                                               text=True).strip()
            self.assertEqual(cache(paths[0]), cache(paths[1]))
            self.assertNotEqual(cache(paths[0]), cache(paths[1], "2" * 64))
            with (paths[1] / ".config").open("a") as stream:
                stream.write("CONFIG_PACKAGE_foo=m\n")
            self.assertNotEqual(cache(paths[0]), cache(paths[1]))

    def test_local_go_cache_allows_saved_stash_without_relaxing_release_seal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree = root / "openwrt"
            tree.mkdir()
            downloads = root / "downloads"
            downloads.mkdir()
            (tree / "package/feeds").mkdir(parents=True)
            (tree / "feeds.conf").touch()
            (tree / ".config").write_text("CONFIG_USE_APK=y\n")
            (tree / ".gitignore").write_text("/.config\n")
            (tree / "Makefile").write_text("initial\n")
            def git(*args):
                return subprocess.check_output(["git", "-C", tree, *args], stderr=subprocess.DEVNULL)
            git("init")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            git("add", ".")
            git("commit", "-m", "native fixture")
            def cache():
                return subprocess.check_output(["bash", SCRIPTS / "go-cache.sh", tree, downloads], text=True).strip()
            initial = cache()
            (tree / "Makefile").write_text("stashed change\n")
            git("stash", "push", "-m", "preserve fixture")
            self.assertEqual(cache(), initial)
            strict = subprocess.run(["bash", SCRIPTS / "prepare-feeds.sh", "--snapshot", tree],
                                    capture_output=True, text=True)
            self.assertNotEqual(strict.returncode, 0)
            self.assertIn("Preserve stashed changes", strict.stderr)
            self.assertIn(b"preserve fixture", git("stash", "list"))
            (tree / "Makefile").write_text("active edit\n")
            self.assertNotEqual(cache(), initial)

    def test_release_and_sdk_build_verbosity_is_opt_in(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copyfile(PROJECT / "Makefile", root / "Makefile")
            env = dict(os.environ)
            for name in ("V", "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES"):
                env.pop(name, None)
            for target in (["build-firmware"], ["package", "CHANNEL=development", "PACKAGE=demo"]):
                for value, override in (("w", []), ("s", ["V=s"])):
                    result = subprocess.run(
                        ["make", "-n", *target, "COMMIT=" + "1" * 40,
                         "SIGNING_KEY=/tmp/test-key", "OUTPUT=/tmp/test-output", *override],
                        cwd=root, env=env, capture_output=True, text=True, check=True)
                    self.assertIn(f'--verbosity "{value}"', result.stdout)

    def test_release_ccache_defaults_on_without_changing_config(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copyfile(PROJECT / "Makefile", root / "Makefile")
            env = {k: v for k, v in os.environ.items()
                   if k not in {"RELEASE_CCACHE", "MAKEFLAGS", "MFLAGS"}}
            for override, mode in (([], "1"), (["RELEASE_CCACHE=0"], "0"),
                                   (["RELEASE_CCACHE=1"], "1")):
                output = subprocess.check_output(
                    ["make", "-n", "build-firmware", "COMMIT=" + "1" * 40,
                     "SIGNING_KEY=/tmp/test-key", "OUTPUT=/tmp/test-output",
                     *override], cwd=root, env=env, text=True)
                self.assertIn(f'--ccache "{mode}"', output)
            launcher = (SCRIPTS / "build-firmware.sh").read_text()
            self.assertIn('configure BUILD_RADIO=both CCACHE=0', launcher)
            self.assertIn('cache_args=(CONFIG_CCACHE=y "CONFIG_CCACHE_DIR=$cache" CCACHE_BASEDIR= "CCACHE_MAXSIZE=$cache_maxsize")', launcher)
            self.assertIn('guard+=(--path "$cache")', launcher)
            # Invalid mode fails before allocating work or reading signing keys.
            result = subprocess.run(["bash", SCRIPTS / "build-firmware.sh",
                                     "--commit", "1" * 40, "--output", str(root / "out"),
                                     "--signing-key", str(root / "key"), "--ccache", "2"],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Release ccache must be 0 or 1", result.stderr)
            # Reconstruction defaults to uncached and refuses explicit caching.
            metadata = root / "metadata.json"
            metadata.write_text("{}")
            base = ["bash", SCRIPTS / "build-firmware.sh", "--commit", "1" * 40,
                    "--output", str(root / "out"), "--signing-key", str(root / "key"),
                    "--package-metadata", str(metadata)]
            for flag in ([], ["--ccache", "0"]):
                result = subprocess.run(base + flag, capture_output=True, text=True)
                self.assertIn("Select an existing APK signing private key", result.stderr)
            result = subprocess.run(base + ["--ccache", "1"], capture_output=True, text=True)
            self.assertIn("Historical SDK reconstruction must use its original configuration", result.stderr)

    @unittest.skipUnless(shutil.which("ccache") and shutil.which("gcc"),
                         "native gcc and ccache required")
    def test_release_ccache_preserves_compiler_header_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            include = root / "include"
            include.mkdir()
            work = root / "compile"
            work.mkdir()
            (include / "probe.h").write_text('static const char *path(void) { return __FILE__; }\n')
            source = work / "probe.c"
            source.write_text('#include "probe.h"\nconst char *probe(void) { return path(); }\n')
            env = {k: v for k, v in os.environ.items() if not k.startswith("CCACHE_")}
            env.update(CCACHE_DIR=str(root / "cache"), CCACHE_BASEDIR="",
                       CCACHE_COMPILERCHECK="content", CCACHE_CONFIGPATH="/dev/null")
            flags = ["gcc", "-O2", "-I" + str(include),
                     f"-ffile-prefix-map={root}=.", "-c", str(source)]
            for prefix, name in (([], "reference.o"), (["ccache"], "cold.o"),
                                 (["ccache"], "warm.o")):
                subprocess.run(prefix + flags + ["-o", name], cwd=work,
                               env=env, check=True, capture_output=True)
            self.assertIn(b"./include/probe.h", (work / "reference.o").read_bytes())
            self.assertEqual((work / "reference.o").read_bytes(), (work / "cold.o").read_bytes())
            self.assertEqual((work / "reference.o").read_bytes(), (work / "warm.o").read_bytes())

    def test_feed_conflicts_preserve_older_video_sdk_compatibility(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp)
            (tree / "scripts").mkdir()
            feeds = tree / "scripts/feeds"
            feeds.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            feeds.chmod(0o755)
            for video in (False, True):
                if video:
                    (tree / "package/feeds/video").mkdir(parents=True)
                result = subprocess.check_output(
                    ["bash", SCRIPTS / "prepare-feeds.sh", "--exclude-conflicts", tree],
                    text=True).splitlines()
                expected = ["uninstall", "fwknop", "luci-app-fwknopd"]
                if video:
                    expected += ["qt5base", "qt6base"]
                self.assertEqual(result, expected)

    def test_local_ccache_default_and_persistent_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "project"
            project.mkdir()
            scripts = project / "scripts"
            scripts.mkdir()
            shutil.copyfile(PROJECT / "Makefile", project / "Makefile")
            shutil.copyfile(SCRIPTS / "configure.sh", scripts / "configure.sh")
            for name in ("bootstrap-source.sh", "prepare-feeds.sh"):
                (scripts / name).write_text("exit 0\n")
            tree = project / "openwrt"
            (tree / "tmp").mkdir(parents=True)
            (tree / ".git").mkdir()
            (tree / "scripts/config").mkdir(parents=True)
            conf = tree / "scripts/config/conf"
            conf.write_text('#!/bin/sh\ncp "${1#--defconfig=}" "$3"\n')
            conf.chmod(0o755)
            (tree / "Makefile").write_text(
                ".PHONY: scripts/config/conf prepare-tmpinfo dirclean\n"
                "scripts/config/conf prepare-tmpinfo dirclean:\n\t@true\n")
            (project / "config").mkdir()
            (project / "config/jidu6111.diffconfig").write_text(
                "# CONFIG_CCACHE is not set\n# CONFIG_USE_LTO is not set\n"
                "CONFIG_PACKAGE_base=y\nCONFIG_PACKAGE_optional=m\n")
            env = dict(os.environ, XDG_STATE_HOME=str(root / "state"),
                       JIDU6111_BUILD_ROOT=str(root / "builds"),
                       JIDU6111_DOWNLOAD_CACHE=str(root / "downloads"))
            for name in ("CCACHE", "JIDU6111_CCACHE", "JIDU6111_CCACHE_DIR",
                         "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES"):
                env.pop(name, None)
            def run(*args):
                return subprocess.run(["make", *args], cwd=project, env=env,
                                      capture_output=True, text=True)
            cache = root / "state/jidu6111/ccache"
            result = run("configure")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("CONFIG_CCACHE=y", (tree / ".config").read_text())
            self.assertIn(f'CONFIG_CCACHE_DIR="{cache}"', (tree / ".config").read_text())
            self.assertTrue(cache.is_dir())
            self.assertIn("CONFIG_PACKAGE_optional=m", (tree / ".config").read_text())
            result = run("configure", "OPTIONAL_PACKAGES=0")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("CONFIG_PACKAGE_base=y", (tree / ".config").read_text())
            self.assertNotIn("CONFIG_PACKAGE_optional=m", (tree / ".config").read_text())
            result = run("configure", "OPTIONAL_PACKAGES=invalid")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(run("configure").returncode, 0)
            self.assertIn("CONFIG_PACKAGE_optional=m", (tree / ".config").read_text())
            # Both historical recipe locations and dangling links must fail.
            for parent in (tree / "package", tree / "package/feeds/nicx_monitor"):
                parent.mkdir(parents=True, exist_ok=True)
                for name in ("nicx-telemetry", "luci-app-nicx-telemetry"):
                    recipe = parent / name
                    for dangling in (False, True):
                        with self.subTest(recipe=str(recipe), dangling=dangling):
                            if dangling:
                                recipe.symlink_to(parent / "missing-recipe")
                            else:
                                recipe.mkdir()
                            result = run("configure")
                            self.assertNotEqual(result.returncode, 0)
                            self.assertIn("retired monitor recipe", result.stderr)
                            if dangling:
                                recipe.unlink()
                            else:
                                recipe.rmdir()
            self.assertEqual(run("configure").returncode, 0)
            (cache / "sentinel").touch()
            result = run("clean-local", "FULL=1")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((cache / "sentinel").exists())
            result = run("configure", "CCACHE=0")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("# CONFIG_CCACHE is not set", (tree / ".config").read_text())
            self.assertNotIn("CONFIG_CCACHE_DIR=", (tree / ".config").read_text())
            # Reject missing selections exactly, without replacing the active config.
            active = (tree / ".config").read_bytes()
            conf.write_text('#!/bin/sh\nprintf "# CONFIG_CCACHE is not set\\n" > "$3"\n')
            result = run("configure", "CCACHE=0")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Could not select # CONFIG_USE_LTO is not set", result.stderr)
            self.assertEqual((tree / ".config").read_bytes(), active)
            conf.write_text('#!/bin/sh\ncp "${1#--defconfig=}" "$3"\n')
            for invalid in (project / "cache", root / "builds/current/ccache"):
                result = run("configure", f"JIDU6111_CCACHE_DIR={invalid}")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("outside the checkout", result.stderr)
                self.assertFalse(invalid.exists())

            # A logical checkout alias must not hide disposable cache paths.
            alias = root / "alias"
            alias.symlink_to(project, target_is_directory=True)
            invalid = tree / "staging_dir/ccache"
            for candidate in (invalid, alias / "openwrt/staging_dir/ccache"):
                with self.subTest(cache=candidate):
                    result = subprocess.run(
                        ["bash", alias / "scripts/configure.sh"],
                        env=dict(env, JIDU6111_CCACHE="1",
                                 JIDU6111_CCACHE_DIR=str(candidate)),
                        capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("outside the checkout", result.stderr)
                    self.assertFalse(invalid.exists())
            external = root / "external-cache"
            result = subprocess.run(
                ["bash", alias / "scripts/configure.sh"],
                env=dict(env, JIDU6111_CCACHE="1",
                         JIDU6111_CCACHE_DIR=str(external)),
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(external.is_dir())
            for candidate in (root, root / "downloads", root / "downloads/nested"):
                result = run("configure", f"JIDU6111_CCACHE_DIR={candidate}")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Compiler cache", result.stderr)
            external.chmod(0o777)
            result = run("configure", f"JIDU6111_CCACHE_DIR={external}")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("must not be writable", result.stderr)
            self.assertEqual(external.stat().st_mode & 0o777, 0o777)

    def test_local_configure_cleans_only_incompatible_package_selections(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            scripts = project / "scripts"
            scripts.mkdir()
            for name in ("configure.sh", "release_storage.py", "release_workflow.py"):
                shutil.copyfile(SCRIPTS / name, scripts / name)
            (scripts / "prepare-feeds.sh").write_text("#!/bin/sh\nexit 0\n")
            tree = project / "openwrt"
            (tree / "tmp").mkdir(parents=True)
            (tree / "scripts/config").mkdir(parents=True)
            conf = tree / "scripts/config/conf"
            conf.write_text('#!/bin/sh\ncp "${1#--defconfig=}" "$3"\n')
            conf.chmod(0o755)
            (tree / "Makefile").write_text(
                ".PHONY: scripts/config/conf prepare-tmpinfo clean\n"
                "scripts/config/conf prepare-tmpinfo:\n\t@true\n"
                "clean:\n\t@echo clean >> ../calls\n"
            )
            (tree / "tmp/.packageinfo").write_text("Package: demo\n")
            metadata = tree / "staging_dir/toolchain-fixture/info.mk"
            metadata.parent.mkdir(parents=True)
            metadata.touch()
            (project / "config").mkdir()
            seed = project / "config/jidu6111.diffconfig"
            current = tree / ".config"
            base = "CONFIG_GCC_VERSION=14\n# CONFIG_PACKAGE_demo is not set\n"
            added = base.replace("# CONFIG_PACKAGE_demo is not set", "CONFIG_PACKAGE_demo=m")
            current.write_text(base)
            seed.write_text(added)
            def configure(*args):
                return subprocess.run(["bash", scripts / "configure.sh", *args],
                                      capture_output=True, text=True)
            # Metadata alone must not force cleaning before a first build.
            seed.write_text(base.replace("=14", "=15"))
            result = configure()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse((project / "calls").exists())
            current.write_text(base)
            seed.write_text(added)
            (tree / "build_dir/target-fixture").mkdir(parents=True)
            result = configure()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(current.read_text(), added)
            self.assertFalse((project / "calls").exists())
            seed.write_text(base)
            preview = project / "preview.config"
            result = configure("--resolve", str(seed), str(preview))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(current.read_text(), added)
            self.assertFalse((project / "calls").exists())
            result = configure()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(current.read_text(), base)
            self.assertEqual((project / "calls").read_text(), "clean\n")
            seed.write_text(base.replace("=14", "=15"))
            result = configure()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("FULL=1", result.stderr)
            self.assertEqual(current.read_text(), base)
            self.assertEqual((project / "calls").read_text(), "clean\n")

    def test_committed_overlay_refresh_preserves_tools_and_rejects_edits(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference, project = root / "reference", root / "project"
            reference.mkdir()
            project.mkdir()

            def git(path, *args):
                return subprocess.check_output(["git", "-C", str(path), *args],
                                               stderr=subprocess.DEVNULL)

            def commit(path):
                git(path, "add", ".")
                git(path, "commit", "-m", "fixture")

            for path in (reference, project):
                git(path, "init", "-b", "main")
                git(path, "config", "user.name", "Test")
                git(path, "config", "user.email", "test@example.invalid")
            (reference / ".gitignore").write_text("/build_dir\n/staging_dir\n/.config\n")
            (reference / "Makefile").write_text("clean:\n\trm -rf build_dir/target-fixture\n")
            (reference / "base").write_text("base\n")
            commit(reference)
            git(reference, "switch", "-c", "side")
            (reference / "side").touch()
            commit(reference)
            git(reference, "switch", "main")
            (reference / "main").touch()
            commit(reference)
            git(reference, "merge", "--no-ff", "-m", "merge", "side")
            sources = project / "sources"
            overlay = Path("package/kernel/mac80211/patches/ath11k/100-test.patch")
            patch = sources / "openwrt" / overlay
            patch.parent.mkdir(parents=True)
            patch.write_text("old\n")
            (sources / "openwrt.commit").write_bytes(git(reference, "cat-file", "commit", "HEAD"))
            (reference / "base").write_text("patched\n")
            (sources / "openwrt.patch").write_bytes(git(reference, "diff"))
            (project / ".gitignore").write_text("/openwrt/\n")
            (project / "scripts").mkdir()
            for name in ("bootstrap-source.sh", "source_transition.py"):
                shutil.copyfile(SCRIPTS / name, project / "scripts" / name)
            commit(project)
            env = dict(os.environ, JIDU6111_OPENWRT_REFERENCE=str(reference))
            command = ["bash", str(project / "scripts/bootstrap-source.sh")]

            def run():
                return subprocess.run(command, env=env, capture_output=True, text=True)

            result = run()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            tree = project / "openwrt"
            (tree / ".config").touch()
            for folder in ("build_dir/target-fixture", "build_dir/toolchain-fixture", "staging_dir/host"):
                (tree / folder).mkdir(parents=True)
            old_commit = git(project, "rev-parse", "HEAD").decode().strip()
            patch.write_text("new\n")
            commit(project)
            next_commit = git(project, "rev-parse", "HEAD").decode().strip()
            git(project, "switch", "--detach", old_commit)
            preflight = subprocess.run([*command, "--check-refresh", next_commit],
                                       env=env, capture_output=True, text=True)
            self.assertEqual(preflight.returncode, 0, preflight.stdout + preflight.stderr)
            self.assertEqual((tree / overlay).read_text(), "old\n")
            self.assertTrue((tree / "build_dir/target-fixture").exists())
            self.assertFalse((tree / ".git/jidu6111-refreshing").exists())
            git(project, "switch", "main")
            result = run()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((tree / overlay).read_text(), "new\n")
            self.assertFalse((tree / "build_dir/target-fixture").exists())
            self.assertTrue((tree / "build_dir/toolchain-fixture").is_dir())
            self.assertTrue((tree / "staging_dir/host").is_dir())
            (tree / overlay).write_text("developer edit\n")
            patch.write_text("newer\n")
            commit(project)
            self.assertNotEqual(run().returncode, 0)
            self.assertEqual((tree / overlay).read_text(), "developer edit\n")

    def test_feed_exclusion_requires_links_actually_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            (tree / "scripts").mkdir()
            fake = tree / "scripts/feeds"
            fake.write_text("#!/bin/sh\nexit 0\n")
            fake.chmod(0o755)
            link = tree / "package/feeds/packages/fwknop"
            link.parent.mkdir(parents=True)
            link.symlink_to("../../../feeds/packages/net/fwknop")
            result = subprocess.run(["bash", SCRIPTS / "prepare-feeds.sh", "--exclude-conflicts", tree],
                                    capture_output=True, text=True, umask=0o022)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Conflicting feed recipe remains", result.stderr)
            self.assertTrue(link.is_symlink())
            fake.write_text("#!/bin/sh\nrm -f package/feeds/packages/fwknop\n")
            result = subprocess.run(["bash", SCRIPTS / "prepare-feeds.sh", "--exclude-conflicts", tree],
                                    capture_output=True, text=True, umask=0o022)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(link.is_symlink())

    def test_feed_preparation_rejects_wrong_umask_before_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "scripts").mkdir()
            shutil.copyfile(SCRIPTS / "prepare-feeds.sh", project / "scripts/prepare-feeds.sh")
            (project / "openwrt").mkdir()
            (project / "sources").mkdir()
            (project / "sources/feeds.conf").touch()
            result = subprocess.run(["bash", project / "scripts/prepare-feeds.sh"],
                                    capture_output=True, text=True, umask=0o077)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("requires umask 022", result.stderr)
            self.assertFalse((project / "openwrt/feeds.conf").exists())

    def test_feed_setup_reuses_exact_local_pin_without_working_tree_edits(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "project"
            reference = root / "reference/feeds/nicx_monitor"
            reference.mkdir(parents=True)
            def git(*args):
                return subprocess.check_output(["git", "-C", reference, *args], stderr=subprocess.DEVNULL)
            git("init", "-b", "main")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            (reference / "recipe").write_text("pinned")
            git("add", ".")
            git("commit", "-m", "pin")
            pin = git("rev-parse", "HEAD").decode().strip()
            (reference / "recipe").write_text("local edit")
            (project / "scripts").mkdir(parents=True)
            shutil.copyfile(SCRIPTS / "prepare-feeds.sh", project / "scripts/prepare-feeds.sh")
            (project / "sources/feeds").mkdir(parents=True)
            (project / "sources/feeds.conf").write_text(
                f"src-git nicx_monitor https://example.invalid/feed.git^{pin}\n")
            tree = project / "openwrt"
            (tree / "scripts").mkdir(parents=True)
            fake = tree / "scripts/feeds"
            fake.write_text("#!/bin/sh\n[ \"$1 $2\" != 'update nicx_monitor' ]\n")
            fake.chmod(0o755)
            env = dict(os.environ, JIDU6111_OPENWRT_REFERENCE=str(root / "reference"))
            result = subprocess.run(["bash", project / "scripts/prepare-feeds.sh"], env=env,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            clone = tree / "feeds/nicx_monitor"
            self.assertEqual((clone / "recipe").read_text(), "pinned")
            self.assertEqual((reference / "recipe").read_text(), "local edit")
            self.assertFalse((clone / ".git/objects/info/alternates").exists())

    def test_bootstrap_reuses_exact_local_merge_and_preserves_edits(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = root / "reference"
            reference.mkdir()

            def git(*args):
                return subprocess.check_output(["git", "-C", str(reference), *args],
                                               stderr=subprocess.DEVNULL)

            git("init", "-b", "main")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            (reference / "base").write_text("old\n")
            git("add", ".")
            git("commit", "-m", "base")
            git("switch", "-c", "side")
            (reference / "side").write_text("side\n")
            git("add", ".")
            git("commit", "-m", "side")
            git("switch", "main")
            (reference / "main").write_text("main\n")
            git("add", ".")
            git("commit", "-m", "main")
            git("merge", "--no-ff", "-m", "merge", "side")
            pin = git("rev-parse", "HEAD").decode().strip()
            project = root / "project"
            sources = project / "sources"
            (sources / "openwrt").mkdir(parents=True)
            (sources / "openwrt.commit").write_bytes(git("cat-file", "commit", pin))
            (sources / "openwrt.patch").write_text(
                "diff --git a/base b/base\n--- a/base\n+++ b/base\n@@ -1 +1 @@\n-old\n+new\n"
            )
            (sources / "openwrt/overlay").write_text("overlay\n")
            (project / "scripts").mkdir()
            for name in ("bootstrap-source.sh", "source_transition.py"):
                shutil.copyfile(SCRIPTS / name, project / "scripts" / name)
            env = dict(os.environ, JIDU6111_OPENWRT_REFERENCE=str(reference))
            command = ["bash", str(project / "scripts/bootstrap-source.sh")]
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            tree = project / "openwrt"
            self.assertEqual((tree / "base").read_text(), "new\n")
            self.assertEqual((tree / "overlay").read_text(), "overlay\n")
            self.assertEqual(subprocess.check_output(
                ["git", "-C", str(tree), "rev-parse", "HEAD"], text=True).strip(), pin)
            (tree / "base").write_text("developer edit\n")
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((tree / "base").read_text(), "developer edit\n")
            (sources / "openwrt/overlay").write_text("changed\n")
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((tree / "base").read_text(), "developer edit\n")
            self.assertEqual((tree / "overlay").read_text(), "overlay\n")
