import hashlib
from io import BytesIO
import json
import pathlib
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import release_workflow as release


COMMIT = "a" * 40


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.github = Mock()
        self.tag = "v1.1.0-dev.2"
        self.draft = {
            "tag_name": self.tag, "id": 2, "target_commitish": COMMIT,
            "draft": True, "prerelease": True,
            "assets": [{"name": release.MANIFEST, "state": "uploaded", "size": 123,
                        "digest": "sha256:" + "b" * 64, "id": 47}],
            "body": f"{release.MANAGED}\n{release.PENDING}",
        }
        self.old = {**self.draft, "id": 1, "tag_name": "v1.1.0-dev.1", "draft": False,
                    "body": release.MANAGED, "immutable": True}
        self.receipt = release.asset_receipt(self.draft)
        self.github.releases.return_value = [self.draft, self.old]
        self.github.tag_commit.return_value = COMMIT
        self.github.patch.side_effect = lambda entry, **changes: {
            **entry, **changes, "immutable": True,
        }

    def test_asset_replaced_after_verification_blocks_publication(self):
        self.draft["assets"][0]["id"] = 51
        with self.assertRaisesRegex(ValueError, "changed after"):
            release.publish(self.github, "development", self.tag, COMMIT, self.receipt)
        self.github.patch.assert_not_called()

    def test_keeps_previous_and_delays_eligibility_until_public_download(self):
        self.github.verify_public.side_effect = ValueError("download failed")
        with self.assertRaisesRegex(ValueError, "download failed"):
            release.publish(self.github, "development", self.tag, COMMIT, self.receipt)
        self.github.patch.assert_called_once_with(self.draft, draft=False, make_latest="false", body=self.draft["body"])
        self.github.delete.assert_not_called()

    def test_success_makes_new_development_eligible_and_preserves_previous(self):
        release.publish(self.github, "development", self.tag, COMMIT, self.receipt)
        self.assertEqual(self.github.patch.call_args.kwargs, {"body": release.MANAGED, "make_latest": "false"})
        self.github.delete.assert_not_called()

    def test_editing_draft_notes_cannot_skip_public_download_verification(self):
        self.draft["body"] = f"{release.MANAGED}\n\nUpdated notes"
        self.github.verify_public.side_effect = ValueError("download failed")
        with self.assertRaisesRegex(ValueError, "download failed"):
            release.publish(self.github, "development", self.tag, COMMIT, self.receipt)
        self.github.verify_public.assert_called_once()
        self.github.patch.assert_called_once_with(self.draft, draft=False, make_latest="false",
                                                 body=f"{release.PENDING}\n{self.draft['body']}")

    def test_stable_cannot_replace_a_newer_legacy_latest(self):
        stable = {**self.draft, "tag_name": "v1.2.0", "prerelease": False}
        self.github.releases.return_value = [stable, {"draft": False, "prerelease": False}]
        self.github.api.return_value = {"id": 71, "tag_name": "v1.10.0"}
        with self.assertRaisesRegex(ValueError, "superseded by v1.10.0"):
            release.publish(self.github, "stable", "v1.2.0", COMMIT, self.receipt)
        self.github.patch.assert_not_called()

    def test_retirement_preserves_failed_backup_and_is_safe_to_retry(self):
        new = {**self.draft, "draft": False, "immutable": True, "body": release.MANAGED}
        self.github.releases.return_value = [new, self.old]
        with tempfile.TemporaryDirectory() as temporary:
            backup = pathlib.Path(temporary)
            def check_backup(entry, directory, manifest):
                self.assertEqual(entry["id"], self.old["id"])
                self.assertEqual(directory, backup)
                return release.asset_receipt(entry)

            with patch.object(release, "verify_local", side_effect=ValueError("corrupt")):
                with self.assertRaisesRegex(ValueError, "corrupt"):
                    release.retire(self.github, "development", self.old["tag_name"], self.tag,
                                   directory=backup, apply=True)
            self.github.api.assert_not_called()
            with patch.object(release, "verify_local"), patch.object(release, "match_download", side_effect=check_backup):
                release.retire(self.github, "development", self.old["tag_name"], self.tag, directory=backup)
                self.github.api.assert_not_called()
                release.retire(self.github, "development", self.old["tag_name"], self.tag, directory=backup, apply=True)
                self.github.api.assert_called_once_with("releases/1", method="DELETE")
                self.github.releases.return_value = [new]
                release.retire(self.github, "development", self.old["tag_name"], self.tag, directory=backup, apply=True)
                self.github.api.assert_called_once()

    def test_automatic_retirement_requires_the_exact_archived_receipt(self):
        new = {**self.draft, "draft": False, "immutable": True, "body": release.MANAGED}
        self.github.releases.return_value = [new, self.old]
        with self.assertRaisesRegex(ValueError, "differs from its verified"):
            release.delete_archived(self.github, "development", self.old["tag_name"], self.tag, "0" * 64)
        self.github.api.assert_not_called()
        release.delete_archived(self.github, "development", self.old["tag_name"], self.tag,
                                release.asset_receipt(self.old))
        self.github.api.assert_called_once_with("releases/1", method="DELETE")

    def test_automatic_retirement_preserves_predecessor_if_successor_download_fails(self):
        new = {**self.draft, "draft": False, "immutable": True, "body": release.MANAGED}
        self.github.releases.return_value = [new, self.old]
        self.github.verify_public.side_effect = ValueError("download failed")
        with self.assertRaisesRegex(ValueError, "download failed"):
            release.delete_archived(self.github, "development", self.old["tag_name"], self.tag,
                                    release.asset_receipt(self.old))
        self.github.api.assert_not_called()

    def test_retirement_refuses_a_pending_replacement(self):
        with tempfile.TemporaryDirectory() as temporary, self.assertRaisesRegex(ValueError, "active verified"):
            release.retire(self.github, "development", self.old["tag_name"], self.tag,
                           directory=pathlib.Path(temporary), apply=True)
        self.github.api.assert_not_called()

    def test_interrupted_upload_only_removes_the_incomplete_starter(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = pathlib.Path(temporary)
            manifest = directory / release.MANIFEST
            manifest.write_bytes(b"manifest")
            good = directory / "good.bin"
            good.write_bytes(b"preserve")
            self.draft["assets"] = [
                {"name": release.MANIFEST, "state": "starter", "size": 0, "id": 31},
                {"name": good.name, "state": "uploaded", "size": good.stat().st_size, "id": 32,
                 "digest": f"sha256:{release.digest(good)}"},
            ]
            self.github.api.return_value = {"enabled": True}
            with patch.object(release, "verify_local", return_value={"assets": {good.name: {}}}):
                release.stage(self.github, "development", self.tag, COMMIT, directory, "candidate")
            self.github.api.assert_called_with("releases/assets/31", method="DELETE")
            self.github.upload.assert_called_once_with(self.tag, manifest)


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = pathlib.Path(self.temporary.name)
        (self.directory / "image.bin").write_bytes(b"image")
        self.index = self.directory / "packages.adb"
        self.index.write_bytes(b"index")
        self.apk = self.directory / "kernel-6.18.60~1234abcd-r1.apk"
        self.apk.write_bytes(b"kernel")
        with tarfile.open(self.directory / "feed.tar.gz", "w:gz") as archive:
            archive.add(self.index, arcname=self.index.name)
            archive.add(self.apk, arcname=self.apk.name)
        self.index.unlink()
        self.apk.unlink()
        self.manifest = {
            "schema": 1, "source_commit": COMMIT,
            "build": {
                "board": "jiorouter,ax6000-jidu6111",
                "architecture": "aarch64_cortex-a53", "kernel": "6.18.60~aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-r1",
                "key_sha256": "f" * 64, "feed": "feed.tar.gz",
                "images": [{"radio": "dual-band", "file": "image.bin"}],
            },
            "assets": {
                path.name: {"size": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                for path in self.directory.iterdir()
            },
        }

    def test_requires_an_exact_set_of_checksummed_files(self):
        path = self.directory / "release-manifest.json"
        path.write_text(json.dumps(self.manifest))
        self.assertEqual(release.verify_local(self.directory, COMMIT), self.manifest)
        (self.directory / "image.bin").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "checksum"):
            release.verify_local(self.directory, COMMIT)

    def test_rejects_an_undeclared_staging_file(self):
        (self.directory / "release-manifest.json").write_text(json.dumps(self.manifest))
        (self.directory / "extra.txt").write_text("not an asset")
        with self.assertRaisesRegex(ValueError, "only manifest assets"):
            release.verify_local(self.directory, COMMIT)

    def test_rejects_oversized_manifest_before_json_parsing(self):
        path = self.directory / release.MANIFEST
        path.write_bytes(b"x" * (release.MANIFEST_LIMIT + 1))
        with self.assertRaisesRegex(ValueError, "exceeds the size limit"):
            release.verify_local(self.directory)

    def test_invalid_schema_and_kernel_are_rejected_before_staging(self):
        path = self.directory / "release-manifest.json"
        for field, value in (("schema", True), ("kernel", None)):
            with self.subTest(field=field):
                invalid = json.loads(json.dumps(self.manifest))
                destination = invalid if field == "schema" else invalid["build"]
                destination[field] = value
                path.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    release.verify_local(self.directory, COMMIT)


class GitHubTests(unittest.TestCase):
    def test_resolves_lightweight_and_annotated_release_tags(self):
        github = release.GitHub(release.REPO)
        tag = "v1.0.0"
        commit = {"object": {"type": "commit", "sha": COMMIT}}
        with patch.object(github, "api", return_value=commit) as api:
            self.assertEqual(github.tag_commit(tag), COMMIT)
            api.assert_called_once_with(f"git/ref/tags/{tag}")
        with patch.object(github, "api", side_effect=[{"object": {"type": "tag", "sha": "b" * 40}}, commit]) as api:
            self.assertEqual(github.tag_commit(tag), COMMIT)
            self.assertEqual(api.call_args.args, (f"git/tags/{'b'*40}",))

    def test_reads_concatenated_paginated_json_from_older_gh(self):
        self.assertEqual(release.json_pages('  [{"id":1}] [{"id":2}]\n'), [[{"id": 1}], [{"id": 2}]])

    def test_allows_time_for_a_published_asset_to_become_available(self):
        contents = b"firmware"
        assets = {"firmware.bin": {"size": len(contents), "sha256": hashlib.sha256(contents).hexdigest()}}
        responses = [OSError("download unavailable"), OSError("download unavailable"), BytesIO(contents)]
        with patch.object(release.urllib.request, "urlopen", side_effect=responses), \
                patch.object(release.time, "sleep") as sleep:
            release.GitHub(release.REPO).verify_public({"tag_name": "v1.0.0"}, assets)
        self.assertEqual([call.args for call in sleep.call_args_list], [(1,), (2,)])
