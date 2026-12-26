import unittest
from plan import allocate


class LayoutTest(unittest.TestCase):
    def test_layouts_keep_total_cpu_budget(self):
        for budget in (4, 8):
            cpus = list(range(0, budget * 2, 2))
            for count in (1, 2, 4, 8):
                if count > budget:
                    continue
                layout = allocate(cpus, count, 1001)
                rows = layout["instances"]
                self.assertEqual(sum((row["cpus"] for row in rows), []), cpus)
                self.assertEqual(layout["opensips_cpus"], cpus)
                self.assertEqual(sum(row["calls_target"] for row in rows), 1001)
                for left, right in zip(rows, rows[1:]):
                    self.assertLess(left["port_max"], right["port_min"])
                self.assertEqual(len({row["opensips_sock"] for row in rows}), count)

    def test_rejects_overlaps_or_capacity_shortfall(self):
        for kw in ({"first": 22250, "last": 29999}, {"first": 32000, "last": 34999}):
            with self.assertRaises(ValueError):
                allocate([0, 2, 4, 6], 2, 1000, **kw)
        with self.assertRaises(ValueError):
            allocate([0, 0, 4, 6], 2, 1000)


if __name__ == "__main__":
    unittest.main()
