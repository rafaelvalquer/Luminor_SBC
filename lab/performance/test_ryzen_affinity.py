from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ryzen_affinity import cpu_list, select


class RyzenAffinityTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "online").write_text("0-31\n")
        for cpu in range(32):
            path = self.sibling_path(cpu)
            path.parent.mkdir(parents=True)
            first = cpu - cpu % 2
            path.write_text(f"{first}-{first + 1}\n")

    def sibling_path(self, cpu):
        return self.root / f"cpu{cpu}/topology/thread_siblings_list"

    def test_all_profiles_hold_generator_and_guest_cores_fixed(self):
        for name, expected, cores, threads in (
                ("4c-4t", "0,2,4,6", 4, 1),
                ("8c-8t", "0,2,4,6,8,10,12,14", 8, 1),
                ("12c-12t", "0,2,4,6,8,10,12,14,16,18,20,22", 12, 1),
                ("4c-8t", "0-7", 4, 2),
                ("8c-16t", "0-15", 8, 2),
                ("12c-24t", "0-23", 12, 2),
        ):
            with self.subTest(profile=name):
                effective = f"{expected},24,26,28,30"
                if name == "12c-24t":
                    effective = "0-24,26,28,30"
                sbc, generator, proof = select(name, effective, self.root)
                self.assertEqual(sbc, expected)
                self.assertEqual(generator, "24,26,28,30")
                self.assertEqual(proof["sbc_grupos_smt"], cores)
                self.assertEqual(proof["sbc_threads_por_grupo"], threads)
                self.assertEqual(proof["gerador_grupos_smt"], 4)
                self.assertEqual(len(proof["sbc_cpus"]), cores * threads)

    def test_generator_profile_uses_the_same_four_groups_and_no_sbc(self):
        sbc, generator, proof = select("generator-p5", "24,26,28,30", self.root)
        self.assertEqual(sbc, "")
        self.assertEqual(generator, "24,26,28,30")
        self.assertEqual(proof["sbc_cpus"], [])
        self.assertEqual(proof["sbc_grupos_smt"], 0)
        self.assertEqual(proof["gerador_grupos_smt"], 4)
        for effective in ("24,26,28", "24-30", "0,24,26,28,30"):
            with self.subTest(cpuset=effective), self.assertRaisesRegex(ValueError, "cpuset efetivo"):
                select("generator-p5", effective, self.root)

    def test_unknown_profile_cannot_reserve_all_guest_cpus_for_sbc(self):
        with self.assertRaisesRegex(ValueError, "desconhecido"):
            select("16c-32t", "0-31", self.root)

    def test_rejects_reduced_or_oversized_container_cpuset(self):
        for effective in ("0-7,24,26,28", "0-7,24,26,28,30-31", "0-31"):
            with self.subTest(cpuset=effective), self.assertRaisesRegex(ValueError, "cpuset efetivo"):
                select("4c-8t", effective, self.root)

    def test_rejects_offline_guest_cpu_and_alternative_pairing(self):
        online = self.root / "online"
        online.write_text("0-30\n")
        with self.assertRaisesRegex(ValueError, "32 CPUs online"):
            select("4c-4t", "0,2,4,6,24,26,28,30", self.root)
        online.write_text("0-31\n")
        self.sibling_path(25).write_text("1,25\n")
        with self.assertRaisesRegex(ValueError, "CPU 25"):
            select("4c-4t", "0,2,4,6,24,26,28,30", self.root)

    def test_cpulist_parser_preserves_ranges_and_rejects_invalid_values(self):
        self.assertEqual(cpu_list("0-2,4\n"), {0, 1, 2, 4})
        for invalid in ("", "2-0", "0-3,2", "0-3,", "0, 24", "x", "1-999"):
            with self.subTest(cpulist=invalid), self.assertRaises(ValueError):
                cpu_list(invalid)


if __name__ == "__main__":
    unittest.main()
