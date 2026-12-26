import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from bridge_sched_trace import tid_filter


class BridgeSchedTraceTest(unittest.TestCase):
    def test_compacts_contiguous_tids_without_including_gaps(self):
        self.assertEqual(tid_filter("prev_pid", [8, 3, 4, 3, 10]),
                         "(prev_pid >= 3 && prev_pid <= 4) || prev_pid == 8 || prev_pid == 10")

    def test_many_threads_in_one_run_use_two_comparisons(self):
        self.assertEqual(tid_filter("pid", range(100, 168)), "(pid >= 100 && pid <= 167)")


if __name__ == "__main__":
    unittest.main()
