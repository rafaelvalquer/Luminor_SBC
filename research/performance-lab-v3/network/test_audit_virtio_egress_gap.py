import unittest

from analyze_ng_capture import summarize_commands
from audit_virtio_egress_gap import SBC_IP, longest_gap


class EgressGapTest(unittest.TestCase):
    def test_longest_interval_requires_strictly_interior_ingress(self):
        host = {
            (SBC_IP, "peer", 1): 1_000,
            (SBC_IP, "peer", 2): 5_000,
            (SBC_IP, "peer", 3): 7_000,
            (SBC_IP, "peer", 4): 9_000,
            ("peer", SBC_IP, 1): 5_000,
            ("peer", SBC_IP, 2): 6_000,
            ("another", SBC_IP, 1): 6_000,
            ("peer", SBC_IP, 3): 7_000,
        }
        self.assertEqual(longest_gap(host, (0, 0.009)), {
            "start_epoch": 0.005, "end_epoch": 0.007, "duration_ms": 2,
            "ingress_packets_between_egress": 2,
        })

    def test_no_gap_when_no_egress_closes_the_interval(self):
        host = {(SBC_IP, "peer", 1): 1_000, ("peer", SBC_IP, 1): 3_000}
        self.assertIsNone(longest_gap(host, (0, 1)))

    def test_ng_reports_completed_operations_intersecting_interval(self):
        host = "127.0.0.1"
        keys = [(host, 49000, host, 2223, cookie) for cookie in (b"a", b"b", b"c", b"d")]
        first, second, third, fourth = keys
        requests = {
            first: [(1, b"answer")], second: [(2, b"offer")],
            third: [(3, b"delete")], fourth: [(4, b"list")],
        }
        replies = {first: [(1.5, b"ok")], second: [(3.5, b"ok")], third: [(4, b"ok")]}
        overlap = summarize_commands(requests, replies, 7, False, overlap=(3, 4))["completed_overlapping"]
        self.assertEqual([item["command"] for item in overlap], ["offer", "delete"])
        self.assertEqual(overlap[0]["reply_delay_ms"], 1500)


if __name__ == "__main__":
    unittest.main()
