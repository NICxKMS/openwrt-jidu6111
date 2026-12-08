"""Only the reviewed host dispatcher may migrate existing firmware identities."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
spec=importlib.util.spec_from_file_location("entrypoint",SCRIPTS/"reconcile-update-entrypoint.py")
migration=importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


class EntrypointTransitionTests(unittest.TestCase):
    def test_exact_dispatcher_transformation(self):
        old=b"JOBS ?= 8\n"+migration.OLD_HELP+b"\n"+migration.OLD_RULE+b"\nother-rule:\n"
        new=migration.expected_makefile(old)
        self.assertEqual(new,b"JOBS ?= 8\n"+migration.NEW_HELP+b"\n"+migration.NEW_RULE+b"\nother-rule:\n")
        with self.assertRaisesRegex(ValueError,"Unrecognized"):
            migration.expected_makefile(old.replace(b"--ccache",b"--unknown"))
        with self.assertRaisesRegex(ValueError,"Unrecognized"):
            migration.expected_makefile(old+old)

    def test_rejects_other_makefile_changes(self):
        old=migration.OLD_HELP+b"\n"+migration.OLD_RULE+b"\nJOBS ?= 8\n"
        new=migration.expected_makefile(old).replace(b"JOBS ?= 8",b"JOBS ?= 4")
        with patch.object(migration,"git",side_effect=[new,old]):
            with self.assertRaisesRegex(ValueError,"beyond the reviewed"):
                migration.verify_transition("old","new")

    def test_rejects_changed_native_input(self):
        old=migration.OLD_HELP+b"\n"+migration.OLD_RULE
        new=migration.expected_makefile(old)
        with patch.object(migration,"git",side_effect=[new,old,b"old-tree",b"new-tree"]):
            with self.assertRaisesRegex(ValueError,"compilation inputs changed"):
                migration.verify_transition("old","new")

    def test_make_update_dispatches_to_native_first(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/"Makefile").write_bytes((SCRIPTS.parent/"Makefile").read_bytes())
            result=subprocess.check_output(["make","-n","update-package","PACKAGE=luci-theme-vantage",
                                            "RECIPE=/tmp/recipe","SIGNING_KEY=/tmp/key",
                                            "OUTPUT=/tmp/output","JOBS=4","V=s","COMMIT="+"1"*40],
                                           cwd=root,text=True)
            self.assertIn("scripts/update-package.py",result)
            self.assertIn('--jobs "4" --verbosity "s"',result)
            self.assertNotIn("scripts/package_build.py build",result)


if __name__=="__main__":
    unittest.main()
