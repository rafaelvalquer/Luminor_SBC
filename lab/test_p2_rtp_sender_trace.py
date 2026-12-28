from pathlib import Path
from runpy import run_path
import unittest


CORRELATE = run_path(str(Path(__file__).with_name("check-p2-rtp-sender-trace.py")))["correlate"]
PCMU = "192.168.56.20:20150->192.168.56.31:22000"
G729 = "192.168.56.20:20058->192.168.56.10:21000"


class SenderTraceTest(unittest.TestCase):
    def test_logs_can_distinguish_forward_order_from_wire_order(self):
        capture = (
            "8053\t88.986156\t192.168.56.10\t21000\t192.168.56.20\t20058\t132\t5120\t0x00417000\t0\n"
            "8056\t89.005787\t192.168.56.10\t21000\t192.168.56.20\t20058\t133\t5280\t0x00417000\t0\n"
            "8058\t89.008918\t192.168.56.20\t20150\t192.168.56.31\t22000\t133\t5520\t0x00417000\t18\n"
            "8059\t89.009672\t192.168.56.20\t20150\t192.168.56.31\t22000\t132\t5360\t0x00417000\t18\n"
        )
        events = [{"MESSAGE": message} for message in (
            "[call/from_tag/1 port 20058]: Scheduling to send RTP packet (seq 132 TS 5360) in 18.0 ms (at 1798410000.089010)",
            "[call/from_tag/1 port 20058]: Scheduling to send RTP packet (seq 133 TS 5520) in 0.0 ms (at 1798410000.089011)",
            "Forward to sink endpoint: local 192.168.56.20:20150 -> remote 192.168.56.31:22000 (RTP seq 132 TS 5360 SSRC 417000)",
            "Forward to sink endpoint: local 192.168.56.20:20150 -> remote 192.168.56.31:22000 (RTP seq 133 TS 5520 SSRC 417000)",
        )]
        report = CORRELATE(capture, events)[PCMU]
        self.assertEqual(report["matched_forward"], 2)
        self.assertEqual(report["schedule_joined"], 2)
        self.assertEqual(report["schedule_max_delay_ms"], 18.0)
        self.assertEqual(report["forward_vs_wire_order"], [[(8058, 133, 4), (8059, 132, 3)]])

    def test_equal_sequence_and_timestamp_are_identified_by_ingress_port(self):
        capture = (
            "8\t0.98\t192.168.56.10\t21000\t192.168.56.20\t20058\t100\t0\t0x00417000\t0\n"
            "9\t0.99\t192.168.56.31\t22000\t192.168.56.20\t20150\t100\t0\t0x00417001\t18\n"
            "10\t1.00\t192.168.56.20\t20150\t192.168.56.31\t22000\t100\t0\t0x00417000\t18\n"
            "11\t1.01\t192.168.56.20\t20058\t192.168.56.10\t21000\t100\t0\t0x00417001\t0\n"
        )
        events = [{"MESSAGE": message} for message in (
            "[call/from_tag/1 port 20058]: Scheduling to send RTP packet (seq 100 TS 0) in 0.0 ms (at 1798410001.000000)",
            "[call/to_tag/1 port 20150]: Scheduling to send RTP packet (seq 100 TS 0) in 0.0 ms (at 1798410001.000000)",
            "Forward to sink endpoint: local 192.168.56.20:20150 -> remote 192.168.56.31:22000 (RTP seq 100 TS 0 SSRC 417000)",
            "Forward to sink endpoint: local 192.168.56.20:20058 -> remote 192.168.56.10:21000 (RTP seq 100 TS 0 SSRC 417001)",
        )]
        report = CORRELATE(capture, events)
        self.assertEqual(report[PCMU]["matched_forward"], 1)
        self.assertEqual(report[G729]["matched_forward"], 1)
        self.assertEqual(report[PCMU]["schedule_events"][0]["ingress_port"], "20058")
        self.assertEqual(report[G729]["schedule_events"][0]["ingress_port"], "20150")

    def test_duplicate_wire_packets_cannot_share_one_forward_record(self):
        capture = (
            "10\t1.00\t192.168.56.20\t20150\t192.168.56.31\t22000\t100\t0\t0x00417000\t18\n"
            "11\t1.01\t192.168.56.20\t20150\t192.168.56.31\t22000\t100\t0\t0x00417000\t18\n"
        )
        log = {"MESSAGE": "Forward to sink endpoint: local 192.168.56.20:20150 -> remote "
                          "192.168.56.31:22000 (RTP seq 100 TS 0 SSRC 417000)"}
        report = CORRELATE(capture, [log])[PCMU]
        self.assertEqual(report["matched_forward"], 0)
        self.assertEqual(report["ambiguous_forward_frames"], [10, 11])
        self.assertEqual(report["forward_vs_wire_order"], [])
