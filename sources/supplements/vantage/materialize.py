#!/usr/bin/env python3
"""Materialize latest stable Vantage recipes; never execute upstream installers."""
import argparse
import json
import os
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
from urllib.request import Request, urlopen

URL = 'https://github.com/anothaDev/luci-theme-vantage.git'
API = 'https://api.github.com/repos/anothaDev/luci-theme-vantage'
# r2 had noncanonical directory modes; r3 was used by a local cache fixture.
# Keep corrected production candidates distinct from both old identities.
LOCAL_RELEASE = 4
PACKAGES = ('luci-app-vantage', 'luci-app-vantage-aps', 'luci-app-vantage-tailscale',
            'luci-app-vantage-traffic', 'luci-theme-vantage')


# Exact source of the already build-qualified v1.3.2-r4 APK collection.
# Advance this record only after reviewing the upstream source changes.
# Discovery remains rolling; automatic compilation does not.
APPROVED_RELEASE = {
    "archive_sha256": "1e74360dc383c8284674cea39ce3f4567f778e3ba27fdb74ac497fc26b23e4e8",
    "commit": "7d29dc33f12070b9df1ebeb52ed855b17cdadd63",
    "tag": "v1.3.2",
    "tag_sha": "996c356f29243221d26484355ab28542ce9fac75",
    "tree": "d1ff6de2cccda45f524b82c4723ed4ba05a53f26"
}


# Reviewed build contracts from v1.3.1 and v1.3.2. Version/release changes
# alone do not change the contract. New Make rules require explicit review.
REVIEWED_CONTRACTS = {
    'luci-app-vantage': 'a4c5578e82366ac29ccbb8e1f316d7dd3e26ebff15c64e1f02770c4966228e9b',
    'luci-app-vantage-aps': 'd4019b5b7dfbd0e5297d48c0698b84c1fa8369111222b28b28085b3bc4688ad1',
    'luci-app-vantage-tailscale': '79f856fd4ea9c3506d7590cd6388cd503d8d250c91240a1f2fad002e3fb376dd',
    'luci-app-vantage-traffic': '6617135383dfcb0ab7901d998915cd907e54515d5aa267b5f1b913bb2c93e3bf',
    'luci-theme-vantage': '1154d5d4d4ffaead61d5d5465d89ef6ee43d51633302c22628e025bfcdc98dc3',
}


def git(source, *args):
    return subprocess.check_output(['git', '-C', source, *args], text=True).strip()


def api_json(path):
    headers = {'Accept': 'application/vnd.github+json',
               'User-Agent': 'jidu6111-vantage-materializer'}
    token = os.environ.get('JIDU6111_VANTAGE_READ_TOKEN')
    if token:
        headers['Authorization'] = 'Bearer ' + token
    request = Request(API + path, headers=headers)
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def object_sha(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{40}', value):
        raise ValueError('Invalid upstream Git object identity')
    return value


def resolve_latest():
    release = api_json('/releases/latest')
    tag = release.get('tag_name', '')
    if (release.get('draft') is not False or release.get('prerelease') is not False
            or not isinstance(tag, str) or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag)):
        raise ValueError('Expected a stable Vantage release tag')
    ref = api_json('/git/ref/tags/' + tag)['object']
    tag_sha = object_sha(ref['sha'])
    if ref['type'] == 'tag':
        ref = api_json('/git/tags/' + tag_sha)['object']
    if ref['type'] != 'commit':
        raise ValueError('Vantage tag must resolve to a commit')
    commit = object_sha(ref['sha'])
    tree = object_sha(api_json('/git/commits/' + commit)['tree']['sha'])
    return {'tag': tag, 'commit': commit, 'tree': tree, 'tag_sha': tag_sha}


def require_approved_release(release):
    keys = ("tag", "tag_sha", "commit", "tree")
    if any(release.get(key) != APPROVED_RELEASE[key] for key in keys):
        raise ValueError(
            f"Latest stable Vantage {release.get('tag')} ({release.get('commit')}) "
            "requires source review and an updated APPROVED_RELEASE before compilation"
        )


def validate_recipe_contract(package, directory):
    allowed = {"Makefile", "NOTICE", "root", "htdocs", "po", "ucode"}
    if any(item.name not in allowed for item in directory.iterdir()):
        raise ValueError(f"New Vantage recipe layout requires review: {package}")
    text = (directory / "Makefile").read_text()
    if (len(re.findall(r"(?m)^PKG_VERSION:=[0-9]+(?:\.[0-9]+)+$", text)) != 1
            or len(re.findall(r"(?m)^PKG_RELEASE:=[0-9]+$", text)) != 1):
        raise ValueError(f"Ambiguous Vantage recipe version: {package}")
    normalized = re.sub(r"(?m)^(PKG_VERSION|PKG_RELEASE):=[0-9.]+$", r"\1:=VERSION", text)
    if sha256(normalized.encode()).hexdigest() != REVIEWED_CONTRACTS[package]:
        raise ValueError(f"Changed Vantage build contract requires review: {package}")


