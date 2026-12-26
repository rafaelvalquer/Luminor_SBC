import unittest

from audit_host_cpu_alignment import COUNTERS, align


def traces():
    host = [{"kind": "clock", "phase": "before", "start_epoch_ms": 0, "end_epoch_ms": 20,
             "guest_epoch": "0.050000000"}]
    for start in (1000, 2000, 3000):
        host.append({"kind": "sample", "start_epoch_ms": start, "end_epoch_ms": start + 20,
                     "monotonic_start_ms": start, "monotonic_end_ms": start + 20,
                     "cores": [{"Name": "0,0", **dict.fromkeys(COUNTERS, 1)}]})
    host.extend([
        {"kind": "summary", "count": 3, "logical_processors": 1, "interval_ms": 1000,
         "collection_wall_ms": 2020, "collector_cpu_ms": 15},
        {"kind": "clock", "phase": "after", "start_epoch_ms": 4000, "end_epoch_ms": 4020,
         "guest_epoch": "4.050000000"},
    ])
    guest = [{"ts_wall": stamp, "ts_mono": stamp + 20} for stamp in (0.35, 1.35, 2.35, 3.35)]
    return host, guest


class AlignmentTests(unittest.TestCase):
    def test_matches_samples_in_the_common_window(self):
        host, guest = traces()
        result = align(host, guest)
        self.assertEqual([pair["host_sample_index"] for pair in result["pairs"]], [0, 1])
        self.assertAlmostEqual(result["clock_offset_ms"], 39.5)
        self.assertAlmostEqual(result["max_query_alignment_bound_ms"], 321.0)

    def test_rejects_interrupted_capture_and_clock_step(self):
        host, guest = traces()
        with self.assertRaisesRegex(ValueError, "incompleta"):
            align(host[:-1], guest)
        host[-1]["guest_epoch"] = "4.150000000"
        with self.assertRaisesRegex(ValueError, "relógios mudou"):
            align(host, guest)

    def test_rejects_guest_step_and_duplicate_cpu_instances(self):
        host, guest = traces()
        guest[2]["ts_mono"] += .1
        with self.assertRaisesRegex(ValueError, "relógio entre amostras do WSL"):
            align(host, guest)
        host[2]["cores"].append({"Name": "0,0"})
        with self.assertRaisesRegex(ValueError, "duplicatas"):
            align(host, guest)

    def test_rejects_nonfinite_anchor_and_negative_collector_cost(self):
        host, guest = traces()
        host[-2]["collector_cpu_ms"] = -9
        with self.assertRaisesRegex(ValueError, "custo do coletor"):
            align(host, guest)
        host[-1]["guest_epoch"] = "nan"
        with self.assertRaisesRegex(ValueError, "não finita"):
            align(host, guest)

    def test_experimental_window_must_be_covered_on_both_sides(self):
        host, guest = traces()
        result = align(host, guest, window=(1.1, 2.9))
        self.assertEqual(result["scope"], "sustained_window_queries_only")
        for window in ((1.0, 2.9), (1.1, 3.2)):
            with self.subTest(window=window):
                with self.assertRaisesRegex(ValueError, "Consultas Windows não cobrem"):
                    align(host, guest, window=window)
