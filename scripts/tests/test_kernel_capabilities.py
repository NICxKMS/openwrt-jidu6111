"""Fail closed when a required capability is silently dropped or expensive debugging enabled."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kernel_capabilities import REQUIRED, check_kernel_config, check_kernel_metadata


class KernelCapabilitiesTests(unittest.TestCase):
    def config(self, **changes):
        values = REQUIRED | changes
        return "\n".join(f"CONFIG_{name}={value}" if value != "n" else
                         f"# CONFIG_{name} is not set" for name, value in values.items()
                         if value is not None)

    def test_expected_configuration(self):
        self.assertEqual(len(check_kernel_config(self.config())), len(REQUIRED))

    def test_conflicting_or_duplicate_options_rejected(self):
        with self.assertRaisesRegex(ValueError, "Duplicate kernel option CONFIG_PSI"):
            check_kernel_config(self.config() + "\nCONFIG_PSI=n")

    def test_missing_required_option(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_IKCONFIG_PROC"):
            check_kernel_config(self.config(IKCONFIG_PROC=None))

    def test_disabled_accounting(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_IRQ_TIME_ACCOUNTING"):
            check_kernel_config(self.config(IRQ_TIME_ACCOUNTING="n"))

    def test_heavy_debugging(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_MEM_ALLOC_PROFILING_DEBUG"):
            check_kernel_config(self.config(MEM_ALLOC_PROFILING_DEBUG="y"))

    def test_unavailable_disabled_option(self):
        check_kernel_config(self.config(KASAN=None))

    def test_module_is_not_builtin(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_IKCONFIG"):
            check_kernel_config(self.config(IKCONFIG="m"))

    def test_profiling_must_not_activate_by_default(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_MEM_ALLOC_PROFILING_ENABLED_BY_DEFAULT"):
            check_kernel_config(self.config(MEM_ALLOC_PROFILING_ENABLED_BY_DEFAULT="y"))

    def test_profiling_is_excluded_from_normal_build(self):
        with self.assertRaisesRegex(ValueError, "CONFIG_MEM_ALLOC_PROFILING"):
            check_kernel_config(self.config(MEM_ALLOC_PROFILING="y"))

    def test_cake_and_ifb_modules_are_required(self):
        for name in ("NET_SCH_CAKE", "IFB", "NET_SCH_INGRESS", "NET_ACT_MIRRED"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                check_kernel_config(self.config(**{name: "n"}))

    def test_metadata_required_and_exact(self):
        info = {"resolved_kernel_config": self.config()}
        with self.assertRaisesRegex(ValueError, "metadata is missing"):
            check_kernel_metadata(info)
        info["kernel_capabilities"] = check_kernel_config(info["resolved_kernel_config"])
        check_kernel_metadata(info)
        info["kernel_capabilities"]["CONFIG_MEM_ALLOC_PROFILING"] = "y"
        with self.assertRaisesRegex(ValueError, "differs"):
            check_kernel_metadata(info)

    def test_metadata_missing_both_fields(self):
        with self.assertRaisesRegex(ValueError, "resolved_kernel_config, kernel_capabilities"):
            check_kernel_metadata({})

    def test_metadata_invalid_types(self):
        for info in (None, [], {"resolved_kernel_config": None, "kernel_capabilities": {}},
                     {"resolved_kernel_config": self.config(), "kernel_capabilities": []}):
            with self.subTest(info=info), self.assertRaises(ValueError):
                check_kernel_metadata(info)
