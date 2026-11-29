import json
from hashlib import sha256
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
                result = deepcopy(LEGACY)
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
