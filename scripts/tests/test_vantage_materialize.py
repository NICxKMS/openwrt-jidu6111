import hashlib
import json
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[2] / 'sources/supplements/vantage/materialize.py'
SPEC = importlib.util.spec_from_file_location('vantage_materialize', MODULE)
materializer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(materializer)


class VantageMaterializationTests(unittest.TestCase):
    def test_latest_release_resolution(self):
        commit, tree, tag = 'a' * 40, 'b' * 40, 'c' * 40
        responses = [{'tag_name': 'v1.3.1', 'draft': False, 'prerelease': False},
                     {'object': {'type': 'tag', 'sha': tag}},
                     {'object': {'type': 'commit', 'sha': commit}},
                     {'tree': {'sha': tree}}]
        with patch.object(materializer, 'api_json', side_effect=responses):
            self.assertEqual(materializer.resolve_latest(),
                             {'tag': 'v1.3.1', 'commit': commit, 'tree': tree, 'tag_sha': tag})
        with patch.object(materializer, 'api_json', return_value={
                'tag_name': 'v1.3.2', 'draft': False, 'prerelease': True}):
            with self.assertRaisesRegex(ValueError, 'stable'):
                materializer.resolve_latest()
        self.assertEqual(materializer.URL, 'https://github.com/anothaDev/luci-theme-vantage.git')
        self.assertEqual(materializer.PACKAGES,
                         ('luci-app-vantage', 'luci-app-vantage-aps',
                          'luci-app-vantage-tailscale', 'luci-app-vantage-traffic',
                          'luci-theme-vantage'))
        with patch.object(materializer, 'api_json', side_effect=[
                {'tag_name': 'v9.8.7', 'draft': False, 'prerelease': False},
                {'object': {'type': 'commit', 'sha': commit}}, {'tree': {'sha': tree}}]):
            self.assertEqual(materializer.resolve_latest()['tag'], 'v9.8.7')

    def test_api_optional_read_token(self):
        import io
        for token in ("", "fixture-read-token"):
            with patch.dict(os.environ, {"JIDU6111_VANTAGE_READ_TOKEN":token}), \
                 patch.object(materializer, "urlopen", return_value=io.BytesIO(b"{}")) as request:
                self.assertEqual(materializer.api_json("/releases/latest"),{})
                sent=request.call_args.args[0]
                self.assertEqual(sent.get_header("Authorization"), "Bearer "+token if token else None)
                self.assertEqual(sent.full_url,materializer.API+"/releases/latest")

    def test_recipe_contract_allows_version_but_not_build_rule_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            name=materializer.PACKAGES[0]
            original="PKG_VERSION:=1.3.2\nPKG_RELEASE:=1\ninclude $(TOPDIR)/feeds/luci/luci.mk\n"
            normalized="PKG_VERSION:=VERSION\nPKG_RELEASE:=VERSION\ninclude $(TOPDIR)/feeds/luci/luci.mk\n"
            with patch.object(materializer,"REVIEWED_CONTRACTS",{name:hashlib.sha256(normalized.encode()).hexdigest()}):
                makefile=root/"Makefile"
                makefile.write_text(original)
                materializer.validate_recipe_contract(name,root)
                makefile.write_text(original.replace("1.3.2","1.3.3"))
                materializer.validate_recipe_contract(name,root)
                makefile.write_text(original+"LUCI_DEPENDS:=+other\n")
                with self.assertRaisesRegex(ValueError,"build contract requires review"):
                    materializer.validate_recipe_contract(name,root)
                makefile.write_text(original)
                (root/"src").mkdir()
                with self.assertRaisesRegex(ValueError,"layout requires review"):
                    materializer.validate_recipe_contract(name,root)

    def test_resolved_archive_materializes_and_rejects_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'upstream'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q', repo], check=True)
            for name in materializer.PACKAGES:
                recipe = repo / name
                recipe.mkdir()
                (recipe / 'Makefile').write_text('PKG_VERSION:=1.3.1\nPKG_RELEASE:=1\n')
            fonts = repo / 'luci-theme-vantage/htdocs/luci-static/vantage/fonts'
            fonts.mkdir(parents=True)
            (fonts / 'OFL.txt').write_text('font license fixture\n')
            (repo / 'luci-theme-vantage/NOTICE').write_text('attribution fixture\n')
            (repo / 'LICENSE').write_text('license fixture\n')
            subprocess.run(['git', '-C', repo, 'add', '.'], check=True)
            subprocess.run(['git', '-C', repo, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], check=True)
            commit = materializer.git(repo, 'rev-parse', 'HEAD')
            tree = materializer.git(repo, 'rev-parse', 'HEAD^{tree}')
            archive = subprocess.check_output(['git', '-c', 'tar.umask=0022', '-C', repo, 'archive', '--format=tar', commit, 'LICENSE', *materializer.PACKAGES])
            checksum = hashlib.sha256(archive).hexdigest()
            release = {'tag': 'v1.3.1', 'commit': commit, 'tree': tree, 'tag_sha': commit}
            approval = patch.object(materializer, "APPROVED_RELEASE",
                                    release | {"archive_sha256": checksum})
            approval.start()
            self.addCleanup(approval.stop)
            fixture_contract = hashlib.sha256(b"PKG_VERSION:=VERSION\nPKG_RELEASE:=VERSION\n").hexdigest()
            contracts = patch.object(materializer, "REVIEWED_CONTRACTS",
                                     dict.fromkeys(materializer.PACKAGES, fixture_contract))
            contracts.start()
            self.addCleanup(contracts.stop)
            with patch.object(materializer, 'resolve_latest', return_value=release.copy()):
                old_umask = os.umask(0o077)
                try:
                    output = materializer.materialize(root / 'recipes', repo)
                finally:
                    os.umask(old_umask)
                normal = materializer.materialize(root / 'normal', repo)
                with patch.object(materializer, 'resolve_latest', side_effect=AssertionError("network discovery forbidden")):
                    approved = materializer.materialize(root / 'approved', repo, approved_only=True)
                self.assertEqual((approved/'vantage-source.json').read_bytes(),
                                 (normal/'vantage-source.json').read_bytes())
                for path in output.rglob('*'):
                    if path.is_dir():
                        self.assertEqual(path.stat().st_mode & 0o777, 0o755)
                        self.assertEqual(path.stat().st_mode & 0o777, (normal / path.relative_to(output)).stat().st_mode & 0o777)
                for name in materializer.PACKAGES:
                    self.assertEqual((output / name / 'Makefile').read_text(), 'PKG_VERSION:=1.3.1\nPKG_RELEASE:=4\n')
                self.assertEqual((output / 'LICENSE').read_text(), 'license fixture\n')
                provenance = json.loads((output / 'vantage-source.json').read_text())
                self.assertEqual(provenance['archive_sha256'], checksum)
                self.assertEqual(provenance['local_package_release'], 4)
                self.assertEqual((output / 'luci-theme-vantage/NOTICE').read_text(), 'attribution fixture\n')
                with self.assertRaisesRegex(ValueError, 'new directory'):
                    materializer.materialize(output, repo)
            with patch.object(materializer, 'resolve_latest', return_value=release | {'tag': 'v9.8.7'}):
                with self.assertRaisesRegex(ValueError, 'requires source review'):
                    materializer.materialize(root / 'bad-version', repo)
                self.assertFalse((root / 'bad-version').exists())
            with patch.object(materializer, 'resolve_latest', return_value=release | {'tree': '0' * 40}):
                with self.assertRaisesRegex(ValueError, 'requires source review'):
                    materializer.materialize(root / 'bad-tree', repo)
                self.assertFalse((root / 'bad-tree').exists())

            # A moved tag with an otherwise known release and an incorrect
            # archived payload must be rejected before any output is exposed.
            with patch.object(materializer, 'resolve_latest', return_value=release | {'tag_sha': '0' * 40}):
                with self.assertRaisesRegex(ValueError, 'requires source review'):
                    materializer.materialize(root / 'moved-tag', repo)
                self.assertFalse((root / 'moved-tag').exists())
            with patch.object(materializer, 'resolve_latest', return_value=release.copy()), \
                 patch.object(materializer, 'APPROVED_RELEASE', release | {'archive_sha256': '0'*64}):
                with self.assertRaisesRegex(ValueError, 'archive differs'):
                    materializer.materialize(root / 'bad-archive', repo)
                self.assertFalse((root / 'bad-archive').exists())

    def test_unknown_latest_release_is_rejected_before_fetch(self):
        with tempfile.TemporaryDirectory() as temp:
            target=Path(temp)/"unapproved"
            release={key:value for key,value in materializer.APPROVED_RELEASE.items()
                     if key!="archive_sha256"}
            release["tag"]="v99.0.0"
            with patch.object(materializer,"resolve_latest",return_value=release), \
                 patch.object(materializer.subprocess,"run") as run:
                with self.assertRaisesRegex(ValueError,"requires source review"):
                    materializer.materialize(target)
                run.assert_not_called()
                self.assertFalse(target.exists())


if __name__ == '__main__':
    unittest.main()
