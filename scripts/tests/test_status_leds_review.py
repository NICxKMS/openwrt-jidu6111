"""Deep-review tests: per-refresh observation caching and native LED restore."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'sources/supplements/status-leds/files/status-leds'


class ObserveOnceUnit(unittest.TestCase):
    def call_script(self, commands):
        engine = ENGINE.read_text()
        snippet = engine[engine.index('observe_once() {'):engine.index('compare() {')]
        script = """#!/bin/sh
hits=0
observed_cache=''
observations_used=0
observe() {
    hits=$((hits + 1))
    case "$1" in
        fail) return 1;;
        path) observed='/etc/adguardhome/config file';;
        pipe) observed='value|pipe';;
        *) observed=1;;
    esac
    return 0
}
""" + snippet + commands
        proc = subprocess.run(['/bin/sh'], input=script, text=True,
                              capture_output=True, timeout=5)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip().splitlines()

    def test_same_observation_queried_once(self):
        out = self.call_script("""
observe_once first
a=$observed
observe_once first
b=$observed
printf '%s %s %s\n' "$hits" "$a" "$b"
""")
        self.assertEqual(out[-1], '1 1 1')

    def test_unknown_result_cached_and_never_matches(self):
        out = self.call_script("""
observe_once fail && echo unsafe || echo unknown
observe_once fail && echo unsafe || echo unknown
printf 'hits=%s\n' "$hits"
""")
        self.assertEqual(out, ['unknown', 'unknown', 'hits=1'])

    def test_uci_path_and_spaces_remain_valid(self):
        out = self.call_script("""
observe_once path
a=$observed
observe_once path
b=$observed
printf 'calls=%s a=[%s] b=[%s]\n' "$hits" "$a" "$b"
""")
        self.assertEqual(out[-1],
                         'calls=1 a=[/etc/adguardhome/config file] '
                         'b=[/etc/adguardhome/config file]')

    def test_delimiter_still_allows_observation_without_cache(self):
        out = self.call_script("""
observe_once pipe
a=$observed
observe_once pipe
b=$observed
printf 'calls=%s a=%s b=%s\n' "$hits" "$a" "$b"
""")
        self.assertEqual(out[-1], 'calls=2 a=value|pipe b=value|pipe')

    def test_hard_cap_32_distinct_observations(self):
        out = self.call_script("""
i=1
while [ "$i" -le 100 ]; do
    observe_once "condition_$i" || :
    i=$((i+1))
done
printf 'used=%s calls=%s bytes=%s\n' "$observations_used" "$hits" "${#observed_cache}"
""")
        self.assertRegex(out[-1], r'^used=32 calls=32 bytes=[0-9]+$')
        self.assertLess(int(out[-1].rsplit('=', 1)[1]), 2048)

    def test_malformed_identifier_rejected_without_evaluation(self):
        out = self.call_script("""
observe_once ../path && echo unsafe || echo blocked
observe_once 's|x' && echo unsafe || echo blocked
observe_once '' && echo unsafe || echo blocked
printf 'hits=%s\n' "$hits"
""")
        self.assertEqual(out, ['blocked', 'blocked', 'blocked', 'hits=0'])


class CustomCheckBudget(unittest.TestCase):
    def test_only_four_custom_checks_are_executed_in_a_scan(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            checks = root / 'checks'
            checks.mkdir()
            for i in range(1, 7):
                path = checks / f'check{i}'
                path.write_text('#!/bin/sh\necho 1\n')
                path.chmod(0o755)
            source = ENGINE.read_text()
            source = source[source.index('valid() {'):source.index('observe_once() {')]
            source = source.replace('path="/etc/status-leds/checks/$target"',
                                    f'path="{checks}/$target"')
            script = """#!/bin/sh
custom_checks_used=0
config_get() {
    case "$3" in kind) eval "$1=custom";; target) eval "$1=$2";; esac
}
stat() {
    case "$2" in %u) echo 0;; %a) echo 755;; esac
}
""" + source + """
i=1
while [ "$i" -le 6 ]; do
    if observe "check$i"; then
        echo "ok:$i:$observed"
    else
        echo "unknown:$i"
    fi
    i=$((i+1))
