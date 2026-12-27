from hashlib import sha256
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audit_p4_rtp_headers import audit, PORT, recorder_evidence


LOCAL = "127.0.0.1"
UAC, UAS, SBC = "192.168.56.10", "192.168.56.30", "192.168.56.20"
MEDIA = {
    "caller": (UAC, 21000), "callee": (UAS, 23000), "offer": (SBC, 32000), "answer": (SBC, 32002),
    "offered": 0.9, "answered": 1.0, "deleted": 5.1, "closed": 5.35,
}
WINDOW = (2.0, 4.0)


def record(at, origin, target, data, ip_total=200):
    return at, (origin[0], target[0], origin[1], target[1], data, ip_total), 1


def frames(*, dropped=(), reorder=False, duplicate=False, pause=False):
    marker = (LOCAL, PORT)
    packets = [record(.75, (LOCAL, 65400), marker, b"LUMINOR-P4-WIRE-BEGIN")]
    for i in range(151):
        for name, source, relay_in, relay_out, sink in (
            ("forward", "caller", "answer", "offer", "callee"),
            ("reverse", "callee", "offer", "answer", "caller"),
        ):
            at = 1.596 + i * .02
            if pause and name == "forward" and i >= 70:
                at += .35
            data = struct.pack("!BBHII", 0x80, 8, (65510 + i) & 0xffff,
                               (0xfffffd00 + i * 160) & 0xffffffff, 11 if name == "forward" else 12)
            if (name, "ingress", i) not in dropped:
                packets.append(record(at, MEDIA[source], MEDIA[relay_in], data))
            if (name, "egress", i) not in dropped:
                delay = .04 if reorder and (name, i) == ("forward", 60) else .01
                packets.append(record(at + delay, MEDIA[relay_out], MEDIA[sink], data))
                if duplicate and (name, i) == ("forward", 50):
                    packets.append(record(at + delay + .001, MEDIA[relay_out], MEDIA[sink], data))
    packets.append(record(5.25, (LOCAL, 65400), marker, b"LUMINOR-P4-WIRE-END"))
    return sorted(packets, key=lambda packet: packet[0])


class HeaderAuditTests(unittest.TestCase):
    def replay(self, packets, count=None):
        with patch("audit_p4_rtp_headers._ipv4_udp", side_effect=lambda raw, _: raw):
            return audit(packets, {(22250, 5.1): MEDIA}, WINDOW, count or len(packets), (0.6, 5.5))

    def test_wraparound_and_window_edges_match_using_guard_data(self):
        report = self.replay(frames())
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["stable_directions"], 2)
        self.assertEqual(report["totals"]["ingress_without_egress"], 0)
        self.assertEqual(report["totals"]["egress_without_ingress"], 0)

    def test_flags_loss_reorder_duplicate_and_shared_ingress_gap(self):
        dropped = {("forward", "egress", 45), ("reverse", "ingress", 70), ("reverse", "egress", 70)}
        report = self.replay(frames(dropped=dropped, reorder=True, duplicate=True))
        self.assertEqual(report["status"], "FAIL")
        for key in ("ingress_without_egress", "duplicates", "reordered", "ingress_sequence_gaps"):
            self.assertEqual(report["totals"][key], 1, key)
        self.assertEqual(report["totals"]["egress_sequence_gaps"], 2)

    def test_missing_direction_and_invalid_recorder_coverage(self):
        report = self.replay(frames(dropped={("forward", "egress", i) for i in range(151)}))
        self.assertEqual(report["totals"]["no_egress"], 1)
        with self.assertRaisesRegex(ValueError, "marcadores RTP"):
            self.replay(frames()[:-1])
        with self.assertRaisesRegex(ValueError, "diverge do tcpdump"):
            self.replay(frames(), 999)

    def test_flags_suspension_even_when_neither_leg_skips_sequence(self):
        report = self.replay(frames(pause=True))
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["totals"]["long_media_gap"], 1)
        self.assertEqual(report["totals"]["ingress_without_egress"], 0)
        self.assertEqual(report["totals"]["ingress_sequence_gaps"], 0)

    def test_recorder_requires_manifest_and_zero_kernel_drops(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            metadata = {"schema": 1, "snaplen": 96, "cpu": 12, "filter": "udp",
                        "argv": ["tcpdump"], "started_epoch": .6, "ended_epoch": 5.5}
            files = {"recorder.json": json.dumps(metadata).encode(), "rtp-headers.pcap": b"fixture",
                     "rtp-headers.log": b"1 packets captured\n0 packets dropped by kernel\n"}
            for name, content in files.items():
                (directory / name).write_bytes(content)
            manifest = directory / "manifest.sha256"
            with self.assertRaises(FileNotFoundError):
                recorder_evidence(directory)
            manifest.write_text("".join(f"{sha256(content).hexdigest()}  ./{name}\n" for name, content in files.items()))
            self.assertEqual(recorder_evidence(directory)[0], 1)
            bad = b"1 packets captured\n1 packets dropped by kernel\n"
            (directory / "rtp-headers.log").write_bytes(bad)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                recorder_evidence(directory)
            manifest.write_text(manifest.read_text().replace(
                sha256(files["rtp-headers.log"]).hexdigest(), sha256(bad).hexdigest()))
            with self.assertRaisesRegex(ValueError, "zero descartes"):
                recorder_evidence(directory)
