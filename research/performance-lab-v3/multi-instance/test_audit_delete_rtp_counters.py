import unittest
from unittest.mock import patch

from audit_delete_rtp_counters import reconcile


LOCAL = "127.0.0.1"
CLIENT, PORT = 49000, 22250


def stream(host, port, media, incoming, outgoing):
    def ssrc(identity):
        return {b"SSRC": identity, b"packets": 1, b"bytes": 172, b"last RTP seq": 10,
                b"last RTP timestamp": 1600}

    return {b"flags": [b"RTP"], b"local port": media,
            b"endpoint": {b"address": host.encode(), b"port": port, b"family": b"IPv4"},
            b"stats": {b"packets": 1, b"bytes": 172, b"errors": 0},
            b"stats_out": {b"packets": 1, b"bytes": 172, b"errors": 0},
            b"ingress SSRCs": [ssrc(incoming)], b"egress SSRCs": [ssrc(outgoing)]}


def fixture(codec=b"PCMA/8000"):
    caller = ["192.168.56.10", 21000]
    callee = ["192.168.56.30", 23000]
    streams = (stream(*caller, 32002, 1, 2), stream(*callee, 32000, 2, 1))
    tags = {str(i).encode(): {b"medias": [{b"codec": codec, b"streams": [entry]}]}
            for i, entry in enumerate(streams)}
    reply = {b"result": b"ok", b"tags": tags}
    sessions = {(PORT, 5.1): {"caller": caller, "callee": callee,
                             "answer": ["192.168.56.20", 32002], "offer": ["192.168.56.20", 32000]}}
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
