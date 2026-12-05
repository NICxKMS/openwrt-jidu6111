"""Offline tests for the package's checksum-pinned dependency preparation."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

RECIPE = Path(__file__).resolve().parents[2] / 'sources/supplements/adguardhome'
SPEC = importlib.util.spec_from_file_location('prepare_agh_dependencies', RECIPE / 'prepare-dependencies.py')
HELPER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HELPER)


@unittest.skipUnless(shutil.which('go') and shutil.which('patch'), 'Go and GNU patch required')
class DependencyPreparationTests(unittest.TestCase):
    name = 'example.test/fixture'
    version = 'v1.0.0'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = self.root / 'app'
        self.app.mkdir()
        self.recipe = self.root / 'recipe'
        self.patchdir = self.recipe / 'dependency-patches'
        self.patchdir.mkdir(parents=True)
        proxy = self.root / 'proxy'
        self.proxy = proxy.as_uri()
        dist = proxy / self.name / '@v'
        dist.mkdir(parents=True)
        mod = f'module {self.name}\n\ngo 1.23.0\n'
        (dist / f'{self.version}.mod').write_text(mod)
        (dist / f'{self.version}.info').write_text(json.dumps({'Version': self.version, 'Time': '2026-01-01T00:00:00Z'}))
        self.archive = dist / f'{self.version}.zip'
        with zipfile.ZipFile(self.archive, 'w') as z:
            z.writestr(f'{self.name}@{self.version}/go.mod', mod)
            z.writestr(f'{self.name}@{self.version}/value.go', 'package fixture\n\nfunc Value() string { return "old" }\n')
        self.goenv = dict(os.environ, GOENV='off', GOWORK='off', GOTOOLCHAIN='local',
                          GOFLAGS='', GOPROXY=self.proxy, GOSUMDB='off', GONOPROXY='none',
                          GOMODCACHE=str(self.root / 'fixture-cache'))
        (self.app / 'go.mod').write_text(f'module example.test/app\n\ngo 1.23.0\n\nrequire {self.name} {self.version}\n')
        (self.app / 'main.go').write_text(f'package main\nimport ("fmt"; "{self.name}")\nfunc main() {{ fmt.Print(fixture.Value()) }}\n')
        info = json.loads(subprocess.check_output(['go', 'mod', 'download', '-json', f'{self.name}@{self.version}'], cwd=self.app, env=self.goenv, text=True))
        (self.app / 'go.sum').write_text(f'{self.name} {self.version} {info["Sum"]}\n{self.name} {self.version}/go.mod {info["GoModSum"]}\n')
        self.original_mod = (self.app / 'go.mod').read_bytes()
        self.original_sum = (self.app / 'go.sum').read_bytes()
        self.diff = self.patchdir / '010-fixture.patch'
        self.diff.write_text('--- a/value.go\n+++ b/value.go\n@@ -1,3 +1,3 @@\n package fixture\n \n-func Value() string { return "old" }\n+func Value() string { return "new" }\n')
        self.manifest = {'modules': [{'module': self.name, 'version': self.version,
            'sum': info['Sum'], 'mod_sum': info['GoModSum'], 'patches': [
                {'id': 'fixture', 'path': self.diff.name, 'sha256': hashlib.sha256(self.diff.read_bytes()).hexdigest()}]}]}
        self.save()

    def save(self):
        (self.patchdir / 'manifest.json').write_text(json.dumps(self.manifest))

    def prepare(self):
        with patch.dict(os.environ, {'GOSUMDB': 'off'}):
            HELPER.prepare(self.app, self.recipe, self.proxy)

    def assert_clean(self):
        self.assertEqual((self.app / 'go.mod').read_bytes(), self.original_mod)
        self.assertEqual((self.app / 'go.sum').read_bytes(), self.original_sum)
        self.assertFalse((self.app / HELPER.OUTPUT).exists())
        self.assertEqual(list(self.app.glob('.agh-deps-*')), [])

    def test_compiled_application_uses_patched_module(self):
        self.prepare()
        self.assertEqual((self.app / 'go.sum').read_bytes(), self.original_sum)
        self.assertEqual(subprocess.check_output(['go', 'run', '-mod=readonly', '.'], cwd=self.app, env=self.goenv, text=True), 'new')
        with self.assertRaises(ValueError):
            self.prepare()

    def test_bad_digest_fails_before_publication(self):
        self.diff.write_text('tampered')
        with self.assertRaises(ValueError):
            self.prepare()
        self.assert_clean()

    def test_wrong_checksum_fails_before_publication(self):
        self.manifest['modules'][0]['sum'] = 'h1:invalid'
        self.save()
        with self.assertRaises(ValueError):
            self.prepare()
        self.assert_clean()

    def test_invalid_patch_order_fails_before_publication(self):
        self.manifest['modules'][0]['patches'][0]['depends_on'] = ['later']
        self.save()
        with self.assertRaises(ValueError):
            self.prepare()
        self.assert_clean()

    def test_failed_patch_cleans_generated_stage(self):
        self.diff.write_text(self.diff.read_text().replace('return "old"', 'return "unmatched"'))
        self.manifest['modules'][0]['patches'][0]['sha256'] = hashlib.sha256(self.diff.read_bytes()).hexdigest()
        self.save()
        with self.assertRaises(RuntimeError):
            self.prepare()
        self.assert_clean()

    def test_unlisted_patch_is_refused(self):
        (self.patchdir / '020-unlisted.patch').write_text(self.diff.read_text())
        with self.assertRaises(ValueError):
            self.prepare()
        self.assert_clean()

    def test_nested_unlisted_patch_is_refused(self):
        nested = self.patchdir / 'nested'
        nested.mkdir()
        (nested / 'unlisted.patch').write_text(self.diff.read_text())
        with self.assertRaisesRegex(ValueError, 'inventory is incomplete'):
            self.prepare()
        self.assert_clean()

    def test_vcs_fallback_is_refused(self):
        with self.assertRaises(ValueError):
            HELPER.prepare(self.app, self.recipe, self.proxy + ',direct')
        self.assert_clean()

    def test_tampered_module_archive_is_refused(self):
        with zipfile.ZipFile(self.archive, 'w') as z:
            z.writestr(f'{self.name}@{self.version}/go.mod', f'module {self.name}\n\ngo 1.23.0\n')
            z.writestr(f'{self.name}@{self.version}/value.go', 'package fixture\n\nfunc Value() string { return "tampered" }\n')
        with self.assertRaises(RuntimeError):
            self.prepare()
        self.assert_clean()

    def test_changed_required_version_is_refused(self):
        (self.app / 'go.mod').write_bytes(self.original_mod.replace(b'v1.0.0', b'v1.0.1'))
        self.original_mod = (self.app / 'go.mod').read_bytes()
        with self.assertRaises(ValueError):
            self.prepare()
        self.assert_clean()

    def test_existing_replacement_is_refused(self):
        (self.app / 'go.mod').write_bytes(self.original_mod + f'\nreplace {self.name} => ./existing\n'.encode())
        self.original_mod = (self.app / 'go.mod').read_bytes()
        with self.assertRaises(ValueError):
            self.prepare()
        self.assert_clean()

    def test_graph_modification_is_refused(self):
        self.diff.write_text(f'--- a/go.mod\n+++ b/go.mod\n@@ -1,3 +1,3 @@\n module {self.name}\n \n-go 1.23.0\n+go 1.24.0\n')
        self.manifest['modules'][0]['patches'][0]['sha256'] = hashlib.sha256(self.diff.read_bytes()).hexdigest()
        self.save()
        with self.assertRaises(ValueError):
            self.prepare()
        self.assert_clean()

    def test_experimental_selects_only_experimental_and_common_patches(self):
        (self.recipe / 'engine-profile').write_text('experimental\n')
        first = self.manifest['modules'][0]['patches'][0]
        first['profiles'] = ['optimized']
        alt = self.patchdir / '020-experimental.patch'
        alt.write_text(self.diff.read_text().replace('return "new"', 'return "experimental"'))
        self.manifest['modules'][0]['patches'].append({
            'id': 'experimental', 'path': alt.name, 'profiles': ['experimental'],
            'sha256': hashlib.sha256(alt.read_bytes()).hexdigest()})
        self.save()
        self.prepare()
        self.assertEqual(subprocess.check_output(['go', 'run', '-mod=readonly', '.'],
                         cwd=self.app, env=self.goenv, text=True), 'experimental')

    def test_inactive_dependency_is_rejected(self):
        (self.recipe / 'engine-profile').write_text('experimental\n')
        first = self.manifest['modules'][0]['patches'][0]
        first['profiles'] = ['optimized']
        alt = self.patchdir / '020-experimental.patch'
        alt.write_text(self.diff.read_text())
        self.manifest['modules'][0]['patches'].append({
            'id': 'experimental', 'path': alt.name, 'profiles': ['experimental'],
            'depends_on': ['fixture'], 'sha256': hashlib.sha256(alt.read_bytes()).hexdigest()})
        self.save()
        with self.assertRaises(ValueError):
            self.prepare()
        self.assert_clean()

    def test_unknown_profile_is_rejected(self):
        (self.recipe / 'engine-profile').write_text('unknown\n')
        with self.assertRaises(ValueError):
            self.prepare()
        self.assert_clean()
