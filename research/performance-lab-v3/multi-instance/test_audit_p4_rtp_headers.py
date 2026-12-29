from hashlib import sha256
import gzip
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audit_p4_rtp_headers import audit, MAX_DIALOGUE_S, PORT, recorder_evidence, _iter_pcap


LOCAL = "127.0.0.1"
UAC, UAS, SBC = "192.168.56.10", "192.168.56.30", "192.168.56.20"
MEDIA = {
    "caller": (UAC, 21000), "callee": (UAS, 23000), "offer": (SBC, 32000), "answer": (SBC, 32002),
    "offered": 0.9, "answered": 1.0, "deleted": 5.1, "closed": 5.35,
}
WINDOW = (2.0, 4.0)


def record(at, origin, target, data, ip_total=200):
    return at, (origin[0], target[0], origin[1], target[1], data, ip_total), 1


def frames(*, dropped=(), reorder=False, duplicate=False, pause=False, payload_type=8, ip_total=200,
           peer_format=None, transcoding_offset=80):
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
            identity = ((65510 + i) & 0xffff, (0xfffffd00 + i * 160) & 0xffffffff,
                        11 if name == "forward" else 12)
            caller_format = payload_type, ip_total
            callee_format = peer_format or caller_format
            incoming, outgoing = (caller_format, callee_format) if name == "forward" else (callee_format, caller_format)
            ingress_data = struct.pack("!BBHII", 0x80, incoming[0], *identity)
            seq, timestamp, ssrc = identity
            if peer_format is not None and name == "forward":
                timestamp = (timestamp + transcoding_offset) % (1 << 32)
            egress_data = struct.pack("!BBHII", 0x80, outgoing[0], seq, timestamp, ssrc)
            if (name, "ingress", i) not in dropped:
                packets.append(record(at, MEDIA[source], MEDIA[relay_in], ingress_data, incoming[1]))
            if (name, "egress", i) not in dropped:
                delay = .04 if reorder and (name, i) == ("forward", 60) else .01
                packets.append(record(at + delay, MEDIA[relay_out], MEDIA[sink], egress_data, outgoing[1]))
                if duplicate and (name, i) == ("forward", 50):
                    packets.append(record(at + delay + .001, MEDIA[relay_out], MEDIA[sink], egress_data, outgoing[1]))
    packets.append(record(5.25, (LOCAL, 65400), marker, b"LUMINOR-P4-WIRE-END"))
    return sorted(packets, key=lambda packet: packet[0])


