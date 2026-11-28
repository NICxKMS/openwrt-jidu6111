import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from promotion import EVIDENCE, FUNCTIONS, development_manifest, prepare, verify_hardware, verify_promotion
from release_workflow import MANAGED, MANIFEST, verify_local


class HardwareEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / 'development'
        self.directory.mkdir()
        self.evidence = self.directory.parent / 'test.json'
        self.commit = 'a' * 40
        self.tag = 'v1.2.0-dev.1'
        self.assets = {}
        for name in ('dual-band.bin', 'wcss-off.bin', 'feed.tar.gz'):
            payload = name.encode()
            (self.directory / name).write_bytes(payload)
            self.assets[name] = {'sha256': hashlib.sha256(payload).hexdigest(), 'size': len(payload)}
        self.dev = {
            'schema': 1, 'source_commit': self.commit, 'assets': self.assets,
            'build': {'board': 'jiorouter,ax6000-jidu6111', 'architecture': 'aarch64_cortex-a53',
                      'kernel': f'6.18.65~{"a"*32}-r1', 'build_id': 'c' * 32, 'key_sha256': 'd' * 64,
                      'images': [{'radio': radio, 'file': f'{radio}.bin', 'hardware_verification': 'not-tested'}
                                 for radio in ('dual-band', 'wcss-off')]},
        }
        (self.directory / MANIFEST).write_text(json.dumps(self.dev))
        self.report = {'source_commit': self.commit, 'production': {
            'radio': 'dual-band', 'installed_radio': 'dual-band', 'image_sha256': self.assets['dual-band.bin']['sha256'],
            'build_id': self.dev['build']['build_id'], 'installed_kernel': self.dev['build']['kernel'],
            'confirmed_installed': True, 'level': 'functionally-tested',
            'started_at': '2020-01-01T00:00:00Z', 'ended_at': '2020-01-01T00:30:00Z',
            'checks': dict.fromkeys(FUNCTIONS, 'pass'), 'configuration': 'wired management',
            'workload': 'fixtures', 'observations': 'fixtures',
        }}
        self.evidence.write_text(json.dumps(self.report))

    def test_exact_promotion_is_atomic_retryable_and_describes_only_tested_radio(self):
        output = prepare(self.directory, self.dev, 'v1.2.0', self.tag, self.evidence)
        self.assertEqual(prepare(self.directory, self.dev, 'v1.2.0', self.tag, self.evidence), output)
        self.assertEqual(verify_local(self.directory, self.commit), self.dev)
        stable = verify_local(output, self.commit)
        verify_promotion(output, stable, self.dev)
        self.assertEqual([image['hardware_verification'] for image in stable['build']['images']],
                         ['functionally-tested', 'not-tested'])
        self.assertIn(EVIDENCE, stable['assets'])
        tampered = copy.deepcopy(stable)
        tampered['assets']['feed.tar.gz']['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'must match Development exactly'):
            verify_promotion(output, tampered, self.dev)

    def test_rejects_wrong_installed_build_or_unconfirmed_installation(self):
        for key, wrong in (('build_id', '0' * 32), ('confirmed_installed', False), ('installed_kernel', '6.18.65'), ('installed_radio', 'wcss-off')):
            report = copy.deepcopy(self.report)
            report['production'][key] = wrong
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, 'Incomplete production hardware evidence'):
                verify_hardware(report, self.dev)

    def test_published_manifest_digest_is_required(self):
        github = Mock()
        blob = (self.directory / MANIFEST).read_bytes()
        release = {'tag_name': self.tag, 'immutable': True, 'prerelease': True, 'draft': False, 'body': MANAGED,
                   'id': 1, 'target_commitish': self.commit, 'assets': [
                       {'name': MANIFEST, 'id': 2, 'state': 'uploaded', 'size': len(blob), 'digest': 'sha256:' + '2' * 64}]}
        github.releases.return_value = [release]
        github.tag_commit.return_value = self.commit
        github.download.side_effect = lambda entry, directory, name: (directory / name).write_bytes(blob)
        with self.assertRaisesRegex(ValueError, 'manifest does not match its published checksum'):
            development_manifest(github, self.directory, self.tag, self.commit)
