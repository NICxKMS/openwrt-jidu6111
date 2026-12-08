"""Native batch selection and shared compiler cache policy."""
import os
import json
from pathlib import Path
import sys
import subprocess
from contextlib import ExitStack
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import package_build as pb


class NativeBatchTests(unittest.TestCase):
    def test_batch_requires_exact_base_and_distinct_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = SimpleNamespace(package="first", output=root/"a", exact_base=True,
                                also_package=[("third", root/"c"), ("second", root/"b")])
            self.assertEqual([v.package for v in pb.batch_outputs(a)], ["first", "second", "third"])
            a.exact_base = False
            with self.assertRaisesRegex(ValueError, "exact-base"):
                pb.batch_outputs(a)
            a.exact_base = True
            a.also_package = [("first", root/"b")]
            with self.assertRaisesRegex(ValueError, "distinct"):
                pb.batch_outputs(a)

    def test_preflight_output_paths_do_not_follow_retargeted_alias(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/"a").mkdir();(root/"b").mkdir()
            alias=root/"alias";alias.symlink_to(root/"a")
            args=SimpleNamespace(package="first",output=root/"first",exact_base=True,
                                 also_package=[("second",alias/"feed")])
            args.validated_outputs=tuple((item.package,item.output) for item in pb.batch_outputs(args))
            alias.unlink();alias.symlink_to(root/"b")
            args.canonical_public=b"late verified public key"
            self.assertEqual(pb.batch_outputs(args)[1].output,root/"a/feed")
            self.assertEqual(pb.batch_outputs(args)[1].canonical_public,args.canonical_public)

    def test_paired_batch_preserves_recipe_graph(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("optimized", "experimental"):
                recipe = root / name
                recipe.mkdir()
                (recipe / "Makefile").write_text("PKG_NAME:=adguardhome")
                (recipe / "engine-profile").write_text(name)
            args = SimpleNamespace(package="adguardhome", output=root/"first",
                                   exact_base=True, recipe=str(root/"optimized"),
                                   dependency_recipe=["demo="+str(root/"demo")],
                                   next_profile=(str(root/"experimental"), str(root/"second")),
                                   also_package=[("demo", root/"demo-output")])
            with self.assertRaisesRegex(ValueError, "one AdGuard profile"):
                pb.profile_variants(args)
            args.also_package = []
            first, second = pb.profile_variants(args)
            self.assertEqual([v.package for v in pb.batch_outputs(first)], ["adguardhome"])
            self.assertEqual([v.package for v in pb.batch_outputs(second)], ["adguardhome"])
            self.assertEqual(first.dependency_recipe, second.dependency_recipe)

    def test_legacy_collection_migrates_verified_marker_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root/"package-sdk-cache"/("a"*24)
            folder.mkdir(mode=0o700, parents=True)
            (folder/".jidu6111-owned").touch()
            source = folder/"openwrt"
            recipe = source/"package/adguardhome"
            recipe.mkdir(parents=True)
            (recipe/"Makefile").write_text("PKG_NAME:=adguardhome")
            (recipe/"engine-profile").write_text("optimized")
            (source/"tmp").mkdir()
            (source/"tmp/.packageinfo").write_text(
                "Source-Makefile: package/adguardhome/Makefile\nPackage: adguardhome\n")
            old = {"sdk":{"build_id":"fixture"},"recipes":{
                "adguardhome":pb.recipe_tree_digest(recipe),"demo":"same"}}
            new = {"sdk":old["sdk"],"recipes":{
                "adguardhome":pb.adguard_common_digest(recipe),"demo":"same"}}
            previous, wanted = json.dumps(old), json.dumps(new)
            (folder/"ready.json").write_text(previous)
            args = SimpleNamespace(package="adguardhome", recipe=str(recipe))
            target = "package-sdk-cache/"+("b"*24)
            self.assertEqual(pb.select_native_cache(root,wanted,target,args),
                             (str(folder.relative_to(root)),previous))
            new["recipes"]["demo"] = "different"
            self.assertEqual(pb.select_native_cache(root,json.dumps(new),target,args),(target,None))
            (recipe/"Makefile").write_text("unexpected")
            self.assertEqual(pb.select_native_cache(root,wanted,target,args),(target,None))

    def test_vantage_asset_updates_are_narrowly_compatible(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            name = "luci-theme-vantage"
            for rel, release in (("old",1),("new",2)):
                r = root/rel
                (r/"htdocs").mkdir(parents=True)
                (r/"htdocs/theme.css").write_text(str(release))
                (r/"Makefile").write_text(
                    f"PKG_NAME:={name}\nPKG_VERSION:=1.3.1\nPKG_RELEASE:={release}\nLUCI_DEPENDS:=+luci-base\n")
            old, new = root/"old", root/"new"
            self.assertTrue(pb.vantage_asset_update(name,old,new))
            self.assertFalse(pb.vantage_asset_update("other",old,new))
            (new/"src").mkdir()
            self.assertFalse(pb.vantage_asset_update(name,old,new))
            (new/"src").rmdir()
            makefile = new/"Makefile"
            makefile.write_text(makefile.read_text().replace("+luci-base","+libc"))
            self.assertFalse(pb.vantage_asset_update(name,old,new))

    def test_sdk_luci_metadata_does_not_invalidate_vantage_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            name="luci-theme-vantage"
            folder=root/"package-sdk-cache"/("a"*24)
            folder.mkdir(mode=0o700,parents=True)
            (folder/".jidu6111-owned").touch()
            source=folder/"openwrt"
            existing=source/"package"/name
            incoming=root/"incoming"
            for recipe,version in ((existing,"1.3.1"),(incoming,"1.3.2")):
                (recipe/"htdocs").mkdir(parents=True)
                (recipe/"htdocs/theme.css").write_text(version)
                (recipe/"Makefile").write_text(f"PKG_NAME:={name}\nPKG_VERSION:={version}\nPKG_RELEASE:=4\nLUCI_DEPENDS:=+luci-base\ninclude $(TOPDIR)/feeds/luci/luci.mk\n")
            (source/"tmp").mkdir()
            (source/"tmp/.packageinfo").write_text(f"Source-Makefile: package/{name}/Makefile\nPackage: {name}\n")
            raw=pb.recipe_tree_digest(existing)
            pb.set_luci_versions(existing/"Makefile")
            self.assertNotEqual(raw,pb.recipe_tree_digest(existing))
            self.assertTrue(pb.sdk_recipe_matches(existing,raw))
            self.assertTrue(pb.vantage_asset_update(name,existing,incoming,sdk=True))
            self.assertFalse(pb.vantage_asset_update(name,existing,incoming))
            before={"sdk":{"build_id":"fixture"},"recipes":{name:raw}}
            after={"sdk":before["sdk"],"recipes":{name:pb.recipe_tree_digest(incoming)}}
            previous=json.dumps(before)
            (folder/"ready.json").write_text(previous)
            args=SimpleNamespace(package=name,recipe=incoming,dependency_recipe=[])
            dest="package-sdk-cache/"+("b"*24)
            self.assertEqual(pb.select_native_cache(root,json.dumps(after),dest,args),
                             (str(folder.relative_to(root)),previous))
            (existing/"htdocs/theme.css").write_text("unrecognized edit")
            self.assertEqual(pb.select_native_cache(root,json.dumps(after),dest,args),(dest,None))
            (existing/"htdocs/theme.css").write_text("1.3.1")
            mf=existing/"Makefile"
            mf.write_text(mf.read_text().replace("LuCI local recipe","Unreviewed branch"))
            self.assertEqual(pb.select_native_cache(root,json.dumps(after),dest,args),(dest,None))

    def test_go_namespace_invariant_to_primary_order_and_asset_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            theme, demo = root/"theme", root/"demo"
            (theme/"htdocs").mkdir(parents=True)
            demo.mkdir()
            (theme/"Makefile").write_text("PKG_NAME:=luci-theme-vantage\nPKG_VERSION:=1.3.1\nPKG_RELEASE:=2\n")
            (theme/"htdocs/style.css").write_text("before")
            (demo/"Makefile").write_text("PKG_NAME:=demo\n")
            first = SimpleNamespace(package="luci-theme-vantage", recipe=str(theme),
                                   dependency_recipe=["demo="+str(demo)], bootstrap_provenance=None)
            second = SimpleNamespace(package="demo", recipe=str(demo),
                                    dependency_recipe=["luci-theme-vantage="+str(theme)], bootstrap_provenance=None)
            base = {"build_id":"fixture"}
            previous = pb.go_cache_namespace(first, base)
            self.assertEqual(previous, pb.go_cache_namespace(second, base))
            (theme/"htdocs/style.css").write_text("after")
            self.assertEqual(previous, pb.go_cache_namespace(second, base))
            (demo/"Makefile").write_text("PKG_NAME:=demo\nPKG_RELEASE:=2\n")
            self.assertNotEqual(previous, pb.go_cache_namespace(second, base))

    def test_publication_refuses_destination_collision(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/"verified"
            source.mkdir()
            (source/"receipt").write_text("verified")
            final = root/"output"
            other = root/"other"
            other.mkdir()
            with self.assertRaisesRegex(ValueError, "appeared"):
                pb.publish_collection([(source, final), (source, other)])
            self.assertFalse(final.exists())

    def test_atomic_collection_success_and_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root/"collection"
            args = SimpleNamespace(collection_output=target, output=target/"a",
                                   also_package=[("other", target/"b")],
                                   exact_base=True, next_profile=None)
            def fake_build(build):
                self.assertFalse(target.exists())
                build.output.mkdir()
                for _, path in build.also_package:
                    Path(path).mkdir()
            with patch.object(pb, "build_root", return_value=root/"native"), \
                    patch.object(pb, "compile_package", side_effect=fake_build):
                pb.compile_collection(args)
            self.assertEqual({p.name for p in target.iterdir()}, {"a","b"})
            failed = root/"failed"
            args.collection_output, args.output = failed, failed/"a"
            args.also_package = [("other",failed/"b")]
            def fail(build):
                build.output.mkdir()
                raise ValueError("solver failure")
            with patch.object(pb, "build_root", return_value=root/"native"), \
                    patch.object(pb, "compile_package", side_effect=fail):
                with self.assertRaisesRegex(ValueError,"solver failure"):
                    pb.compile_collection(args)
            self.assertFalse(failed.exists())
            self.assertFalse(list(root.glob(".jidu-collection-*")))

    def test_ccache_separation_and_native_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build, downloads, cache = root/"build", root/"downloads", root/"ccache"
            with patch.dict(os.environ, {"JIDU6111_CCACHE_DIR": str(cache), "CCACHE_MAXSIZE": "4Gi"}):
                path, flags = pb.supplemental_ccache(build, downloads)
                self.assertEqual(path, cache)
                self.assertIn("CONFIG_CCACHE=y", flags)
                self.assertIn("CCACHE_BASEDIR=", flags)
                self.assertEqual(cache.stat().st_mode & 0o777, 0o700)
                cache.chmod(0o777)
                with self.assertRaisesRegex(ValueError, "not writable"):
                    pb.supplemental_ccache(build, downloads)
            with patch.dict(os.environ, {"JIDU6111_CCACHE_DIR": str(downloads/"ccache")}):
                with self.assertRaisesRegex(ValueError, "separate"):
                    pb.supplemental_ccache(build, downloads)

    def test_batch_uses_one_native_graph_and_independent_output_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            native, staging, cache = root/"native", root/"scratch", root/"downloads"
            source = native/"openwrt"
            (source/"bin").mkdir(parents=True)
            (native/"recipes").mkdir()
            staging.mkdir()
            cache.mkdir(mode=0o700)
            (source/"dl").symlink_to(cache)
            args = SimpleNamespace(package="first", output=root/"first", recipe=None,
                                   dependency_recipe=[], recipe_provenance={},
                                   builder_sha256="fixture", bootstrap_provenance=None,
                                   exact_base=True, canonical_public=b"public", jobs="8",
                                   retry_jobs="4", verbosity="w", also_package=[("second", root/"second")])
            compile_calls, defconfigs = [], []
            def run(argv, **kwargs):
                if argv[0] == "python3" and any(str(x).endswith("build-space.py") for x in argv):
                    compile_calls.append(argv)
                    (source/"bin/first-1.0-r1.apk").touch()
                    (source/"bin/second-1.0-r1.apk").touch()
                elif argv[-1] == "defconfig":
                    defconfigs.append((source/".config").read_text())
                return subprocess.CompletedProcess(argv, 0)
            with ExitStack() as stack:
                for name, value in (
                    ("build_root", root), ("package_download_cache", cache),
                    ("verify_builder_digest", None), ("reset_signed_outputs", None),
                    ("oom_kill_count", 0),
                ):
                    stack.enter_context(patch.object(pb, name, return_value=value))
                stack.enter_context(patch.object(pb, "package_recipe", side_effect=lambda _, name: "package/"+name))
                stack.enter_context(patch.object(pb.subprocess, "run", side_effect=run))
                prepare = stack.enter_context(patch.object(pb, "prepare_feed_candidates", return_value="candidate"))
                combined = stack.enter_context(patch.object(pb, "verify_collection"))
                expose = stack.enter_context(patch.object(pb, "publish_collection"))
                publish = stack.enter_context(patch.object(pb, "build_feed", return_value="1.0-r1"))
                pb.build_supplement(args, root, staging, "local", {"build_id":"fixture"}, root/"feed",
                                    root/"key", b"public", installed={}, native=native,
                                    shared=True, canonical=root/"canonical")
                # Fail the real combined gate in the same mocked native
                # graph, not merely a publication destination collision.
                prepare.reset_mock();combined.reset_mock();expose.reset_mock();publish.reset_mock()
                compile_calls.clear();defconfigs.clear()
                staging=root/"failed-staging";staging.mkdir()
                combined.side_effect=ValueError("combined solver failure")
                with self.assertRaisesRegex(ValueError,"combined solver failure"):
                    pb.build_supplement(args, root, staging, "local", {"build_id":"fixture"}, root/"feed",
                                        root/"key", b"public", installed={}, native=native,
                                        shared=True, canonical=root/"canonical")
                expose.assert_not_called()
                combined.side_effect=None
                staging=root/"retry-staging";staging.mkdir()
                # A fresh invocation must still complete publication.
                prepare.reset_mock();combined.reset_mock();publish.reset_mock()
                compile_calls.clear();defconfigs.clear()
                pb.build_supplement(args, root, staging, "local", {"build_id":"fixture"}, root/"feed",
                                    root/"key", b"public", installed={}, native=native,
                                    shared=True, canonical=root/"canonical")
            self.assertEqual(prepare.call_count, 1)
            self.assertEqual(combined.call_count, 1)
            self.assertEqual(expose.call_count, 1)
            self.assertEqual(len(compile_calls), 1)
            self.assertEqual(compile_calls[0][-1], "package/compile")
            self.assertIn("package/builddirs-compile=first second", compile_calls[0])
            self.assertEqual(len(defconfigs), 1)
            self.assertIn("CONFIG_PACKAGE_first=m", defconfigs[0])
            self.assertIn("CONFIG_PACKAGE_second=m", defconfigs[0])
            self.assertEqual([call.args[0].package for call in publish.call_args_list], ["first","second"])
            self.assertEqual((native/"selected-package").read_text(), "first\nsecond")


if __name__ == "__main__":
    unittest.main()
