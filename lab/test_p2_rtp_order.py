from pathlib import Path
from runpy import run_path
import unittest


AUDIT = run_path(str(Path(__file__).with_name("check-p2-rtp-order.py")))
ANALYZE = AUDIT["analyze"]


class RTPOrderTest(unittest.TestCase):
    def test_egress_reorder_with_complete_delivery(self):
        result = ANALYZE(
            "8053\t88.986156\t192.168.56.10\t21000\t192.168.56.20\t20058\t132\t5120\t0x00417000\t0\n"
            "8056\t89.005787\t192.168.56.10\t21000\t192.168.56.20\t20058\t133\t5280\t0x00417000\t0\n"
            "8058\t89.008918\t192.168.56.20\t20150\t192.168.56.31\t22000\t133\t5520\t0x00417000\t18\n"
            "8059\t89.009672\t192.168.56.20\t20150\t192.168.56.31\t22000\t132\t5360\t0x00417000\t18\n"
        )["pcmu-to-g729"]["settled"]
        self.assertEqual(result["ingress_inversions"], 0)
        self.assertEqual(result["egress_inversions"], [[133, 132, 8058, 8059]])
        self.assertEqual(result["relay_inversions"], result["egress_inversions"])
        self.assertEqual(result["missing_egress"], [])
        self.assertEqual(result["timestamp_offsets"], [240])
        self.assertEqual(result["ingress_gap_ms"], [19.631, 19.631])
        self.assertEqual(result["transit_max_ms"], 23.516)

    def test_missing_and_duplicate_are_independent(self):
        result = ANALYZE(
            "1\t0.1\t192.168.56.31\t22000\t192.168.56.20\t20058\t100\t0\t0x00417001\t18\n"
            "2\t0.12\t192.168.56.31\t22000\t192.168.56.20\t20058\t101\t160\t0x00417001\t18\n"
            "3\t0.125\t192.168.56.20\t20150\t192.168.56.10\t21000\t100\t0\t0x00417001\t0\n"
            "4\t0.13\t192.168.56.20\t20150\t192.168.56.10\t21000\t100\t0\t0x00417001\t0\n"
        )["g729-to-pcmu"]["before"]
        self.assertEqual(result["missing_egress"], [101])
        self.assertEqual(result["egress_duplicates"], 1)
        self.assertEqual(result["egress_inversions"], [])
        self.assertIsNone(result["transit_max_ms"])


    def test_reorder_can_cross_nominal_window_boundaries(self):
        result = ANALYZE(
            "1\t0.08\t192.168.56.10\t21000\t192.168.56.20\t20058\t111\t1760\t0x00417000\t0\n"
            "2\t0.10\t192.168.56.10\t21000\t192.168.56.20\t20058\t112\t1920\t0x00417000\t0\n"
            "3\t0.11\t192.168.56.20\t20150\t192.168.56.31\t22000\t112\t1920\t0x00417000\t18\n"
            "4\t0.12\t192.168.56.20\t20150\t192.168.56.31\t22000\t111\t1760\t0x00417000\t18\n"
        )["pcmu-to-g729"]
        self.assertEqual(result["before"]["relay_inversions"], [])
        self.assertEqual(result["pending"]["relay_inversions"], [])
        self.assertEqual(result["whole_call"]["relay_inversions"], [[112, 111, 3, 4]])
