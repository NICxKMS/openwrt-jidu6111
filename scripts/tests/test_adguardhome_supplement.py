"""Offline service fixtures: never modify host configuration or start a daemon."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

RECIPE = Path(__file__).resolve().parents[2] / 'sources/supplements/adguardhome'


class AdGuardServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / 'config'
        self.config.mkdir()
        self.work = self.root / 'ram'
        self.work.mkdir()
        self.alias = self.root / 'ram-alias'
        self.alias.symlink_to(self.work, target_is_directory=True)
        self.init = self.root / 'init'
        self.init.write_text((RECIPE / 'files/adguardhome.init').read_text()
                             .replace('/etc/adguardhome', str(self.config)))

    def run_init(self, workdir, memlimit=512, cache=''):
        # Override the OpenWrt service API and the privileged path/ownership
        # probes in a private shell. No actual jail, chown, or procd calls.
        script = f'extra_command() {{ :; }}\n. {shlex.quote(str(self.init))}\n' + r'''
logger() { :; }
config_load() { :; }
uci_validate_section() {
    config_file="$FIXTURE_CONFIG/adguardhome.yaml"
    work_dir="$FIXTURE_WORK"
    user=adguardhome
    group=adguardhome
    enabled=1
    neighbor_interface=''
    filter_cache_dir="$FIXTURE_CACHE"
    gc=0
    maxprocs=0
    verbose=0
    memlimit="$FIXTURE_MEMLIMIT"
}
id() { printf '853\n'; }
awk() { printf '853\n'; }
safe_owned_dir() { [ -d "$1" ]; }
stat() { [ "$1" = -f ] && printf 'tmpfs\n'; }
procd_open_instance() { :; }
procd_set_param() { printf 'set %s\n' "$*"; }
procd_append_param() { printf 'append %s\n' "$*"; }
procd_add_jail() { :; }
procd_add_jail_mount_rw() { printf 'mount %s\n' "$*"; }
procd_add_jail_mount() { :; }
procd_close_instance() { :; }
config_list_foreach() { :; }
start_service
'''
        return subprocess.run(
            ['sh', '-c', script], capture_output=True, text=True,
            env={**os.environ, 'FIXTURE_CONFIG': str(self.config),
                 'FIXTURE_WORK': str(workdir), 'FIXTURE_MEMLIMIT': str(memlimit),
                 'FIXTURE_CACHE': str(cache)},
            timeout=10)

    def test_uses_canonical_ram_path_for_command_and_mount(self):
        result = self.run_init(self.alias)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'append command --work-dir {self.work}\n', result.stdout)
        self.assertIn(f'mount {self.work}\n', result.stdout)
        self.assertNotIn(str(self.alias), result.stdout)

    def test_relative_work_dir_is_refused_before_start(self):
        result = self.run_init('relative/ram')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('work directory must be absolute', result.stderr)
        self.assertNotIn('set command', result.stdout)

    def test_memory_limit_uses_mib_units(self):
        result = self.run_init(self.work)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('append env GOMEMLIMIT=512MiB\n', result.stdout)
        disabled = self.run_init(self.work, memlimit=0)
        self.assertEqual(disabled.returncode, 0, disabled.stderr)
        self.assertNotIn('GOMEMLIMIT', disabled.stdout)

    def test_memory_limit_rejects_legacy_and_invalid_values(self):
        for value in ('134217728', '1048576', '4097', '999999999999999999999',
                      '-1', '0x80', '0128', '128MiB', '1.5', '128 256', ''):
            with self.subTest(value=value):
                result = self.run_init(self.work, memlimit=value)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('AdGuard memlimit', result.stderr)
                self.assertNotIn('set command', result.stdout)
                self.assertNotIn('GOMEMLIMIT', result.stdout)

    def test_memory_limit_is_stable_across_repeated_starts(self):
        for value in (1, 128, 4096, 128):
            with self.subTest(value=value):
                result = self.run_init(self.work, memlimit=value)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f'append env GOMEMLIMIT={value}MiB\n', result.stdout)

    def test_real_directory_validation_and_narrow_mode_repair(self):
        # Exercise real mkdir/stat/chmod on private filesystem fixtures.
        # Only parent identity and filesystem type are simulated.
        parent = self.root / 'lib'
        parent.mkdir()
        leaf = parent / 'adguardhome'
        target = self.root / 'unrelated'
        target.mkdir(mode=0o755)
        target.chmod(0o755)
        script = self.root / 'mode-init'
        script.write_text(self.init.read_text().replace('/tmp/lib/adguardhome', str(leaf)))
        runner = r"""