def materialize(output, source=None, *, approved_only=False):
    if not hasattr(tarfile, "data_filter"):
        raise ValueError("Vantage materialization requires Python with tarfile.data_filter support (3.10.12+, 3.11.4+, or 3.12+)")
    output = output.absolute()
    if output.exists() or output.is_symlink() or not output.parent.is_dir():
        raise ValueError('OUTPUT must be a new directory under an existing parent')
    release = ({key: APPROVED_RELEASE[key] for key in ("tag", "tag_sha", "commit", "tree")}
               if approved_only else resolve_latest())
    require_approved_release(release)
    tag, commit, tree = (release[k] for k in ('tag', 'commit', 'tree'))
    version = tag[1:]
    with tempfile.TemporaryDirectory(prefix='.vantage-', dir=output.parent) as temp:
        work = Path(temp)
        if source is None:
            source = work / 'source'
            source.mkdir()
            subprocess.run(['git', 'init', '-q', source], check=True)
            subprocess.run(['git', '-C', source, 'fetch', '--no-tags', '--depth=1', URL, 'refs/tags/' + tag], check=True)
            if (git(source, 'rev-parse', 'FETCH_HEAD') != release['tag_sha']
                    or git(source, 'rev-parse', 'FETCH_HEAD^{commit}') != commit):
                raise ValueError('Vantage release tag changed during fetch')
        if git(source, 'rev-parse', f'{commit}^{{commit}}') != commit or git(source, 'rev-parse', f'{commit}^{{tree}}') != tree:
            raise ValueError('Vantage resolved commit/tree mismatch')
        archive = work / 'source.tar'
        with archive.open('wb') as target:
            subprocess.run(['git', '-c', 'tar.umask=0022', '-C', source, 'archive', '--format=tar', commit, 'LICENSE', *PACKAGES], stdout=target, check=True)
        with archive.open('rb') as stream:
            checksum = sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                checksum.update(block)
            release['archive_sha256'] = checksum.hexdigest()
        if release['archive_sha256'] != APPROVED_RELEASE['archive_sha256']:
            raise ValueError('Vantage exported archive differs from approved source')
        result = work / 'recipes'
        result.mkdir()
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
            for item in members:
                parts = Path(item.name).parts
                if (not parts or parts[0] not in ('LICENSE', *PACKAGES) or '..' in parts
                        or not (item.isdir() or item.isfile())):
                    raise ValueError('Unexpected Vantage archive member')
            tar.extractall(result, members=members, filter='data')
            # data_filter ignores directory modes; restore Git archive's
            # canonical directory permissions inside private staging.
            for item in members:
                if item.isdir():
                    (result / item.name).chmod(0o755)
        for package in PACKAGES:
            validate_recipe_contract(package, result / package)
            makefile = result / package / 'Makefile'
            text = makefile.read_text()
            if not re.search(r'^PKG_VERSION:=' + re.escape(version) + r'$', text, re.MULTILINE) or len(re.findall(r'^PKG_RELEASE:=1$', text, re.MULTILINE)) != 1:
                raise ValueError(f'Unexpected recipe version: {package}')
            # Keep the corrected package metadata under a fresh local APK release.
            makefile.write_text(re.sub(r'^PKG_RELEASE:=1$', f'PKG_RELEASE:={LOCAL_RELEASE}', text, flags=re.MULTILINE))
        if not (result / 'luci-theme-vantage/NOTICE').is_file() or not (result / 'luci-theme-vantage/htdocs/luci-static/vantage/fonts/OFL.txt').is_file():
            raise ValueError('Vantage font attribution missing')
        release['local_package_release'] = LOCAL_RELEASE
        (result / 'vantage-source.json').write_text(json.dumps(release, sort_keys=True, indent=2) + '\n')
        subprocess.run(['mv', '-nT', '--', result, output], check=True)
        if result.exists():
            raise ValueError('OUTPUT appeared during materialization')
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--source', type=Path, help='Existing local Git repository containing the resolved latest release commit')
    parser.add_argument('--approved-only', action='store_true', help='Use the approved exact release without API discovery')
    args = parser.parse_args()
    try:
        print(materialize(args.output, args.source, approved_only=args.approved_only))
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError, KeyError, TypeError) as exc:
        parser.exit(1, f'{exc}\n')
