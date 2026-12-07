import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'sources/supplements/cake-autorate/files/health'


class AutorateHealth(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.p = Path(self.temp.name)
        self.bin = self.p / 'bin'
        self.bin.mkdir()
        self.profile = self.p / 'profile.sh'
        self.profile.write_text('dl_if=ifb4wan\nul_if=wan\nadjust_dl_shaper_rate=1\n'
                                'adjust_ul_shaper_rate=1\nbase_dl_shaper_rate_kbps=25000\n'
                                'base_ul_shaper_rate_kbps=25000\nmax_dl_shaper_rate_kbps=95000\n'
                                'max_ul_shaper_rate_kbps=90000\n')
        self.boot = self.p / 'S97cake-autorate'
        self.boot.symlink_to(self.profile)
        self.log = self.p / 'controller.log'
        self.log.write_text(self.summary(25000, 25000))
        self.runfile = self.p / 'health'
        script = SCRIPT.read_text()
        for old, new in (
            ('export PATH=/usr/sbin:/usr/bin:/sbin:/bin', f'export PATH={self.bin}:/usr/bin:/bin'),
            ('/etc/cake-autorate/config.primary.sh', str(self.profile)),
            ('/etc/rc.d/S97cake-autorate', str(self.boot)),
            ('/var/log/cake-autorate.primary.log', str(self.log)),
            ('state_dir=/var/run/cake-autorate-health', f'state_dir={self.p / "state"}'),
        ):
            script = script.replace(old, new)
        self.runfile.write_text(script)
        self.runfile.chmod(0o700)
        self.make('uci', '#!/bin/sh\nprintf "%s\\n" "$ENABLED"\n')
        self.make('ubus', '#!/bin/sh\nprintf "{}\\n"\n')
        self.make('jsonfilter', '''#!/bin/sh
case "$2" in
  *running*) printf '%s\\n' "$RUNNING";;
  *respawn_count*) printf '%s\\n' "$RESPAWNS";;
esac
''')
        self.make('pgrep', '#!/bin/sh\n[ "$PROBE" = true ]\n')
        self.make('tc', '''#!/bin/sh
case "$*" in
  "qdisc show dev wan") [ "$QDISC" = missing ] || echo "qdisc cake 8025: root bandwidth 25Mbit";;
  "qdisc show dev ifb4wan") [ "$QDISC" = missing ] || echo "qdisc cake 8026: root bandwidth 88.1Mbit";;
esac
''')
        self.make('logger', '#!/bin/sh\nprintf "%s\\n" "$*" >> "$ALERTS"\n')
        self.alerts = self.p / 'alerts'
        self.vars = dict(ENABLED='1', RUNNING='true', RESPAWNS='0', PROBE='true', QDISC='present')

    @staticmethod
    def summary(download=25000, upload=25000, *, age=0):
        return (f'SUMMARY; x; {int(time.time()) - age}.5; 500; 300; 0; 0; -10; -20; '
                f'dl_idle; ul_idle; {download}; {upload}\n')

    def make(self, name, script):
        path = self.bin / name
        path.write_text(script)
        path.chmod(0o755)

    def run_check(self, watch=False, **overrides):
        env = dict(os.environ)
        env.update(self.vars)
        env.update(overrides)
        env['ALERTS'] = str(self.alerts)
        p = subprocess.run([str(self.runfile), *(['--watch'] if watch else [])],
                           env=env, text=True, capture_output=True, timeout=5, check=True)
        return json.loads(p.stdout)

    def test_healthy_and_current_both_queues(self):
        x = self.run_check()
        self.assertEqual((x['status'], x['download_kbps'], x['upload_kbps']),
                         ('healthy', 88100, 25000))
        # Download IFB = 88.1 Mbps; upload WAN = 25 Mbps, independent of idle baseline.
        self.assertTrue(x['probe_running'])
        self.assertLessEqual(x['summary_age_s'], 5)

    def test_broken_when_stopped_even_with_old_summary(self):
        self.log.write_text(self.summary(age=240))
        result = self.run_check(RUNNING='false')
        self.assertEqual(result['status'], 'broken')
        self.assertEqual(result['reason'], 'supervised_controller_not_running')

    def test_missing_probe_is_broken(self):
        self.assertEqual(self.run_check(PROBE='false')['reason'], 'latency_probe_process_missing')

    def test_missing_cake_queue_is_broken(self):
        self.assertEqual(self.run_check(QDISC='missing')['reason'], 'cake_queue_missing_or_unreadable')

    def test_stale_samples_are_not_healthy(self):
        self.log.write_text(self.summary(age=240))
        result = self.run_check()
        self.assertEqual(result['status'], 'degraded')
        self.assertEqual(result['reason'], 'controller_samples_missing_or_stale')

    def test_disabled_is_not_reported_healthy(self):
        result = self.run_check(ENABLED='0')
        self.assertEqual(result['status'], 'disabled')

    def test_boot_disabled_is_degraded(self):
        self.boot.unlink()
        self.assertEqual(self.run_check()['reason'], 'controller_not_enabled_at_boot')

    def test_respawn_count_is_exposed(self):
        result = self.run_check(RESPAWNS='3')
        self.assertEqual(result['status'], 'degraded')
        self.assertEqual(result['respawns'], 3)

    def test_adjustment_disabled_is_degraded_not_healthy(self):
        self.profile.write_text(self.profile.read_text().replace('adjust_dl_shaper_rate=1',
                                                                 'adjust_dl_shaper_rate=0'))
        result = self.run_check()
        self.assertEqual(result['status'], 'degraded')
        self.assertEqual(result['reason'], 'rate_adjustment_disabled')
        self.assertFalse(result['adjust_download'])

    def test_no_capacity_to_increase_is_degraded(self):
        self.profile.write_text(self.profile.read_text().replace('max_ul_shaper_rate_kbps=90000',
                                                                 'max_ul_shaper_rate_kbps=25000'))
        result = self.run_check()
        self.assertEqual(result['reason'], 'rate_bounds_prevent_increase')

    def test_watch_only_logs_transitions(self):
        self.run_check(watch=True)
        self.run_check(watch=True)
        self.assertEqual(len(self.alerts.read_text().splitlines()), 1)
        self.run_check(watch=True, PROBE='false')
        self.run_check(watch=True, PROBE='false')
        self.assertEqual(len(self.alerts.read_text().splitlines()), 2)
        self.assertIn('daemon.err', self.alerts.read_text())
        self.run_check(watch=True)
        self.assertEqual(len(self.alerts.read_text().splitlines()), 3)


if __name__ == '__main__':
    unittest.main()
