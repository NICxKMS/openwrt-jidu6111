#!/usr/bin/env python3
"""Prepare pinned, patched Go dependencies in a generated AGH module."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

RECIPE = Path(__file__).resolve().parent
OUTPUT = '.downstream-modules'


def run(args, cwd, env):
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(f'{args[0]} failed: {result.stderr}\n{result.stdout}')
    return result.stdout


def prepare(app, recipe=RECIPE, proxy='https://proxy.golang.org'):
    app = Path(app).resolve(strict=True)
    fd = os.open(app, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        _prepare(app, Path(recipe).resolve(strict=True), proxy)
    finally:
        os.close(fd)


def _prepare(app, recipe, proxy):
    if (app / '.git').exists() or (app / '.git').is_symlink():
        raise ValueError('Refusing a Git checkout; use a generated source directory')
    output = app / OUTPUT
    if output.exists() or output.is_symlink():
        raise ValueError('Existing generated dependencies; use a fresh workspace')
    original_mod, original_sum = app / 'go.mod', app / 'go.sum'
    if any(not f.is_file() or f.is_symlink() for f in (original_mod, original_sum)):
        raise ValueError('Expected regular generated Go manifests')
    mod_bytes, sum_bytes = original_mod.read_bytes(), original_sum.read_bytes()
    sums = set(sum_bytes.decode().splitlines())
    if any(not item.startswith(('file://', 'https://'))
           for item in proxy.replace('|', ',').split(',')):
        raise ValueError('Only file:// and HTTPS module proxies are supported')
    env = dict(os.environ, GOENV='off', GOWORK='off', GOTOOLCHAIN='local',
               GOFLAGS='', GONOPROXY='none', GOPROXY=proxy)
    patch_root = recipe / 'dependency-patches'
    marker = recipe / 'engine-profile'
    profile = marker.read_text().strip() if marker.exists() else 'optimized'
    if profile not in ('optimized', 'experimental'):
        raise ValueError(f'Unknown engine profile: {profile}')
    modules = json.loads((patch_root / 'manifest.json').read_text())['modules']
    seen_modules, seen_patches, seen_paths = set(), set(), set()
    patch_bytes = {}
    selected_ids = set()
    for m in modules:
        name, version = m['module'], m['version']
        short = name.rsplit('/', 1)[-1]
        if not short.isascii() or not short.isalnum() or short in seen_modules:
            raise ValueError(f'Invalid or duplicate module: {name}')
        seen_modules.add(short)
        for suffix, key in (('', 'sum'), ('/go.mod', 'mod_sum')):
            if f'{name} {version}{suffix} {m[key]}' not in sums:
                raise ValueError(f'Pinned application checksum missing: {name}@{version}{suffix}')
        selected = []
        for p in m['patches']:
            profiles = p.get('profiles', ['optimized', 'experimental'])
            if not profiles or not set(profiles).issubset({'optimized', 'experimental'}):
                raise ValueError('Invalid patch profiles')
            rel = Path(p['path'])
            if rel.parent != Path('.') or rel.suffix != '.patch' or rel in seen_paths:
                raise ValueError(f'Invalid or duplicate patch path: {rel}')
            source = patch_root / rel
            if not source.is_file() or source.is_symlink():
                raise ValueError(f'Missing or symlinked patch: {rel}')
            data = source.read_bytes()
            if hashlib.sha256(data).hexdigest() != p['sha256']:
                raise ValueError(f'Patch digest mismatch: {rel}')
            if p['id'] in seen_patches or not set(p.get('depends_on', [])).issubset(seen_patches):
                raise ValueError(f'Invalid patch order: {p["id"]}')
            seen_patches.add(p['id'])
            seen_paths.add(rel)
            if profile in profiles:
                if not set(p.get('depends_on', [])).issubset(selected_ids):
                    raise ValueError(f'Inactive patch dependency: {p["id"]}')
                selected_ids.add(p['id'])
                selected.append(p)
                patch_bytes[p['id']] = data
        if not selected:
            raise ValueError(f'No patches selected for {name} ({profile})')
        m['patches'] = selected
    if seen_paths != {p.relative_to(patch_root) for p in patch_root.rglob('*.patch')}:
        raise ValueError('Dependency patch inventory is incomplete')
    with tempfile.TemporaryDirectory(prefix='agh-deps-') as tmp:
        temp = Path(tmp)
        fetch, edited, verified = (temp / n for n in ('fetch', 'edited', 'patches'))
        for directory in (fetch, edited, verified):
            directory.mkdir()
        (fetch / 'go.mod').write_text('module downstream.local/prepare\n\ngo 1.23.0\n')
        (fetch / 'go.sum').write_bytes(sum_bytes)
        (edited / 'go.mod').write_bytes(mod_bytes)
        env['GOMODCACHE'] = str(temp / 'cache')
        download_env = dict(env, GOFLAGS='-modcacherw')
        for i, (patch_id, data) in enumerate(patch_bytes.items()):
            path = verified / f'{i:03}.patch'
            path.write_bytes(data)
            patch_bytes[patch_id] = path
        mod = json.loads(run(['go', 'mod', 'edit', '-json'], edited, env))
        requires = {x['Path']: x['Version'] for x in mod.get('Require') or []}
        existing = {x['Old']['Path'] for x in mod.get('Replace') or []}
        staging = Path(tempfile.mkdtemp(prefix='.agh-deps-', dir=app))
        published = False
        try:
            replacements = []
            for m in modules:
                name, version = m['module'], m['version']
                short = name.rsplit('/', 1)[-1]
                if requires.get(name) != version or name in existing:
                    raise ValueError(f'Unexpected version or existing replacement: {name}')
                info = json.loads(run(['go', 'mod', 'download', '-json', f'{name}@{version}'],
                                      fetch, download_env))
                if (info.get('Path'), info.get('Version'), info.get('Sum'), info.get('GoModSum')) != (
                        name, version, m['sum'], m['mod_sum']):
                    raise ValueError(f'Module checksum mismatch: {name}')
                source = Path(info['Dir']).resolve(strict=True)
                if not source.is_relative_to(temp / 'cache'):
                    raise ValueError(f'Module source is outside isolated cache: {name}')
                dest = staging / short
                shutil.copytree(source, dest)
                for f in (dest, *dest.rglob('*')):
                    if f.is_symlink():
                        raise ValueError(f'Unexpected module symlink: {f}')
                    f.chmod(f.stat().st_mode | 0o200)
                for p in m['patches']:
                    args = ['patch', '--batch', '--forward', '--fuzz=0',
                            '--no-backup-if-mismatch', '-p1', '-i', str(patch_bytes[p['id']])]
                    run([*args, '--dry-run'], dest, env)
                    run(args, dest, env)
                for graph in ('go.mod', 'go.sum'):
                    before, after = source / graph, dest / graph
                    if before.exists() != after.exists() or (
                            before.exists() and before.read_bytes() != after.read_bytes()):
                        raise ValueError(f'Unexpected graph modification: {name}/{graph}')
                replacements.append(f'-replace={name}@{version}=./{OUTPUT}/{short}')
            run(['go', 'mod', 'edit', *replacements], edited, env)
            if original_mod.read_bytes() != mod_bytes or original_sum.read_bytes() != sum_bytes:
                raise ValueError('Application manifests changed during preparation')
            if output.exists() or output.is_symlink():
                raise ValueError('Dependency output appeared during preparation')
            new_mod = staging / '.application-go.mod'
            new_mod.write_bytes((edited / 'go.mod').read_bytes())
            new_mod.chmod(original_mod.stat().st_mode & 0o777)
            staging.rename(output)
            published = True
            os.replace(output / new_mod.name, original_mod)
        except BaseException:
            if published:
                if original_mod.read_bytes() == mod_bytes:
                    shutil.rmtree(output)
            elif staging.exists():
                shutil.rmtree(staging)
            raise
    print(f'Prepared {len(modules)} checksum-verified modules ({profile}) in {output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', type=Path)
    parser.add_argument('--proxy', default='https://proxy.golang.org')
    args = parser.parse_args()
    prepare(args.app, proxy=args.proxy)
