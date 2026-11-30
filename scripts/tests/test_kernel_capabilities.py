"""Fail closed when a required capability is silently dropped or expensive debugging enabled."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kernel_capabilities import REQUIRED, check_kernel_config


class KernelCapabilitiesTests(unittest.TestCase):
    def config(self, **changes):
        values = REQUIRED | changes
        return "\n".join(f"CONFIG_{name}={value}" if value != "n" else
                         f"# CONFIG_{name} is not set" for name, value in values.items()
                         if value is not None)

    def test_expected_configuration(self):
        self.assertEqual(len(check_kernel_config(self.config())), len(REQUIRED))

    def test_missing_required_option(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_IKCONFIG_PROC"):
            check_kernel_config(self.config(IKCONFIG_PROC=None))

    def test_disabled_accounting(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_IRQ_TIME_ACCOUNTING"):
            check_kernel_config(self.config(IRQ_TIME_ACCOUNTING="n"))

    def test_heavy_debugging(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_MEM_ALLOC_PROFILING"):
            check_kernel_config(self.config(MEM_ALLOC_PROFILING="y"))

    def test_unavailable_disabled_option(self):
        check_kernel_config(self.config(KASAN=None))

    def test_module_is_not_builtin(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_IKCONFIG"):
            check_kernel_config(self.config(IKCONFIG="m"))
