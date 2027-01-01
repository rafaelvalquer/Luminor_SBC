from pathlib import Path
from struct import pack
import unittest
from unittest.mock import patch

from audit_g729_rtp_backlog import SBC_IP, collect, match_summary, peak_age_by_group


def frame(sequence, payload=b"voice", payload_type=18):
    return pack("!BBHII", 0x80, payload_type, sequence, 8000, 9000) + payload


class RtpBacklogTest(unittest.TestCase):
    def test_peak_age_uses_frame_order_at_the_same_timestamp(self):
        report = peak_age_by_group({
            "old": [((1.001, 1), (1.010, 5))],
            "recent": [((1.009, 2), (1.010, 3)), ((1.010, 4), (1.012, 6))],
            "later_frame": [((1.010, 7), (1.012, 8))],
        }, 4)
        self.assertEqual(report["old"]["pending_older_than_5ms"], 1)
        self.assertEqual(report["old"]["max_pending_age_ms"], 9)
        self.assertEqual(report["recent"]["pending"], 1)
        self.assertEqual(report["recent"]["matched_ingress_last_5ms"], 2)
        self.assertEqual(report["recent"]["matched_egress_last_5ms"], 1)
        self.assertEqual(report["later_frame"]["pending"], 0)

    def test_reports_peak_of_matched_pairs_before_their_egress(self):
        pairs = [((1.002, 1), (1.012, 5)), ((1.003, 2), (1.005, 3)), ((1.009, 4), (1.015, 6))]
        report = match_summary(pairs, 1, 0.020)
        self.assertEqual(report["matched"], 3)
        self.assertEqual(report["peak_pending_matches"], 2)
        self.assertEqual(report["peak_pending_frame"], 2)
        self.assertEqual(report["delay_p99_ms"], 10)
        self.assertEqual(report["delay_above_5ms"], 2)

    @patch("audit_g729_rtp_backlog._ipv4_udp", side_effect=lambda packet, _: packet)
    @patch("audit_g729_rtp_backlog._iter_pcap")
    def test_requires_same_direction_and_payload_with_unique_single_match(self, packets, _parse):
        uac, uas = "test-uac", "test-uas"
        records = [
            (1.001, (uac, SBC_IP, 10000, 22400, frame(1), 64), 1),
            (1.010, (SBC_IP, uas, 22402, 10002, frame(1), 64), 1),
            (1.002, (uac, SBC_IP, 10000, 22400, frame(2), 64), 1),
            (1.011, (SBC_IP, uas, 22402, 10002, frame(2, b"altered"), 64), 1),
            (1.003, (uac, SBC_IP, 10000, 22400, frame(3), 64), 1),
            (1.004, (uac, SBC_IP, 10000, 22400, frame(3), 64), 1),
            (1.012, (SBC_IP, uas, 22402, 10002, frame(3), 64), 1),
            (1.005, (uas, SBC_IP, 10002, 22402, frame(4), 64), 1),
            (1.004, (SBC_IP, uac, 22400, 10000, frame(4), 64), 1),
        ]
        packets.return_value = records
        pairs, duplicates, inversions = collect(Path("not-opened"), (1, 2),
                                                {uac: (0, 0), uas: (0, 1)}, {0: (22400, 22500)})
        self.assertEqual(dict(pairs), {(0, 0): [((1.001, 1), (1.010, 2))]})
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(inversions, 1)


    @patch("audit_g729_rtp_backlog._ipv4_udp", side_effect=lambda packet, _: packet)
    @patch("audit_g729_rtp_backlog._iter_pcap")
    def test_bridge_matches_pcma_without_counting_g729(self, packets, _parse):
        pcma = frame(1, payload_type=8)
        g729 = frame(1)
        packets.return_value = [
            (1.001, ("left", SBC_IP, 10000, 22400, pcma, 64), 1),
            (1.002, ("left", SBC_IP, 10000, 22400, g729, 64), 1),
            (1.003, (SBC_IP, "right", 22402, 10002, g729, 64), 1),
            (1.010, (SBC_IP, "right", 22402, 10002, pcma, 64), 1),
        ]
        pairs, duplicates, inversions = collect(
            Path("not-opened"), (1, 2), {"left": (0, 0), "right": (0, 1)}, {0: (22400, 22500)}, 8,
        )
        self.assertEqual(dict(pairs), {(0, 0): [((1.001, 1), (1.010, 4))]})
        self.assertFalse(duplicates)
        self.assertEqual(inversions, 0)


if __name__ == "__main__":
    unittest.main()
