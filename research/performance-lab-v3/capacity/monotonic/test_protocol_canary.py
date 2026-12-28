from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
import unittest

from protocol_canary import CONTROL_MAGIC, independent_sip_ties, parse_udp, verify


SBC = "192.168.56.20"
CALLER, CALLEE = "192.168.56.10", "192.168.56.30"


def udp(src, dst, sport, dport, body, ident=0):
    ethernet = bytes(12) + bytes.fromhex("0800")
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 28 + len(body), ident, 0, 64, 17, 0,
                     socket.inet_aton(src), socket.inet_aton(dst))
    return ethernet + ip + struct.pack("!HHHH", sport, dport, 8 + len(body), 0) + body


def sip(method, cseq, response=False):
    line = "SIP/2.0 200 OK" if response else f"{method} sip:a@localhost SIP/2.0"
    return f"{line}\r\nCall-ID: proof\r\nCSeq: {cseq} {method}\r\n\r\n".encode()


def packets():
    sip_packets = [
        udp(CALLER, SBC, 5070, 5060, sip(method, cseq))
        if not response else udp(SBC, CALLER, 5060, 5070, sip(method, cseq, True))
        for method, cseq in (("INVITE", 1), ("INVITE", 2), ("BYE", 3)) for response in (False, True)
    ]
    ng_packets = []
    for index, verb in enumerate((b"offer", b"answer", b"delete"), 1):
        cookie = f"ng{index} ".encode()
        ng_packets.extend((
            udp("127.0.0.1", "127.0.0.1", 42000, 22250, cookie + b"d7:command" + str(len(verb)).encode()
                + b":" + verb + b"e"),
            udp("127.0.0.1", "127.0.0.1", 22250, 42000, cookie + b"d6:result2:oke"),
        ))
    media = bytes.fromhex("8008000000000000deedbeef") + b"\xd5" * 160
    audio = [udp(src, dst, 33000, 33002, media) for src, dst in
             ((CALLER, SBC), (SBC, CALLEE), (CALLEE, SBC), (SBC, CALLER))]
    return sip_packets + ng_packets + audio


class IndependentSipTiesTest(unittest.TestCase):
    def setUp(self):
        self.inbound = udp(CALLER, SBC, 5060, 5060, sip("INVITE", 1))
        self.outbound = udp(SBC, CALLEE, 5060, 5060, sip("INVITE", 3).replace(b"Call-ID: proof", b"Call-ID: other"))
        self.records = [(1000, self.inbound), (1000, self.outbound)]

    def test_accepts_two_known_shards_without_inferring_an_order(self):
        mapping = {CALLER: 0, CALLEE: 1}
        [tie] = independent_sip_ties(self.records, SBC, 5060, mapping)
        self.assertEqual(tie["monotonic_ns"], 1000)
        self.assertEqual(tie["causal_order"], "not_inferred")
        self.assertEqual([entry["shard"] for entry in tie["packets"]], [0, 1])

    def test_refuses_two_peers_of_the_same_shard(self):
        with self.assertRaisesRegex(ValueError, "shards independentes"):
            independent_sip_ties(self.records, SBC, 5060, {CALLER: 0, CALLEE: 0})

    def test_refuses_ng_ties(self):
        ng = udp("127.0.0.1", "127.0.0.1", 42000, 22250, b"ng")
        with self.assertRaisesRegex(ValueError, "fora da sinalização SIP"):
            independent_sip_ties([(1000, self.inbound), (1000, ng)], SBC, 5060, {CALLER: 0, CALLEE: 1})

    def test_refuses_shared_linked_id_across_shards(self):
        linked = sip("INVITE", 3).replace(b"Call-ID: proof",
                                         b"Call-ID: other\r\nX-Luminor-Inbound-Call-ID: proof")
        outbound = udp(SBC, CALLEE, 5060, 5060, linked)
        with self.assertRaisesRegex(ValueError, "identificador de diálogo compartilhado"):
            independent_sip_ties([(1000, self.inbound), (1000, outbound)], SBC, 5060, {CALLER: 0, CALLEE: 1})


class ProtocolCanaryTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.frames = packets()
        (self.directory / "tcpdump.log").write_text("0 packets dropped by kernel\n")

    def save(self, monotonic=None, wall=None, *, inversion=True, dropped=0, truncated=False, seconds_test=False,
             ties=None, control_only=False):
        if monotonic is None:
            monotonic = self.frames
        if wall is None:
            wall = self.frames
        if ties is None:
            ties = {}
        spacing = 125_000_000 if seconds_test else 10
        if control_only:
            trace = bytearray(CONTROL_MAGIC)
            for n, frame in enumerate(monotonic):
                trace.extend(struct.pack("<QI", 1000 + spacing * ties.get(n, n), len(frame)) + frame)
            trace.extend(struct.pack("<QIQ", 0, 0, dropped))
            (self.directory / "monotonic.bin").write_bytes(trace)
        else:
            rows = ["ready", *(f"{1000 + spacing * ties.get(n, n)},{frame.hex()}"
                               for n, frame in enumerate(monotonic)), f"dropped,{dropped}"]
            (self.directory / "monotonic.log").write_text("\n".join(rows) + "\n")
        pcap = bytearray(bytes.fromhex("d4c3b2a1") + struct.pack("<HHIIII", 2, 4, 0, 0, 65535, 1))
        for n, frame in enumerate(wall):
            if seconds_test:
                seconds, timestamp = divmod(7_000_000 + n * 125_000 - (1500 if n >= 8 else 0), 1_000_000)
            else:
                seconds, timestamp = 7, n - 2 if inversion and n == 4 else n
            capture = frame[:-1] if truncated and n == 5 else frame
            pcap.extend(struct.pack("<IIII", seconds, timestamp, len(capture), len(frame)))
            pcap.extend(capture)
        (self.directory / "wall.pcap").write_bytes(pcap)

    def check(self, **options):
        return verify(self.directory, **({"sbc_ip": SBC, "sip_port": 5060, "ng_ports": {22250}, "rtp_pt": 8,
                                          "require_reinvite": True} | options))

    def save_ping_tie(self, *, second_port=22251, mutation=None):
        loopback = "127.0.0.1"
        self.frames = packets()[:-4]
        for frame in self.frames[6:12]:
            row = parse_udp(frame)
            self.frames.append(udp(row.src, row.dst, 22251 if row.sport == 22250 else row.sport,
                                   22251 if row.dport == 22250 else row.dport, row.payload))
        self.frames.append(udp(loopback, loopback, 41998, 31998, b"marker"))
        a = len(self.frames)
        pairs = (
            (22250, 42003, b"cookie-a d7:command4:pinge", b"cookie-a d6:result4:ponge"),
            (second_port, 42004, b'cookie-b {"command":"ping"}', b'cookie-b {"result":"pong"}'),
        )
        for port, client, request, response in pairs:
            self.frames.extend((udp(loopback, loopback, client, port, request),
                                udp(loopback, loopback, port, client, response)))
        ties = {a + 1: a + 3}
        if mutation == "missing":
            self.frames[a] = udp(loopback, loopback, 41998, 31998, b"second marker")
        if mutation == "duplicate":
            row = parse_udp(self.frames[a])
            self.frames.append(udp(row.src, row.dst, row.sport, row.dport, row.payload, ident=1))
        if mutation == "inverted":
            ties[a] = a + 4
        if mutation == "same_exchange":
            ties[a] = a + 3
        if mutation == "sip":
            ties[0] = a + 3
        if mutation == "offer":
            ties[6] = a + 3
        if mutation == "ambiguous_json":
            self.frames[a + 3] = udp(loopback, loopback, second_port, 42004,
                                     b'cookie-b {"result":"ok","result":"pong"}')
        if mutation == "control_inverted":
            ties[6] = 8
            ties[8] = 6
        self.save(control_only=True, ties=ties)

    def check_ping_tie(self, **options):
        return self.check(control_only=True, ng_ports={22250, 22251}, marker_ports={31998}, **options)

    def with_ssrc(self, index, ssrc):
        frame = bytearray(self.frames[index])
        struct.pack_into("!I", frame, 50, ssrc)
        return bytes(frame)

    def test_matches_full_datagrams_with_wall_clock_backstep(self):
        self.save()
        result = self.check()
        self.assertEqual(result["capture_realtime_backsteps"], 1)
        self.assertEqual(result["packets_by_protocol"], {"sip": 6, "ng": 6, "rtp": 4})
        self.assertEqual(result["sip"]["dialogs_with_reinvite"], 1)

    def test_different_late_bytes_do_not_join(self):
        self.save(wall=self.frames[:-1] + [self.frames[-1][:-1] + b"\xe0"])
        with self.assertRaisesRegex(ValueError, "sem par exato"):
            self.check()

    def test_keeps_large_ng_reply_without_truncation(self):
        body = b"stats d4:more5000:" + b"x" * 5000 + b"6:result2:oke"
        self.frames.append(udp("127.0.0.1", "127.0.0.1", 22250, 42000, body))
        self.save()
        self.assertEqual(self.check()["packets_by_protocol"]["ng"], 7)

    def test_detects_offset_shift_without_rewriting_wall_time(self):
        self.save(seconds_test=True)
        result = self.check()
        self.assertEqual(result["capture_realtime_backsteps"], 0)
        self.assertEqual(result["sampled_realtime_offset_shifts"],
                         [{"before_second": 0, "after_second": 1, "change_ns": -1_500_000}])

    def test_identical_retransmission_is_ambiguous(self):
        self.frames.append(self.frames[0])
        self.save()
        with self.assertRaisesRegex(ValueError, "identidade ambígua"):
            self.check()

    def test_retransmission_with_distinct_ipv4_id_can_join(self):
        clone = bytearray(self.frames[0])
        clone[19] = 1
        self.frames.append(bytes(clone))
        self.save()
        self.assertEqual(self.check()["sip"]["invite_requests"], 3)

    def test_ng_time_inversion_is_not_repaired(self):
        source = self.frames.copy()
        source[6:8] = reversed(source[6:8])
        self.save(monotonic=source)
        with self.assertRaisesRegex(ValueError, "ACK ok"):
            self.check()

    def test_ng_ping_tie_requires_opt_in_and_does_not_infer_order(self):
        self.save_ping_tie()
        with self.assertRaisesRegex(ValueError, "sem ordem monotônica estrita"):
            self.check_ping_tie()
        report = self.check_ping_tie(allow_independent_ng_ping_ties=True)
        tie, = report["independent_ng_ping_ties"]
        self.assertEqual(tie["causal_order"], "not_inferred")
        self.assertEqual({(packet["ng_port"], packet["direction"]) for packet in tie["packets"]},
                         {(22250, "pong"), (22251, "pong")})
        self.assertNotIn("cookie-a", repr(tie))
        self.assertEqual(report["ng"], {"answer": 2, "delete": 2, "offer": 2})

    def test_ng_ping_tie_policy_requires_control_capture(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "captura seletiva"):
            self.check(allow_independent_ng_ping_ties=True)

    def test_ng_ping_tie_rejects_same_instance_and_other_operations(self):
        self.save_ping_tie(second_port=22250)
        with self.assertRaisesRegex(ValueError, "mesma instância"):
            self.check_ping_tie(allow_independent_ng_ping_ties=True)
        for mutation in ("sip", "offer", "ambiguous_json"):
            with self.subTest(mutation=mutation):
                self.save_ping_tie(mutation=mutation)
                with self.assertRaisesRegex(ValueError, "não é ping/pong NG"):
                    self.check_ping_tie(allow_independent_ng_ping_ties=True)

    def test_ng_ping_tie_rejects_missing_duplicate_and_inverted_pair(self):
        for mutation in ("missing", "duplicate", "inverted", "same_exchange"):
            with self.subTest(mutation=mutation):
                self.save_ping_tie(mutation=mutation)
                with self.assertRaisesRegex(ValueError, "único ping e pong|mesma instância"):
                    self.check_ping_tie(allow_independent_ng_ping_ties=True)

    def test_ng_ping_tie_does_not_turn_off_ack_order_check(self):
        self.save_ping_tie(mutation="control_inverted")
        with self.assertRaisesRegex(ValueError, "ACK ok"):
            self.check_ping_tie(allow_independent_ng_ping_ties=True)

    def test_one_way_audio_fails(self):
        self.frames.pop()
        self.save()
        with self.assertRaisesRegex(ValueError, "mídia bidirecional"):
            self.check()

    def test_pcap_snaplen_truncation_fails(self):
        self.save(truncated=True)
        with self.assertRaisesRegex(ValueError, "comprimento ou timestamp PCAP inesperado"):
            self.check()

    def test_ring_drop_fails(self):
        self.save(dropped=1)
        with self.assertRaisesRegex(ValueError, "descartes"):
            self.check()

    def test_independent_egress_timestamps_require_opt_in_and_are_reported_without_order(self):
        for index in (14, 15):
            self.frames[index] = self.with_ssrc(index, 0xDEADBEEF)
        self.save(ties={13: 15})
        paths = [self.directory / name for name in ("monotonic.log", "wall.pcap")]
        original = [path.read_bytes() for path in paths]
        with self.assertRaisesRegex(ValueError, "sem ordem monotônica estrita"):
            self.check()
        report = self.check(allow_independent_rtp_ties=True)
        self.assertEqual(report["packets_by_protocol"], {"sip": 6, "ng": 6, "rtp": 4})
        tie, = report["independent_rtp_ties"]
        self.assertEqual(tie["monotonic_ns"], 1150)
        self.assertEqual(tie["direction"], "egress")
        self.assertEqual(tie["causal_order"], "not_inferred")
        self.assertEqual({row["pcap_record"] for row in tie["packets"]}, {14, 16})
        self.assertEqual({row["ssrc"] for row in tie["packets"]}, {0xDEEDBEEF, 0xDEADBEEF})
        self.assertEqual([path.read_bytes() for path in paths], original)

    def test_rejects_tie_with_same_ssrc_in_distinct_tuples(self):
        self.save(ties={13: 15})
        with self.assertRaisesRegex(ValueError, "tupla ou SSRC RTP repetido"):
            self.check(allow_independent_rtp_ties=True)

    def test_rejects_tie_with_same_tuple_even_with_distinct_ssrc(self):
        self.frames.append(self.with_ssrc(13, 0xDEADBEEF))
        self.save(ties={13: 16})
        with self.assertRaisesRegex(ValueError, "tupla ou SSRC RTP repetido"):
            self.check(allow_independent_rtp_ties=True)

    def test_rejects_ingress_egress_tie_even_with_distinct_ssrc(self):
        self.frames[13] = self.with_ssrc(13, 0xDEADBEEF)
        self.save(ties={12: 13})
        with self.assertRaisesRegex(ValueError, "entre ingresso e egresso RTP"):
            self.check(allow_independent_rtp_ties=True)

    def test_rejects_ties_in_sip_and_ng(self):
        for indices in ({0: 1}, {6: 7}):
            with self.subTest(indices=indices):
                self.save(ties=indices)
                with self.assertRaisesRegex(ValueError, "não é RTP elegível"):
                    self.check(allow_independent_rtp_ties=True)

    def test_rejects_tie_with_rtcp(self):
        rtcp = bytes.fromhex("80c80006deedbeef") + bytes(20)
        self.frames.append(udp(SBC, CALLEE, 33001, 33003, rtcp))
        self.save(ties={13: 16})
        with self.assertRaisesRegex(ValueError, "não é RTP elegível"):
            self.check(allow_independent_rtp_ties=True)

    def test_rejects_tie_with_malformed_rtp_extension(self):
        malformed = bytes.fromhex("9008000000000000deadbeefbe")
        self.frames.append(udp(SBC, CALLEE, 33001, 33003, malformed))
        self.save(ties={13: 16})
        with self.assertRaisesRegex(ValueError, "extensão RTP truncada"):
            self.check(allow_independent_rtp_ties=True)


if __name__ == "__main__":
    unittest.main()
