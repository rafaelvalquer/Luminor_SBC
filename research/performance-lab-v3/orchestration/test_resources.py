"""Regressões offline do inventário Linux e das reservas de recursos."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .resources import discover, parse_cpu_list, reserve_cpus, validate_memory


class ResourcesTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.sysfs = root / "cpu"
        self.proc = root / "proc"
        self.cgroup = root / "cgroup"
        self.affinity = {0, 2, 4, 6, 8, 10, 12, 14}

        self.write(self.proc / "self/cgroup", "0::/lab/worker\n")
        self.write(self.proc / "cpuinfo", "flags\t: fpu sse2\n")
        self.write(self.proc / "meminfo", "MemAvailable:   10000 kB\n")
        self.write(self.sysfs / "online", "0,2,4,6,8,10,12,14\n")
        self.write(self.cgroup / "lab/worker/cpuset.cpus.effective", "0,2,4,6,8,10,12,14\n")
        for package, core, cpus, cache in (
            (0, 3, (0, 4), "0,2,4,6"), (0, 4, (2, 6), "0,2,4,6"),
            (0, 7, (8, 12), "8,10,12,14"), (0, 8, (10, 14), "8,10,12,14"),
        ):
            for cpu in cpus:
                cpu_dir = self.sysfs / f"cpu{cpu}"
                self.write(cpu_dir / "topology/core_id", str(core))
                self.write(cpu_dir / "topology/physical_package_id", str(package))
                self.write(cpu_dir / "topology/thread_siblings_list", ",".join(map(str, cpus)))
                self.write(cpu_dir / "cache/index3/level", "3\n")
                self.write(cpu_dir / "cache/index3/shared_cpu_list", cache)

    @staticmethod
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def discover(self, **kwargs):
        opts = {
            "sysfs": self.sysfs, "proc": self.proc, "cgroup_root": self.cgroup,
            "affinity": self.affinity, "probe_lscpu": False,
        } | kwargs
        return discover(**opts)

    def test_parses_linux_cpu_lists(self):
        self.assertEqual(parse_cpu_list(" 0,2-4,7\n"), {0, 2, 3, 4, 7})
        for invalid in ("", "2-0", "2,", "-2", "2-3-4", "a"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_cpu_list(invalid)

    def test_reserves_noncontiguous_siblings_in_observed_cache_groups(self):
        info = self.discover()
        self.assertEqual(info["source"], "linux-native")
        self.assertTrue(info["physical_verified"])
        self.assertEqual(info["l3_groups"], [[0, 2, 4, 6], [8, 10, 12, 14]])
        self.assertEqual(info["cores"][0], {
            "package": 0, "core": 3, "threads": [0, 4], "eligible": True, "l3_shared": [0, 2, 4, 6],
        })
        self.assertEqual(reserve_cpus(info, [0, 10], require_physical=True), (0, 4, 10, 14))

    def test_virtual_topology_never_becomes_physical_with_explicit_limit(self):
        self.write(self.proc / "cpuinfo", "flags\t: fpu sse2 hypervisor\n")
        info = self.discover(core_limit=2)
        self.assertEqual(info["source"], "linux-guest")
        self.assertFalse(info["physical_verified"])
        self.assertEqual([entry["eligible"] for entry in info["cores"]], [True, True, False, False])
        self.assertEqual(reserve_cpus(info, [0, 2]), (0, 2, 4, 6))
        with self.assertRaisesRegex(ValueError, "física não comprovada"):
            reserve_cpus(info, [0], require_physical=True)
        with self.assertRaisesRegex(ValueError, "não está integralmente"):
            reserve_cpus(info, [8])

    def test_wsl_release_recognizes_the_guest_without_the_cpuid_hypervisor_flag(self):
        self.write(self.proc / "sys/kernel/osrelease", "6.6.112.1-microsoft-standard-WSL2\n")
        info = self.discover()
        self.assertEqual(info["source"], "linux-guest")
        self.assertFalse(info["physical_verified"])

    def test_effective_affinity_requires_the_whole_core_to_be_reservable(self):
        self.write(self.cgroup / "lab/cpuset.cpus.effective", "0,4,6\n")
        info = self.discover(affinity={0, 2, 6, 8})
        self.assertEqual(info["allowed_cpus"], [0, 6])
        for cpu in (0, 6):
            with self.subTest(cpu=cpu), self.assertRaisesRegex(ValueError, "não está integralmente"):
                reserve_cpus(info, [cpu])
        with self.assertRaisesRegex(ValueError, "fora da afinidade efetiva"):
            reserve_cpus(info, [2])

    def test_nested_cpu_and_memory_limits_include_ancestors(self):
        self.write(self.cgroup / "cpu.max", "max 100000\n")
        self.write(self.cgroup / "lab/cpu.max", "150000 100000\n")
        self.write(self.cgroup / "lab/worker/cpu.max", "400000 100000\n")
        self.write(self.cgroup / "lab/memory.max", "2000000\n")
        self.write(self.cgroup / "lab/memory.current", "1900000\n")
        self.write(self.cgroup / "lab/worker/memory.max", "1000000\n")
        self.write(self.cgroup / "lab/worker/memory.current", "250000\n")
        info = self.discover()
        self.assertEqual(info["cpu_quota"], 1.5)
        self.assertEqual(info["memory_limit_bytes"], 1000000)
        self.assertEqual(info["available_memory_bytes"], 100000)
        self.assertEqual(reserve_cpus(info, [0]), (0, 4))
        with self.assertRaisesRegex(ValueError, "quota"):
            reserve_cpus(info, [0, 2])
        validate_memory(info, 40000, 60000)
        with self.assertRaisesRegex(ValueError, "memória insuficiente"):
            validate_memory(info, 40001, 60000)

    def test_delegated_cgroup_uses_target_ancestors_and_inherited_affinity(self):
        worker = self.cgroup / "lab/worker"
        target = self.cgroup / "lab/delegated/leaf"
        self.write(target / "cgroup.procs", "")
        self.write(worker / "cpuset.cpus.effective", "0,4,6,8,10,12\n")
        self.write(target.parent / "cpuset.cpus.effective", "0,2,4,6,12\n")
        self.write(target / "cpuset.cpus.effective", "0,2,4,6,8,12\n")

        self.write(worker / "cpu.max", "50000 100000\n")
        self.write(worker / "memory.max", "3000\n")
        self.write(worker / "memory.current", "2000\n")
        self.write(target.parent / "cpu.max", "150000 100000\n")
        self.write(target / "cpu.max", "200000 100000\n")
        self.write(target.parent / "memory.high", "800000\n")
        self.write(target.parent / "memory.current", "700000\n")
        self.write(target / "memory.max", "750000\n")
        self.write(target / "memory.current", "10000\n")

        info = self.discover(delegated_cgroup=target)
        self.assertEqual(info["allowed_cpus"], [0, 4, 6, 12])
        self.assertEqual(info["cpu_quota"], 1.5)
        self.assertEqual(info["memory_limit_bytes"], 750000)
        self.assertEqual(info["memory_high_bytes"], 800000)
        self.assertEqual(info["available_memory_bytes"], 100000)
        self.assertEqual(info["cgroup"]["membership"], "/lab/worker")
        self.assertEqual(info["cgroup"]["delegated_path"], str(target.resolve()))
        self.assertEqual(reserve_cpus(info, [0]), (0, 4))
        with self.assertRaisesRegex(ValueError, "não está integralmente"):
            reserve_cpus(info, [6])
        with self.assertRaisesRegex(ValueError, "quota de CPU"):
            reserve_cpus(info, [0, 4])

    def test_rejects_delegated_directory_outside_cgroup_and_missing_control(self):
        outside = self.cgroup.with_name("outside")
        self.write(outside / "cgroup.procs", "")
        with self.assertRaisesRegex(ValueError, "fora da hierarquia"):
            self.discover(delegated_cgroup=outside)
        with self.assertRaisesRegex(ValueError, "absoluto"):
            self.discover(delegated_cgroup=Path("lab/worker"))
        with self.assertRaisesRegex(ValueError, "indisponível"):
            self.discover(delegated_cgroup=self.cgroup / "missing")
        with self.assertRaisesRegex(ValueError, "sem cgroup.procs"):
            self.discover(delegated_cgroup=self.cgroup / "lab/worker")

    def test_rejects_symlink_to_delegated_directory_outside_the_mount(self):
        outside = self.cgroup.with_name("outside")
        self.write(outside / "cgroup.procs", "")
        link = self.cgroup / "alias"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("ambiente sem permissão para criar symlink de fixture")
        with self.assertRaisesRegex(ValueError, "fora da hierarquia"):
            self.discover(delegated_cgroup=link)

    def test_empty_effective_mask_in_delegate_blocks_launch(self):
        target = self.cgroup / "lab/delegated"
        self.write(target / "cgroup.procs", "")
        self.write(target / "cpuset.cpus.effective", "\n")
        with self.assertRaisesRegex(ValueError, "nenhuma CPU efetiva"):
            self.discover(delegated_cgroup=target)

    def test_memory_preflight_respects_reclaim_threshold(self):
        self.write(self.cgroup / "lab/memory.max", "1000000\n")
        self.write(self.cgroup / "lab/memory.high", "800000\n")
        self.write(self.cgroup / "lab/memory.current", "750000\n")
        info = self.discover()
        self.assertEqual(info["memory_limit_bytes"], 1000000)
        self.assertEqual(info["memory_high_bytes"], 800000)
        self.assertEqual(info["available_memory_bytes"], 50000)
        with self.assertRaisesRegex(ValueError, "memória insuficiente"):
            validate_memory(info, 50001)

    def test_discovers_the_real_mount_path_and_hierarchy(self):
        self.write(self.proc / "self/mountinfo",
                   f"12 7 0:3 / {self.cgroup.as_posix()} rw - cgroup2 cgroup2 rw\n")
        info = self.discover(cgroup_root=None)
        self.assertEqual(info["cgroup"], {"membership": "/lab/worker", "mount_root": "/"})
        self.assertEqual(info["available_memory_bytes"], 10000 * 1024)

    def test_rejects_divergent_smt_or_l3_inventory(self):
        self.write(self.sysfs / "cpu4/topology/thread_siblings_list", "4")
        with self.assertRaisesRegex(ValueError, "divergente entre irmãos"):
            self.discover()
        self.write(self.sysfs / "cpu4/topology/thread_siblings_list", "0,4")
        self.write(self.sysfs / "cpu0/cache/index3/shared_cpu_list", "0,4,8,12")
        self.write(self.sysfs / "cpu4/cache/index3/shared_cpu_list", "0,4,8,12")
        with self.assertRaisesRegex(ValueError, "grupos L3 sobrepostos"):
            self.discover()

    def test_rejects_invalid_resource_requests(self):
        info = self.discover()
        for cpus in ([], [0, 0], [True], [-1]):
            with self.subTest(cpus=cpus), self.assertRaises(ValueError):
                reserve_cpus(info, cpus)
        with self.assertRaisesRegex(ValueError, "não negativos"):
            validate_memory(info, 0, -1)
        with self.assertRaisesRegex(ValueError, "inteiro e positivo"):
            self.discover(core_limit=True)


if __name__ == "__main__":
    unittest.main()
