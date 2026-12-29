import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bridge_capture import media_address
from capacity_media import verify_flow_bindings
from capacity_wire import TAIL_PORT, audit
from media import ensure_g729


UAC, SBC, UAS = "192.168.56.10", "192.168.56.20", "192.168.56.30"
NG = 22250
MARKER = b"tail"


def capture(payload, codec, *, peer=None, shared_relay=False):
    def sdp(host, port, *, destination=False):
        pt, name = peer if destination and peer else (payload, codec)
        return f"c=IN IP4 {host}\r\nm=audio {port} RTP/AVP {pt}\r\na=rtpmap:{pt} {name}\r\n"

    def packet(src, dst, src_port, dst_port, body):
        return src, dst, src_port, dst_port, body, len(body)

    def sip(src, dst, name, method, number, *, status=False, description="", link=""):
        first = "SIP/2.0 200 OK" if status else f"{method} sip:7000@{dst} SIP/2.0"
        tag = ";tag=b" if status or method == "BYE" else ""
        text = (f"{first}\r\nVia: SIP/2.0/UDP {src};branch=z9hG4bK{number}\r\n"
                f"From: <sip:uac@{UAC}>;tag=a\r\nTo: <sip:uas@{UAS}>{tag}\r\n"
                f"Call-ID: {name}\r\nCSeq: {number} {method}\r\n"
                f"X-Luminor-Inbound-Call-ID: {link}\r\n\r\n{description}")
        return packet(src, dst, 5060, 5060, text.encode())

    def ng(operation, description="", *, reply=False):
        fields = {"result": "ok"} if reply else {"command": operation, "call-id": "ng"}
        if description:
            fields["sdp"] = description
        ports = (NG, 49000) if reply else (49000, NG)
        return packet("127.0.0.1", "127.0.0.1", *ports, f"{operation} {json.dumps(fields)}".encode())

    caller = sdp(UAC, 21000)
    callee = sdp(UAS, 23000, destination=True)
    offered = sdp(SBC, 32000, destination=True)
    answered = sdp(SBC, 32000 if shared_relay else 32002)
    return [
        sip(UAC, SBC, "in", "INVITE", 1, description=caller),
        ng("offer", caller), ng("offer", offered, reply=True),
        sip(SBC, UAS, "out", "INVITE", 1, description=offered, link="in"),
        sip(UAS, SBC, "out", "INVITE", 1, status=True, description=callee),
        ng("answer", callee), ng("answer", answered, reply=True),
        sip(SBC, UAC, "in", "INVITE", 1, status=True, description=answered, link="out"),
        sip(UAC, SBC, "in", "BYE", 2), sip(SBC, UAS, "out", "BYE", 2),
        ng("delete"), ng("delete", reply=True),
        sip(UAS, SBC, "out", "BYE", 2, status=True), sip(SBC, UAC, "in", "BYE", 2, status=True),
        packet("127.0.0.1", "127.0.0.1", TAIL_PORT, TAIL_PORT, MARKER),
    ]


