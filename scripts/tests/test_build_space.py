"""Exercise live reserve checks without filling the real disk."""
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

SCRIPT = Path(__file__).resolve().parents[1] / "build-space.py"
spec = importlib.util.spec_from_file_location("build_space", SCRIPT)
space = importlib.util.module_from_spec(spec)
spec.loader.exec_module(space)


class SpaceTests(unittest.TestCase):
    def test_reserve_is_configurable_but_not_disabled(self):
        with patch.dict(os.environ, {"JIDU6111_RESERVE_MIB": "512"}):
            self.assertEqual(space.reserve(), 512 * space.MIB)
        for value in ("0", "bad", "99999"):
            with patch.dict(os.environ, {"JIDU6111_RESERVE_MIB": value}):
                with self.assertRaises(ValueError):
                    space.reserve()

    def test_guard_uses_configured_ccache_and_skips_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree = root / "openwrt"
            tree.mkdir()
            config = tree / ".config"
            external = root / "external-cache"
            for text, expected in (
                ("# CONFIG_CCACHE is not set\n", []),
                ("CONFIG_CCACHE=y\n", [tree / ".ccache"]),
                ('CONFIG_CCACHE=y\nCONFIG_CCACHE_DIR=""\n', [tree / ".ccache"]),
                (f'CONFIG_CCACHE=y\nCONFIG_CCACHE_DIR="{external}"\n', [external]),
            ):
                config.write_text(text)
                self.assertEqual(space.openwrt_ccache(tree), expected)
            config.write_text('CONFIG_CCACHE=y\nCONFIG_CCACHE_DIR="relative"\n')
            with self.assertRaisesRegex(ValueError, "absolute"):
                space.openwrt_ccache(tree)

    def test_checks_bytes_and_inodes(self):
        for free, inodes in ((500, 10000), (2000, 100)):
            stat = Mock(f_bavail=free, f_frsize=space.MIB, f_files=100000, f_favail=inodes)
            with patch.object(space.os, "statvfs", return_value=stat):
                with self.assertRaisesRegex(RuntimeError, "Low disk space"):
                    space.check([Path("/")], 1536 * space.MIB)

    def test_preflight_refuses_without_launch(self):
        with patch.object(space, "check", side_effect=RuntimeError("low")), \
             patch.object(space.subprocess, "Popen") as spawn:
            with self.assertRaises(RuntimeError):
                space.run([Path("/")], ["true"], 1)
            spawn.assert_not_called()

    def test_low_space_interrupts_only_launched_group(self):
        with patch.object(space, "check", side_effect=[None, RuntimeError("low")]), \
             patch.object(space, "stop", wraps=space.stop) as stop:
            status = space.run([Path("/")], [sys.executable, "-c", "import time; time.sleep(30)"], 1)
            self.assertEqual(status, 1)
            self.assertEqual(stop.call_count, 1)
            self.assertIsNotNone(stop.call_args.args[0].poll())

    def test_exit_status_and_same_filesystem_dedup(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(len(space.filesystems([temp, Path(temp) / "not-yet"])), 1)
            self.assertEqual(space.run([Path(temp)], [sys.executable, "-c", "raise SystemExit(7)"], 1), 7)

    def test_signal_during_spawn_stops_the_new_child(self):
        original = subprocess.Popen
        def spawn(*args, **kwargs):
            child = original(*args, **kwargs)
            os.kill(os.getpid(), signal.SIGTERM)
            return child
        with patch.object(space, "check", return_value={}), \
             patch.object(space.subprocess, "Popen", side_effect=spawn), \
             patch.object(space, "stop", wraps=space.stop) as stop:
            self.assertEqual(space.run([Path("/")], [sys.executable, "-c", "import time; time.sleep(30)"], 1), 143)
            self.assertEqual(stop.call_count, 1)
            self.assertIsNotNone(stop.call_args.args[0].poll())

    def test_external_interrupt_stops_child(self):
        import time
        with tempfile.TemporaryDirectory() as temp:
            child = Path(temp) / "child.pid"
            launcher = (
                "import runpy, sys; m=runpy.run_path(sys.argv.pop(1)); "
                "m['run'].__globals__['check']=lambda paths, minimum: {}; "
                "raise SystemExit(m['main']())"
            )
            command = [sys.executable, "-c", launcher, str(SCRIPT), "--path", temp, "--", sys.executable,
                       "-c", "import os,sys,time; open(sys.argv[1],'w').write(str(os.getpid())); time.sleep(30)", str(child)]
            proc = subprocess.Popen(command, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 5
                while not child.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(child.exists())
                pid = int(child.read_text())
                proc.send_signal(signal.SIGTERM)
                self.assertEqual(proc.communicate(timeout=10)[0], None)
                self.assertEqual(proc.returncode, 143)
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


class BuildLogTests(unittest.TestCase):
    # Keep real subprocesses and pipe behavior, but do not depend on the
    # machine running the tests having the production free-space reserve.
    launcher = (
        "import runpy, sys; m=runpy.run_path(sys.argv.pop(1)); "
        "m['run'].__globals__['check']=lambda paths, minimum: {}; "
        "raise SystemExit(m['main']())"
    )

    def test_received_line_deltas_and_native_duration(self):
        import io
        output = io.StringIO()
        with patch.object(space.time, "monotonic", side_effect=[10.125, 12.625, 12.75, 13, 13.1]):
            log = space.BuildLog(10, output)
            log.feed(b"first\r")
            log.feed(b"\nsecond\n")
            log.feed(b"time: tools/demo/compile#0.12#0.04#2.00")
            log.finish()
        lines = output.getvalue().splitlines()
        self.assertIn("[+0.125s] [elapsed 0.125s] first", lines[0])
        self.assertIn("[+2.500s] [elapsed 2.625s] second", lines[1])
        self.assertIn("wall 2.00s; CPU user 0.12s, system 0.04s", lines[2])
        self.assertIn("parallel tasks overlap", lines[3])
        self.assertIn("2.00s  tools/demo/compile", lines[4])

    def test_streams_stdout_stderr_partial_line_and_exit_code(self):
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run(
                [sys.executable, "-c", self.launcher, str(SCRIPT), "--path", temp, "--", sys.executable, "-u", "-c",
                 "import sys; print('first'); print('error', file=sys.stderr); "
                 "sys.stdout.write('final partial'); sys.exit(7)"],
                capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 7, result.stderr)
            lines = result.stdout.splitlines()
            self.assertEqual(len(lines), 3, result.stdout)
            for line, message in zip(lines, ("first", "error", "final partial")):
                self.assertRegex(line, r"^\[.*\] \[\+\d+\.\d{3}s\] \[elapsed \d+\.\d{3}s\] " + message + "$")

    def test_large_output_drained_without_deadlock(self):
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run(
                [sys.executable, "-c", self.launcher, str(SCRIPT), "--path", temp, "--", sys.executable, "-c",
                 "for i in range(3000): print('x' * 100)"],
                capture_output=True, text=True, timeout=15, check=True)
            self.assertEqual(len(result.stdout.splitlines()), 3000)

    def test_continuous_inherited_pipe_writer_cannot_block_exit(self):
        with tempfile.TemporaryDirectory() as temp:
            child = """
import os, sys, time
if os.fork() == 0:
    end = time.monotonic() + 5
    try:
        while time.monotonic() < end:
            os.write(1, b"background\\n")
            time.sleep(0.01)
    except BrokenPipeError:
        pass
    os._exit(0)
else:
    print("parent done", flush=True)
    sys.exit(7)
"""
            result = subprocess.run(
                [sys.executable, "-c", self.launcher, str(SCRIPT), "--path", temp,
                 "--", sys.executable, "-u", "-c", child],
                capture_output=True, text=True, timeout=4, check=False)
            self.assertEqual(result.returncode, 7, result.stderr)
            self.assertIn("parent done", result.stdout)

    def test_post_exit_drain_deadline_even_when_pipe_always_ready(self):
        import io
        import contextlib
        child = Mock()
        child.poll.return_value = 7
        selector = Mock()
        selector.get_map.return_value = {1: True}
        selector.select.return_value = [(Mock(fd=1), None)]
        # Started, first exit observation, next iteration after the deadline.
        clock = iter([0.0, 0.1, 0.2, 1.2, 1.3])
        with patch.object(space, "check", return_value={}), \
             patch.object(space.subprocess, "Popen", return_value=child), \
             patch.object(space.selectors, "DefaultSelector", return_value=selector), \
             patch.object(space.os, "read", return_value=b"trailing output\n"), \
             patch.object(space.time, "monotonic", side_effect=lambda: next(clock)), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(space.run([Path("/")], ["fixture"], 1), 7)
        self.assertEqual(selector.select.call_count, 1)
