import unittest

from audit_guest_clock import offset_changes


class GuestClockTest(unittest.TestCase):
    def test_detects_a_persistent_backward_offset_change(self):
        report = offset_changes([(100.0, 10.0), (101.0, 11.0), (101.9985, 12.0), (102.9985, 13.0)], 0.25)
        self.assertEqual(report, [{"wall_before_epoch": 101.0, "wall_after_epoch": 101.9985,
                                   "monotonic_interval_s": 1.0, "offset_change_ms": -1.5,
                                   "stable_at_next_anchor": True}])

    def test_rejects_invalid_monotonic_time_and_ignores_jitter_below_threshold(self):
        self.assertEqual(offset_changes([(100.0, 10.0), (101.0001, 11.0)], 0.25), [])
        with self.assertRaisesRegex(ValueError, "monotônico"):
            offset_changes([(100.0, 10.0), (101.0, 10.0)], 0.25)
