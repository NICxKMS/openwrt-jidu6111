import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package_build import LEGACY, check_sdk, compatible_entries, identity, verify_kernel
from release_workflow import digest


class PackageBuildTests(unittest.TestCase):
    def setUp(self):
        self.stable = identity(LEGACY)
        self.dev = {**self.stable, "build_id": "a" * 32}
        self.package = {"name": "new-package", "version": "1.0-r1", "arch": "aarch64_cortex-a53"}

    def test_rejects_an_incompatible_kernel_abi_even_for_userspace(self):
        mismatched = {**self.package, "depends": ["kernel=6.18.60~bad-r1"]}
        with self.assertRaisesRegex(ValueError, "kernel dependency does not match"):
            list(compatible_entries([mismatched], [], self.dev))

    def test_rejects_legacy_kernel_dependencies_but_accepts_userspace(self):
        module = {**self.package, "name": "kmod-test", "depends": [f'kernel={self.stable["kernel"]}']}
        self.assertEqual(list(compatible_entries([module], [], self.dev)), [module])
        with self.assertRaisesRegex(ValueError, "archived Stable kernel configuration"):
            list(compatible_entries([module], [], self.stable))
        self.assertEqual(list(compatible_entries([self.package], [], self.stable)), [self.package])

    def test_never_republishes_existing_identity(self):
        new = {**self.package, "version": "1.0-r2"}
        self.assertEqual(list(compatible_entries([self.package, new], [self.package], self.dev)), [new])
        with self.assertRaisesRegex(ValueError, "architecture"):
            list(compatible_entries([{**new, "arch": "x86_64"}], [], self.dev))

    def test_architecture_change_cannot_overwrite_an_existing_version(self):
        prior = {**self.package, "arch": "noarch"}
        self.assertEqual(list(compatible_entries([self.package], [prior], self.dev)), [])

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
            kernel = root / "build_dir/target-test/linux-qualcommbe_ipq95xx/linux-6.18.61"
            kernel.mkdir(parents=True)
            (kernel / ".vermagic").write_text("eba97b3f0429a487f7b0fdcbc66d5e11")
            with self.assertRaisesRegex(ValueError, "Prepared kernel ABI"):
                verify_kernel(root, self.stable["kernel"])
