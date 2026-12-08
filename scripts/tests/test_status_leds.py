"""Portable status LED policy regression tests with mocked sysfs and OpenWrt UCI."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / 'sources/supplements/status-leds'
ENGINE = PKG / 'files/status-leds'


class StatusLedRules(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.led = self.root / 'leds' / 'red:status'
        self.led.mkdir(parents=True)
        for name, value in [('trigger', '[none]\n'), ('brightness', '0\n'),
                            ('max_brightness', '1\n'), ('delay_on', ''), ('delay_off', '')]:
            (self.led / name).write_text(value)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        lib = self.root / 'functions.sh'
        lib.write_text(r"""
config_load() { :; }
config_get() {
  local val=
  case "$2:$3" in
    main:enabled) val=1;; main:interval) val=5;;
    both:enabled|fallback:enabled) val=1;;
    both:led|fallback:led) val=red:status;;
    both:mode) val=solid;; fallback:mode) val=blink;;
    both:logic|fallback:logic) val=all;;
    both:on_ms|fallback:on_ms) val=200;;
    both:off_ms|fallback:off_ms) val=500;;
    adguard:TYPE|cake:TYPE) val=condition;;
    adguard:kind) val=constant;; adguard:target) val="$ADGUARD";;
    adguard:operator|cake:operator) val=eq;;
    adguard:expected) val=1;;
    cake:kind) val=health;; cake:target) val=cake-autorate;;
    cake:expected) val=healthy;;
    *) val="$4";;
  esac
  eval "$1=\$val"
}
config_foreach() {
  local fn="$1" kind="$2"
  shift 2
  case "$kind" in rule) "$fn" both "$@"; "$fn" fallback "$@";; esac
}
config_list_foreach() {
  local sec="$1" option="$2" fn="$3"
  case "$sec:$option" in
    both:condition) "$fn" adguard; "$fn" cake;;
    fallback:condition) "$fn" adguard;;
  esac
}
""")
        for name, source in {
            'jsonfilter': '#!/bin/sh\necho "$HEALTH"\n',
            'logger': '#!/bin/sh\nexit 0\n',
            'id': '#!/bin/sh\necho 0\n',
        }.items():
            p = self.bin / name
            p.write_text(source)
            p.chmod(0o700)
        health = self.root / 'health'
        health.write_text('#!/bin/sh\necho "{\\"status\\":\\"healthy\\"}"\n')
        health.chmod(0o700)
        text = ENGINE.read_text()
        for old, new in (
            ('. /lib/functions.sh', f'. {lib}'),
            ('ROOT=/sys/class/leds', f'ROOT={self.led.parent}'),
            ('STATE=/var/run/status-leds', f'STATE={self.root / "state"}'),
            ('PATH=/usr/sbin:/usr/bin:/sbin:/bin', f'PATH={self.bin}:/usr/sbin:/usr/bin:/sbin:/bin'),
            ('/usr/sbin/cake-autorate-health', str(health)),
            ('[ "$(stat -c \'%u:%a\' "$STATE" 2>/dev/null)" = 0:700 ]', '[ -d "$STATE" ]'),
            # A real sysfs trigger read returns a bracketed active option;
            # regular files cannot emulate it. Observe one complete policy
            # iteration at a barrier, not during another mocked file write.
            ('sleep "$interval" &', 'sleep 60 &'),
            # Publish only after the TERM trap can see the sleeper PID.
            ('    sleeper=$!\n', '    sleeper=$!\n    : > "$STATE/fixture-ready"\n'),
        ):
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.engine = self.root / 'engine'
        self.engine.write_text(text)
        self.engine.chmod(0o700)

    def check(self, adguard='1', health='healthy'):
        env = dict(os.environ, ADGUARD=adguard, HEALTH=health)
        proc = subprocess.Popen(['/bin/sh', str(self.engine)], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            record = self.root / 'state' / 'red:status.rule'
            for _ in range(200):
                if (record.parent / 'fixture-ready').is_file():
                    self.assertTrue(record.is_file(), 'policy did not publish a rule')
                    return (record.read_text().strip(),
                            (self.led / 'trigger').read_text().strip(),
                            (self.led / 'brightness').read_text().strip())
                if proc.poll() is not None:
                    self.fail('LED engine exited before finishing its first iteration')
                time.sleep(0.03)
            self.fail('no LED rule applied')
        finally:
            proc.terminate()
            _, err = proc.communicate(timeout=4)
            self.assertEqual(proc.returncode, 0, err.decode())
            self.assertFalse((self.root / 'state').exists())

    def test_both_healthy_solid_priority(self):
        self.assertEqual(self.check(), ('both', 'none', '1'))

    def test_degraded_health_falls_back_to_blink(self):
        rule, trigger, _ = self.check(health='degraded')
        self.assertEqual((rule, trigger), ('fallback', 'timer'))
        self.assertEqual((self.led / 'delay_on').read_text().strip(), '200')
        self.assertEqual((self.led / 'delay_off').read_text().strip(), '500')

    def test_false_service_switches_claimed_led_off(self):
        self.assertEqual(self.check(adguard='0'), ('default', 'none', '0'))

    def test_default_package_is_disabled_and_no_cron(self):
        self.assertIn("option enabled '0'", (PKG / 'files/status-leds.config').read_text())
        self.assertNotIn('crontab', ENGINE.read_text())
        self.assertNotIn('cron', (PKG / 'Makefile').read_text().lower())

    def test_luci_permissions_and_menu(self):
        p = PKG / 'luci/root/usr/share/rpcd/acl.d/luci-app-status-leds.json'
        acl = json.loads(p.read_text())['luci-app-status-leds']
        self.assertEqual(acl['write']['uci'], ['status-leds'])
        self.assertEqual(acl['read']['uci'], ['status-leds'])
        self.assertNotIn('ubus', acl['write'])
        menu = PKG / 'luci/root/usr/share/luci/menu.d/luci-app-status-leds.json'
        self.assertIn('admin/services/status-leds', json.loads(menu.read_text()))


if __name__ == '__main__':
    unittest.main()