extra_command() { :; }
logger() { :; }
. "$FIXTURE_SCRIPT"
stat() {
    if [ "$1" = -f ]; then printf 'tmpfs\n'; return; fi
    if [ "$3" = "$FIXTURE_PARENT" ]; then
        case "$2" in '%u:%g:%a') printf '0:0:755\n';; '%u:%a') printf '0:755\n';; esac
        return
    fi
    command stat "$@"
}
chown() { [ "$1" = "$(id -u):$(id -g)" ]; }
safe_owned_dir "$FIXTURE_LEAF" "$(id -u)" "$(id -g)" "$FIXTURE_REPAIR"
"""
        def check(repair, path=leaf):
            return subprocess.run(['sh', '-c', runner], capture_output=True, text=True,
                                  env={**os.environ, 'FIXTURE_SCRIPT': str(script),
                                       'FIXTURE_PARENT': str(parent), 'FIXTURE_LEAF': str(path),
                                       'FIXTURE_REPAIR': repair}, timeout=5)
        self.assertEqual(check('default-ram').returncode, 0)
        self.assertEqual(leaf.stat().st_mode & 0o777, 0o700)
        leaf.chmod(0o755)
        self.assertNotEqual(check('').returncode, 0)
        self.assertEqual(leaf.stat().st_mode & 0o777, 0o755)
        self.assertEqual(check('default-ram').returncode, 0)
        self.assertEqual(leaf.stat().st_mode & 0o777, 0o700)
        leaf.chmod(0o777)
        result = check('default-ram')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(leaf), result.stderr)
        self.assertEqual(leaf.stat().st_mode & 0o777, 0o777)
        self.assertNotEqual(check('default-ram', target).returncode, 0)
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)
        leaf.rmdir()
        leaf.symlink_to(target, target_is_directory=True)
        self.assertNotEqual(check('default-ram').returncode, 0)
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)

    def test_preparation_failure_is_not_successful_registration(self):
        result = subprocess.run(['sh', '-c',
            'extra_command() { :; }; logger() { :; }; . "$1"; '
            'prepare_service() { return 7; }; start_service; service_started',
            'fixture', str(self.init)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 7)
        self.assertIn('Service preparation failed', result.stderr)

    def test_status_checks_daemon_not_helper(self):
        result = subprocess.run(['sh', '-c',
            'extra_command() { :; }; . "$1"; '
            '_procd_status() { printf "%s %s\\n" "$1" "$2"; return 4; }; status_service',
            'fixture', str(self.init)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 4)
        self.assertEqual(result.stdout.strip(), 'adguardhome adguardhome')

    def test_recovery_events_never_restart_healthy_or_stopped_service(self):
        script = r"""
