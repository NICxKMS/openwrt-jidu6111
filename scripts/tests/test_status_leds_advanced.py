import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'sources/supplements/status-leds/files/status-leds'


class StatusLEDAdvanced(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name)
        self.leds = self.p / 'leds'
        self.state = self.p / 'state'
        self.bin = self.p / 'bin'
        self.bin.mkdir()
        for channel in ('red', 'green', 'blue'):
            d = self.leds / (channel + ':status')
            d.mkdir(parents=True)
            for key, val in (('trigger', 'none'), ('brightness', '0'),
                             ('max_brightness', '1'), ('delay_on', '0'), ('delay_off', '0')):
                (d / key).write_text(val)
        self.functions = self.p / 'functions.sh'
        self.functions.write_text(r'''
config_load() { :; }
config_get() {
    local _name=$1
    local _key="$2:$3"
    local _value=${4-}
    case "$_key" in
        main:enabled) _value=1;;
        main:interval) _value=5;;
        rule_both:TYPE|rule_agh:TYPE|rule_auto:TYPE|rule_neither:TYPE) _value=rule;;
        cond_agh:TYPE|cond_auto:TYPE|cond_not_agh:TYPE|cond_not_auto:TYPE) _value=condition;;
        cond_agh:kind|cond_auto:kind|cond_not_agh:kind|cond_not_auto:kind) _value=service;;
        cond_agh:target|cond_not_agh:target) _value=adguardhome;;
        cond_auto:target|cond_not_auto:target) _value=cake-autorate;;
        cond_agh:operator|cond_auto:operator|cond_not_agh:operator|cond_not_auto:operator) _value=eq;;
        cond_agh:expected|cond_auto:expected|cond_not_agh:expected|cond_not_auto:expected) _value=1;;
        cond_not_agh:negate|cond_not_auto:negate) _value=1;;
        rule_both:led|rule_agh:led|rule_auto:led|rule_neither:led) _value=rgb:status;;
        rule_both:enabled|rule_agh:enabled|rule_auto:enabled|rule_neither:enabled) _value=1;;
        rule_both:logic|rule_agh:logic|rule_auto:logic|rule_neither:logic) _value=all;;
        rule_both:mode|rule_neither:mode) _value=solid;;
        rule_agh:mode) _value=blink;;
        rule_auto:mode) _value=heartbeat;;
        rule_both:color) _value=green;;
        rule_agh:color) _value=yellow;;
        rule_auto:color) _value=blue;;
        rule_neither:color) _value=red;;
        rule_agh:on_ms) _value=100;;
        rule_agh:off_ms) _value=900;;
    esac
    eval "$_name=\$_value"
}
config_foreach() {
    local _fn=$1; shift 2
    "$_fn" rule_both "$@"
    "$_fn" rule_agh "$@"
    "$_fn" rule_auto "$@"
    "$_fn" rule_neither "$@"
}
config_list_foreach() {
    local _fn=$3
    case "$1" in
        rule_both) "$_fn" cond_agh; "$_fn" cond_auto;;
        rule_agh) "$_fn" cond_agh; "$_fn" cond_not_auto;;
        rule_auto) "$_fn" cond_not_agh; "$_fn" cond_auto;;
        rule_neither) "$_fn" cond_not_agh; "$_fn" cond_not_auto;;
    esac
}
''')
        b = self.bin / 'ubus'
        b.write_text('#!/bin/sh\necho "{}"\n')
        b.chmod(0o755)
        b = self.bin / 'jsonfilter'
        b.write_text('''#!/bin/sh
case "$2" in
  *adguardhome*) v="$TEST_AGH";;
  *cake-autorate*) v="$TEST_AUTORATE";;
  *) exit 1;;
esac
[ "$v" = unknown ] && exit 1
printf '%s\\n' "$v"
''')
        b.chmod(0o755)
        b = self.bin / 'logger'
        b.write_text('#!/bin/sh\nexit 0\n')
        b.chmod(0o755)
        script = ENGINE.read_text()
        script = script.replace('. /lib/functions.sh', '. "$MOCK_FUNCTIONS"')
        script = script.replace('ROOT=/sys/class/leds', f'ROOT={self.leds}')
        script = script.replace('STATE=/var/run/status-leds', f'STATE={self.state}')
        script = script.replace('PATH=/usr/sbin:/usr/bin:/sbin:/bin', f'PATH={self.bin}:/usr/bin:/bin')
        script = script.replace('/etc/init.d/led restart', ':')
        script = script.replace('[ "$(id -u)" = 0 ] || exit 1', ': # mocked root')
        script = script.replace('= 0:700 ] || exit 1', f'= {os.getuid()}:700 ] || exit 1')
        self.script = self.p / 'status-leds'
        self.script.write_text(script)
        self.script.chmod(0o700)

    def check(self, agh, autorate):
        env = dict(os.environ, MOCK_FUNCTIONS=str(self.functions), TEST_AGH=agh,
                   TEST_AUTORATE=autorate)
        proc = subprocess.Popen(['/bin/sh', str(self.script)], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
        try:
            for _ in range(80):
                if all((self.state / (name + ':status.current')).exists()
                       for name in ('red', 'green', 'blue')):
                    break
                time.sleep(0.02)
            else:
                self.fail('No complete LED state (process rc=%s)' % proc.poll())
            result = {}
            for channel in ('red', 'green', 'blue'):
                d = self.leds / (channel + ':status')
                result[channel] = {
                    'mode': (self.state / (channel + ':status.current')).read_text().strip(),
                    'trigger': (d / 'trigger').read_text().strip(),
                    'brightness': (d / 'brightness').read_text().strip(),
                    'on_ms': (d / 'delay_on').read_text().strip(),
                }
            return result
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)

    def test_both_services_solid_green(self):
        r = self.check('true', 'true')
        self.assertEqual(r['green']['brightness'], '1')
        self.assertEqual(r['green']['mode'], 'solid:250:750')
        self.assertEqual(r['red']['brightness'], '0')
        self.assertEqual(r['blue']['brightness'], '0')

    def test_only_adguard_blinks_yellow(self):
        r = self.check('true', 'false')
        self.assertEqual(r['red']['trigger'], 'timer')
        self.assertEqual(r['green']['trigger'], 'timer')
        self.assertEqual(r['red']['on_ms'], '100')
        self.assertEqual(r['blue']['mode'], 'off:100:900')

    def test_only_autorate_blue_heartbeat(self):
        r = self.check('false', 'true')
        self.assertEqual(r['blue']['trigger'], 'heartbeat')
        self.assertEqual(r['green']['mode'], 'off:250:750')
        self.assertEqual(r['red']['mode'], 'off:250:750')

    def test_neither_service_red(self):
        r = self.check('false', 'false')
        self.assertEqual(r['red']['brightness'], '1')
        self.assertEqual(r['blue']['brightness'], '0')

    def test_invalid_numeric_comparison_does_not_match_not(self):
        source = self.functions.read_text().replace(
            'cond_agh:operator|cond_auto:operator|cond_not_agh:operator|cond_not_auto:operator) _value=eq;;',
            'cond_not_auto:operator) _value=gt;;\n'
            '        cond_not_auto:expected) _value=notnumeric;;\n'
            '        cond_agh:operator|cond_auto:operator|cond_not_agh:operator|cond_not_auto:operator) _value=eq;;')
        self.functions.write_text(source)
        r = self.check('true', 'false')
        self.assertEqual(r['red']['mode'], 'off:250:750')
        self.assertEqual(r['green']['mode'], 'off:250:750')

    def test_invalid_operator_does_not_match_not(self):
        source = self.functions.read_text().replace(
            'cond_agh:operator|cond_auto:operator|cond_not_agh:operator|cond_not_auto:operator) _value=eq;;',
            'cond_not_auto:operator) _value=invalid;;\n'
            '        cond_agh:operator|cond_auto:operator|cond_not_agh:operator|cond_not_auto:operator) _value=eq;;')
        self.functions.write_text(source)
        r = self.check('true', 'false')
        self.assertEqual(r['red']['mode'], 'off:250:750')
        self.assertEqual(r['green']['mode'], 'off:250:750')

    def test_unknown_not_treated_as_false(self):
        r = self.check('unknown', 'false')
        self.assertEqual(r['red']['mode'], 'off:250:750')
        self.assertEqual(r['green']['mode'], 'off:250:750')
        self.assertEqual(r['blue']['mode'], 'off:250:750')


if __name__ == '__main__':
    unittest.main()