done
echo "budget=$custom_checks_used"
"""
            r = subprocess.run(['/bin/sh'], input=script, text=True,
                               capture_output=True, timeout=6)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip().splitlines(),
                             [f'ok:{i}:1' for i in range(1, 5)] +
                             ['unknown:5', 'unknown:6', 'budget=4'])

    def test_custom_stdout_is_bounded_and_failures_unknown(self):
        with tempfile.TemporaryDirectory() as temp:
            checks = Path(temp) / 'checks'
            checks.mkdir()
            scripts = {
                'normal': '#!/bin/sh\necho alpha\n',
                'failed': '#!/bin/sh\nprintf 1\nexit 1\n',
                'oversize': '#!/bin/sh\nprintf "%0200d" 1\n',
                'multiline': '#!/bin/sh\necho alpha\necho beta\n',
            }
            for name, content in scripts.items():
                path = checks / name
                path.write_text(content)
                path.chmod(0o755)
            source = ENGINE.read_text()
            source = source[source.index('valid() {'):source.index('observe_once() {')]
            source = source.replace('path="/etc/status-leds/checks/$target"',
                                    f'path="{checks}/$target"')
            script = """#!/bin/sh
custom_checks_used=0
config_get() {
    case "$3" in kind) eval "$1=custom";; target) eval "$1=$2";; esac
}
stat() {
    case "$2" in %u) echo 0;; %a) echo 755;; esac
}
""" + source + """
for name in normal failed oversize multiline; do
    if observe "$name"; then
        echo "$name:ok:$observed"
    else
        echo "$name:unknown"
    fi
done
"""
            run = subprocess.run(['/bin/sh'], input=script, text=True,
                                 capture_output=True, timeout=6)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.strip().splitlines(),
                             ['normal:ok:alpha', 'failed:unknown',
                              'oversize:unknown', 'multiline:unknown'])

    def test_optional_health_check_has_deadline(self):
        engine = ENGINE.read_text()
        self.assertIn('timeout 3 /usr/sbin/cake-autorate-health', engine)
        self.assertIn('custom_checks_used=0', engine)
        self.assertIn('failed_leds=', engine)


class RGBReuseAndRestoration(unittest.TestCase):
    def helper(self):
        from test_status_leds_advanced import StatusLEDAdvanced
        h = StatusLEDAdvanced('test_both_services_solid_green')
        h.setUp()
        self.addCleanup(h.doCleanups)
        return h

    def test_two_checks_for_three_rgb_channels(self):
        h = self.helper()
        calls = h.p / 'ubus_calls'
        b = h.bin / 'ubus'
        b.write_text(
            '#!/bin/sh\n'
            f'echo "called" >> "{calls}"\n'
            'printf "{}\n"\n')
        b.chmod(0o700)
        with patch.dict(os.environ, {}):
            output = h.check('true', 'true')
        self.assertEqual(output['green']['mode'], 'solid:250:750')
        self.assertEqual(len(calls.read_text().splitlines()), 2)

    def test_unknown_conditions_checked_once_across_rgb(self):
        h = self.helper()
        calls = h.p / 'ubus_calls'
        b = h.bin / 'ubus'
        b.write_text(
            '#!/bin/sh\n'
            f'echo "called" >> "{calls}"\n'
            'printf "{}\n"\n')
        b.chmod(0o700)
        output = h.check('unknown', 'false')
        self.assertEqual(output['red']['mode'], 'off:250:750')
        self.assertEqual(len(calls.read_text().splitlines()), 4)

    def test_all_original_led_triggers_restored_on_stop(self):
        h = self.helper()
        for name in ('red', 'green', 'blue'):
            (h.leds / (name + ':status') / 'trigger').write_text('[netdev]\n')
        output = h.check('true', 'false')
        self.assertEqual(output['red']['trigger'], 'timer')
        for name in ('red', 'green', 'blue'):
            self.assertEqual(
                (h.leds / (name + ':status') / 'trigger').read_text().strip(),
                'netdev')
        self.assertFalse(h.state.exists())


if __name__ == '__main__':
    unittest.main()
