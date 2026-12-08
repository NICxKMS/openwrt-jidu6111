#!/usr/bin/env python3
"""Assemble and verify release assets from OpenWrt build outputs."""

import argparse
import gzip
import hashlib
import io
import json
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import zlib
from pathlib import Path

from kernel_capabilities import check_kernel_config, check_kernel_metadata
from release_feed import DOWNLOAD_LIMIT, extract_feed
from release_workflow import verify_local

BOARD = 'jiorouter,ax6000-jidu6111'
TARGET = 'qualcommbe/ipq95xx'
ARCHITECTURE = 'aarch64_cortex-a53'
DEVICE = 'jiorouter_ax6000-jidu6111'
RADIOS = {'dual-band': DEVICE, 'wcss-off': f'{DEVICE}-wcss-off'}
WCSS_SIZE = 43 * 1024 * 1024
FILE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+~-]*\Z')
BUILD_MARKER_CPIO = re.compile(rb'07070[12]([0-9a-fA-F]{104})((?:/|\./)?etc/jidu6111-build\x00)')


def command(*args, **kwargs):
    return subprocess.check_output(args, **kwargs)


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as contents:
        for chunk in iter(lambda: contents.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def output_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def safe_file(directory, name):
    if not isinstance(name, str) or not FILE_NAME.fullmatch(name):
        raise ValueError(f'Invalid artifact name {name!r}')
    path = directory / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Missing regular artifact {name}')
    return path


def pack_feed(repository, archive):
    packages = sorted(repository.glob('*.apk'))
    index = repository / 'packages.adb'
    if not packages or not index.is_file():
        raise ValueError(f'Incomplete APK repository at {repository}')
    with archive.open('wb') as output, gzip.GzipFile(fileobj=output, filename='', mode='wb',
                                                      mtime=0, compresslevel=1) as compressed, \
            tarfile.open(fileobj=compressed, mode='w') as bundle:
        for path in [index, *packages]:
            if not FILE_NAME.fullmatch(path.name) or not path.is_file():
                raise ValueError(f'Invalid APK repository file {path.name!r}')
            with path.open('rb') as contents:
                member = tarfile.TarInfo(path.name)
                member.size = path.stat().st_size
                member.mode = 0o644
                bundle.addfile(member, contents)


def installed_packages(database):
    result = {}
    for block in database.split('\n\n'):
        fields = {line[0]: line[2:] for line in block.splitlines() if line[1:2] == ':'}
        if 'P' not in fields:
            continue
        if not {'V', 'A'} <= fields.keys() or fields['P'] in result:
            raise ValueError('Invalid installed APK database')
        result[fields['P']] = (fields['V'], fields['A'])
    return result


def validate_index(packages, kernel, architecture):
    kernels = {(package['version'], package.get('arch')) for package in packages
               if package['name'] == 'kernel'}
    if kernels != {(kernel, architecture)} or not re.fullmatch(r'[^~]+~[A-Fa-f0-9]+-r\d+', kernel):
        raise ValueError('The signed index does not match the complete image kernel ABI')
    for package in packages:
        name = package['name']
        if package.get('arch') not in {architecture, 'noarch', 'all'}:
            raise ValueError(f'Wrong APK architecture for {name}')
        dependencies = [dep for dep in package.get('depends', [])
                        if re.match(r'^!?kernel(?:$|[<>=~])', dep)]
        if (name.startswith('kmod-') or dependencies) and dependencies != [f'kernel={kernel}']:
            raise ValueError(f'Wrong kernel ABI for {name}')


def validate_sqm_feed(packages, installed):
    """The default feed supports CAKE without bundling a rate controller or full tc."""
    required = {"luci-app-sqm", "sqm-scripts", "tc-tiny", "kmod-sched-core",
                "kmod-sched-cake", "kmod-ifb", "bash", "fping"}
    available = {package["name"] for package in packages}
    if missing := required - available:
        raise ValueError("Missing signed SQM/autorate packages: " + ", ".join(sorted(missing)))
    if unwanted := available & {"tc-full", "tc-bpf"}:
        raise ValueError("Unexpected default tc alternatives: " + ", ".join(sorted(unwanted)))
    if bundled := required & installed.keys():
        raise ValueError("Optional SQM/autorate packages unexpectedly installed: " + ", ".join(sorted(bundled)))


# Runtime dependencies declared by the independently released monitor pair.
# Keep this contract aligned with its package recipes, without importing them.
MONITOR_DEPENDENCIES = ("curl", "ca-bundle", "jshn", "jsonfilter", "ubus",
                        "uci", "rpcd", "coreutils-stat", "luci-base")
MONITOR_PACKAGES = frozenset(("nicx-telemetry", "luci-app-nicx-telemetry"))


def validate_monitor_feed(packages, installed):
    available = {package["name"] for package in packages}
    if missing := set(MONITOR_DEPENDENCIES) - available:
        raise ValueError("Missing signed monitor runtime dependencies: " + ", ".join(sorted(missing)))
    if bundled := MONITOR_PACKAGES & (available | installed.keys()):
        raise ValueError("Independent monitor APKs must not be built into firmware or feed: "
                         + ", ".join(sorted(bundled)))


def verify_simulated_inventory(output, required):
    """Check concrete installs from APK's empty-root simulation, not virtual provides."""
    selected = dict(re.findall(r'^\(\s*\d+/\s*\d+\) Installing (\S+) \(([^)\n]+)\)$',
                               output, re.MULTILINE))
    missing = sorted(name for name, version in required.items()
                     if name not in selected or (version is not None and selected[name] != version))
    if missing:
        raise ValueError("APK simulation omitted required concrete packages or versions: "
                         + ", ".join(missing))


def verify_optional_dependencies(apk, root, index, architecture, installed):
    """Resolve SQM and monitor prerequisites offline without replacing base packages."""
    options = (apk, '--root', root, '--keys-dir', 'etc/apk/keys',
               '--arch', architecture, '--repositories-file', '/dev/null',
               '--no-network', '--no-scripts', '--usermode', '--progress=no')
    command(*options, 'add', '--initdb')
    constraints = [f'{name}={version}' for name, (version, _) in sorted(installed.items())]
    requested = ('luci-app-sqm', 'tc-tiny', 'bash', 'fping', *MONITOR_DEPENDENCIES)
    output = command(*options, '--repository', index.as_uri(), 'add', '--simulate',
                     *constraints, *requested, text=True)
    verify_simulated_inventory(output, dict.fromkeys(requested) |
                               {name: version for name, (version, _) in installed.items()})


def sysupgrade_metadata(path: Path) -> dict:
    trailer = struct.Struct('>4sIB3xI')
    with path.open('rb') as image:
        end = path.stat().st_size
        for expected_type in (None, 1):
            if end < trailer.size:
                raise ValueError(f'Missing sysupgrade metadata in {path.name}')
            image.seek(end - trailer.size)
            magic, crc, kind, size = trailer.unpack(image.read(trailer.size))
            if (magic != b'FWx0' or not trailer.size < size <= end
                    or kind not in (0, 1) or (expected_type is not None and kind != expected_type)):
                raise ValueError(f'Invalid sysupgrade trailer in {path.name}')
            image.seek(0)
            remaining = end - trailer.size
            computed = 0
            while remaining:
                block = image.read(min(1024 * 1024, remaining))
                if not block:
                    raise ValueError(f'Truncated sysupgrade metadata in {path.name}')
                computed = zlib.crc32(block, computed)
                remaining -= len(block)
            if (computed ^ 0xffffffff) != crc:
                raise ValueError(f'Sysupgrade metadata CRC mismatch in {path.name}')
            if kind == 0:
                end -= size
                continue
            image.seek(end - size)
            header = image.read(8)
            if size <= trailer.size + len(header) or size > 32 * 1024 or header != b'\0' * 8:
                raise ValueError(f'Invalid sysupgrade metadata header in {path.name}')
            metadata = json.loads(image.read(size - trailer.size - len(header)))
            if not isinstance(metadata, dict):
                raise ValueError(f'Invalid sysupgrade metadata in {path.name}')
            return metadata
    raise ValueError(f'Missing sysupgrade metadata in {path.name}')


def fit_property(path, node, field, kind='s'):
    return command('fdtget', '-t', kind, path, node, field, text=True).strip()


def has_recovery_marker(data, marker):
    # Linux embeds the canonical uncompressed newc archive in the RAM-boot Image.
    entries = BUILD_MARKER_CPIO.finditer(data)
    entry = next(entries, None)
    if entry is None:
        return False
    if next(entries, None) is not None:
        raise ValueError('Duplicate recovery build marker entries')
    fields, path = entry.groups()
    mode = int(fields[8:16], 16)
    size = int(fields[48:56], 16)
    path_length = int(fields[88:96], 16)
    start = entry.end() + (-(110 + len(path)) % 4)
    return (mode & 0o170000 == 0o100000 and size == len(marker) and path_length == len(path)
            and data[start:start + size] == marker)


def embedded_kernel_capabilities(contents):
    """Read the kernel's own IKCONFIG gzip payload, with a bounded decode."""
    begin, end = b'IKCFG_ST', b'IKCFG_ED'
    if contents.count(begin) != 1 or contents.count(end) != 1:
        raise ValueError('Missing or ambiguous embedded kernel configuration')
    start = contents.index(begin) + len(begin)
    stop = contents.index(end)
    limit = 2 * 1024 * 1024
    if not 0 < stop - start <= limit:
        raise ValueError('Invalid embedded kernel configuration length')
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(contents[start:stop])) as compressed:
            config = compressed.read(limit + 1)
        if len(config) > limit:
            raise ValueError('Embedded kernel configuration exceeds size limit')
        return check_kernel_config(config.decode('utf-8'))
    except (OSError, EOFError, UnicodeError, zlib.error) as error:
        raise ValueError('Invalid embedded kernel configuration') from error