extra_command() { :; }
. "$FIXTURE_INIT"
procd_lock() { printf 'locked\n'; }
uci_validate_section() {
    [ "$*" = 'adguardhome adguardhome config enabled:bool:0' ] || return 1
    case "$FIXTURE_ENABLED" in
        1|true|on|yes|enabled) enabled=1 ;;
        0|false|off|no|disabled|'') enabled=0 ;;
        *) return 1 ;;
    esac
}
enabled() { [ "$FIXTURE_BOOT" = 1 ]; }
status_service() { return "$FIXTURE_STATUS"; }
stop() { printf 'stop\n'; }
start() { printf 'start\n'; }
recover
"""
        for status, enabled, boot, expected in (
            (0, '1', '1', 'locked'),
            (3, '1', '1', 'locked'),
            (4, '1', '1', 'locked\nstop\nstart'),
            (5, '1', '1', 'locked\nstop\nstart'),
            (4, 'true', '1', 'locked\nstop\nstart'),
            (4, 'on', '1', 'locked\nstop\nstart'),
            (4, 'yes', '1', 'locked\nstop\nstart'),
            (4, 'enabled', '1', 'locked\nstop\nstart'),
            (4, 'false', '1', 'locked'),
            (4, 'invalid', '1', 'locked'),
            (4, '0', '1', 'locked'),
            (4, '1', '0', 'locked'),
        ):
            result = subprocess.run(['sh', '-c', script], capture_output=True, text=True,
                                    env={**os.environ, 'FIXTURE_INIT': str(self.init),
                                         'FIXTURE_ENABLED': enabled, 'FIXTURE_BOOT': boot,
                                         'FIXTURE_STATUS': str(status)}, timeout=5)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout.strip(), expected)

    def test_snapshot_producer_refuses_symlink_directory(self):
        target = self.root / 'target'
        target.mkdir()
        link = self.root / 'snapshot'
        link.symlink_to(target, target_is_directory=True)
        script = self.root / 'neighbors'
        wrapper = r'''
stat() { printf '0:853:750\n'; }
timeout() { printf 'collection reached\n' >&2; return 1; }
sleep() { return 1; }
. "$FIXTURE_SCRIPT" lan 853
'''
        for directory, reached in ((target, True), (link, False)):
            with self.subTest(directory=directory):
                script.write_text((RECIPE / 'files/adguardhome-neighbors').read_text()
                                  .replace('dir=/tmp/adguard-client-identity',
                                           'dir=' + shlex.quote(str(directory))))
                result = subprocess.run(['bash', '-c', wrapper], capture_output=True,
                                        text=True, env={**os.environ, 'FIXTURE_SCRIPT': str(script)}, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual('collection reached' in result.stderr, reached)
                self.assertEqual(list(target.iterdir()), [])


    def test_cache_link_requires_exact_canonical_text(self):
        cache = self.config / 'filters'
        cache.mkdir()
        data = self.work / 'data'
        data.mkdir()
        link = data / 'filters'
        for text, accepted in ((str(cache), True),
                               (str(self.config) + '/./filters', False),
                               (str(self.config / 'other'), False)):
            if link.is_symlink():
                link.unlink()
            link.symlink_to(text)
            result = self.run_init(self.work, cache=cache)
            self.assertEqual(result.returncode == 0, accepted,
                             result.stdout + result.stderr)
            if accepted:
                self.assertIn(f'ADGUARDHOME_FILTER_CACHE={cache}', result.stdout)
            else:
                self.assertIn('must exactly match the canonical cache path', result.stderr)
                self.assertNotIn('set command', result.stdout)

    def test_external_cache_requires_distinct_mounted_filesystem(self):
        mountinfo = self.root / 'mountinfo'
        copy = self.root / 'mount-init'
        copy.write_text(self.init.read_text().replace('/proc/self/mountinfo', str(mountinfo)))
        root = '1 0 0:1 / / rw - overlay overlay rw\n'
        candidates = (
            ('', False),
            ('2 1 0:1 / /mnt/cache rw - ext4 /dev/fake rw\n', False),
            ('2 1 0:2 / /mnt/cache rw - tmpfs tmpfs rw\n', False),
            ('2 1 8:2 / /mnt/cache-other rw - ext4 /dev/fake rw\n', False),
            ('2 1 8:2 / /mnt/cache rw - ext4 /dev/fake rw\n', True),
            ('2 1 8:2 / /mnt/cache rw - ext4 /dev/fake rw\n'
             '3 1 8:3 / /mnt/cache rw - ext4 /dev/fake2 rw\n', False),
        )
        for mounts, accepted in candidates:
            with self.subTest(mounts=mounts):
                mountinfo.write_text(root + mounts)
                result = subprocess.run(['sh', '-c', 'extra_command() { :; }; . "$1"; external_cache_mounted /mnt/cache/adguardhome-filters',
                                         'fixture', str(copy)], capture_output=True, timeout=5)
                self.assertEqual(result.returncode == 0, accepted, result.stderr)

    def test_snapshot_producer_replaces_stale_snapshot_and_cleans_on_exit(self):
        directory = self.root / 'snapshot'
        directory.mkdir(mode=0o750)
        (directory / 'neighbors').write_text('stale fixture')
        script = self.root / 'neighbors'
        script.write_text((RECIPE / 'files/adguardhome-neighbors').read_text()
                          .replace('dir=/tmp/adguard-client-identity',
                                   'dir=' + shlex.quote(str(directory))))
        # Only fixture commands are mocked. The real script still creates,
        # chmods, atomically publishes, and cleans its private files.
        wrapper = r'''
stat() { printf '0:853:750\n'; }
chown() { [ "$1" = 0:853 ]; }
timeout() {
    [ ! -e "$FIXTURE_DIR/neighbors" ] || return 1
    printf '192.0.2.1 lladdr 02:00:00:00:00:01 REACHABLE\n'
}
sleep() {
    printf 'mode=%s\n' "$(/usr/bin/stat -c '%a' "$FIXTURE_DIR/neighbors")"
    cat "$FIXTURE_DIR/neighbors"
    return 1
}
. "$FIXTURE_SCRIPT" lan 853
'''
        result = subprocess.run(['bash', '-c', wrapper], capture_output=True, text=True,
                                env={**os.environ, 'FIXTURE_DIR': str(directory),
                                     'FIXTURE_SCRIPT': str(script)}, timeout=5)
        self.assertIn('mode=640\n192.0.2.1 02:00:00:00:00:01\n', result.stdout)
        self.assertEqual(list(directory.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
