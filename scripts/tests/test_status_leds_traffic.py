"""WAN traffic sampling: RAM-only counter state and resource-budget tests."""
import os
from pathlib import Path
import select
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "sources/supplements/status-leds/files/status-leds"
PKG = ROOT / "sources/supplements/status-leds"


class InProcessWanSampler(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.net = self.root / "net"
        self.device = self.net / "wan0" / "statistics"
        self.device.mkdir(parents=True)
        self.up = self.root / "up"
        self.dev = self.root / "dev"
        self.fail_flag = self.root / "fail"
        self.uptime = self.root / "uptime"
        self.up.write_text("true\n")
        self.dev.write_text("wan0\n")
        self.fail_flag.write_text("0\n")
        self.configure(100, 0, 0)
        self.add_script("ubus", """#!/bin/sh
[ "$(cat "$MOCK_DIR/fail")" = 1 ] && exit 1
printf '{}\\n'
""")
        self.add_script("jsonfilter", """#!/bin/sh
case "$2" in
  '@.up') cat "$MOCK_DIR/up";;
  '@.l3_device') cat "$MOCK_DIR/dev";;
  *) exit 1;;
esac
""")
        src = ENGINE.read_text()
        a = src.index("traffic_uint() {")
        b = src.index("observe() {", a)
        sampler = src[a:b]
        sampler = sampler.replace("/sys/class/net", str(self.net))
        sampler = sampler.replace("/proc/uptime", str(self.uptime))
        runner = self.root / "runner"
        runner.write_text(
            "#!/bin/sh\n"
            "export LC_ALL=C\n"
            f"PATH={self.bin}:/usr/bin:/bin\n"
            + sampler +
            """
traffic_prev_dev=''
traffic_prev_time=''
traffic_prev_rx=''
traffic_prev_tx=''
traffic_polled=0
traffic_available=0
traffic_rx_kbps=0
traffic_tx_kbps=0
traffic_total_kbps=0
while IFS= read -r action; do
    case "$action" in
        sample)
            traffic_polled=0
            traffic_available=0
            sample_wan_traffic || :
            if [ "$traffic_available" = 1 ]; then
                printf 'ok %s %s %s\\n' "$traffic_rx_kbps" "$traffic_tx_kbps" "$traffic_total_kbps"
            else
                echo unknown
            fi;;
        *) echo invalid;;
    esac
done
""")
        runner.chmod(0o700)
        self.proc = subprocess.Popen(
            ["/bin/sh", str(runner)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1,
            env=dict(os.environ, MOCK_DIR=str(self.root)))
        self.addCleanup(self.close)
        self.initial_pid = self.proc.pid

    def add_script(self, name, content):
        p = self.bin / name
        p.write_text(content)
        p.chmod(0o700)

    def configure(self, second, rx, tx, interface="wan0"):
        d = self.net / interface / "statistics"
        d.mkdir(parents=True, exist_ok=True)
        (d / "rx_bytes").write_text(f"{rx}\n")
        (d / "tx_bytes").write_text(f"{tx}\n")
        self.uptime.write_text(f"{second}.45 0.0\n")

    def sample(self):
        self.assertIsNone(self.proc.poll(), "sampler process exited")
        self.proc.stdin.write("sample\n")
        self.proc.stdin.flush()
        readable, _, _ = select.select([self.proc.stdout], [], [], 3)
        self.assertTrue(readable, "sampler did not answer within 3s")
        return self.proc.stdout.readline().strip()

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)
        self.proc.stdout.close()
        self.proc.stderr.close()

    def test_initial_is_unknown_and_no_file(self):
        self.assertEqual(self.sample(), "unknown")
        self.assertEqual(list(self.root.glob("**/traffic-*.previous")), [])

    def test_rx_tx_combined_and_15_mbps(self):
        self.assertEqual(self.sample(), "unknown")
        self.configure(105, 10_000_000, 1_250_000)
        self.assertEqual(self.sample(), "ok 16000 2000 18000")

    def test_above_100_mbps(self):
        self.sample()
        self.configure(105, 63_125_000, 0)
        self.assertEqual(self.sample(), "ok 101000 0 101000")

    def test_zero_interval_then_recovery(self):
        self.sample()
        self.configure(100, 10_000_000, 0)
        self.assertEqual(self.sample(), "unknown")
        self.configure(105, 20_000_000, 0)
        self.assertEqual(self.sample(), "ok 16000 0 16000")

    def test_counter_reset_then_recovery(self):
        self.configure(100, 100_000, 100_000)
        self.sample()
        self.configure(105, 0, 0)
        self.assertEqual(self.sample(), "unknown")
        self.configure(110, 10_000_000, 0)
        self.assertEqual(self.sample(), "ok 16000 0 16000")

    def test_wan_down_requires_two_new_samples(self):
        self.sample()
        self.up.write_text("false\n")
        self.assertEqual(self.sample(), "unknown")
        self.up.write_text("true\n")
        self.configure(105, 10_000_000, 0)
        self.assertEqual(self.sample(), "unknown")
        self.configure(110, 20_000_000, 0)
        self.assertEqual(self.sample(), "ok 16000 0 16000")

    def test_device_change_requires_new_window(self):
        self.sample()
        self.dev.write_text("wan1\n")
        self.configure(105, 100_000, 0, interface="wan1")
        self.assertEqual(self.sample(), "unknown")
        self.configure(110, 10_100_000, 0, interface="wan1")
        self.assertEqual(self.sample(), "ok 16000 0 16000")

    def test_stale_sample_unknown(self):
        self.sample()
        self.configure(400, 100_000_000, 0)
        self.assertEqual(self.sample(), "unknown")

    def test_invalid_counter_and_ubus_are_unknown(self):
        self.sample()
        self.configure(105, "NaN", 0)
        self.assertEqual(self.sample(), "unknown")
        self.fail_flag.write_text("1\n")
        self.assertEqual(self.sample(), "unknown")
        self.fail_flag.write_text("0\n")
        self.configure(110, 10_000_000, 0)
        self.assertEqual(self.sample(), "unknown")

    def test_invalid_device_and_missing_stats_are_unknown(self):
        self.sample()
        self.dev.write_text("../escape\n")
        self.assertEqual(self.sample(), "unknown")
        self.dev.write_text("notpresent\n")
        self.assertEqual(self.sample(), "unknown")

    def test_invalid_up_status_does_not_match(self):
        self.sample()
        self.up.write_text("unexpected\n")
        self.assertEqual(self.sample(), "unknown")

    def test_no_resource_accumulation_across_80_samples(self):
        def rss_kb():
            p = Path(f"/proc/{self.proc.pid}/status")
            if not p.exists():
                self.skipTest("Linux procfs needed for RSS measurement")
            for line in p.read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
            self.skipTest("VmRSS unavailable")
        def fd_count():
            return len(list(Path(f"/proc/{self.proc.pid}/fd").iterdir()))
        # Allow /bin/sh's initial libraries and buffers to fault into RAM
        # before measuring *growth*, rather than treating startup RSS as leak.
        self.assertEqual(self.sample(), "unknown")
        self.configure(105, 10_000_000, 1_000_000)
        self.assertEqual(self.sample(), "ok 16000 1600 17600")
        initial_rss, initial_fd = rss_kb(), fd_count()
        for i in range(2, 82):
            self.configure(100 + 5*i, i * 10_000_000, i * 1_000_000)
            result = self.sample()
            self.assertEqual(result, "ok 16000 1600 17600")
        self.assertEqual(self.proc.pid, self.initial_pid)
        self.assertLessEqual(rss_kb() - initial_rss, 1024)
        self.assertEqual(fd_count(), initial_fd)
        children = Path(f"/proc/{self.proc.pid}/task/{self.proc.pid}/children")
        if children.exists():
            self.assertEqual(children.read_text().strip(), "")
        self.assertFalse(list(self.root.glob("**/traffic-*.previous")))
        self.assertFalse(list(self.root.glob("**/traffic-*.current")))

    def test_no_network_test_or_history(self):
        code = ENGINE.read_text()
        block = code[code.index("sample_wan_traffic() {"):code.index("observe() {")]
        for bad in ("curl ", "ping ", "/etc/crontabs", ".previous", "/var/run/status-leds",
                    "sleep ", "$(cat ", "$(awk ", "$(sed "):
            self.assertNotIn(bad, block)
        self.assertIn("IFS= read -r rx", block)
        self.assertIn("IFS= read -r tx", block)
        self.assertNotIn("wan-traffic", (PKG / "Makefile").read_text())


class TrafficRuleIntegration(unittest.TestCase):
    def setUp(self):
        from test_status_leds_advanced import StatusLEDAdvanced
        self.h = StatusLEDAdvanced("test_both_services_solid_green")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.calls = self.h.p / "calls"
        script = self.h.script.read_text()
        a = script.index("sample_wan_traffic() {")
        b = script.index("observe() {", a)
        script = script[:a] + (
            "sample_wan_traffic() {\n"
            " traffic_polled=1\n"
            f" printf 'x\\n' >> '{self.calls}'\n"
            " traffic_available=0\n"
            ' [ "$MOCK_RATE_FAIL" = true ] && return 1\n'
            ' traffic_rx_kbps="$MOCK_RX"\n'
            ' traffic_tx_kbps="$MOCK_TX"\n'
            ' traffic_total_kbps="$MOCK_TOTAL"\n'
            " traffic_available=1\n"
            "}\n"
        ) + script[b:]
        self.h.script.write_text(script)
        self.prepare_rule("wan:rx", 15)

    def prepare_rule(self, target, expected):
        import re
        s = self.h.functions.read_text()
        if "cond_agh:kind) _value=traffic;;" not in s:
            s = s.replace(
                "cond_agh:kind|cond_auto:kind|cond_not_agh:kind|cond_not_auto:kind) _value=service;;",
                "cond_agh:kind) _value=traffic;;\n"
                "        cond_auto:kind|cond_not_agh:kind|cond_not_auto:kind) _value=service;;")
            s = s.replace(
                "cond_agh:target|cond_not_agh:target) _value=adguardhome;;",
                "cond_agh:target) _value=wan:rx;;\n"
                "        cond_not_agh:target) _value=adguardhome;;")
            s = s.replace(
                "cond_agh:operator|cond_auto:operator|cond_not_agh:operator|cond_not_auto:operator) _value=eq;;",
                "cond_agh:operator) _value=gt;;\n"
                "        cond_auto:operator|cond_not_agh:operator|cond_not_auto:operator) _value=eq;;")
            s = s.replace(
                "cond_agh:expected|cond_auto:expected|cond_not_agh:expected|cond_not_auto:expected) _value=1;;",
                "cond_agh:expected) _value=15;;\n"
                "        cond_auto:expected|cond_not_agh:expected|cond_not_auto:expected) _value=1;;")
        s = re.sub(r"cond_agh:target\) _value=[^;]*;;",
                   f"cond_agh:target) _value={target};;", s)
        s = re.sub(r"cond_agh:expected\) _value=[^;]*;;",
                   f"cond_agh:expected) _value={expected};;", s)
        self.h.functions.write_text(s)

    def run_rule(self, rx="16000", tx="1000", total="17000", fail="false"):
        with patch.dict(os.environ, dict(MOCK_RX=rx, MOCK_TX=tx,
                                        MOCK_TOTAL=total, MOCK_RATE_FAIL=fail)):
            return self.h.check("true", "true")

    def test_download_over_15_mbps(self):
        r = self.run_rule()
        self.assertEqual(r["green"]["mode"], "solid:250:750")
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)

    def test_download_below_threshold(self):
        self.assertEqual(self.run_rule(rx="14999")["green"]["mode"], "off:250:750")

    def test_upload_direction(self):
        self.prepare_rule("wan:tx", 15)
        self.assertEqual(self.run_rule(rx="2000", tx="16000")["green"]["mode"], "solid:250:750")

    def test_combined_over_100_mbps(self):
        self.prepare_rule("wan:total", 100)
        self.assertEqual(self.run_rule(rx="80000", tx="21000", total="101000")
                         ["green"]["mode"], "solid:250:750")

    def test_leading_zero_threshold_rejected(self):
        self.prepare_rule("wan:rx", "015")
        self.assertEqual(self.run_rule()["green"]["mode"], "off:250:750")

    def test_unknown_direction_does_not_poll(self):
        self.prepare_rule("lan:rx", 15)
        self.assertEqual(self.run_rule()["green"]["mode"], "off:250:750")
        self.assertFalse(self.calls.exists())

    def test_failed_sample_does_not_match(self):
        self.assertEqual(self.run_rule(fail="true")["green"]["mode"], "off:250:750")

    def test_no_traffic_rules_no_sampling(self):
        from test_status_leds_advanced import StatusLEDAdvanced
        h = StatusLEDAdvanced("test_both_services_solid_green")
        h.setUp()
        self.addCleanup(h.doCleanups)
        script = h.script.read_text()
        a, b = script.index("sample_wan_traffic() {"), script.index("observe() {")
        marker = h.p / "unexpected"
        h.script.write_text(
            script[:a] +
            "sample_wan_traffic() {\n"
            f"  echo unexpected > '{marker}'\n"
            "}\n" + script[b:])
        h.check("true", "true")
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