def inspect_fit(path, temp, radio, linux, recovery_marker=None):
    configuration = fit_property(path, '/configurations', 'default')
    if configuration != 'config@1':
        raise ValueError(f'Unexpected FIT boot configuration in {path.name}')
    config = f'/configurations/{configuration}'
    nodes = command('fdtget', '-l', path, '/images', text=True).split()
    result = {}
    for field, expected_type, compression in (('fdt', 'flat_dt', 'none'), ('kernel', 'kernel', 'gzip')):
        name = fit_property(path, config, field)
        node = f'/images/{name}'
        if (nodes.count(name) != 1 or fit_property(path, node, 'type') != expected_type
                or fit_property(path, node, 'compression') != compression
                or fit_property(path, node, 'arch') != 'arm64'):
            raise ValueError(f'Invalid boot {field} in {path.name}')
        # The pinned Qualcomm BE FitImage template uses this load/entry
        # address for both JIDU6111 profiles (including RAM recovery).
        if field == 'kernel' and (
                fit_property(path, node, 'os') != 'linux'
                or any(fit_property(path, node, prop, 'x') != '41000000'
                       for prop in ('load', 'entry'))):
            raise ValueError(f'Invalid kernel boot address or OS in {path.name}')
        payload = temp / field
        subprocess.run(['dumpimage', '-T', 'flat_dt', '-p', str(nodes.index(name)), '-o', payload, path],
                       check=True, capture_output=True)
        hashes = command('fdtget', '-l', path, node, text=True).split()
        data = payload.read_bytes()
        actual = {'sha1': hashlib.sha1(data).digest(),
                  'crc32': struct.pack('>I', zlib.crc32(data))}
        seen = set()
        for child in hashes:
            hash_node = f'{node}/{child}'
            algorithm = fit_property(path, hash_node, 'algo')
            if algorithm not in actual or algorithm in seen:
                raise ValueError(f'Unexpected or duplicate FIT {field} checksum in {path.name}')
            expected = bytes(int(part, 16) for part in fit_property(path, hash_node, 'value', 'bx').split())
            if actual[algorithm] != expected:
                raise ValueError(f'FIT {field} {algorithm} checksum differs in {path.name}')
            seen.add(algorithm)
        if seen != actual.keys():
            raise ValueError(f'Missing FIT {field} checksum in {path.name}')
        result[field] = sha256(payload)

    dtb = temp / 'fdt'
    if fit_property(dtb, '/', 'compatible').split() != [BOARD, 'qcom,ipq9574']:
        raise ValueError(f'Wrong embedded board in {path.name}')
    pci = '/soc@0/pcie@10000000'
    qcn = f'{pci}/pcie@0/wifi@0,0'
    # ath11k prefers the current binding and falls back to the legacy
    # binding. Retain compatibility with historical release verification,
    # while rejecting absent, incorrect or conflicting board identities.
    properties = command('fdtget', '-p', dtb, qcn, text=True).split()
    variants = [fit_property(dtb, qcn, prop) for prop in
                ('qcom,calibration-variant', 'qcom,ath11k-calibration-variant')
                if prop in properties]
    if (fit_property(dtb, pci, 'status') != 'okay'
            or fit_property(dtb, qcn, 'compatible') != 'pci17cb,1104'
            or not variants or any(variant != 'JIDU6111' for variant in variants)):
        raise ValueError(f'5 GHz PCI radio or calibration differs in {path.name}')
    for node in (f'{pci}/pcie@0', qcn):
        properties = command('fdtget', '-p', dtb, node, text=True).split()
        if 'status' in properties and fit_property(dtb, node, 'status') not in {'okay', 'ok'}:
            raise ValueError(f'5 GHz PCI radio is disabled in {path.name}')
    status = 'okay' if radio == 'dual-band' else 'disabled'
    reservation = '/reserved-memory/wcss@4ab00000'
    for node in ('/soc@0/wifi@c000000', '/soc@0/remoteproc@cd00000', reservation):
        if fit_property(dtb, node, 'status') != status:
            raise ValueError(f'Embedded device tree does not match {radio} in {path.name}')
    if [int(part, 16) for part in fit_property(dtb, reservation, 'reg', 'x').split()] != [0, 0x4ab00000, 0, WCSS_SIZE]:
        raise ValueError(f'Wrong WCSS reservation in {path.name}')
    # OpenWrt wraps the ARM64 Image in gzip. Inspect the compiled banner, independently of FIT text.
    limit = 128 * 1024 * 1024
    with gzip.open(temp / 'kernel', 'rb') as payload:
        contents = payload.read(limit + 1)
    if len(contents) > limit:
        raise ValueError(f'FIT kernel exceeds size limit in {path.name}')
    if (f'Linux version {linux} '.encode() not in contents
            or (recovery_marker is not None and not has_recovery_marker(contents, recovery_marker))):
        raise ValueError(f'Compiled kernel or recovery identity differs in {path.name}')
    result['capabilities'] = embedded_kernel_capabilities(contents)
    return result


