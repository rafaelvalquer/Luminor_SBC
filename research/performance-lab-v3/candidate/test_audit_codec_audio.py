import math
from pathlib import Path
import unittest
from unittest.mock import patch

from audit_codec_audio import audit_transcoded_sample, decode, longest_contiguous, tones
from media import _encode_cycle


class AudioTests(unittest.TestCase):
    def test_sequence_and_timestamp_wrap_preserve_continuity(self):
        packets = [((65535, (1 << 32) - 160, 9), b"a"), ((0, 0, 9), b"b"), ((2, 320, 9), b"c")]
        self.assertEqual(longest_contiguous(packets), [b"a", b"b"])

    def test_expected_tone_passes_and_other_direction_and_silence_fail(self):
        samples = decode("PCMA", _encode_cycle("PCMA", 440) * 16)
        self.assertEqual(tones(samples, 440), (2, 2))
        self.assertEqual(tones(samples, 880), (2, 0))
        self.assertEqual(tones([0] * 3200, 440), (2, 0))

    def test_trailing_partial_window_is_excluded(self):
        samples = [int(4000 * math.sin(math.tau * 880 * n / 8000)) for n in range(1700)]
        self.assertEqual(tones(samples, 880), (1, 1))

    def test_transcoded_quality_requires_both_peers_and_reports_p99_without_a_new_limit(self):
        caller, callee = "192.168.56.10", "192.168.56.30"
        result = {"mode": "standard", "fixtures": {"uac": {"codec": "PCMA", "frequency_hz": 440},
                                                      "uas": {"codec": "G729", "frequency_hz": 880}},
                  "parameters": {"shards": [{"uac_ip": caller, "uas_ip": callee}], "target_calls": 1}}
        sample = {"available": True, "packet_cap_hit": False, "start_epoch": 1, "end_epoch": 2,
                  "payload_window_epoch": [1, 2], "capture_file": {"sha256": "fixture-hash"}}
        bindings = {"matched_dialogues_by_peer": {caller: 1, callee: 1},
                    "delay_p99_ms": {"forward": 8.0, "reverse": 10.0}}
        rows = [{"destination": peer, "eligible": 1, "wrong_codec_datagrams": 0, "tested": [{"pass": True}]}
                for peer in (caller, callee)]
        path = Path("sample.pcap")
        with (patch("audit_codec_audio.verified_capture", return_value=path) as capture,
              patch("audit_codec_audio.verify_flow_bindings", return_value=bindings) as bound,
              patch("audit_codec_audio.audit_tones", return_value=rows) as audio):
            report = audit_transcoded_sample(path.parent, result, sample, [])
            self.assertTrue(report["complete"])
            self.assertEqual(report["delay_p99_ms"], bindings["delay_p99_ms"])
            capture.assert_called_once_with(path.parent, sample)
            bound.assert_called_once_with(path, [], payload_type=8, peer_payload_type=18, window=(1, 2))
            audio.assert_called_once_with(path, {caller: ("PCMA", 880), callee: ("G729", 440)}, window=(1, 2))
            rows[1]["tested"][0]["pass"] = False
            self.assertFalse(audit_transcoded_sample(path.parent, result, sample, [])["complete"])
