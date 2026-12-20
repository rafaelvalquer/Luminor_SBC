import io
import struct
import unittest

from bridge_internal_latency import EGRESS, INGRESS, LOCAL, analyze


def sdp(host, port):
    return f"v=0\r\nc=IN IP4 192.168.56.{host}\r\nm=audio {port} RTP/AVP 8\r\n".encode()


def sip(identity, host, port):
    return (b"INVITE sip:7000@lab SIP/2.0\r\nCSeq: 1 INVITE\r\nTo: <sip:7000@lab>\r\n"
            b"Call-ID: " + identity + b"\r\n\r\n" + sdp(host, port))


def ng(cookie, field, value, host, port):
    body = sdp(host, port)
    return cookie + b" d" + field + value + f"3:sdp{len(body)}:".encode() + body + b"e"


def events(*, offer_port=21000, relay=20000, answer_cookie=b"a", reply_time=5, client=33000):
    return [
        (1, INGRESS, 5061, 5061, sip(b"uac", 10, 21000)),
        (3, LOCAL, client, 2223, ng(b"a", b"7:command", b"5:offer", 10, offer_port)),
        (reply_time, LOCAL, 2223, client, ng(answer_cookie, b"6:result", b"2:ok", 20, relay)),
        (8, EGRESS, 5061, 5061, sip(b"sbc", 20, 20000)),
    ]


def pcap(rows):
    header = struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
    records = []
    for ms, pair, source, dest, payload in sorted(rows, key=lambda row: row[0]):
        udp = struct.pack("!HHHH", source, dest, 8 + len(payload), 0) + payload
        ip = bytearray(20)
        ip[0], ip[9] = 0x45, 17
        struct.pack_into("!H", ip, 2, 20 + len(udp))
        ip[12:16], ip[16:20] = pair
        frame = bytes(12) + b"\x08\x00" + ip + udp
        sec, micros = divmod(ms * 1000, 1_000_000)
        records.append(struct.pack("<IIII", sec, micros, len(frame), len(frame)) + frame)
    return io.BytesIO(header + b"".join(records))


class BridgeInternalLatencyTest(unittest.TestCase):
    def test_retransmissions_do_not_extend_the_measurement(self):
        original = events()
        duplicates = [(ms + 20, pair, sport, dport, payload)
                      for ms, pair, sport, dport, payload in original]
        report = analyze(pcap(original + duplicates), 1)
        self.assertEqual(report, {"calls": 1, "latency_ms": {
            "ingress_to_offer": dict.fromkeys(("p50", "p95", "p99"), 2),
            "offer_to_ng_response": dict.fromkeys(("p50", "p95", "p99"), 2),
            "ng_response_to_egress": dict.fromkeys(("p50", "p95", "p99"), 3),
            "ingress_to_egress": dict.fromkeys(("p50", "p95", "p99"), 7),
        }})

    def test_same_cookie_on_distinct_ng_clients_is_correlated_by_sdp(self):
        alternate = [
            (2, INGRESS, 5067, 5067, sip(b"uac-2", 10, 21002)),
            (4, LOCAL, 33100, 2223, ng(b"a", b"7:command", b"5:offer", 10, 21002)),
            (9, LOCAL, 2223, 33100, ng(b"a", b"6:result", b"2:ok", 20, 20002)),
            (11, EGRESS, 5067, 5067, sip(b"sbc-2", 20, 20002)),
        ]
        report = analyze(pcap(events() + alternate), 2)
        self.assertEqual(report["latency_ms"]["offer_to_ng_response"], {"p50": 2, "p95": 5, "p99": 5})

    def test_ingress_order_uses_capture_time_and_keeps_percentiles(self):
        first = [
            (0, INGRESS, 5067, 5067, sip(b"private-first", 10, 21002)),
            (4, LOCAL, 33100, 2223, ng(b"a", b"7:command", b"5:offer", 10, 21002)),
            (9, LOCAL, 2223, 33100, ng(b"a", b"6:result", b"2:ok", 20, 20002)),
            (11, EGRESS, 5067, 5067, sip(b"private-peer", 20, 20002)),
        ]
        rows = events() + first
        baseline = analyze(pcap(rows), 2)
        report = analyze(pcap(rows), 2, include_ingress_order=True)
        order = report.pop("ingress_order")
        self.assertEqual(report, baseline)
        self.assertEqual(order, [
            {"ordinal": 1, "ingress_offset_ns": 0, "durations_ns": {
                "ingress_to_offer": 4_000_000, "offer_to_ng_response": 5_000_000,
                "ng_response_to_egress": 2_000_000, "ingress_to_egress": 11_000_000}},
            {"ordinal": 2, "ingress_offset_ns": 1_000_000, "durations_ns": {
                "ingress_to_offer": 2_000_000, "offer_to_ng_response": 2_000_000,
                "ng_response_to_egress": 3_000_000, "ingress_to_egress": 7_000_000}},
        ])

    def test_local_rc2_uses_the_selected_ng_port(self):
        for port in (22230, 22231):
            actual = [(ms, pair, port if source == 2223 else source,
                       port if destination == 2223 else destination, payload)
                      for ms, pair, source, destination, payload in events()]
            with self.subTest(port=port):
                report = analyze(pcap(actual), 1, ng_port=port)
                self.assertEqual(report["latency_ms"]["ingress_to_egress"]["p99"], 7)
                with self.assertRaisesRegex(ValueError, "Cobertura"):
                    analyze(pcap(actual), 1)

    def test_missing_or_ambiguous_matches_are_rejected(self):
        cases = (
            (events(answer_cookie=b"b"), "Resposta NG ausente"),
            (events(reply_time=2), "Cronologia"),
            (events(offer_port=21002), "correspondência SIP"),
            (events(relay=20004), "correspondência SIP"),
            (events()[:-1], "Quantidade"),
            (events() + [(9, INGRESS, 5060, 5060, sip(b"another", 10, 21000))], "Quantidade"),
            (events() + [(9, LOCAL, 2223, 33000, ng(b"a", b"6:result", b"2:ok", 20, 20004))], "ambígua"),
        )
        for rows, reason in cases:
            for include_order in (False, True):
                with self.subTest(reason=reason, include_order=include_order), self.assertRaisesRegex(ValueError, reason):
                    analyze(pcap(rows), 1, include_ingress_order=include_order)


if __name__ == "__main__":
    unittest.main()
