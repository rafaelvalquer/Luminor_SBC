"""Regressões para os gates do ensaio RC.2."""
from hashlib import sha256
from pathlib import Path
from unittest import TestCase, mock

from rc2_report import CODECS, FRAMES, SBC, UAC, UAS, sdp_ports, validate_stream, verify_ng


class Rc2ReportTests(TestCase):
    def test_sdp_pairs_require_the_same_call_id(self):
        def row(src, dst, method, status, dialog, port, payload):
            body = f"SIP/2.0\r\n\r\nm=audio {port} RTP/AVP {payload}\r\n"
            return src, dst, method, status, dialog, body.encode().hex()
        packets = [
            row(UAC, SBC, "INVITE", "", "uac", 21000, 0),
            row(SBC, UAC, "", "200", "uac", 30002, 0),
            row(SBC, UAS, "INVITE", "", "uas", 30004, 18),
            row(UAS, SBC, "", "200", "uas", 22000, 18),
        ]
        with mock.patch("rc2_report.rows", return_value=packets):
            pairs = sdp_ports(Path("synthetic.pcap"), CODECS["PCMU"], 1)
        self.assertEqual(pairs[(UAC, SBC)], {(21000, 30002)})
        self.assertEqual(pairs[(SBC, UAS)], {(30004, 22000)})
        wrong = packets[:-1] + [row(UAS, SBC, "", "200", "mismatch", 22000, 18)]
        with mock.patch("rc2_report.rows", return_value=wrong), self.assertRaisesRegex(ValueError, "diálogos"):
            sdp_ports(Path("synthetic.pcap"), CODECS["PCMU"], 1)

    def test_rtp_rejects_repeated_packets_and_changed_audio(self):
        payload = b"\x10" * 20
        frames = [(i * 20_000_000, (65530 + i) % 65536, i * 160, 1, payload) for i in range(FRAMES)]
        expected = sha256(payload * FRAMES).hexdigest()
        self.assertEqual(validate_stream(frames, 20, expected), 0)
        with self.assertRaisesRegex(ValueError, "sequência"):
            validate_stream(frames[:-1] + [frames[-2]], 20, expected)
        with self.assertRaisesRegex(ValueError, "áudio"):
            validate_stream(frames, 20, "0" * 64)

    def test_counter_requires_both_directions_and_complete_frames(self):
        packet_count = 2 * FRAMES
        stats = [
            {"chain": "PCMA/8000 -> G729/8000", "num": 0, "packets": packet_count,
             "bytes": packet_count * 160, "samples": packet_count * 160},
            {"chain": "G729/8000 -> PCMA/8000", "num": 0, "packets": packet_count,
             "bytes": packet_count * 20, "samples": packet_count * 160},
        ]
        verify_ng(stats, "PCMA", 2)
        stats[-1]["samples"] -= 160
        with self.assertRaisesRegex(ValueError, "Contadores"):
            verify_ng(stats, "PCMA", 2)
