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
