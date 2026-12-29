from hashlib import sha256
from ipaddress import IPv4Address
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from audit_bridge_pause_drain import SBC_IP, audit, locate


def packet(src, dst, pt, seq, payload):
    rtp = struct.pack("!BBHII", 0x80, pt, seq, seq * 160, 42) + payload
    udp = struct.pack("!HHHH", 10000, 10001, 8 + len(rtp), 0) + rtp
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0,
                     IPv4Address(src).packed, IPv4Address(dst).packed)
    return ip + udp


class PauseDrainTest(unittest.TestCase):
    def fixture(self, root, mode, pt, size, corrupt=False):
        caller, callee, neighbor = "192.168.56.11", "192.168.56.12", "192.168.56.13"
        payload = b"x" * size
        frames = [
            (1000, packet(SBC_IP, callee, pt, 1, payload)),
            (2100, packet(caller, SBC_IP, pt, 2, payload)),
            (3100, packet(SBC_IP, neighbor, pt, 5, payload)),
            (7200, packet(SBC_IP, callee, pt, 2, b"z" * size if corrupt else payload)),
        ]
        capture = root / "rtp_sample.pcap"
        raw = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 101)
        raw += b"".join(struct.pack("<IIII", 1, us, len(data), len(data)) + data for us, data in frames)
        capture.write_bytes(raw)
        result = root / "result.json"
        result.write_text(json.dumps({
            "mode": mode, "run_id": "pause",
            "p4": {"daemons": [{"set_id": 11, "ng_port": 22250}, {"set_id": 12, "ng_port": 22251}],
                   "ingress_trunk_sets": {"pbx_0": 11, "pbx_1": 12}},
            "parameters": {"shards": [
                {"index": 0, "uac_ip": caller, "uas_ip": callee},
                {"index": 1, "uac_ip": "192.168.56.14", "uas_ip": neighbor},
            ]},
            "rtp_capture_attempts": [{"path": capture.name, "exit_status": 0}],
            "rtp_samples": [{
                "capture_file": {"path": capture.name, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)},
                "available": True, "packet_cap_hit": False, "capture_log_dropped": "0 packets dropped by kernel",
                "payload_window_epoch": [1, 1.01],
            }],
        }), encoding="utf-8")
        return result

    def test_locates_and_binds_pause_for_bridge_and_g729(self):
        for mode, codec, pt, size in (("bridge", "PCMA", 8, 160), ("passthrough_g729", "G729", 18, 20)):
            with TemporaryDirectory() as directory, self.subTest(codec=codec):
                path = self.fixture(Path(directory), mode, pt, size)
                located = locate(path, 1)
                candidate, = located["candidates"]
                self.assertEqual(candidate["egress_gap_us"], 6200)
                self.assertEqual(candidate["observed_ingress"], 1)
                report = audit(path, 1, candidate["ng_port"], *candidate["egress_frames"])
                self.assertEqual(report["codec"], codec)
                self.assertEqual(report["egress_window_epoch_ns"], [1001000000, 1007200000])
                self.assertEqual(report["neighboring_egress_during_pause"], {"22251": 1})
                self.assertEqual(report["capture_sha256"], located["capture_sha256"])
                self.assertEqual(report["result_sha256"], sha256(path.read_bytes()).hexdigest())

    def test_rejects_changed_g729_payload_and_transcoding(self):
        with TemporaryDirectory() as directory:
            path = self.fixture(Path(directory), "passthrough_g729", 18, 20, corrupt=True)
            with self.assertRaisesRegex(ValueError, "Egresso inválido"):
                audit(path, 1, 22250, 1, 4)
            path = self.fixture(Path(directory), "transcoding", 18, 20)
            with self.assertRaisesRegex(ValueError, "sem transcodificação"):
                locate(path, 1)