def inspect_image(path, temp, variant, recovery):
    prefix = f'sysupgrade-{DEVICE}'
    with tarfile.open(path, 'r:') as image:
        members = image.getmembers()
        names = {f'{prefix}/{name}' for name in ('CONTROL', 'kernel', 'root')}
        if len(members) != 4 or {member.name for member in members} != names | {prefix}:
            raise ValueError(f'Unexpected OpenWrt sysupgrade members in {path.name}')
        control, kernel, root = (image.getmember(f'{prefix}/{name}') for name in ('CONTROL', 'kernel', 'root'))
        if not image.getmember(prefix).isdir() or not all(member.isfile() and member.size > 0
                                                       for member in (control, kernel, root)):
            raise ValueError(f'Invalid OpenWrt sysupgrade image {path.name}')
        if control.size > 256 or image.extractfile(control).read().decode().strip() != f'BOARD={DEVICE}':
            raise ValueError(f'Wrong board in {path.name}')
        rootfs = temp / 'rootfs.squashfs'
        fit = temp / 'sysupgrade.itb'
        for member, target in ((root, rootfs), (kernel, fit)):
            with image.extractfile(member) as contents, target.open('wb') as output:
                shutil.copyfileobj(contents, output)

    def read_image(name):
        return command('unsquashfs', '-processors', '1', '-cat', rootfs, name)

    architecture = read_image('etc/apk/arch').decode().strip()
    packages = installed_packages(read_image('lib/apk/db/installed').decode())
    key = read_image('etc/apk/keys/public-key.pem')
    release = read_image('etc/openwrt_release').decode()
    revision = re.search(r"^DISTRIB_REVISION='([^']+)'$", release, flags=re.MULTILINE)
    build_marker = read_image('etc/jidu6111-build')
    marker = re.fullmatch(r'source_commit=([0-9a-f]{40})\nbuild_id=([0-9a-f]{32})\n',
                          build_marker.decode())
    if (architecture != ARCHITECTURE or not key or packages['kernel'][1] != architecture or not revision
            or f"DISTRIB_TARGET='{TARGET}'" not in release.splitlines() or not marker):
        raise ValueError(f'Wrong image identity in {path.name}')
    metadata = sysupgrade_metadata(path)
    if (metadata['supported_devices'] != [BOARD] or metadata['version']['target'] != TARGET
            or metadata['version']['revision'] != revision[1]):
        raise ValueError(f'Sysupgrade metadata does not match {path.name}')
    linux = packages['kernel'][0].split('~')[0]
    sysupgrade = inspect_fit(fit, temp, variant, linux)
    ramboot = inspect_fit(recovery, temp, variant, linux, build_marker)
    if (sysupgrade['fdt'] != ramboot['fdt'] or sysupgrade['kernel'] == ramboot['kernel']
            or sysupgrade['capabilities'] != ramboot['capabilities']):
        raise ValueError(f'Recovery FIT does not match {path.name}')
    identity = {'architecture': architecture, 'kernel': packages['kernel'][0], 'firmware_revision': revision[1],
                'key_sha256': hashlib.sha256(key).hexdigest(), 'build_id': marker[2]}
    return identity, packages, key, marker[1], sysupgrade['kernel'], ramboot['kernel'], sha256(rootfs)


