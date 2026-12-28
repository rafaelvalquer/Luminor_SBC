"""Regression tests for per-flow coverage in the mixed soak pilot."""

from pathlib import Path
from runpy import run_path
import struct
import unittest


summary = run_path(str(Path(__file__).with_name("docker-mixed-summary.py")))
verify_rtp = summary["verify_rtp"]
CASES = summary["CASES"]


def packets(port, codec, count, ssrc=1):
    for offset in range(count):
        sequence = (65500 + offset) % (1 << 16)
        timestamp = ((1 << 32) - 3200 + 160 * offset) % (1 << 32)
        header = struct.pack("!BBHII", 0x80, codec, sequence, timestamp, ssrc)
        yield f"{port}\t{(header + bytes(20 if codec == 18 else 160)).hex()}\n"


class SoakSummaryTest(unittest.TestCase):
    def test_per_flow_coverage_accepts_sequence_and_timestamp_wrap(self):
        lines = (line for group, codec in CASES.values()
                 for port in (group, group + 2) for line in packets(port, codec, 100))
        result = verify_rtp(lines, 2)
        self.assertEqual(result[34000], {"matching_rtp": 200, "payload": 18,
                                        "rtp_flows": 2, "min_rtp_per_flow": 100})

    def test_aggregate_packets_cannot_hide_underfilled_flow(self):
        lines = list(packets(31000, 8, 100)) + list(packets(31002, 8, 90))
        with self.assertRaisesRegex(ValueError, "minimum 90 packets"):
            verify_rtp(lines, 2)

    def test_one_oversized_flow_cannot_hide_a_missing_flow(self):
        with self.assertRaisesRegex(ValueError, "sequence span"):
            verify_rtp(packets(31000, 8, 200), 2)

    def test_missing_packets_cannot_extend_the_sequence_span(self):
        lines = list(packets(31000, 8, 101))
        del lines[20:26]
        with self.assertRaisesRegex(ValueError, "sequence span"):
            verify_rtp(lines, 1)

    def test_header_without_audio_does_not_count_as_coverage(self):
        port, encoded = next(packets(34000, 18, 1)).split()
        with self.assertRaisesRegex(ValueError, "audio size"):
            verify_rtp([f"{port}\t{encoded[:24]}\n"], 1)

    def test_timestamp_must_advance_with_sequence(self):
        first, second = list(packets(31000, 8, 2))
        port, encoded = second.split()
        raw = bytearray.fromhex(encoded)
        struct.pack_into("!I", raw, 4, 0)
        with self.assertRaisesRegex(ValueError, "timestamp cadence"):
            verify_rtp([first, f"{port}\t{raw.hex()}\n"], 1)

    def test_repeated_sequence_does_not_count_as_coverage(self):
        lines = list(packets(31000, 8, 100))
        lines.insert(1, lines[0])
        with self.assertRaisesRegex(ValueError, "repeated or out-of-order"):
            verify_rtp(lines, 1)
