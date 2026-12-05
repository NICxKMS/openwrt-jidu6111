#!/usr/bin/env python3
"""Materialize only pinned Vantage recipes; never execute upstream installers."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

URL = 'https://github.com/anothaDev/luci-theme-vantage.git'
COMMIT = 'b166c48591ca333d488d36a906d79ef69959ca8f'
TREE = '25ab1b0898b30b3e8f1da1a3fa63b512cb2784b4'
ARCHIVE_SHA256 = '68fd00b869037ffad92f94ff0401e81e765aeff9e4134601a67f99b4adc7b809'
PACKAGES = ('luci-app-vantage', 'luci-app-vantage-aps', 'luci-app-vantage-tailscale',
            'luci-app-vantage-traffic', 'luci-theme-vantage')


def git(source, *args):
    return subprocess.check_output(['git', '-C', source, *args], text=True).strip()


def materialize(output, source=None):
    if not hasattr(tarfile, "data_filter"):
        raise ValueError("Vantage materialization requires Python with tarfile.data_filter support (3.10.12+, 3.11.4+, or 3.12+)")
    output = output.absolute()
    if output.exists() or output.is_symlink() or not output.parent.is_dir():
        raise ValueError('OUTPUT must be a new directory under an existing parent')
    with tempfile.TemporaryDirectory(prefix='.vantage-', dir=output.parent) as temp:
        work = Path(temp)
        if source is None:
            source = work / 'source'
            source.mkdir()
            subprocess.run(['git', 'init', '-q', source], check=True)
            subprocess.run(['git', '-C', source, 'fetch', '--no-tags', '--depth=1', URL, COMMIT], check=True)
        if git(source, 'rev-parse', f'{COMMIT}^{{commit}}') != COMMIT or git(source, 'rev-parse', f'{COMMIT}^{{tree}}') != TREE:
            raise ValueError('Vantage pinned commit/tree mismatch')
        archive = work / 'source.tar'
        with archive.open('wb') as target:
            subprocess.run(['git', '-C', source, 'archive', '--format=tar', COMMIT, 'LICENSE', *PACKAGES], stdout=target, check=True)
        with archive.open('rb') as stream:
            if sha256(stream.read()).hexdigest() != ARCHIVE_SHA256:
                raise ValueError('Vantage recipe archive differs from its pin')
        result = work / 'recipes'
        result.mkdir()
        with tarfile.open(archive) as tar:
            for item in tar.getmembers():
                parts = Path(item.name).parts
                if (not parts or parts[0] not in ('LICENSE', *PACKAGES) or '..' in parts
                        or not (item.isdir() or item.isfile())):
                    raise ValueError('Unexpected Vantage archive member')
            tar.extractall(result, filter='data')
        for package in PACKAGES:
            makefile = result / package / 'Makefile'
            text = makefile.read_text()
            if not re.search(r'^PKG_VERSION:=1\.3\.0$', text, re.MULTILINE) or len(re.findall(r'^PKG_RELEASE:=1$', text, re.MULTILINE)) != 1:
                raise ValueError(f'Unexpected recipe version: {package}')
            # Rebuilt outputs cannot reuse the upstream/previous local r1 identity.
            makefile.write_text(re.sub(r'^PKG_RELEASE:=1$', 'PKG_RELEASE:=2', text, flags=re.MULTILINE))
        if not (result / 'luci-theme-vantage/NOTICE').is_file() or not (result / 'luci-theme-vantage/htdocs/luci-static/vantage/fonts/OFL.txt').is_file():
            raise ValueError('Vantage font attribution missing')
        subprocess.run(['mv', '-nT', '--', result, output], check=True)
        if result.exists():
            raise ValueError('OUTPUT appeared during materialization')
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--source', type=Path, help='Existing local Git repository containing the pinned commit')
    args = parser.parse_args()
    try:
        print(materialize(args.output, args.source))
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        parser.exit(1, f'{exc}\n')