def validate_native_engine(packages, installed, profile):
    suffix = {"experimental": "x", "optimized": "o"}.get(profile)
    if suffix is None:
        raise ValueError("Unknown native AdGuard engine")
    versions = [entry["version"] for entry in packages if entry["name"] == "adguardhome"]
    if len(versions) != 1 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+" + suffix + r"-r[0-9]+", versions[0]):
        raise ValueError("Canonical AdGuard APK differs from the selected engine")
    if {"adguardhome", "luci-app-adguardhome"} & installed.keys():
        raise ValueError("AdGuard packages must remain optional modules")


def check_build(apk, folder, images, archive, commit, *, native_profile=None):
    if len(images) != len(RADIOS) or {image['radio'] for image in images} != RADIOS.keys():
        raise ValueError('Both radio variants are required')
    with tempfile.TemporaryDirectory(prefix='jidu6111-verify-') as staging:
        staging = Path(staging)
        installed = {}
        expected = None
        for image in images:
            radio = image['radio']
            path = safe_file(folder, image['file'])
            recovery = safe_file(folder, image['recovery_file'])
            identity, packages, key, source, kernel_hash, recovery_hash, rootfs_hash = inspect_image(path, staging, radio, recovery)
            if source != commit or image['wcss_reservation_bytes'] != (WCSS_SIZE if radio == 'dual-band' else 0):
                raise ValueError(f'Source identity or WCSS reservation differs in {path.name}')
            current = (identity, packages, kernel_hash, recovery_hash, rootfs_hash)
            if expected is not None and current != expected:
                raise ValueError('The two images do not share one kernel, rootfs, package inventory and signing key')
            expected = current
            installed[radio] = packages
        architecture, kernel = identity['architecture'], identity['kernel']
        key_directory = staging / 'etc/apk/keys'
        key_directory.mkdir(parents=True)
        (key_directory / 'public-key.pem').write_bytes(key)
        feed_directory = staging / 'feed'
        feed = safe_file(folder, archive)
        if feed.stat().st_size > DOWNLOAD_LIMIT:
            raise ValueError('Signed feed exceeds the supported download limit')
        extract_feed(feed, feed_directory)
        apk_paths = sorted(feed_directory.glob('*.apk'))
        index = feed_directory / 'packages.adb'
        apk_verify = (apk, '--quiet', '--root', staging, '--keys-dir', 'etc/apk/keys')
        command(*apk_verify, 'verify', index)
        for start in range(0, len(apk_paths), 100):
            command(*apk_verify, 'verify', *apk_paths[start:start + 100])
        packages = json.loads(command(apk, 'adbdump', '--format', 'json', index))['packages']
        validate_index(packages, kernel, architecture)
        validate_sqm_feed(packages, installed["dual-band"])
        validate_monitor_feed(packages, installed["dual-band"])
        if native_profile is not None:
            validate_native_engine(packages, installed["dual-band"], native_profile)
        regenerated = staging / 'regenerated.adb'
        command(*apk_verify, 'mkndx', '--output', regenerated, *apk_paths)
        regenerated_packages = json.loads(command(apk, 'adbdump', '--format', 'json', regenerated))['packages']
        if packages != regenerated_packages:
            raise ValueError('The package files do not match the signed APK index')
        available = {(package['name'], package['version'], package['arch']) for package in packages}
        missing = sorted(name for name, (version, arch) in installed['dual-band'].items()
                         if (name, version, arch) not in available)
        if missing:
            raise ValueError(f'Installed packages missing from the signed feed: {", ".join(missing)}')
        verify_optional_dependencies(apk, staging, index, architecture, installed['dual-band'])
    return identity, installed


