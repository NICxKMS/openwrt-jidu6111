import hashlib
import importlib.util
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
    def test_pinned_archive_materializes_and_rejects_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            repo = root / 'upstream'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q', repo], check=True)
            for name in materializer.PACKAGES:
                recipe = repo / name
                recipe.mkdir()
                (recipe / 'Makefile').write_text('PKG_VERSION:=1.3.0\nPKG_RELEASE:=1\n')
            fonts = repo / 'luci-theme-vantage/htdocs/luci-static/vantage/fonts'
            fonts.mkdir(parents=True)
            (fonts / 'OFL.txt').write_text('font license fixture\n')
            (repo / 'luci-theme-vantage/NOTICE').write_text('attribution fixture\n')
            (repo / 'LICENSE').write_text('license fixture\n')
            subprocess.run(['git', '-C', repo, 'add', '.'], check=True)
            subprocess.run(['git', '-C', repo, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], check=True)
            commit = materializer.git(repo, 'rev-parse', 'HEAD')
            tree = materializer.git(repo, 'rev-parse', 'HEAD^{tree}')
            archive = subprocess.check_output(['git', '-C', repo, 'archive', '--format=tar', commit, 'LICENSE', *materializer.PACKAGES])
            checksum = hashlib.sha256(archive).hexdigest()
            with patch.multiple(materializer, COMMIT=commit, TREE=tree, ARCHIVE_SHA256=checksum):
                output = materializer.materialize(root / 'recipes', repo)
                for name in materializer.PACKAGES:
                    self.assertEqual((output / name / 'Makefile').read_text(), 'PKG_VERSION:=1.3.0\nPKG_RELEASE:=2\n')
                self.assertEqual((output / 'LICENSE').read_text(), 'license fixture\n')
                self.assertEqual((output / 'luci-theme-vantage/NOTICE').read_text(), 'attribution fixture\n')
                with self.assertRaisesRegex(ValueError, 'new directory'):
                    materializer.materialize(output, repo)
            with patch.multiple(materializer, COMMIT=commit, TREE=tree, ARCHIVE_SHA256='0' * 64):
                with self.assertRaisesRegex(ValueError, 'archive differs'):
                    materializer.materialize(root / 'bad', repo)
                self.assertFalse((root / 'bad').exists())
            with patch.multiple(materializer, COMMIT=commit, TREE='0' * 40, ARCHIVE_SHA256=checksum):
                with self.assertRaisesRegex(ValueError, 'tree mismatch'):
                    materializer.materialize(root / 'bad-tree', repo)
                self.assertFalse((root / 'bad-tree').exists())


if __name__ == '__main__':
    unittest.main()