class HeaderAuditTests(unittest.TestCase):
    def replay_quiet(self, *, first_bye=4.8, window=(0.8, 5.5), expected=151):
        packets = frames()
        packets[0] = (-0.3, *packets[0][1:])
        packets[-1] = (6.6, *packets[-1][1:])
        session = dict(MEDIA, answered=1.2, first_bye=first_bye, delete_request=4.9, deleted=5.09)
        with patch("audit_p4_rtp_headers._ipv4_udp", side_effect=lambda raw, _: raw):
            return audit(packets, {(22250, session["deleted"]): session}, window, len(packets), (-0.4, 6.7),
                         quiet_frames=expected)

    def test_quiet_gate_requires_whole_dialogues_exact_frames_and_both_clocks(self):
        passed = self.replay_quiet()
        self.assertEqual(passed["status"], "PASS")
        self.assertEqual(passed["pre_bye_quiet"]["qualified_directions"], 2)
        self.assertAlmostEqual(passed["pre_bye_quiet"]["minimum_to_bye_ms"], 194.0)
        self.assertAlmostEqual(passed["pre_bye_quiet"]["minimum_to_delete_request_ms"], 294.0)
        for result in (self.replay_quiet(first_bye=4.61), self.replay_quiet(expected=150)):
            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["pre_bye_quiet"]["failed_directions"], 2)
        incomplete = self.replay_quiet(window=(1.0, 5.5))
        self.assertEqual(incomplete["status"], "FAIL")
        self.assertEqual(incomplete["pre_bye_quiet"]["qualified_directions"], 0)

    def replay(self, packets, count=None, codec="PCMA", peer_codec=None):
        with patch("audit_p4_rtp_headers._ipv4_udp", side_effect=lambda raw, _: raw):
            return audit(packets, {(22250, 5.1): MEDIA}, WINDOW, count or len(packets), (0.6, 5.5),
                         codec=codec, peer_codec=peer_codec)

    def test_continuous_pass_through_requires_correct_payload_type_and_size(self):
        for codec, pt, size in (("PCMU", 0, 200), ("G729", 18, 60)):
            with self.subTest(codec=codec):
                passed = self.replay(frames(payload_type=pt, ip_total=size), codec=codec)
                self.assertEqual((passed["status"], passed["codec"]), ("PASS", codec))
                with self.assertRaisesRegex(ValueError, f"IPv4/RTP {codec}"):
                    self.replay(frames(payload_type=8, ip_total=size), codec=codec)
                with self.assertRaisesRegex(ValueError, f"IPv4/RTP {codec}"):
                    self.replay(frames(payload_type=pt, ip_total=size + 1), codec=codec)

    def test_transcoding_requires_explicit_codec_and_correct_format_on_every_leg(self):
        packets = frames(peer_format=(18, 60))
        report = self.replay(packets, peer_codec="G729")
        self.assertEqual((report["status"], report["codec"], report["peer_codec"]), ("PASS", "PCMA", "G729"))
        self.assertNotIn("peer_codec", self.replay(frames()))
        wrong_offset = self.replay(frames(peer_format=(18, 60), transcoding_offset=0), peer_codec="G729")
        self.assertGreater(wrong_offset["totals"]["identity_discrepancies"], 0)
        with self.assertRaisesRegex(ValueError, "IPv4/RTP PCMA"):
            self.replay(packets)
        with self.assertRaisesRegex(ValueError, "PCMA e G729"):
            self.replay(packets, peer_codec="PCMU")
        with self.assertRaisesRegex(ValueError, "diferente de G729 na perna"):
            self.replay(frames(), peer_codec="G729")
        with self.assertRaisesRegex(ValueError, "IPv4/RTP"):
            self.replay(frames(peer_format=(18, 61)), peer_codec="G729")

    def test_transcoding_retains_continuity_and_identity_gates(self):
        broken = frames(peer_format=(18, 60), dropped={("forward", "egress", 45)}, reorder=True, duplicate=True)
        report = self.replay(broken, peer_codec="G729")
        self.assertEqual(report["status"], "FAIL")
        for key in ("ingress_without_egress", "duplicates", "reordered", "egress_sequence_gaps"):
            self.assertEqual(report["totals"][key], 1, key)

        rewritten = []
        for at, raw, link in frames(peer_format=(18, 60)):
            src, dst, sport, dport, data, ip_total = raw
            if (src, sport, dst, dport) == (*MEDIA["offer"], *MEDIA["callee"]):
                data = data[:8] + struct.pack("!I", 99)
            rewritten.append((at, (src, dst, sport, dport, data, ip_total), link))
        report = self.replay(rewritten, peer_codec="G729")
        self.assertEqual(report["status"], "FAIL")
        self.assertGreater(report["totals"]["identity_discrepancies"], 0)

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

    def replay_long(self, packets, sessions):
        with patch("audit_p4_rtp_headers._ipv4_udp", side_effect=lambda raw, _: raw):
            return audit(packets, sessions, (2.0, 1802.0), len(packets), (0.6, 1803.5))

    def long_fixture(self, dropped=()):
        first, second = frames(dropped=dropped), frames()
        shift = 1798.0
        first_media = dict(MEDIA, answered=1.2, deleted=5.05, closed=5.3)
        second_media = {key: val + shift if isinstance(val, float) else val for key, val in first_media.items()}
        sessions = {(22250, first_media["deleted"]): first_media, (22250, second_media["deleted"]): second_media}
        packets = first[:-1] + [(at + shift, raw, link) for at, raw, link in second[1:]]
        return packets, sessions

    def test_long_window_releases_reused_tuples_and_preserves_reports(self):
        packets, sessions = self.long_fixture()
        report = self.replay_long(packets, sessions)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["stable_directions"], 4)
        self.assertEqual(report["peak_resident_directions"], 2)
        self.assertEqual(report["resident_directions_retired_before_eof"], 2)
        broken, _ = self.long_fixture({("forward", "egress", 45)})
        report = self.replay_long(broken, sessions)
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["directions"][0]["ingress_without_egress"], 1)

    def test_clock_order_tolerates_small_lag_and_rejects_late_packet(self):
        packets, sessions = self.long_fixture()
        packets[2], packets[3] = packets[3], packets[2]
        self.assertEqual(self.replay_long(packets, sessions)["status"], "PASS")
        packets.insert(-1, packets[2])
        with self.assertRaisesRegex(ValueError, "atrasado além da tolerância"):
            self.replay_long(packets, sessions)

    def test_retirement_keeps_inclusive_boundary_at_the_watermark(self):
        packets, sessions = self.long_fixture()
        sessions[(22250, 5.05)]["closed"] = 8.0
        marker = record(9.0, MEDIA["caller"], MEDIA["answer"], b"\x80\xc8")
        late = record(8.0, MEDIA["caller"], MEDIA["answer"], packets[7][1][4])
        index = next(i for i, (at, _, _) in enumerate(packets) if at > 10)
        packets[index:index] = [marker, late]
        report = self.replay_long(packets, sessions)
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["totals"]["duplicates"], 1)

    def test_dialogue_duration_and_observed_sequence_span_are_bounded(self):
        packets, sessions = self.long_fixture()
        first = sessions[(22250, 5.05)]
        first["closed"] = first["offered"] + MAX_DIALOGUE_S
        with self.assertRaisesRegex(ValueError, "intervalo do diálogo RTP"):
            self.replay_long(packets, sessions)
        packets, sessions = self.long_fixture()
        origin = 65510
        tick = 0xfffffd00
        data = struct.pack("!BBHII", 0x80, 8, (origin + 32768) & 0xffff,
                           (tick - 32768 * 160) & 0xffffffff, 11)
        packets.insert(2, record(1.598, MEDIA["caller"], MEDIA["answer"], data))
        with self.assertRaisesRegex(ValueError, "sequência RTP atingiu meia-volta"):
            self.replay_long(packets, sessions)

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

    def test_gzip_verifies_manifest_and_stream_integrity(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            metadata = {"schema": 1, "snaplen": 96, "cpu": 12, "filter": "udp", "format": "gzip",
                        "argv": ["tcpdump"], "started_epoch": .6, "ended_epoch": 5.5}
            raw = struct.pack("<IHHIIIIIIII", 0xa1b2c3d4, 2, 4, 0, 0, 96, 1, 2, 0, 3, 3) + b"rtp"
            compressed = gzip.compress(raw)
            files = {"recorder.json": json.dumps(metadata).encode(), "rtp-headers.pcap.gz": compressed,
                     "rtp-headers.log": b"1 packets captured\n0 packets dropped by kernel\n"}
            manifest = directory / "manifest.sha256"

            def write_inputs():
                for name, content in files.items():
                    (directory / name).write_bytes(content)
                manifest.write_text("".join(f"{sha256(content).hexdigest()}  ./{name}\n"
                                            for name, content in files.items()))

            write_inputs()
            count, hashes, _, capture = recorder_evidence(directory)
            self.assertEqual(count, 1)
            self.assertEqual(hashes["rtp-headers.pcap.gz"], sha256(compressed).hexdigest())
            self.assertEqual(list(_iter_pcap(capture, strict_records=True)), [(2.0, b"rtp", 1)])
            for bad, error in (
                (compressed[:-8], EOFError),
                (compressed[:-8] + bytes([compressed[-8] ^ 1]) + compressed[-7:], gzip.BadGzipFile),
                (compressed + b"garbage", gzip.BadGzipFile),
            ):
                files["rtp-headers.pcap.gz"] = bad
                write_inputs()
                _, _, _, capture = recorder_evidence(directory)
                with self.assertRaises(error):
                    list(_iter_pcap(capture, strict_records=True))
            files["rtp-headers.pcap"] = raw
            write_inputs()
            with self.assertRaisesRegex(ValueError, "manifesto ambíguo"):
                recorder_evidence(directory)