def describe_assets(folder):
    return {path.name: {'sha256': sha256(path), 'size': path.stat().st_size}
            for path in sorted(folder.iterdir()) if path.is_file() and not path.is_symlink()
            and path.name != 'release-manifest.json'}


def collect(args):
    target = args.openwrt / 'bin/targets' / TARGET
    profiles = json.loads((target / 'profiles.json').read_text(encoding='utf-8'))
    apk = args.openwrt / 'staging_dir/host/bin/apk'
    images = []
    for radio, device in RADIOS.items():
        info = profiles['profiles'][device]
        if info['supported_devices'] != [BOARD]:
            raise ValueError(f'Invalid OpenWrt board metadata for {device}')
        filenames = {}
        for kind, filesystem, name in (('sysupgrade', 'squashfs', 'sysupgrade.bin'),
                                        ('kernel', 'initramfs', 'initramfs.itb')):
            matches = [item for item in info['images'] if item['type'] == kind and item['filesystem'] == filesystem]
            if len(matches) != 1:
                raise ValueError(f'Expected a single {filesystem} {kind} for {device}')
            original = safe_file(target, matches[0]['name'])
            if sha256(original) != matches[0]['sha256']:
                raise ValueError(f'OpenWrt image checksum differs for {original.name}')
            filenames[kind] = f'jidu6111-{radio}-{name}'
            shutil.copyfile(original, args.output / filenames[kind])
        images.append({'radio': radio, 'file': filenames['sysupgrade'], 'recovery_file': filenames['kernel'],
                       'type': 'sysupgrade', 'hardware_verification': 'not-tested', 'known_issues': [],
                       'wcss_reservation_bytes': WCSS_SIZE if radio == 'dual-band' else 0})
    feed = 'jidu6111-feed.tar.gz'
    pack_feed(args.openwrt / 'staging_dir/packages/qualcommbe', args.output / feed)
    native_inputs = args.openwrt.parent.parent / 'native-input/native-inputs.json'
    native_metadata = ({'native_feed': json.loads(native_inputs.read_text())}
                       if native_inputs.is_file() else {})
    identity, installed = check_build(apk, args.output, images, feed, args.commit,
                                      native_profile=native_metadata.get('native_feed', {}).get('adguard_profile'))
    public = args.openwrt / 'public-key.pem'
    if identity['key_sha256'] != sha256(public):
        raise ValueError('Image key differs from the explicitly selected build key')
    if identity['architecture'] != profiles['arch_packages']:
        raise ValueError('OpenWrt image metadata reports a different package architecture')
    buildinfo = 'jidu6111-buildinfo.json'
    tool_versions = dict(args.tool_version or [])

    def portable(text):
        if native_metadata:
            go = (native_inputs.parent / 'go-root').read_text().strip()
            text = text.replace(str(native_inputs.parent), '${NATIVE_INPUT}').replace(go, '${GO_ROOT}')
        return (text.replace(f'file://{args.openwrt.parent}', 'https://github.com/NICxKMS/openwrt-jidu6111.git')
                .replace(str(args.openwrt), '${OPENWRT_DIR}'))

    configuration = portable((args.openwrt / '.config').read_text(encoding='utf-8'))
    config_sha256 = hashlib.sha256(configuration.encode()).hexdigest()
    kernel_configs = list(args.openwrt.glob('build_dir/target-*/linux-qualcommbe_ipq95xx/linux-*/.config'))
    if len(kernel_configs) != 1:
        raise ValueError('Expected one resolved qualcommbe/ipq95xx kernel configuration')
    kernel_config = kernel_configs[0]
    resolved_kernel = kernel_config.read_text(encoding='utf-8')
    capabilities = check_kernel_config(resolved_kernel)
    abi = (kernel_config.parent / '.vermagic').read_text().strip()
    if abi != identity['kernel'].split('~')[1].rsplit('-r', 1)[0]:
        raise ValueError('Resolved kernel ABI differs from the image kernel package')
    kernel_version = profiles['linux_kernel']['version']
    kernel_source = safe_file(args.openwrt / 'dl', f'linux-{kernel_version}.tar.xz')
    source = args.openwrt.parent
    inputs = command('git', '-C', source, 'ls-tree', '-r', '--name-only', args.commit,
                     '--', 'config', 'sources', text=True).splitlines()
    input_hashes = {name: sha256(source / name) for name in inputs}
    output_json(args.output / buildinfo, {
        **native_metadata,
        'source_commit': args.commit,
        'openwrt_commit': command('git', '-C', args.openwrt, 'rev-parse', 'HEAD', text=True).strip(),
        'feed_revisions': {path.name: command('git', '-C', path, 'rev-parse', 'HEAD', text=True).strip()
                           for path in sorted((args.openwrt / 'feeds').iterdir())
                           if path.is_dir() and (path / '.git').exists()},
        'buildinfo': {name: portable((target / name).read_text(encoding='utf-8'))
                      for name in ('config.buildinfo', 'version.buildinfo', 'feeds.buildinfo')},
        'resolved_config': configuration,
        'resolved_kernel_config': portable(resolved_kernel),
        'kernel_capabilities': capabilities,
        'source_inputs_sha256': input_hashes,
        'kernel': {**profiles['linux_kernel'], 'vermagic': abi},
        'kernel_source_sha256': sha256(kernel_source),
        'installed_packages': installed,
        'tool_versions': tool_versions,
        'build_host': {'system': platform.system(), 'machine': platform.machine(),
                       'distribution': platform.freedesktop_os_release()['PRETTY_NAME']},
        'verification': 'build-verified',
    })
    build = {'board': BOARD, 'target': TARGET, 'feed': feed, 'images': images, 'buildinfo': buildinfo,
             'config_sha256': config_sha256, 'kernel_abi': abi, **identity}
    output_json(args.output / 'release-manifest.json', {
        'schema': 1, 'source_commit': args.commit, 'build': build, 'assets': describe_assets(args.output),
    })


