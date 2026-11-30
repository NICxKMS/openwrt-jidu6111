"""Compile and exercise the exact helper code added by the local procd patch."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATCH = ROOT / "sources/openwrt/package/system/procd/patches/900-service-memory-accounting-opt-in.patch"


class ProcdMemoryTests(unittest.TestCase):
    def test_opt_in_controller_write_and_failure_paths(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A native C compiler is required for the procd regression")
        lines = PATCH.read_text().splitlines()
        added = "\n".join(line[1:] for line in lines
                          if line.startswith("+") and not line.startswith("+++"))
        start = added.index("static int\ninstance_enable_memory")
        end = added.index("\n\t/* Accounting is best effort", start)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "procd_memory_helpers.h").write_text(added[start:end] + "\n")
            binary = directory / "test"
            subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-I", temporary, str(Path(__file__).with_name("procd_memory_harness.c")),
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
