import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from hold_kernel import packet_counters, summarize


SECOND = 1_000_000_000
SIP = {"window_start_ns": 10 * SECOND, "window_end_ns": 40 * SECOND}


def table(counters):
    lines = []
    for port, packets in counters.items():
        lines.extend((f"local inet4 192.0.2.10:{port}", "  Destinations: 1",
                      f"  RTP payload type 8: {packets * 172} bytes, {packets} packets"))
    lines.extend(("local inet4 192.0.2.10:20001", "  RTCP only"))
    return "\n".join(lines)


def sample(at, counters):
    return {"utc_ns": at * SECOND, "kernel_table": table(counters)}


class HoldKernelTest(unittest.TestCase):
    def test_port_count_ignores_rtcp(self):
        self.assertEqual(packet_counters(table({20000: 5, 20002: 8})), {20000: 5, 20002: 8})

    def test_window_boundaries_and_positive_per_port_growth(self):
        report = summarize([
            sample(9, {}),
            sample(10, {20000: 4, 20002: 7}),
            sample(25, {20000: 754, 20002: 757}),
            sample(39, {20000: 1454, 20002: 1456}),
            sample(41, {}),
        ], SIP, 1)
        self.assertTrue(report["valid"])
        self.assertIsNone(report["reason"])
        self.assertEqual(report["first_sample_ns"], 10 * SECOND)
        self.assertEqual(report["last_sample_ns"], 39 * SECOND)
        self.assertEqual(report["sample_count"], 3)
        self.assertEqual(report["ports"], [20000, 20002])
        self.assertEqual(report["delta_packets"], 2899)
        self.assertEqual(report["min_port_delta_packets"], 1449)
        self.assertEqual(report["max_port_delta_packets"], 1450)
        self.assertAlmostEqual(report["min_port_packets_per_s"], 1449 / 29)
        self.assertNotIn("192.0.2.10", json.dumps(report))

    def test_rejects_coverage_gap_at_start_or_end(self):
        for first, last in [(13, 39), (11, 37)]:
            with self.subTest(first=first, last=last):
                report = summarize([sample(first, {20000: 4, 20002: 7}),
                                    sample(last, {20000: 13, 20002: 14})], SIP, 1)
                self.assertFalse(report["valid"])
                self.assertIn("cobertura", report["reason"])

    def test_rejects_stalled_port_even_with_positive_total(self):
        report = summarize([sample(10, {20000: 4, 20002: 7}),
                            sample(40, {20000: 4, 20002: 14})], SIP, 1)
        self.assertFalse(report["valid"])
        self.assertEqual(report["delta_packets"], 7)
        self.assertEqual(report["min_port_delta_packets"], 0)
        self.assertIn("sem crescimento", report["reason"])

    def test_rejects_positive_counts_below_pcma_cadence(self):
        report = summarize([sample(10, {20000: 4, 20002: 7}),
                            sample(40, {20000: 5, 20002: 8})], SIP, 1)
        self.assertFalse(report["valid"])
        self.assertEqual(report["min_port_delta_packets"], 1)
        self.assertIn("cadência", report["reason"])

    def test_rejects_wrong_port_duplicate_and_unexpected_count(self):
        for counters, message in [
            ({20000: 4, 20400: 7}, "faixa"),
            ({20000: 4}, "quantidade"),
            ({20000: 4, 20002: 7, 20004: 8}, "quantidade"),
        ]:
            with self.subTest(counters=counters):
                report = summarize([sample(10, counters)], SIP, 1)
                self.assertFalse(report["valid"])
                self.assertIn(message, report["reason"])
        duplicate = table({20000: 4}) + "\n" + table({20000: 5})
        with self.assertRaisesRegex(ValueError, "ambíguo"):
            packet_counters(duplicate)

    def test_rejects_reset_between_valid_extremes(self):
        report = summarize([sample(10, {20000: 4, 20002: 7}),
                            sample(25, {20000: 2, 20002: 9}),
                            sample(40, {20000: 13, 20002: 14})], SIP, 1)
        self.assertFalse(report["valid"])
        self.assertIn("regrediu", report["reason"])

    def test_rejects_ports_replaced_during_window(self):
        report = summarize([sample(10, {20000: 4, 20002: 7}),
                            sample(40, {20000: 13, 20004: 14})], SIP, 1)
        self.assertFalse(report["valid"])
        self.assertIn("mudaram", report["reason"])

    def test_cli_preserves_invalid_evidence_as_json(self):
        script = Path(__file__).with_name("hold_kernel.py")
        with tempfile.TemporaryDirectory() as directory:
            sip = Path(directory) / "sip.json"
            samples = Path(directory) / "samples.jsonl"
            sip.write_text(json.dumps(SIP), encoding="utf-8")
            samples.write_text("{", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(script), str(samples), "--sip", str(sip), "--calls", "1"],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
        report = json.loads(result.stdout)
        self.assertFalse(report["valid"])
        self.assertEqual(report["reason"], "amostra JSON inválida")


if __name__ == "__main__":
    unittest.main()
