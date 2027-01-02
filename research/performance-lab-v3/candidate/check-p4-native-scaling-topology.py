"""Read the guest CPU topology for the fixed Ryzen Profile F."""

import json
import os
from pathlib import Path
import platform


CPU_ROOT = Path("/sys/devices/system/cpu")
FIXED = {
    "host_observer": (2,),
    "postgresql": (4,),
    "console_and_ng": (6,),
    "clock_control": (8,),
    "wire_compression": (10,),
    "wire_capture": (12,),
    "sip_capture": (14,),
    "sipp": (24, 26, 28, 30),
}
SBC = (16, 18, 20, 22)


def inspect(affinity, sibling_by_cpu):
    fixed_cpus = [cpu for cpus in FIXED.values() for cpu in cpus]
    selected = fixed_cpus + list(SBC)
    missing = set(selected) - affinity
    assigned = [sibling_by_cpu[cpu] for cpu in selected if cpu in affinity]
    core_count = len(set(assigned))
    fixed_groups = {sibling_by_cpu[cpu] for cpu in fixed_cpus if cpu in affinity}
    available_groups = set(sibling_by_cpu.values()) - fixed_groups
    disjoint = not missing and core_count == len(selected)
    return {
        "guest_affinity": sorted(affinity),
        "guest_smt_groups_by_cpu": sibling_by_cpu,
        "host_physical_placement_verified": False,
        "fixed_roles": FIXED,
        "sbc_roles": {"1x1": SBC[:1], "1x2": SBC[:2], "1x4": SBC},
        "missing_affinity_cpus": sorted(missing),
        "separate_guest_cores_for_current_roles": disjoint,
        "guest_smt_groups_available_for_sbc": sorted(available_groups),
        "eight_separate_guest_cores_with_fixed_roles": disjoint and len(available_groups) >= 8,
    }


def main():
    affinity = os.sched_getaffinity(0)
    sibling_by_cpu = {
        cpu: (CPU_ROOT / f"cpu{cpu}/topology/thread_siblings_list").read_text().strip()
        for cpu in sorted(affinity)
    }
    result = inspect(affinity, sibling_by_cpu)
    result["guest_kernel"] = platform.release()
    print(json.dumps(result, indent=2))
    return 0 if result["separate_guest_cores_for_current_roles"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
