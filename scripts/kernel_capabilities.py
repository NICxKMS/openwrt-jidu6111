#!/usr/bin/env python3
"""Validate the actual JIDU6111 Linux configuration, not merely OpenWrt requests."""
import argparse
from pathlib import Path

# Both radio images share the same kernel configuration and ABI.
REQUIRED = {
    **dict.fromkeys((
        "PROC_FS", "SYSFS", "PROC_PAGE_MONITOR", "VM_EVENT_COUNTERS",
        "PSI", "TICK_CPU_ACCOUNTING", "IRQ_TIME_ACCOUNTING", "CPU_FREQ_STAT",
        "CGROUPS", "CGROUP_CPUACCT", "CGROUP_SCHED", "MEMCG", "BLK_CGROUP",
        "CGROUP_PIDS", "SLUB_DEBUG", "IKCONFIG", "IKCONFIG_PROC", "KALLSYMS",
        "TASKSTATS", "TASK_DELAY_ACCT", "TASK_XACCT", "TASK_IO_ACCOUNTING",
        "SCHEDSTATS", "SCHED_INFO", "RPS", "XPS", "DEBUG_FS",
    ), "y"),
    "SMP": "y",
    "NET_SCH_CAKE": "m",
    "NET_SCH_INGRESS": "m",
    "NET_ACT_MIRRED": "m",
    "IFB": "m",
    "NF_CONNTRACK": "m",
    "NF_CONNTRACK_PROCFS": "y",
    "THERMAL": "y",
    "PSI_DEFAULT_DISABLED": "n",
    "MEMCG_V1": "n",
    "SLUB_DEBUG_ON": "n",
    "MEM_ALLOC_PROFILING": "n",
    "MEM_ALLOC_PROFILING_ENABLED_BY_DEFAULT": "n",
    "MEM_ALLOC_PROFILING_DEBUG": "n",
    "PAGE_OWNER": "n",
    "KASAN": "n",
    "KCSAN": "n",
    "KFENCE": "n",
    "LOCKDEP": "n",
    "DEBUG_PAGEALLOC": "n",
    "ZRAM_MEMORY_TRACKING": "n",
    "PERF_EVENTS": "n",
}


def check_kernel_config(text):
    config = {}
    for line in text.splitlines():
        if line.startswith("CONFIG_") and "=" in line:
            name, value = line.removeprefix("CONFIG_").split("=", 1)
        elif line.startswith("# CONFIG_") and line.endswith(" is not set"):
            name, value = line[9:-11], "n"
        else:
            continue
        if name in config:
            raise ValueError(f"Duplicate kernel option CONFIG_{name}")
        config[name] = value
    failures = [
        f"CONFIG_{name}: expected {expected}, got {config.get(name, 'absent')}"
        for name, expected in REQUIRED.items()
        if config.get(name, "n" if expected == "n" else "absent") != expected
    ]
    if failures:
        raise ValueError("Kernel capability contract failed:\n" + "\n".join(failures))
    return {f"CONFIG_{name}": expected for name, expected in REQUIRED.items()}


def check_kernel_metadata(info):
    """Require the capability contract in every newly verified artifact set."""
    if not isinstance(info, dict):
        raise ValueError("Build information must be an object")
    required_fields = ("resolved_kernel_config", "kernel_capabilities")
    missing = [field for field in required_fields if field not in info]
    if missing:
        raise ValueError("Kernel capability metadata is missing: " + ", ".join(missing))
    if not isinstance(info["resolved_kernel_config"], str) or not isinstance(info["kernel_capabilities"], dict):
        raise ValueError("Kernel capability metadata has invalid types")
    if check_kernel_config(info["resolved_kernel_config"]) != info["kernel_capabilities"]:
        raise ValueError("Kernel capability metadata differs from the resolved configuration")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    print(f"Verified {len(check_kernel_config(args.config.read_text()))} kernel capability assertions.")
