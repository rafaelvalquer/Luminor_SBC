"""Offline regression tests for the P0 capture tools."""

import math
from pathlib import Path
import runpy
import struct
import tempfile
import unittest
import wave


HERE = Path(__file__).resolve().parent
reconstruct = runpy.run_path(str(HERE / "extract-pcma.py"))["reconstruct"]
sip_tools = runpy.run_path(str(HERE / "check-sip-dialogs.py"))
check_leg = sip_tools["check_leg"]
measure_setup = sip_tools["measure_setup"]
verify_tone = runpy.run_path(str(HERE / "check-pcma-tones.py"))["verify"]


class CaptureToolsTest(unittest.TestCase):
    def test_rtp_wrap_reorder_duplicate_and_gap(self):
        records = ["a\t0\td5", "a\t4294967295\t55", "a\t0\td5", "a\t2\td5"]
        self.assertEqual(reconstruct(records), ([-8, 8, 0, 8], 3, 1, 1))

    def test_rtp_rejects_empty_mixed_conflicting_and_overlapping_packets(self):
        for records in (
            [],
            ["a\t0\td5", "b\t1\td5"],
            ["a\t0\td5", "a\t0\t55"],
            ["a\t0\td5d5", "a\t1\td5"],
        ):
            with self.subTest(records=records), self.assertRaises(ValueError):
                reconstruct(records)

    def test_sip_requires_matching_bye_response(self):
        records = [
            ["uac", "sbc", "leg-a", "1", "INVITE", ""],
            ["sbc", "uac", "leg-a", "1", "INVITE", "200"],
            ["uac", "sbc", "leg-a", "1", "ACK", ""],
            ["uac", "sbc", "leg-a", "2", "BYE", ""],
            ["sbc", "uac", "leg-a", "2", "BYE", "200"],
        ]
        self.assertEqual(check_leg(records, "uac", "sbc"), "leg-a")
        records[-1][3] = "3"
        with self.assertRaisesRegex(ValueError, "BYE"):
            check_leg(records, "uac", "sbc")

    def test_sip_setup_uses_first_matching_frames_and_exact_deltas(self):
        invite = ["uac", "sbc", "leg-a", "1", "INVITE", "", "branch-a"]
        records = [
            invite + ["1", "1796500000.000000001"],
            invite + ["2", "1796500000.000000002"],
            ["sbc", "uas", "leg-b", "17", "INVITE", "", "branch-b", "3", "1796500000.000000101"],
            ["uas", "sbc", "leg-b", "17", "INVITE", "200", "unrelated", "4", "1796500000.000000102"],
            ["uas", "sbc", "leg-b", "17", "INVITE", "200", "branch-b", "5", "1796500000.000000301"],
            ["sbc", "uac", "leg-a", "1", "INVITE", "200", "branch-a", "6", "1796500000.000000601"],
        ]
        self.assertEqual(measure_setup(records, "uac", "sbc", "uas", "leg-a", "leg-b"), {
            "frames": {"ingress_invite": 1, "egress_invite": 3, "egress_200": 5, "ingress_200": 6},
            "routing_ns": 100, "downstream_answer_ns": 200, "answer_relay_ns": 300, "setup_ns": 600,
        })
        with self.assertRaisesRegex(ValueError, "matching 200"):
            measure_setup(records[:4] + records[5:], "uac", "sbc", "uas", "leg-a", "leg-b")
        records[-1][-1] = "1796500000.000000201"
        with self.assertRaisesRegex(ValueError, "out of sequence"):
            measure_setup(records, "uac", "sbc", "uas", "leg-a", "leg-b")

    def test_audio_accepts_reference_tones_and_rejects_swapped_tones(self):
        with tempfile.TemporaryDirectory() as folder:
            for frequency in (440, 880):
                with self.subTest(frequency=frequency):
                    path = str(Path(folder) / f"{frequency}.wav")
                    samples = [
                        round(4000 * math.sin(2 * math.pi * frequency * i / 8000))
                        for i in range(32000)
                    ]
                    with wave.open(path, "wb") as output:
                        output.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                        output.writeframes(struct.pack(f"<{len(samples)}h", *samples))
                    self.assertIn("20/20", verify_tone(path, frequency))
                    with self.assertRaises(ValueError):
                        verify_tone(path, 1320 - frequency)


if __name__ == "__main__":
    unittest.main()
