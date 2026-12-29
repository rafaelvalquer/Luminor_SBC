from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audit_delete_rtp_counters import evidence, media_codecs, reconcile
from scenarios import MODES


LOCAL = "127.0.0.1"
CLIENT, PORT = 49000, 22250


def stream(host, port, media, incoming, outgoing, packet_bytes, *, transcoding=False, forward_egress=False):
    packets = 1000 if transcoding else 1
    wire_bytes = packets * packet_bytes
    ingress_packets = 2 * packets if transcoding else packets
    ingress_bytes = packets * (2 * packet_bytes - 12) if transcoding else wire_bytes
    egress_timestamp = 1680 if forward_egress else 1600

    return {b"flags": [b"RTP"], b"local port": media,
            b"endpoint": {b"address": host.encode(), b"port": port, b"family": b"IPv4"},
            b"stats": {b"packets": packets, b"bytes": wire_bytes, b"errors": 0},
            b"stats_out": {b"packets": packets, b"bytes": wire_bytes, b"errors": 0},
            b"ingress SSRCs": [{b"SSRC": incoming, b"packets": ingress_packets, b"bytes": ingress_bytes,
                                b"last RTP seq": 10, b"last RTP timestamp": 1600}],
            b"egress SSRCs": [{b"SSRC": outgoing, b"packets": packets, b"bytes": wire_bytes,
                               b"last RTP seq": 10, b"last RTP timestamp": egress_timestamp}]}


def fixture(codec=b"PCMA/8000", *, peer_codec=None, peer_packet_bytes=32):
    caller = ["192.168.56.10", 21000]
    callee = ["192.168.56.30", 23000]
    answer_port = 32000 if peer_codec else 32002
    transcoding = peer_codec is not None
    streams = (stream(*caller, answer_port, 1, 2, 172, transcoding=transcoding),
               stream(*callee, 32000, 2, 1, peer_packet_bytes if transcoding else 172,
                      transcoding=transcoding, forward_egress=transcoding))
    tags = {str(i).encode(): {b"medias": [{b"codec": name, b"streams": [entry]}]}
            for i, (entry, name) in enumerate(zip(streams, (codec, peer_codec or codec)))}
    reply = {b"result": b"ok", b"tags": tags}
    sessions = {(PORT, 5.1): {"caller": caller, "callee": callee,
                             "answer": ["192.168.56.20", answer_port], "offer": ["192.168.56.20", 32000]}}
    packets = [(5.0, (LOCAL, LOCAL, CLIENT, PORT, b"req", 0), 1),
               (5.1, (LOCAL, LOCAL, PORT, CLIENT, b"ack", 0), 1)]
    return streams, reply, sessions, packets


