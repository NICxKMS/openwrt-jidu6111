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

    def run_init(self, workdir, memlimit=512):
        # Override the OpenWrt service API and the privileged path/ownership
        # probes in a private shell. No actual jail, chown, or procd calls.
        script = f'. {shlex.quote(str(self.init))}\n' + r'''
config_load() { :; }
uci_validate_section() {
    config_file="$FIXTURE_CONFIG/adguardhome.yaml"
    work_dir="$FIXTURE_WORK"
    user=adguardhome
    group=adguardhome
    enabled=1
    neighbor_interface=''
    filter_cache_dir=''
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
                 'FIXTURE_WORK': str(workdir), 'FIXTURE_MEMLIMIT': str(memlimit)},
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

    def test_snapshot_producer_refuses_symlink_directory(self):
        target = self.root / 'target'
        target.mkdir()
        link = self.root / 'snapshot'
        link.symlink_to(target, target_is_directory=True)
        script = self.root / 'neighbors'
        script.write_text((RECIPE / 'files/adguardhome-neighbors').read_text()
                          .replace('dir=/tmp/adguard-client-identity',
                                   'dir=' + shlex.quote(str(link))))
        result = subprocess.run(['bash', str(script), 'lan'], capture_output=True,
                                text=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(target.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