def verify(args):
    document = verify_local(args.directory)
    commit = document['source_commit']
    build = document['build']
    info = json.loads(safe_file(args.directory, build['buildinfo']).read_text())
    identity, installed = check_build(args.apk, args.directory, build['images'], build['feed'], commit,
                                      native_profile=info.get('native_feed', {}).get('adguard_profile'))
    if any(build.get(field) != value for field, value in identity.items()):
        raise ValueError('Manifest build identity differs from the firmware')
    check_kernel_metadata(info)
    if info['installed_packages'] != json.loads(json.dumps(installed)):
        raise ValueError('Build information differs from the firmware package inventories')
    print(f'Verified both radio variants and their signed APK feed for {identity["kernel"]}.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest='operation', required=True)
    collect_parser = operations.add_parser('collect')
    collect_parser.add_argument('--openwrt', type=Path, required=True)
    collect_parser.add_argument('--output', type=Path, required=True)
    collect_parser.add_argument('--commit', required=True)
    collect_parser.add_argument('--tool-version', action='append', nargs=2)
    verify_parser = operations.add_parser('verify')
    verify_parser.add_argument('--directory', type=Path, required=True)
    verify_parser.add_argument('--apk', required=True)
    args = parser.parse_args()
    try:
        {'collect': collect, 'verify': verify}[args.operation](args)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, tarfile.TarError) as error:
        parser.exit(1, f'{error}\n')
    except subprocess.CalledProcessError as error:
        details = error.stderr or error.output or ''
        if isinstance(details, bytes):
            details = details.decode('utf-8', errors='replace')
        details = details.strip()
        parser.exit(1, f'Artifact verification command failed: {error.cmd[0]}\n{details}\n')


if __name__ == '__main__':
    main()
