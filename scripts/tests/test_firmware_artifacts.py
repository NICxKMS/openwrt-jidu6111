import json
import struct
import zlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from firmware_artifacts import embedded_kernel_capabilities, installed_packages, sysupgrade_metadata, validate_index, validate_sqm_feed, validate_monitor_feed, MONITOR_DEPENDENCIES, verify_simulated_inventory, verify_optional_dependencies
from kernel_capabilities import REQUIRED


def embedded_config_fixture(**changes):
    import gzip
    config = "\n".join(f"CONFIG_{name}={value}" if value != "n" else
                       f"# CONFIG_{name} is not set"
                       for name, value in (REQUIRED | changes).items())
    return b"IKCFG_ST" + gzip.compress(config.encode()) + b"IKCFG_ED"


class FirmwareArtifactTests(unittest.TestCase):
    def test_embedded_kernel_configuration_is_required_and_validated(self):
        self.assertEqual(embedded_kernel_capabilities(embedded_config_fixture()),
                         {f"CONFIG_{name}": value for name, value in REQUIRED.items()})
        for contents in (b"", b"IKCFG_STbadIKCFG_ED", embedded_config_fixture() * 2):
            with self.subTest(contents=contents[:30]), self.assertRaises(ValueError):
                embedded_kernel_capabilities(contents)
        with self.assertRaisesRegex(ValueError, "CONFIG_IKCONFIG_PROC"):
            embedded_kernel_capabilities(embedded_config_fixture(IKCONFIG_PROC="n"))

    def test_sqm_feed_keeps_required_packages_optional(self):
        names = ["luci-app-sqm", "sqm-scripts", "tc-tiny", "kmod-sched-core",
                 "kmod-sched-cake", "kmod-ifb", "bash", "fping"]
        packages = [{"name": name} for name in names]
        validate_sqm_feed(packages, {})
        with self.assertRaisesRegex(ValueError, "Missing signed SQM/autorate packages: fping"):
            validate_sqm_feed(packages[:-1], {})
        with self.assertRaisesRegex(ValueError, "Unexpected default tc alternatives: tc-full"):
            validate_sqm_feed(packages + [{"name": "tc-full"}], {})
        with self.assertRaisesRegex(ValueError, "unexpectedly installed: bash"):
            validate_sqm_feed(packages, {"bash": ("1", "aarch64_cortex-a53")})

    def test_monitor_dependencies_present_without_duplicate_monitor_ownership(self):
        packages = [{"name": name} for name in MONITOR_DEPENDENCIES]
        validate_monitor_feed(packages, {})
        with self.assertRaisesRegex(ValueError, "coreutils-stat"):
            validate_monitor_feed([p for p in packages if p["name"] != "coreutils-stat"], {})
        for name in ("nicx-telemetry", "luci-app-nicx-telemetry"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "Independent monitor APKs"):
                    validate_monitor_feed(packages + [{"name": name}], {})
                with self.assertRaisesRegex(ValueError, "Independent monitor APKs"):
                    validate_monitor_feed(packages, {name: ("1", "noarch")})

    def test_optional_dependency_solver_is_offline_and_preserves_base_versions(self):
        from unittest.mock import patch
        requested = ("luci-app-sqm", "tc-tiny", "bash", "fping", *MONITOR_DEPENDENCIES)
        entries = [("kernel", "6.18.65~abcd-r1"), ("libc", "1.2.6-r5"),
                   *((name, "1") for name in requested)]
        output = "\n".join(f"({i}/{len(entries)}) Installing {name} ({version})"
                           for i, (name, version) in enumerate(entries, 1))
        with patch("firmware_artifacts.command", return_value=output) as command:
            verify_optional_dependencies("apk", Path("/tmp/root"), Path("/tmp/feed/packages.adb"),
                                    "aarch64_cortex-a53", {"kernel": ("6.18.65~abcd-r1", "aarch64_cortex-a53"),
                                                           "libc": ("1.2.6-r5", "aarch64_cortex-a53")})
        initialize, solve = [call.args for call in command.call_args_list]
        self.assertEqual(initialize[-2:], ("add", "--initdb"))
        self.assertIn("--no-network", solve)
        self.assertIn("--no-scripts", solve)
        self.assertIn("--simulate", solve)
        self.assertIn("kernel=6.18.65~abcd-r1", solve)
        self.assertIn("libc=1.2.6-r5", solve)
        self.assertEqual(solve[-len(requested):], requested)

    def test_simulation_rejects_virtual_replacements_and_wrong_versions(self):
        required = {"kernel": "6.18.65~abcd-r1", "dnsmasq": None, "controller": "1"}
        output = "( 1/3) Installing kernel (6.18.65~abcd-r1)\n( 2/3) Installing dnsmasq (3)\n( 3/3) Installing controller (1)\n"
        verify_simulated_inventory(output, required)
        for old, new, missing in (("dnsmasq (3)", "other-provider (3)", "dnsmasq"),
                                  ("kernel (6.18.65~abcd-r1)", "kernel (wrong)", "kernel"),
                                  ("controller (1)", "controller (2)", "controller")):
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, missing):
                verify_simulated_inventory(output.replace(old, new), required)
        with self.assertRaises(ValueError):
            verify_simulated_inventory("OK: 1 MiB in 3 packages", required)

    def test_installed_kernel_identity_preserves_complete_abi(self):
        database = 'P:kernel\nV:6.18.65~012345abcdef-r1\nA:aarch64_cortex-a53\n\n'
        packages = installed_packages(database)
        self.assertEqual(packages['kernel'], ('6.18.65~012345abcdef-r1', 'aarch64_cortex-a53'))

    def test_index_rejects_kernel_abi_mismatch(self):
        arch = 'aarch64_cortex-a53'
        index = [
            {'name': 'kernel', 'version': '6.18.65~abcdef-r1', 'arch': arch},
            {'name': 'kmod-foo', 'version': '6.18.65-r1', 'arch': arch,
             'depends': ['kernel=6.18.65~fedcba-r1']},
        ]
        with self.assertRaisesRegex(ValueError, 'kernel ABI'):
            validate_index(index, '6.18.65~abcdef-r1', arch)

    def test_index_rejects_kernel_dependency_from_userspace_on_a_different_abi(self):
        arch = 'aarch64_cortex-a53'
        kernel = '6.18.65~abcdef-r1'
        index = [
            {'name': 'kernel', 'version': kernel, 'arch': arch},
            {'name': 'diagnostics', 'version': '1.0-r1', 'arch': arch,
             'depends': ['kernel=6.18.65~fedcba-r1']},
        ]
        with self.assertRaisesRegex(ValueError, 'kernel ABI'):
            validate_index(index, kernel, arch)

    def test_index_accepts_compatible_modules_and_noarch_packages(self):
        arch = 'aarch64_cortex-a53'
        kernel = '6.18.65~abcdef-r1'
        index = [
            {'name': 'kernel', 'version': kernel, 'arch': arch},
            {'name': 'kmod-foo', 'version': '6.18.65-r1', 'arch': arch, 'depends': [f'kernel={kernel}']},
            {'name': 'luci-app-foo', 'version': '1.0-r1', 'arch': 'noarch'},
        ]
        validate_index(index, kernel, arch)

    def test_build_rejects_invalid_verbosity_before_preparing_sources(self):
        result = subprocess.run(
            ["bash", str(SCRIPTS / "build-firmware.sh"), "--commit", "1" * 40,
             "--output", "/nonexistent/output", "--signing-key", "/nonexistent",
             "--verbosity", "anything"], text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Build verbosity must be w", result.stderr)

    def test_build_refuses_to_replace_existing_output(self):
        revision = subprocess.check_output(['git', '-C', str(SCRIPTS.parent), 'rev-parse', 'HEAD'], text=True).strip()
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'existing'
            output.mkdir()
            marker = output / 'existing_asset'
            marker.write_text('keep this')
            result = subprocess.run(['bash', str(SCRIPTS / 'build-firmware.sh'), '--commit', revision,
                                     '--output', str(output), '--signing-key', '/nonexistent'],
                                    text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('already exists', result.stderr)
            self.assertEqual(marker.read_text(), 'keep this')

    def test_rejects_signing_key_readable_by_others(self):
        commit = subprocess.check_output(['git', '-C', str(SCRIPTS.parent), 'rev-parse', 'HEAD'], text=True).strip()
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            key = parent / 'key.pem'
            key.write_text('fixture')
            key.chmod(0o644)
            result = subprocess.run(['bash', str(SCRIPTS / 'build-firmware.sh'), '--commit', commit,
                                     '--output', str(parent / 'release'), '--signing-key', str(key)],
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn('signing key must be private', result.stderr)

    def test_openwrt_signing_key_reaches_source_preparation_and_failure_cleans_workspace(self):
        commit = subprocess.check_output(['git', '-C', str(SCRIPTS.parent), 'rev-parse', 'HEAD'], text=True).strip()
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            tools = parent / 'bin'
            tools.mkdir()
            make = tools / 'make'
            make.write_text(
                '#!/bin/sh\nset -eu\n'
                'if [ "$1" = --version ]; then echo make-fixture; exit; fi\n'
                'case ":$PATH:" in *:./relative-bin:*|*:"/path with spaces":*) exit 70;; esac\n'
                'test "$(umask)" = 0022\n'
                'test "$(git -C "$2" rev-parse HEAD)" = "$CANDIDATE_COMMIT"\n'
                'git -C "$2" diff --exit-code HEAD -- sources/feeds.conf\n'
                'grep -Eq "^src-git packages https://github[.]com/openwrt/packages[.]git\\^[0-9a-f]{40}$" "$2/sources/feeds.conf"\n'
                'printf "source preparation stopped\\n" >&2\nexit 73\n', encoding='utf-8',
            )
            make.chmod(0o700)
            df = tools / 'df'
            df.write_text('#!/bin/sh\nprintf "header\\nfs 1 1 53687091200 1%% /\\n"\n')
            df.chmod(0o700)
            for tool in ('unsquashfs', 'dumpimage', 'fdtget'):
                helper = tools / tool
                helper.write_text('#!/bin/sh\nexit 99\n', encoding='utf-8')
                helper.chmod(0o700)
            signing_key = parent / 'key.pem'
            # Do not depend on the host OpenSSL's default output permissions.
            signing_key.touch(mode=0o600)
            subprocess.run(['openssl', 'ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', str(signing_key)],
                           check=True, capture_output=True)
            signing_key.chmod(0o600)
            output = parent / 'release'
            builds = parent / 'builds'
            env = {**os.environ, 'PATH': f'{tools}:./relative-bin:/path with spaces:{os.environ["PATH"]}',
                   'JIDU6111_BUILD_ROOT': str(builds), 'JIDU6111_DOWNLOAD_CACHE': str(builds / 'downloads'), 'CANDIDATE_COMMIT': commit, 'KEEP_FAILED': '0', 'CLEAN': '1'}
            env.pop('FIRMWARE_KEY_SHA256', None)
            result = subprocess.run(['bash', str(SCRIPTS / 'build-firmware.sh'), '--commit', commit,
                                     '--output', str(output),
                                     '--signing-key', str(signing_key)], env=env, text=True, capture_output=True, umask=0o077)
            self.assertEqual(result.returncode, 73, result.stderr)
            self.assertIn('source preparation stopped', result.stdout)
            self.assertFalse(output.exists())
            self.assertEqual({path.name for path in builds.iterdir()}, {'clean-build.log', 'clean-build.log.lock', 'downloads'})
            env.pop('CLEAN')
            for _ in range(2):
                result = subprocess.run(['bash', str(SCRIPTS / 'build-firmware.sh'), '--commit', commit,
                                         '--output', str(output), '--signing-key', str(signing_key)],
                                        env=env, text=True, capture_output=True, umask=0o077)
                self.assertEqual(result.returncode, 73, result.stdout + result.stderr)
                self.assertTrue((builds / 'current/source/.git').is_dir())
                self.assertEqual(list((builds / 'current').glob('artifacts.*')), [])


    def test_crc_covers_outer_signature_and_inner_metadata(self):
        def append(data, payload, kind):
            crc = zlib.crc32(data + payload) ^ 0xffffffff
            return data + payload + struct.pack('>4sIB3xI', b'FWx0', crc, kind, len(payload) + 16)

        metadata = {"supported_devices": ["jiorouter,ax6000-jidu6111"]}
        inner = append(b'tar-data', b'\0' * 8 + json.dumps(metadata).encode(), 1)
        wrapped = append(inner, b'signature-data', 0)
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / 'image.bin'
            for value in (inner, wrapped):
                image.write_bytes(value)
                self.assertEqual(sysupgrade_metadata(image), metadata)
            image.write_bytes(wrapped[:len(inner)] + b'S' + wrapped[len(inner)+1:])
            with self.assertRaisesRegex(ValueError, 'CRC mismatch'):
                sysupgrade_metadata(image)
            image.write_bytes(wrapped[:-1])
            with self.assertRaisesRegex(ValueError, 'Invalid sysupgrade trailer'):
                sysupgrade_metadata(image)

    def test_fit_device_tree_proves_actual_radio_and_recovery_identity(self):
        import gzip
        import shutil

        if not all(shutil.which(tool) for tool in ('dtc', 'fdtget', 'fdtput', 'mkimage', 'dumpimage')):
            self.skipTest('Native FIT and device tree tools are not installed')
        from firmware_artifacts import inspect_fit

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            dtb, image = directory / 'board.dtb', directory / 'fit.itb'
            dts = directory / 'board.dts'
            dts.write_text('''/dts-v1/;
/ {
compatible = "jiorouter,ax6000-jidu6111", "qcom,ipq9574";
reserved-memory {
wcss@4ab00000 { status = "disabled"; reg = <0 0x4ab00000 0 0x2b00000>; };
};
soc@0 {
wifi@c000000 { status = "disabled"; };
remoteproc@cd00000 { status = "disabled"; };
pcie@10000000 { status = "okay"; pcie@0 {
wifi@0,0 { compatible = "pci17cb,1104"; qcom,ath11k-calibration-variant = "JIDU6111"; };
}; };
};
};
''')
            subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-o', dtb, dts], check=True)
            marker = b'test-build-marker\n'
            path = b'etc/jidu6111-build\0'
            fields = (1, 0o100644, 0, 0, 1, 0, len(marker), 0, 0, 0, 0, len(path), 0)
            header = b'070701' + b''.join(f'{field:08x}'.encode() for field in fields)
            entry = header + path + bytes(-(len(header) + len(path)) % 4) + marker
            (directory / 'linux.gz').write_bytes(gzip.compress(b'Linux version 6.18.65 (test)\0' + embedded_config_fixture() + entry))
            its = directory / 'image.its'
            its.write_text('''/dts-v1/;
/ {
description = "JIDU test";
#address-cells = <1>;
images {
kernel-1 {
description = "test"; type = "kernel"; os = "linux"; arch = "arm64"; compression = "gzip";
load = <0x41000000>; entry = <0x41000000>; data = /incbin/("linux.gz");
hash-1 { algo = "sha1"; }; hash-2 { algo = "crc32"; };
};
fdt-1 {
description = "test DTB"; type = "flat_dt"; arch = "arm64"; compression = "none";
data = /incbin/("board.dtb"); hash-1 { algo = "sha1"; }; hash-2 { algo = "crc32"; };
};
};
configurations {
default = "config@1";
config@1 { kernel = "kernel-1"; fdt = "fdt-1"; };
};
};
''')
            subprocess.run(['mkimage', '-f', its, image], check=True, capture_output=True)
            inspect_fit(image, directory, 'wcss-off', '6.18.65', marker)
            # Accept the renamed binding and historical binding, but never
            # a missing or mismatched calibration variant.
            radio_node = '/soc@0/pcie@10000000/pcie@0/wifi@0,0'
            legacy = 'qcom,ath11k-calibration-variant'
            current = 'qcom,calibration-variant'
            for properties, valid in (
                    ({current: 'JIDU6111'}, True),
                    ({current: 'JIDU6111', legacy: 'JIDU6111'}, True),
                    ({current: 'WRONG'}, False),
                    ({legacy: 'WRONG'}, False),
                    ({current: 'WRONG', legacy: 'JIDU6111'}, False),
                    ({current: 'JIDU6111', legacy: 'WRONG'}, False),
                    ({}, False)):
                with self.subTest(calibration=properties):
                    subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-o', dtb, dts], check=True)
                    subprocess.run(['fdtput', '-d', dtb, radio_node, legacy], check=True)
                    for prop, value in properties.items():
                        subprocess.run(['fdtput', '-t', 's', dtb, radio_node, prop, value], check=True)
                    subprocess.run(['mkimage', '-f', its, image], check=True, capture_output=True)
                    if valid:
                        inspect_fit(image, directory, 'wcss-off', '6.18.65', marker)
                    else:
                        with self.assertRaisesRegex(ValueError, 'calibration differs'):
                            inspect_fit(image, directory, 'wcss-off', '6.18.65', marker)
            subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-o', dtb, dts], check=True)
            subprocess.run(['mkimage', '-f', its, image], check=True, capture_output=True)
            with self.assertRaisesRegex(ValueError, 'does not match dual-band'):
                inspect_fit(image, directory, 'dual-band', '6.18.65')
            with self.assertRaisesRegex(ValueError, 'recovery identity differs'):
                inspect_fit(image, directory, 'wcss-off', '6.18.65', b'wrong build')
            compressed = directory / 'linux.gz'
            original = compressed.read_bytes()
            compressed.write_bytes(gzip.compress(gzip.decompress(original) + entry[:-len(marker)] + b'stale-marker\n'))
            subprocess.run(['mkimage', '-f', its, image], check=True, capture_output=True)
            with self.assertRaisesRegex(ValueError, 'Duplicate recovery build marker'):
                inspect_fit(image, directory, 'wcss-off', '6.18.65', marker)
            compressed.write_bytes(original)
            fit = its.read_text()
            its.write_text(fit.replace('compression = "gzip"', 'compression = "none"'))
            subprocess.run(['mkimage', '-f', its, image], check=True, capture_output=True)
            with self.assertRaisesRegex(ValueError, 'Invalid boot kernel'):
                inspect_fit(image, directory, 'wcss-off', '6.18.65', marker)
            its.write_text(fit)
            for before, after, error in (
                    ('arch = "arm64"', 'arch = "arm"', 'Invalid boot kernel'),
                    ('entry = <0x41000000>', 'entry = <0x42000000>', 'Invalid kernel boot address'),
                    ('hash-2 { algo = "crc32"; };', '', 'Missing FIT kernel checksum')):
                its.write_text(fit.replace(before, after, 1))
                subprocess.run(['mkimage', '-f', its, image], check=True, capture_output=True)
                with self.assertRaisesRegex(ValueError, error):
                    inspect_fit(image, directory, 'wcss-off', '6.18.65', marker)
            its.write_text(fit)
            subprocess.run(['mkimage', '-f', its, image], check=True, capture_output=True)
            subprocess.run(['fdtput', '-t', 'bx', image, '/images/kernel-1/hash-2',
                            'value', '00', '00', '00', '00'], check=True)
            with self.assertRaisesRegex(ValueError, 'crc32 checksum differs'):
                inspect_fit(image, directory, 'wcss-off', '6.18.65', marker)

            subprocess.run(['fdtput', '-t', 's', dtb, '/soc@0/pcie@10000000/pcie@0/wifi@0,0',
                            'status', 'disabled'], check=True)
            subprocess.run(['mkimage', '-f', its, image], check=True, capture_output=True)
            with self.assertRaisesRegex(ValueError, '5 GHz PCI radio is disabled'):
                inspect_fit(image, directory, 'wcss-off', '6.18.65', marker)

    def test_radio_images_must_share_actual_rootfs_bytes(self):
        from unittest.mock import patch
        from firmware_artifacts import check_build, WCSS_SIZE
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            images = []
            for radio in ("dual-band", "wcss-off"):
                image = {"radio": radio, "file": radio + ".bin",
                         "recovery_file": radio + ".itb",
                         "wcss_reservation_bytes": WCSS_SIZE if radio == "dual-band" else 0}
                images.append(image)
                for field in ("file", "recovery_file"):
                    (folder / image[field]).touch()
            common = ({"build_id": "fixture"}, {}, b"key", "commit", "kernel", "recovery")
            with patch("firmware_artifacts.inspect_image",
                       side_effect=[(*common, "rootfs-a"), (*common, "rootfs-b")]):
                with self.assertRaisesRegex(ValueError, "do not share one kernel, rootfs"):
                    check_build("apk", folder, images, "feed.tar.gz", "commit")

    def test_feed_check_keeps_developer_configuration_and_rejects_wrong_pin(self):
        import shutil

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            scripts = root / 'scripts'
            scripts.mkdir()
            checker = scripts / 'prepare-feeds.sh'
            shutil.copyfile(SCRIPTS / checker.name, checker)
            feed = root / 'openwrt' / 'feeds' / 'nicx_monitor'
            feed.mkdir(parents=True)
            subprocess.run(['git', 'init', '-q', str(feed)], check=True)
            git = ['git', '-C', str(feed), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test']
            subprocess.run([*git, 'commit', '--no-gpg-sign', '--allow-empty', '-qm', 'feed pin'], check=True)
            pin = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
            sources = root / 'sources'
            sources.mkdir()
            pinned = f'src-git nicx_monitor https://example.test/feed.git^{pin}\n'
            (sources / 'feeds.conf').write_text(pinned)
            local = root / 'openwrt' / 'feeds.conf'
            local.write_text('# developer settings\n')
            command = ['bash', checker, '--check']
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn('differs from sources/feeds.conf', result.stderr)
            self.assertEqual(local.read_text(), '# developer settings\n')
            local.write_text(pinned)
            subprocess.run(command, check=True)
            subprocess.run([*git, 'commit', '--no-gpg-sign', '--allow-empty', '-qm', 'local change'], check=True)
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn('differs from its pin', result.stderr)
