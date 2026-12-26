import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import audit_pcma_payload as payload


class PcmaPayloadTest(unittest.TestCase):
    header = struct.pack("!BBHII", 0x80, 8, 17, 160, 123)

    def test_extracts_packet_identity_and_bytes(self):
        self.assertEqual(payload.rtp_frame(self.header + b"A" * 160), ((17, 160, 123), b"A" * 160))

    def test_rejects_truncated_extension_and_short_payload(self):
        with self.assertRaisesRegex(ValueError, "extensão"):
            payload.rtp_frame(bytes([0x90]) + self.header[1:])
        with self.assertRaisesRegex(ValueError, "160 bytes"):
            payload.rtp_frame(self.header + b"A" * 159)

    def test_reports_changed_payload_duplicate_and_missing_reverse(self):
        uac, uas, sbc = "192.168.56.10", "192.168.56.30", payload.SBC_IP
        frames = [
            (1.000, (uac, sbc, 21000, 30000, self.header + b"A" * 160, 200), 1),
            (1.001, (sbc, uas, 30002, 22000, self.header + b"B" * 160, 200), 1),
            (1.002, (sbc, uas, 30002, 22000, self.header + b"B" * 160, 200), 1),
        ]
        with patch.object(payload, "_iter_pcap", return_value=iter(frames)), patch.object(
            payload, "_ipv4_udp", side_effect=lambda data, linktype: data
        ):
            forward, reverse = payload.audit(Path("fixture"), [{"uac_ip": uac, "uas_ip": uas}])
        self.assertEqual(forward["matched"], 1)
        self.assertEqual(forward["payload_mismatches"], 1)
        self.assertEqual(forward["duplicate_egress_candidates"], 1)
        self.assertEqual(reverse["matched"], 0)

    def test_rejects_a_physically_truncated_record(self):
        header = struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 256, 1)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "truncated.pcap"
            for tail in (b"\x01", struct.pack("<IIII", 1, 0, 8, 8) + b"\x01"):
                path.write_bytes(header + tail)
                with self.assertRaisesRegex(ValueError, "PCAP truncado"):
                    payload.audit(path, [{"uac_ip": "192.168.56.10", "uas_ip": "192.168.56.30"}])

    def test_locates_unmatched_packets_in_each_stream_span(self):
        first, last = (65535, 0xfffffff0, 123), (1, 304, 123)
        data = {
            first: (1.0, b""),
            last: (1.04, b""),
            (0, 144, 123): (1.02, b""),
            (2, 464, 123): (1.06, b""),
            (0, 144, 124): (1.02, b""),
        }
        self.assertEqual(payload.unmatched_positions(data, {first, last}), {
            "inside_matched_span": 1,
            "outside_matched_span": 1,
            "without_matched_ssrc": 1,
        })

    def test_window_pairs_boundary_packets_and_exposes_entire_missing_stream(self):
        uac, uas, sbc = "192.168.56.10", "192.168.56.30", payload.SBC_IP
        content = self.header + b"A" * 160
        other_stream = self.header[:-1] + bytes([124]) + b"A" * 160
        frames = [
            (0.999, (uac, sbc, 21000, 30000, content, 200), 1),
            (1.001, (sbc, uas, 30002, 22000, content, 200), 1),
            (1.100, (uac, sbc, 21002, 30002, other_stream, 200), 1),
        ]
        with patch.object(payload, "_iter_pcap", return_value=iter(frames)), patch.object(
            payload, "_ipv4_udp", side_effect=lambda data, linktype: data
        ):
            forward, _ = payload.audit(Path("fixture"), [{"uac_ip": uac, "uas_ip": uas}], window=(1.0, 1.2))
        self.assertEqual(forward["matched"], 1)
        self.assertEqual(forward["ingress_only"], 1)
        self.assertEqual(forward["ingress_only_positions"]["without_matched_ssrc"], 1)
