"""Evidência sintética da fixture de ordem entre os pontos de captura."""

import json
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
import unittest

from protocol_canary import CONTROL_MAGIC
from tap_order_fixture import ACK, NG, PEER, SBC, token, verify


def frame(source, target, payload):
    eth = b"\x00" * 12 + b"\x08\x00"
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 28 + len(payload), 0, 0, 64, 17, 0,
                     socket.inet_aton(source[0]), socket.inet_aton(target[0]))
    udp = struct.pack("!HHHH", source[1], target[1], 8 + len(payload), 0)
    return eth + ip + udp + payload


class TapOrderFixtureTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.ng = frame(NG, ACK, b"N" + token(0))
        self.sip = frame(SBC, PEER, b"S" + token(0))
        (self.directory / "process.json").write_text(json.dumps([[100, 500, 200, 300, 400]]))
        (self.directory / "tcpdump.log").write_text("0 packets dropped by kernel\n")
        self.write_sidecar("eth_p_ip", [(375, self.ng), (350, self.sip)])
        self.write_sidecar("eth_p_all", [(150, self.ng), (340, self.sip)])
        wall = struct.pack("<IHHIIII", 0xA1B23C4D, 2, 4, 0, 0, 8192, 1)
        for ts, data in ((150, self.ng), (212, self.sip)):
            wall += struct.pack("<IIII", 2, ts, len(data), len(data)) + data
        (self.directory / "wall.pcap").write_bytes(wall)

    def write_sidecar(self, name, frames, dropped=0):
        data = CONTROL_MAGIC
        for ts, packet in frames:
            data += struct.pack("<QI", ts, len(packet)) + packet
        (self.directory / f"{name}.bin").write_bytes(data + struct.pack("<QIQ", 0, 0, dropped))

    def test_reports_inversion_only_at_late_tap(self):
        evidence = verify(self.directory)
        self.assertEqual(evidence["matched_frames_per_source"], 2)
        self.assertEqual(evidence["inversions_only_eth_p_ip"], 1)
        self.assertEqual(evidence["process_send_start_minus_ack_recv"]["min_ns"], 100)
        self.assertEqual(evidence["tap_vs_process"]["eth_p_ip"]["recv_minus_ack_tap_ns"]["min_ns"], -175)
        self.assertEqual(evidence["sip_minus_ack_observed"]["pcap"]["min_ns"], 62)

    def test_rejects_mismatched_tramas_or_drops(self):
        with self.subTest("dados diferentes"):
            self.write_sidecar("eth_p_all", [(150, self.ng[:-1] + b"\x01"), (340, self.sip)])
            with self.assertRaisesRegex(ValueError, "byte a byte"):
                verify(self.directory)
        with self.subTest("perda no coletor"):
            self.write_sidecar("eth_p_all", [(150, self.ng), (340, self.sip)], dropped=1)
            with self.assertRaisesRegex(ValueError, "descartes"):
                verify(self.directory)

    def test_rejects_missing_application_causality(self):
        (self.directory / "process.json").write_text(json.dumps([[100, 500, 310, 300, 400]]))
        with self.assertRaisesRegex(ValueError, "ACK antes do envio"):
            verify(self.directory)


if __name__ == "__main__":
    unittest.main()
