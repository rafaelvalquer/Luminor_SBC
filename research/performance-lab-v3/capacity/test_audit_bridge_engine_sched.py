from decimal import Decimal
import unittest

from audit_bridge_engine_sched import bounded_coverage


class BridgeEngineSchedAuditTest(unittest.TestCase):
    def setUp(self):
        self.meta = {
            "sampling_plan_s": [2, 3],
            "sampling": {"armed_ns": 1_000_000_000, "target_start_ns": 3_000_000_000,
                         "tracing_on_ns": 3_001_000_000, "target_end_ns": 6_001_000_000, "complete": True},
            "tracing_end_ns": 6_002_000_000,
            "anchors": [{"wall_ns": 100_000_000_000}, {"wall_ns": 103_000_000_000}],
        }

    def test_bounds_are_inside_observed_anchors(self):
        self.assertEqual(bounded_coverage(self.meta), (Decimal("100.005"), Decimal("102.995")))

    def test_early_shutdown_never_counts_as_completed_slice(self):
        self.meta["sampling"]["complete"] = False
        with self.assertRaisesRegex(ValueError, "não completou"):
            bounded_coverage(self.meta)

    def test_target_must_match_launch_offset(self):
        self.meta["sampling"]["target_start_ns"] -= 1000
        with self.assertRaisesRegex(ValueError, "não completou"):
            bounded_coverage(self.meta)
