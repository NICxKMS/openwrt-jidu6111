"""Regression checks for package feed selection and unpacking."""

import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from release_workflow import PENDING
from release_feed import (
    ROUTER_REPORT, ROUTER_SEPARATOR, RouterIdentity, SelectedFeed, download_feed, extract_feed,
    parse_router_report, release_manifest, select_feed,
)


BOARD = "jiorouter,ax6000-jidu6111"
KEY = "a" * 64
KERNEL = "6.18.60~eba97b3f0429a487f7b0fdcbc66d5e11-r1"
ARCH = "aarch64_cortex-a53"
TARGET = "qualcommbe/ipq95xx"
SOURCE = "b" * 40
BUILD = "d" * 32
MANIFEST = "release-manifest.json"
STABLE = "v1.0.0"
DEVELOPMENT = "v1.0.1-dev.4"


def release(tag, *, prerelease=False, managed=True):
    return {
        "tag_name": tag,
        "draft": False,
        "prerelease": prerelease, "immutable": True,
        "published_at": "2026-11-27T00:00:00Z",
        "body": "<!-- jidu6111-managed -->" if managed else "",
        "assets": [{"name": MANIFEST, "digest": "sha256:" + "f" * 64},
                   {"name": "feed.tar.gz", "digest": "sha256:" + "c" * 64, "size": 10}],
    }


def manifest(**build_changes):
    return {
        "schema": 1,
        "source_commit": SOURCE,
        "build": {
            "build_id": BUILD, "board": BOARD, "target": TARGET, "architecture": ARCH,
            "kernel": KERNEL, "key_sha256": KEY, "feed": "feed.tar.gz",
        } | build_changes,
        "assets": {"feed.tar.gz": {"sha256": "c" * 64, "size": 10}},
    }


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.router = RouterIdentity(BOARD, TARGET, ARCH, KERNEL, frozenset({KEY}), SOURCE, BUILD)

    @patch("release_feed.release_manifest")
    @patch("release_feed.read_json")
    def test_development_skips_pending_unmanaged_and_superseded_releases(self, read, verify):
        pending = release("v1.0.1-dev.5", prerelease=True)
        pending["body"] += "\n" + PENDING
        candidates = [
            pending, release("v1.0.1-dev.6", prerelease=True, managed=False),
            release("v1.0.1-dev.3", prerelease=True), release(DEVELOPMENT, prerelease=True),
        ]
        read.side_effect = [None, candidates]
        verify.return_value = manifest()
        self.assertEqual(select_feed(self.router, "development").tag, DEVELOPMENT)
        verify.assert_called_once_with(candidates[-1])

    @patch("release_feed.release_manifest")
    @patch("release_feed.active_releases")
    def test_same_build_uses_stable_after_promotion(self, active, verify):
        active.return_value = {"development": release(DEVELOPMENT, prerelease=True), "stable": release(STABLE)}
        verify.return_value = manifest()
        self.assertEqual(select_feed(self.router).tag, STABLE)
        verify.assert_called_once_with(active.return_value["stable"])

    @patch("release_feed.release_manifest")
    @patch("release_feed.active_releases")
    def test_uses_development_when_stable_shares_abi_but_is_a_different_build(self, active, verify):
        active.return_value = {"development": release(DEVELOPMENT, prerelease=True), "stable": release(STABLE)}
        verify.side_effect = [manifest(build_id="e" * 32), manifest()]
        self.assertEqual(select_feed(self.router).tag, DEVELOPMENT)

    @patch("release_feed.release_manifest")
    @patch("release_feed.active_releases")
    def test_requires_exact_source_and_all_compatibility_fields(self, active, verify):
        active.return_value = {"stable": release(STABLE)}
        for changed in (
            {"board": "other"}, {"architecture": "aarch64_generic"}, {"build_id": "e" * 32},
            {"key_sha256": "e" * 64}, {"kernel": "6.18.60~wrong-r1"}, {"target": "other/target"},
        ):
            with self.subTest(changed=changed):
                verify.return_value = manifest(**changed)
                with self.assertRaisesRegex(RuntimeError, "No exact"):
                    select_feed(self.router)
        verify.return_value = manifest() | {"source_commit": "a" * 40}
        with self.assertRaisesRegex(RuntimeError, "No exact"):
            select_feed(self.router)

    @patch("release_feed.read_json")
    def test_manifest_needs_a_github_digest(self, read):
        candidate = release(STABLE)
        del candidate["assets"][0]["digest"]
        with self.assertRaisesRegex(RuntimeError, "manifest digest"):
            release_manifest(candidate)
        read.assert_not_called()

    @patch("release_feed.release_manifest")
    @patch("release_feed.active_releases")
    def test_feed_needs_matching_github_digest(self, active, verify):
        candidate = release(STABLE)
        del candidate["assets"][1]["digest"]
        active.return_value = {"stable": candidate}
        verify.return_value = manifest()
        with self.assertRaisesRegex(RuntimeError, "inconsistent package feed"):
            select_feed(self.router)


