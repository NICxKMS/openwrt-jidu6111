"""Native update interruption recovery must not delete unexpected edits."""
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
spec=importlib.util.spec_from_file_location("native_update",SCRIPTS/"update-package.py")
updater=importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)


class NativeUpdateTests(unittest.TestCase):
    def fixture(self, root):
        workspace=root/"current"
        tree=workspace/"source/openwrt"
        recipe=tree/"feeds/jidu/luci-theme-vantage"
        recipe.mkdir(parents=True)
        (tree/"bin").mkdir()
        (tree/"bin/canonical.apk").write_text("signed fixture")
        (workspace/"completed-build").write_text("fixture\n")
        (workspace/"native-input").mkdir()
        (workspace/"native-input/go-root").write_text("/verified/go\n")
        (recipe/"Makefile").write_text("PKG_NAME:=luci-theme-vantage\nPKG_VERSION:=1.3.1\nPKG_RELEASE:=4\n")
        transaction=workspace/"native-update"
        transaction.mkdir()
        backup=transaction/"original"
        shutil.copytree(recipe,backup)
        before=updater.pb.recipe_tree_digest(backup)
        (recipe/"Makefile").write_text((recipe/"Makefile").read_text().replace(":=4",":=5"))
        record={"package":"luci-theme-vantage","build_id":"fixture","before":before,
                "incoming":updater.pb.recipe_tree_digest(recipe),"apks":updater.apk_hashes(tree)}
        (transaction/"transaction.json").write_text(json.dumps(record))
        return workspace,transaction,recipe,record

    def test_interrupted_retired_cleanup_does_not_leave_active_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            transaction=root/"native-update"
            transaction.mkdir();(transaction/"transaction.json").write_text("{}")
            with patch.object(updater.shutil,"rmtree",side_effect=OSError("interrupted")):
                with self.assertRaisesRegex(OSError,"interrupted"):
                    updater.retire_transaction(transaction)
            self.assertFalse(transaction.exists())
            retired=list(root.glob("native-update.retired-*"))
            self.assertEqual(len(retired),1)
            self.assertTrue((retired[0]/"transaction.json").is_file())
            transaction.mkdir()
            updater.retire_transaction(transaction)
            self.assertFalse(transaction.exists())

    def test_restore_replaces_only_matching_temporary_recipe(self):
        with tempfile.TemporaryDirectory() as directory:
            w,t,recipe,record=self.fixture(Path(directory))
            with patch.object(updater,"run_native"),patch.object(updater,"verify_primary") as verify:
                updater.restore(w,t)
                verify.assert_called_once_with(w)
                self.assertEqual(updater.pb.recipe_tree_digest(recipe),record["before"])
                self.assertFalse((t/"original").exists())
                updater.restore(w,t) # interrupted after restore is idempotent

    def test_restore_missing_replacement_after_interrupted_rename(self):
        with tempfile.TemporaryDirectory() as directory:
            w,t,recipe,record=self.fixture(Path(directory))
            shutil.rmtree(recipe)
            with patch.object(updater,"run_native"),patch.object(updater,"verify_primary"):
                updater.restore(w,t)
            self.assertEqual(updater.pb.recipe_tree_digest(recipe),record["before"])

    def test_restore_refuses_unknown_edits_and_changed_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            w,t,recipe,record=self.fixture(Path(directory))
            (recipe/"new-file").write_text("user edit")
            with self.assertRaisesRegex(ValueError,"Unexpected recipe edits"):
                updater.restore(w,t)
            self.assertTrue((t/"original").is_dir())
            self.assertTrue((recipe/"new-file").is_file())
            (recipe/"new-file").unlink()
            (t/"original/Makefile").write_text("changed backup")
            with self.assertRaisesRegex(ValueError,"backup changed"):
                updater.restore(w,t)
            self.assertTrue(recipe.is_dir())

    def test_group_recovery_checks_all_recipes_before_restoring_any(self):
        with tempfile.TemporaryDirectory() as directory:
            w,t,theme,old=self.fixture(Path(directory))
            group=t/"backup-group"
            group.mkdir()
            (t/"original").rename(group/theme.name)
            group.rename(t/"original")
            app=theme.parent/"luci-app-vantage"
            shutil.copytree(theme,app)
            (app/"Makefile").write_text("fixture new app")
            backup=t/"original"/app.name
            shutil.copytree(app,backup)
            (backup/"Makefile").write_text("fixture original app")
            record={"build_id":old["build_id"],"apks":old["apks"],
                    "recipes":{theme.name:{"before":old["before"],"incoming":old["incoming"]},
                               app.name:{"before":updater.pb.recipe_tree_digest(backup),
                                         "incoming":updater.pb.recipe_tree_digest(app)}}}
            (t/"transaction.json").write_text(json.dumps(record))
            (theme/"unexpected").write_text("preserve")
            with self.assertRaisesRegex(ValueError,"Unexpected recipe edits"):
                updater.restore(w,t)
            self.assertTrue(backup.is_dir())
            self.assertTrue((t/"original"/theme.name).is_dir())
            (theme/"unexpected").unlink()
            with patch.object(updater,"run_native"),patch.object(updater,"verify_primary"):
                updater.restore(w,t)
            for name,entry in record["recipes"].items():
                self.assertEqual(updater.pb.recipe_tree_digest(theme.parent/name),entry["before"])

    def test_restore_retry_after_temporary_recipe_detached(self):
        with tempfile.TemporaryDirectory() as directory:
            w,t,recipe,record=self.fixture(Path(directory))
            discarded=t/"discarded"
            discarded.mkdir()
            recipe.rename(discarded/recipe.name)
            with patch.object(updater,"run_native"),patch.object(updater,"verify_primary"):
                updater.restore(w,t)
                self.assertEqual(updater.pb.recipe_tree_digest(recipe),record["before"])
                self.assertTrue((discarded/recipe.name).is_dir())
                updater.restore(w,t)

    def test_legacy_current_base_uses_sdk_without_package_lookup(self):
        from contextlib import nullcontext
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            w=root/"current";w.mkdir()
            (w/"completed-build").write_text("fixture\n")
            (root/"buildinfo.json").write_text("{}")
            args=SimpleNamespace(package="luci-theme-vantage")
            expected={"build_id":"fixture","source_commit":"fixture-source"}
            doc={"build":{"buildinfo":"buildinfo.json"}}
            with patch.object(updater,"locked",return_value=nullcontext((w,root/"downloads",()))), \
                 patch.object(updater,"verify_primary"), \
                 patch.object(updater.pb,"command",return_value="fixture-source"), \
                 patch.object(updater.pb,"package_recipe") as lookup:
                self.assertFalse(updater.native_update(args,root,expected,doc,root,root/"recipe"))
                lookup.assert_not_called()

    def test_changed_canonical_apk_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            w,t,recipe,record=self.fixture(Path(directory))
            (w/"source/openwrt/bin/canonical.apk").write_text("changed")
            with patch.object(updater,"run_native"),patch.object(updater,"verify_primary"):
                with self.assertRaisesRegex(ValueError,"Canonical APK output changed"):
                    updater.restore(w,t)
            self.assertTrue(t.is_dir())

    def test_unqualified_recipe_and_historical_base_use_sdk(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for name in ("adguardhome","luci-app-nicx-telemetry","luci-theme-vantage"):
                args=SimpleNamespace(package=name)
                self.assertFalse(updater.native_update(args,root,{"build_id":"historical"},{},root,root))
                self.assertFalse(updater.native_update(args,root,{"build_id":"historical"},{},root,None))


if __name__=="__main__":
    unittest.main()