class CapacityCodecTest(unittest.TestCase):
    def test_transcoding_binds_each_sip_and_ng_description_to_its_codec(self):
        layout = SimpleNamespace(daemons=[SimpleNamespace(ng_port=NG, set_id=43, port_min=32000, port_max=32199)],
                                 trunk_sets={"pbx_0": 43}, native=False)
        shards = [SimpleNamespace(uac_ip=UAC, uas_ip=UAS, index=0)]
        packets = capture(8, "PCMA/8000", peer=(18, "G729/8000"), shared_relay=True)
        frames = [(now, packet, 1) for now, packet in enumerate(packets, 1)]
        expected = {"expected_packets": len(frames), "peer_payload_type": 18, "peer_rtpmap": "G729/8000"}
        with (patch("capacity_wire._iter_pcap", return_value=frames),
              patch("capacity_wire._ipv4_udp", side_effect=lambda packet, _: packet)):
            proof = audit(Path("wire.pcap"), layout, shards, [1], MARKER, **expected)
            self.assertEqual(proof["confirmed_operations"], 3)
            self.assertEqual(proof["sip_legs_with_bye_200"], 2)
            session = proof["media_sessions"][0]
            self.assertEqual(session["caller"], (UAC, 21000))
            self.assertEqual(session["callee"], (UAS, 23000))
            self.assertEqual(session["offer"], (SBC, 32000))
            self.assertEqual(session["answer"], (SBC, 32000))
            for index, (now, packet, kind) in enumerate(frames[:8]):
                with self.subTest(frame=now), self.assertRaisesRegex(ValueError, "redefiniu"):
                    src, dst, sport, dport, description, _ = packet
                    wrong_codec = (description.replace(b"PCMA/8000", b"G729/8000")
                                   if b"PCMA/8000" in description
                                   else description.replace(b"G729/8000", b"PCMA/8000"))
                    frames[index] = (now, (src, dst, sport, dport, wrong_codec, len(wrong_codec)), kind)
                    try:
                        audit(Path("wire.pcap"), layout, shards, [1], MARKER, **expected)
                    finally:
                        frames[index] = (now, packet, kind)
            frames[:] = [(now, packet, 1) for now, packet in enumerate(
                capture(8, "PCMA/8000", shared_relay=True), 1)]
            with self.assertRaisesRegex(ValueError, "portas fora da reserva"):
                audit(Path("wire.pcap"), layout, shards, [1], MARKER, expected_packets=len(frames))

    def test_exact_g729_rejects_a_fixture_with_extra_packet_without_touching_it(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "voice.g729"
            path.write_bytes(b"\x00" * 40)
            with self.assertRaisesRegex(ValueError, "duração divergente"):
                ensure_g729(path, Path("unused"), 440, 0.02, exact_rtp_packets=1)
            self.assertEqual(path.stat().st_size, 40)
            self.assertEqual(ensure_g729(path, Path("unused"), 440, 0.02), path)
            self.assertEqual(ensure_g729(path, Path("unused"), 440, 0.04, exact_rtp_packets=2), path)

    def test_static_payload_rejects_truncated_explicit_mapping(self):
        sdp = b"c=IN IP4 192.168.56.10\r\nm=audio 21000 RTP/AVP 18\r\n"
        self.assertEqual(media_address(sdp, payload_type=18, rtpmap="G729/8000"), (UAC, 21000))
        for mapping in (b"a=rtpmap:18\r\n", b"a=rtpmap:18 \r\n",
                        b"a=rtpmap:18 G729/8000\r\na=rtpmap:18\r\n"):
            with self.subTest(mapping=mapping), self.assertRaisesRegex(ValueError, "redefiniu"):
                media_address(sdp + mapping, payload_type=18, rtpmap="G729/8000")

    def test_codec_bound_to_sip_ng_and_rtp(self):
        layout = SimpleNamespace(daemons=[SimpleNamespace(ng_port=NG, set_id=43, port_min=32000, port_max=32199)],
                                 trunk_sets={"pbx_0": 43}, native=False)
        shards = [SimpleNamespace(uac_ip=UAC, uas_ip=UAS, index=0)]
        for pt, codec, size in ((0, "PCMU/8000", 160), (18, "G729/8000", 20)):
            with self.subTest(codec=codec):
                packets = capture(pt, codec)
                frames = [(now, packet, 1) for now, packet in enumerate(packets, 1)]
                with (patch("capacity_wire._iter_pcap", return_value=frames),
                      patch("capacity_wire._ipv4_udp", side_effect=lambda packet, _: packet)):
                    proof = audit(Path("wire.pcap"), layout, shards, [1], MARKER,
                                  expected_packets=len(packets), payload_type=pt, rtpmap=codec)
                    self.assertEqual(proof["calls_by_port"], {NG: 1})
                    self.assertEqual(proof["confirmed_operations"], 3)
                    with self.assertRaisesRegex(ValueError, "redefiniu"):
                        audit(Path("wire.pcap"), layout, shards, [1], MARKER,
                              expected_packets=len(packets), payload_type=pt, rtpmap="PCMA/8000")

                data = bytes((128, pt)) + bytes(10 + size)
                frames = [(9, (UAC, SBC, 21000, 32002, data, len(data)), 1),
                          (9.01, (SBC, UAS, 32000, 23000, data, len(data)), 1)]
                with (patch("capacity_media._iter_pcap", return_value=frames),
                      patch("capacity_media._ipv4_udp", side_effect=lambda packet, _: packet)):
                    binding = verify_flow_bindings(Path("media.pcap"), proof["media_sessions"], payload_type=pt)
                    self.assertEqual(binding["same_dialogue_pairs"], 1)
                    with self.assertRaisesRegex(ValueError, "payload type RTP"):
                        verify_flow_bindings(Path("media.pcap"), proof["media_sessions"])