class RouterReportTests(unittest.TestCase):
    def test_reports_exact_installed_apk_identity_and_live_radio(self):
        report = f"\n{ROUTER_SEPARATOR}\n".join((
            json.dumps({"board_name": BOARD, "release": {"target": TARGET}}),
            ARCH, f"kernel-{KERNEL}\n", f"{KEY}  /etc/apk/keys/public-key.pem",
            f"source_commit={SOURCE}\nbuild_id={BUILD}\n", "disabled",
        ))
        self.assertIn("info -e -v kernel", ROUTER_REPORT)
        self.assertEqual(parse_router_report(report),
                         RouterIdentity(BOARD, TARGET, ARCH, KERNEL, frozenset({KEY}), SOURCE, BUILD, "wcss-off"))


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.archive = self.root / "feed.tar.gz"

    def write_archive(self, entries):
        with tarfile.open(self.archive, "w:gz") as output:
            for name, body, kind in entries:
                entry = tarfile.TarInfo(name)
                entry.type = kind
                if kind == tarfile.SYMTYPE:
                    entry.linkname = "/etc/passwd"
                entry.size = len(body)
                output.addfile(entry, io.BytesIO(body))

    def test_unpack_only_signed_feed_files(self):
        self.write_archive([
            ("./packages.adb", b"index", tarfile.REGTYPE),
            ("htop-1.0-r1.apk", b"package", tarfile.REGTYPE),
        ])
        feed = self.root / "verified"
        extract_feed(self.archive, feed)
        self.assertEqual(sorted(item.name for item in feed.iterdir()), ["htop-1.0-r1.apk", "packages.adb"])

    def test_rejects_traversal_links_and_duplicate_names(self):
        for index, entries in enumerate((
            [("packages.adb", b"index", tarfile.REGTYPE), ("htop.apk", b"apk", tarfile.REGTYPE),
             ("../escape.apk", b"bad", tarfile.REGTYPE)],
            [("link.apk", b"", tarfile.SYMTYPE)],
            [("packages.adb", b"one", tarfile.REGTYPE), ("./packages.adb", b"two", tarfile.REGTYPE)],
        )):
            with self.subTest(entries=entries):
                self.write_archive(entries)
                with self.assertRaisesRegex(RuntimeError, "invalid entry"):
                    extract_feed(self.archive, self.root / f"attempt-{index}")
                self.assertFalse((self.root / "escape.apk").exists())

    @patch("release_feed.urlopen")
    def test_download_pins_release_and_removes_the_archive_after_verification(self, request):
        self.write_archive([
            ("packages.adb", b"index", tarfile.REGTYPE),
            ("htop-1.0-r1.apk", b"package", tarfile.REGTYPE),
        ])
        blob = self.archive.read_bytes()
        self.archive.unlink()
        request.return_value = io.BytesIO(blob)
        selection = SelectedFeed(
            "stable", STABLE, "feed.tar.gz", len(blob), hashlib.sha256(blob).hexdigest()
        )
        feed = download_feed(selection, self.root)
        self.assertIn("/releases/download/v1.0.0/feed.tar.gz", request.call_args.args[0].full_url)
        self.assertFalse(self.archive.exists())
        self.assertEqual((feed / "packages.adb").read_bytes(), b"index")

    @patch("release_feed.urlopen")
    def test_download_rejects_same_size_with_wrong_hash(self, request):
        request.return_value = io.BytesIO(b"wrong")
        selection = SelectedFeed("stable", STABLE, "feed.tar.gz", 5, hashlib.sha256(b"right").hexdigest())
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            download_feed(selection, self.root)
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