class DeleteCountersTest(unittest.TestCase):
    def replay(self, sessions, packets, reply, **options):
        request = {b"command": b"delete", b"call-id": b"test"}
        with (patch("audit_delete_rtp_counters._ipv4_udp", side_effect=lambda raw, _: raw),
              patch("audit_delete_rtp_counters.read_ng",
                    side_effect=lambda raw: (b"cookie", request if raw == b"req" else reply))):
            return reconcile(packets, sessions, **options)

    def test_standard_and_luminor_evidence_declare_the_expected_codecs_and_rc2_variant(self):
        for mode, other_mode in (("standard", "luminor"), ("luminor", "standard")):
            with self.subTest(mode=mode), TemporaryDirectory() as temp_dir:
                calls = list(fixture(peer_codec=b"G729/8000")[2].values())
                calls[0].update(ng_port=PORT, deleted=5.1)
                directory = Path(temp_dir)
                capture = b"fixture"
                digest = sha256(capture).hexdigest()
                manifest = {"capture.pcap": digest}
                (directory / "capture.pcap").write_bytes(capture)
                result = {
                    "mode": mode, "parameters": {"mode_spec": dict(MODES[mode])},
                    "capture_file": {"path": "capture.pcap", "sha256": digest, "bytes": len(capture)},
                    "sip_capture_dropped": "0 packets dropped by kernel",
                    "p4": {"wire": {"complete": True, "media_sessions": calls, "sip_legs_with_bye_200": 2,
                                    "confirmed_operations": 3, "calls_by_port": {str(PORT): 1}}},
                }
                payload = json.dumps(result).encode()
                (directory / "result.json").write_bytes(payload)
                manifest["result.json"] = sha256(payload).hexdigest()
                (directory / "manifest.sha256").write_text("".join(
                    f"{digest}  {filename}\n" for filename, digest in manifest.items()))
                legacy_result = evidence(directory)
                self.assertEqual(legacy_result, ({(PORT, 5.1): calls[0]}, manifest, b"PCMA/8000"))
                self.assertEqual(evidence(directory, include_peer=True), (*legacy_result, b"G729/8000"))
                result["parameters"]["mode_spec"]["rc2_engine"] = MODES[other_mode]["rc2_engine"]
                with self.assertRaisesRegex(ValueError, "variante RC.2"):
                    media_codecs(result)

    def test_transcoding_accepts_codec_bytes_on_both_directions_and_binds_shared_port(self):
        streams, reply, sessions, packets = fixture(peer_codec=b"G729/8000")
        reply[b"tags"] = dict(reversed(list(reply[b"tags"].items())))
        report = self.replay(sessions, packets, reply, peer_codec=b"G729/8000")
        self.assertEqual((report["peer_codec"], report["ingress"], report["egress"], report["differences"]),
                         ("G729/8000", 2000, 2000, []))
        with self.assertRaisesRegex(ValueError, "PCMA/8000 por perna"):
            self.replay(sessions, packets, reply)
        streams[0][b"endpoint"][b"port"] += 2
        with self.assertRaisesRegex(ValueError, "diverge da perna"):
            self.replay(sessions, packets, reply, peer_codec=b"G729/8000")
        streams[0][b"endpoint"][b"port"] -= 2
        reply[b"tags"][b"1"][b"medias"][0][b"codec"] = b"PCMA/8000"
        with self.assertRaisesRegex(ValueError, "diverge da perna"):
            self.replay(sessions, packets, reply, peer_codec=b"G729/8000")

    def test_transcoding_detects_different_ssrc_packets_sequence_timestamp_and_errors(self):
        for field, value in ((b"SSRC", 42), (b"packets", 1001), (b"last RTP seq", 11),
                             (b"last RTP timestamp", 1600), (b"errors", 1)):
            with self.subTest(field=field):
                streams, reply, sessions, packets = fixture(peer_codec=b"G729/8000")
                peer = streams[1]
                if field == b"errors":
                    peer[b"stats_out"][field] = value
                else:
                    peer[b"egress SSRCs"][0][field] = value
                if field == b"packets":
                    peer[b"stats_out"].update({b"packets": 1001, b"bytes": 32032})
                    peer[b"egress SSRCs"][0][b"bytes"] = 32032
                report = self.replay(sessions, packets, reply, peer_codec=b"G729/8000")
                difference, = report["differences"]
                self.assertEqual(difference["direction"], "forward")
                self.assertEqual(difference["ssrc_packet_seq_timestamp_match"], field == b"errors")
                self.assertTrue(difference["rtp_packet_bytes_match"])

    def test_transcoding_requires_ingress_ssrc_to_count_exactly_twice_per_frame(self):
        for count in (1000, 1999, 2002):
            with self.subTest(count=count):
                streams, reply, sessions, packets = fixture(peer_codec=b"G729/8000")
                streams[0][b"ingress SSRCs"][0][b"packets"] = count
                with self.assertRaisesRegex(ValueError, "contadores RTP de fluxo e SSRC"):
                    self.replay(sessions, packets, reply, peer_codec=b"G729/8000")

    def test_transcoding_wrapped_forward_timestamp_passes_and_reverse_offset_fails(self):
        streams, reply, sessions, packets = fixture(peer_codec=b"G729/8000")
        streams[0][b"ingress SSRCs"][0][b"last RTP timestamp"] = (1 << 32) - 40
        streams[1][b"egress SSRCs"][0][b"last RTP timestamp"] = 40
        self.assertEqual(self.replay(sessions, packets, reply, peer_codec=b"G729/8000")["differences"], [])
        streams[0][b"egress SSRCs"][0][b"last RTP timestamp"] += 80
        report = self.replay(sessions, packets, reply, peer_codec=b"G729/8000")
        difference, = report["differences"]
        self.assertEqual(difference["direction"], "reverse")
        self.assertFalse(difference["ssrc_packet_seq_timestamp_match"])

    def test_transcoding_rejects_other_byte_accounting_even_when_packet_identity_matches(self):
        _, reply, sessions, packets = fixture(peer_codec=b"G729/8000", peer_packet_bytes=20)
        report = self.replay(sessions, packets, reply, peer_codec=b"G729/8000")
        self.assertEqual([row["direction"] for row in report["differences"]], ["forward", "reverse"])
        for difference in report["differences"]:
            self.assertTrue(difference["ssrc_packet_seq_timestamp_match"])
            self.assertFalse(difference["rtp_packet_bytes_match"])

    def test_resolves_directions_and_detects_different_last_sequence(self):
        streams, reply, sessions, packets = fixture()
        report = self.replay(sessions, packets, reply)
        self.assertEqual((report["calls"], report["ingress"], report["egress"], report["differences"]),
                         (1, 2, 2, []))
        streams[1][b"egress SSRCs"][0][b"last RTP seq"] = 9
        report = self.replay(sessions, packets, reply)
        self.assertEqual([item["direction"] for item in report["differences"]], ["forward"])

    def test_wrong_daemon_and_ack_time_do_not_satisfy_wire(self):
        _, reply, sessions, packets = fixture()
        for ack in ((5.1, (LOCAL, LOCAL, PORT + 1, CLIENT, b"ack", 0), 1),
                    (5.2, packets[-1][1], 1)):
            with self.subTest(ack=ack), self.assertRaisesRegex(ValueError, "vínculo"):
                self.replay(sessions, [packets[0], ack], reply)

    def test_silent_direction_cannot_pass_on_equal_zero_counts(self):
        streams, reply, sessions, packets = fixture()
        for entry, stats_key, ssrc_key in (
            (streams[0], b"stats", b"ingress SSRCs"), (streams[1], b"stats_out", b"egress SSRCs"),
        ):
            entry[stats_key] = {b"packets": 0, b"bytes": 0, b"errors": 0}
            entry[ssrc_key] = []
        report = self.replay(sessions, packets, reply)
        self.assertEqual([item["direction"] for item in report["differences"]], ["forward"])

    def test_expected_codec_must_be_present_on_both_legs(self):
        for codec in (b"PCMU/8000", b"G729/8000"):
            with self.subTest(codec=codec):
                _, reply, sessions, packets = fixture(codec)
                report = self.replay(sessions, packets, reply, codec=codec)
                self.assertEqual((report["codec"], report["differences"]), (codec.decode(), []))
                with self.assertRaisesRegex(ValueError, "PCMA/8000 por perna"):
                    self.replay(sessions, packets, reply)
                reply[b"tags"][b"1"][b"medias"][0][b"codec"] = b"PCMA/8000"
                with self.assertRaisesRegex(ValueError, f"{codec.decode()} por perna"):
                    self.replay(sessions, packets, reply, codec=codec)
