import unittest

from audit_virtio_delete_drain import Direction
from audit_virtio_delete_window import direction_report, request_phase


class DeleteWindowTest(unittest.TestCase):
    def test_distinguishes_ng_capture_ticks_from_strict_intervals(self):
        direction = Direction("forward", 0, 100, 110)
        self.assertEqual([request_phase(at, direction) for at in (99, 100, 101, 110, 111)], [
            "before_request", "at_request_tick", "during_delete", "at_confirmation_tick", "after_confirmation",
        ])
        direction.confirmed_us = 100
        self.assertEqual(request_phase(100, direction), "at_request_and_confirmation_tick")

    def test_analyzes_full_capture_and_uses_ingress_to_scope_sustained_load(self):
        direction = Direction("forward", 0, 100, 110, "dialog")
        identity = [(seq, seq * 160, 19) for seq in range(7)]
        sent = dict(zip(identity[:6], [(90, b"a"), (105, b"b"), (111, b"c"), (98, b"d"),
                                       (99, b"e"), (101, b"f")]))
        relayed = {identity[3]: (102, b"D"), identity[4]: (97, b"e"), identity[6]: (96, b"g")}
        counts, examples = direction_report(direction, sent, relayed, (95, 111))
        self.assertEqual(counts["full"]["ingress"], 6)
        self.assertEqual(counts["sustained"]["ingress"], 4)
        self.assertEqual(counts["full"]["unmatched_after_confirmation"], 1)
        self.assertEqual(counts["sustained"]["unmatched_after_confirmation"], 0)
        self.assertEqual(counts["full"]["unmatched_before_request"], 1)
        self.assertEqual(counts["sustained"]["unmatched_before_request"], 0)
        self.assertEqual(counts["sustained"]["unmatched_during_delete"], 2)
        self.assertEqual(counts["sustained"]["egress_without_ingress"], 1)
        self.assertEqual(counts["sustained"]["matched"], 2)
        self.assertEqual(counts["sustained"]["payload_mismatch"], 1)
        self.assertEqual(counts["sustained"]["time_inversion"], 1)
        self.assertEqual([row["seq"] for row in examples], [0, 1, 5])
