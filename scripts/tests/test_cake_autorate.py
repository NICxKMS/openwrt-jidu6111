import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

RECIPE = Path(__file__).resolve().parents[2] / 'sources/supplements/cake-autorate'


class CakeRecipe(unittest.TestCase):
    def test_stat_runtime_dependency(self):
        # The target's BusyBox has no stat applet; it is not a base package.
        makefile = (RECIPE / 'Makefile').read_text()
        depends = next(line.split(':=', 1)[1].split() for line in makefile.splitlines()
                       if line.strip().startswith('DEPENDS:='))
        self.assertIn('+coreutils-stat', depends)

    def test_health_cron_hooks_reload_an_already_running_daemon(self):
        makefile = (RECIPE / 'Makefile').read_text()
        postinst = makefile.split('define Package/cake-autorate/postinst', 1)[1].split('endef', 1)[0]
        postrm = makefile.split('define Package/cake-autorate/postrm', 1)[1].split('endef', 1)[0]
        for section in (postinst, postrm):
            self.assertIn('/etc/init.d/cron status', section)
            self.assertIn('/etc/init.d/cron restart', section)
            self.assertIn('nicx-cake-autorate-health-v1', section)


class CakeLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.lib = self.root / 'lib'
        self.lib.mkdir()
        self.profile = self.root / 'config.primary.sh'
        self.profile.write_text('ul_if=wan\ndl_if=ifb4wan\n')
        (self.lib / 'defaults.sh').write_text(
            'pinger_binary=fping\nadjust_dl_shaper_rate=1\nadjust_ul_shaper_rate=1\n'
            + ''.join(f'{b}_{d}_shaper_rate_kbps={n}\n'
                      for d in ('dl', 'ul') for b, n in (('min', 5000), ('base', 20000), ('max', 80000))))
        self.script(self.lib / 'cake-autorate.sh', '''#!/bin/bash
echo child >> "$TRACE"
if [[ $MODE == running ]]; then
  trap 'echo stopped >> "$TRACE"; exit 0' TERM
  while :; do /bin/sleep 0.05; done
fi
if [[ $MODE == replaced ]]; then touch "$CHANGED"; fi
exit 1
''')
        self.script(self.bin / 'uci', '''#!/bin/bash
case "$3" in
cake-autorate.primary.enabled) echo "$ENABLED";;
cake-autorate.primary.sqm_section) echo queue1;;
cake-autorate.primary.network) echo wan;;
sqm.queue1) echo queue;;
sqm.queue1.enabled) if [[ $MODE == sqm_off ]]; then echo 0; else echo 1; fi;;
sqm.queue1.interface) echo wan;;
sqm.queue1.qdisc) echo cake;;
sqm.queue1.upload) echo 20000;;
sqm.queue1.download) echo 30000;;
*) exit 1;;
esac
''')
        self.script(self.bin / 'ubus', '''#!/bin/bash
if [[ -e $NET_DOWN ]]; then
  echo '{"up":false,"device":"wan","l3_device":"wan"}'
  exit 0
fi
case "$MODE" in
net_wrong) echo '{"up":true,"device":"wrong","l3_device":"wrong"}';;
net_down) echo '{"up":false,"device":"wan","l3_device":"wan"}';;
*) echo '{"up":true,"device":"wan","l3_device":"wan"}';;
esac
''')
        self.script(self.bin / 'jsonfilter', '''#!/usr/bin/python3
import sys, json
value = json.loads(sys.argv[2]).get(sys.argv[4][2:])
if value is not None:
    print(str(value).lower() if isinstance(value, bool) else value)
else:
    sys.exit(1)
''')
        self.script(self.bin / 'tc', '''#!/bin/bash
case "$1 $2" in
"qdisc show")
  kind=cake
  [[ $MODE != mq ]] || kind=mq
  h=8001:
  [[ ! -e $CHANGED ]] || h=8002:
  echo "qdisc $kind $h root refcnt 2"
  ;;
"-p filter")
  echo 'mirred (Egress Redirect to device ifb4wan) stolen'
  if [[ $MODE == ambiguous ]]; then echo 'mirred (Egress Redirect to device ifb4other) stolen'; fi
  ;;
"qdisc change") echo "$*" >> "$TRACE";;
*) exit 1;;
esac
''')
        self.script(self.bin / 'sleep', '#!/bin/sh\nexit 0\n')
        # Only the private test copy uses mocks. Production has fixed paths.
        text = (RECIPE / 'files/run').read_text()
        text = text.replace('export PATH=/usr/sbin:/usr/bin:/sbin:/bin',
                            f'export PATH={self.bin}:/usr/bin:/bin')
        text = text.replace('export CAKE_AUTORATE_SCRIPT_PREFIX=/usr/lib/cake-autorate',
                            f'export CAKE_AUTORATE_SCRIPT_PREFIX={self.lib}')
        self.lock_dir = self.root / 'run-dir'
        self.lock_dir.mkdir(mode=0o700)
        text = text.replace('lock_dir=/var/run', f'lock_dir={self.lock_dir}')
        self.runfile = self.root / 'run'
        self.runfile.write_text(text)
        self.trace = self.root / 'trace'

    def script(self, path, text):
        path.write_text(text)
        path.chmod(0o755)

    def env(self, mode, enabled='1'):
        return dict(os.environ, MODE=mode, ENABLED=enabled, TRACE=str(self.trace),
                    CHANGED=str(self.root / 'changed'), NET_DOWN=str(self.root / 'net-down'))

    def run_case(self, mode, enabled='1'):
        return subprocess.run(['/bin/bash', str(self.runfile), str(self.profile)],
                              env=self.env(mode, enabled), capture_output=True, text=True, timeout=5)

    def events(self):
        return self.trace.read_text().splitlines() if self.trace.exists() else []

    def test_disabled_no_controller(self):
        self.assertEqual(self.run_case('ok', '0').returncode, 0)
        self.assertEqual(self.events(), [])

    def test_mq_rejected(self):
        self.assertNotEqual(self.run_case('mq').returncode, 0)
        self.assertEqual(self.events(), [])

    def test_ambiguous_redirect_rejected(self):
        self.assertNotEqual(self.run_case('ambiguous').returncode, 0)
        self.assertEqual(self.events(), [])

    def test_wrong_network_rejected(self):
        for mode in ('net_wrong', 'net_down', 'sqm_off'):
            with self.subTest(mode=mode):
                self.assertNotEqual(self.run_case(mode).returncode, 0)
                self.assertEqual(self.events(), [])

    def test_single_direction_restore(self):
        with self.profile.open('a') as f:
            f.write('adjust_dl_shaper_rate=0\n')
        self.assertNotEqual(self.run_case('ok').returncode, 0)
        self.assertEqual(self.events(), ['child',
                         'qdisc change dev wan root handle 8001: cake bandwidth 20000Kbit'])

    def test_bad_bounds(self):
        with self.profile.open('a') as f:
            f.write('min_dl_shaper_rate_kbps=90000\n')
        self.assertNotEqual(self.run_case('ok').returncode, 0)
        self.assertEqual(self.events(), [])

    def test_child_failure_restores_rates(self):
        self.assertNotEqual(self.run_case('ok').returncode, 0)
        self.assertEqual(self.events(), ['child',
                         'qdisc change dev wan root handle 8001: cake bandwidth 20000Kbit',
                         'qdisc change dev ifb4wan root handle 8001: cake bandwidth 30000Kbit'])

    def test_replaced_queue_not_touched(self):
        self.assertNotEqual(self.run_case('replaced').returncode, 0)
        self.assertEqual(self.events(), ['child'])

    def test_stop_waits_and_restores(self):
        proc = subprocess.Popen(['/bin/bash', str(self.runfile), str(self.profile)],
                                env=self.env('running'), stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if self.events(): break
                time.sleep(0.02)
            self.assertEqual(self.events(), ['child'])
            proc.terminate()
            self.assertEqual(proc.wait(timeout=5), 0)
            self.assertEqual(self.events(), ['child', 'stopped',
                             'qdisc change dev wan root handle 8001: cake bandwidth 20000Kbit',
                             'qdisc change dev ifb4wan root handle 8001: cake bandwidth 30000Kbit'])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_link_down_stop_leaves_queues_untouched(self):
        proc = subprocess.Popen(['/bin/bash', str(self.runfile), str(self.profile)],
                                env=self.env('running'), stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if self.events(): break
                time.sleep(0.02)
            self.assertEqual(self.events(), ['child'])
            (self.root / 'net-down').touch()
            proc.terminate()
            self.assertEqual(proc.wait(timeout=5), 0)
            self.assertEqual(self.events(), ['child', 'stopped'])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_duplicate_start_rejected(self):
        proc = subprocess.Popen(['/bin/bash', str(self.runfile), str(self.profile)],
                                env=self.env('running'), stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if self.events(): break
                time.sleep(0.02)
            self.assertEqual(self.events(), ['child'])
            duplicate = self.run_case('ok')
            self.assertNotEqual(duplicate.returncode, 0)
            self.assertIn('instance lock', duplicate.stderr)
            self.assertEqual(self.events(), ['child'])
            proc.terminate()
            self.assertEqual(proc.wait(timeout=5), 0)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)

    def test_unsafe_lock_directory_rejected(self):
        self.lock_dir.chmod(0o777)
        result = self.run_case('ok')
        self.assertIn('unsafe instance lock directory', result.stderr)
        self.assertEqual(self.events(), [])

    def test_symlink_lock_rejected_without_writing_target(self):
        target = self.root / 'target'
        target.write_text('preserve')
        (self.lock_dir / 'cake-autorate-primary.lock').symlink_to(target)
        result = self.run_case('ok')
        self.assertIn('unsafe instance lock file', result.stderr)
        self.assertEqual(target.read_text(), 'preserve')
        self.assertEqual(self.events(), [])

    def test_writable_profile_rejected(self):
        self.profile.chmod(0o666)
        self.assertNotEqual(self.run_case('ok').returncode, 0)
        self.assertEqual(self.events(), [])


if __name__ == '__main__':
    unittest.main()
