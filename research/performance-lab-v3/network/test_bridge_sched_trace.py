import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from bridge_sched_trace import redact_occupancy_trace, tid_filter


class BridgeSchedTraceTest(unittest.TestCase):
    def test_compacts_contiguous_tids_without_including_gaps(self):
        self.assertEqual(tid_filter("prev_pid", [8, 3, 4, 3, 10]),
                         "(prev_pid >= 3 && prev_pid <= 4) || prev_pid == 8 || prev_pid == 10")

    def test_many_threads_in_one_run_use_two_comparisons(self):
        self.assertEqual(tid_filter("pid", range(100, 168)), "(pid >= 100 && pid <= 167)")

    def test_occupancy_trace_discards_unrelated_task_names(self):
        lines = (
            "other-app-333 [016] d..2. 1.020000: sched_switch: prev_comm=a prev_pid=7 prev_pid=333 "
            "prev_prio=120 prev_state=R ==> next_comm=poller next_pid=7 next_prio=120\n",
            "sender-456 [026] d..2. 1.030000: sched_wakeup: comm=poller pid=7 prio=120 target_cpu=016\n",
        )
        switch, wakeup = redact_occupancy_trace(lines, {7})
        self.assertNotIn("other-app", switch)
        self.assertNotIn("a prev_pid=7", switch)
        self.assertNotIn("sender", wakeup)
        self.assertIn("prev_comm=untracked prev_pid=333", switch)
        self.assertIn("next_comm=poller next_pid=7", switch)
        self.assertIn("comm=poller pid=7", wakeup)


if __name__ == "__main__":
    unittest.main()
