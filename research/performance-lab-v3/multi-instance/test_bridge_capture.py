import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from dataclasses import replace

from bridge_capture import Packet, parse_rows, read_ng, verify_capture_tail, verify_controls, verify_trace
from bridge_config import PEERS, SBC_IP, make_layout, peers_for
from run_bridge import CONTROLS, verify_teardown


def bencode(value):
    if isinstance(value, bytes):
        return str(len(value)).encode() + b":" + value
    return b"d" + b"".join(bencode(key) + bencode(val) for key, val in sorted(value.items())) + b"e"


def fixture(arm, dialogs=None):
    layout = make_layout(arm, (0, 2, 4, 6))
    rows = []
    overlap = {daemon.ng_port: [] for daemon in layout}
    survivor = {daemon.ng_port: [] for daemon in layout}
    for index, (uac, uas, number) in enumerate(peers_for(layout, dialogs)):
        daemon = layout[index % len(layout)]
        call = f"ng-{index}"
        delete_at = 3.0 + index * 3
        offer, answer = daemon.port_min + 4 * index, daemon.port_min + 4 * index + 2
        offer_sdp = f"c=IN IP4 {SBC_IP}\r\nm=audio {offer} RTP/AVP 8\r\n".encode()
        answer_sdp = f"c=IN IP4 {SBC_IP}\r\nm=audio {answer} RTP/AVP 8\r\n".encode()
        uac_port, uas_port = 21000 + 100 * index, 22000 + 100 * index
        uac_sdp = f"c=IN IP4 {uac}\r\nm=audio {uac_port} RTP/AVP 8\r\n".encode()
        uas_sdp = f"c=IN IP4 {uas}\r\nm=audio {uas_port} RTP/AVP 8\r\n".encode()
        rows.extend([
            Packet(0.8, uac, SBC_IP, 5060, 5060, b"INVITE sip:" + number.encode()
                   + b" SIP/2.0\r\nCall-ID: in-" + number.encode() + b"\r\n\r\n" + uac_sdp),
            Packet(1.8, uas, SBC_IP, 5060, 5060, b"SIP/2.0 200 OK\r\nCSeq: 1 INVITE\r\nCall-ID: out-"
                   + number.encode() + b"\r\n\r\n" + uas_sdp),
        ])
        rows.extend([
            Packet(1, SBC_IP, uas, 5060, 5060, b"INVITE sip:" + number.encode()
                   + b" SIP/2.0\r\nCall-ID: out-" + number.encode() + b"\r\n\r\n" + offer_sdp),
            Packet(2, SBC_IP, uac, 5060, 5060, b"SIP/2.0 200 OK\r\nCSeq: 1 INVITE\r\nCall-ID: in-"
                   + number.encode() + b"\r\n\r\n" + answer_sdp),
        ])
        for source, target, leg in ((uac, SBC_IP, b"in-"), (SBC_IP, uas, b"out-")):
            call_header = b"\r\nCall-ID: " + leg + number.encode() + b"\r\n"
            rows.extend((
                Packet(2.01, source, target, 5060, 5060, b"ACK sip:test SIP/2.0" + call_header),
                Packet(delete_at - 0.01, source, target, 5060, 5060, b"BYE sip:test SIP/2.0" + call_header),
                Packet(delete_at + 0.02, target, source, 5060, 5060,
                       b"SIP/2.0 200 OK\r\nCSeq: 2 BYE" + call_header),
            ))
        for time, operation, sdp in ((0.9, b"offer", offer_sdp), (1.9, b"answer", answer_sdp),
                                     (delete_at, b"delete", b"")):
            cookie = f"cookie-{index}-{operation.decode()} ".encode()
            req = bencode({b"command": operation, b"call-id": call.encode()})
            res = bencode({b"sdp": sdp, b"result": b"ok"})
            rows.extend((Packet(time, "127.0.0.1", "127.0.0.1", 49200, daemon.ng_port, cookie + req),
                         Packet(time + 0.01, "127.0.0.1", "127.0.0.1", daemon.ng_port, 49200, cookie + res)))
        for source, target, source_port, target_port, dport, sport in (
            (uac, uas, uac_port, uas_port, answer, offer),
            (uas, uac, uas_port, uac_port, offer, answer),
        ):
            for seq in range(int((delete_at - 2) / 0.020) - 1):
                time = 2 + seq * 0.020
                rtp = (b"\x80\x08" + seq.to_bytes(2) + (seq * 160).to_bytes(4)
                       + bytes([index, 0, 0, 1]) + bytes([seq % 256]) * 160)
                rows.extend((Packet(time, source, SBC_IP, source_port, dport, rtp),
                             Packet(time + 0.001, SBC_IP, target, sport, target_port, rtp)))
        overlap[daemon.ng_port].append(call)
        if index:
            survivor[daemon.ng_port].append(call)
    return sorted(rows, key=lambda row: row.time), layout, overlap, survivor


class BridgeCaptureTest(unittest.TestCase):
    def test_branches_affinity_and_survivor(self):
        for arm, calls in (("1x4", 2), ("2x2", 2), ("4x1", 4)):
            evidence = verify_trace(*fixture(arm))
            self.assertEqual([call["ng_call_id"] for call in evidence], [f"ng-{n}" for n in range(calls)])
            self.assertTrue(all(item["after_first_delete"] >= 10 for call in evidence[1:] for item in call["rtp"]))

    def test_rejects_fourth_call_on_other_daemon(self):
        packets, layout, overlap, survivor = fixture("4x1")
        request = next(p for p in packets if p.dport == 22233 and b"5:offer" in p.data)
        reply = next(p for p in packets if p.sport == 22233 and p.time == request.time + 0.01)
        packets.extend((replace(request, dport=22232), replace(reply, sport=22232)))
        with self.assertRaisesRegex(ValueError, "mudou de daemon"):
            verify_trace(packets, layout, overlap, survivor)

    def test_same_four_dialogs_on_each_topology(self):
        for arm, sets in (("1x4", [43] * 4), ("2x2", [43, 44, 43, 44]), ("4x1", [43, 44, 45, 46])):
            with self.subTest(arm=arm):
                evidence = verify_trace(*fixture(arm, 4), dialogs=4)
                self.assertEqual([call["set"] for call in evidence], sets)
                self.assertTrue(all(leg["after_first_delete"] >= 10 for call in evidence[1:] for leg in call["rtp"]))

    def test_rejects_fourth_call_without_delete(self):
        packets, layout, overlap, survivor = fixture("4x1")
        partial = [p for p in packets if not (p.dport == 22233 and b"6:delete" in p.data)]
        with self.assertRaisesRegex(ValueError, "lifecycle NG"):
            verify_trace(partial, layout, overlap, survivor)

    def test_accepts_packet_already_in_transit_before_delete_confirmation(self):
        packets, layout, overlap, survivor = fixture("4x1")
        egress = max((p for p in packets if p.src == SBC_IP and p.sport == 30000), key=lambda p: p.time)
        evidence = verify_trace([replace(p, time=3.005) if p == egress else p for p in packets],
                                layout, overlap, survivor)
        self.assertEqual(evidence[0]["rtp"][0]["matched"], 49)

    def test_rejects_ng_on_other_daemon_even_on_retransmit(self):
        packets, layout, overlap, survivor = fixture("2x2")
        request = next(p for p in packets if p.dport == 22230 and b"5:offer" in p.data)
        reply = next(p for p in packets if p.sport == 22230 and p.time == request.time + 0.01)
        packets.extend((replace(request, dport=22231), replace(reply, sport=22231)))
        with self.assertRaisesRegex(ValueError, "mudou de daemon"):
            verify_trace(packets, layout, overlap, survivor)

    def test_rejects_no_survivor_media_and_missing_delete_reply(self):
        packets, layout, overlap, survivor = fixture("2x2")
        late_removed = [p for p in packets if not (3 < p.time < 6 and p.sport in (30104, 30106))]
        with self.assertRaisesRegex(ValueError, "não pareado integralmente"):
            verify_trace(late_removed, layout, overlap, survivor)
        missing_ack = [p for p in packets if not (p.sport == 22230 and b"-delete " in p.data)]
        with self.assertRaisesRegex(ValueError, "sem confirmação ok"):
            verify_trace(missing_ack, layout, overlap, survivor)

    def test_rejects_wrong_sdp_destination_port_and_c_address(self):
        packets, layout, overlap, survivor = fixture("2x2")
        uac, uas, _ = PEERS[0]
        for label, changed in (
            ("tupla SDP", [replace(p, dport=65000) if p.src == SBC_IP and p.dst == uas and p.sport >= 30000
                           else p for p in packets]),
            ("SDP Bridge", [replace(p, data=p.data.replace(b"c=IN IP4 192.168.56.20", b"c=IN IP4 127.0.0.1"))
                            if p.sport == 5060 and p.src == SBC_IP and p.dst == uac else p for p in packets]),
        ):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, label):
                verify_trace(changed, layout, overlap, survivor)

    def test_rejects_crossed_or_direct_media_and_media_after_delete(self):
        packets, layout, overlap, survivor = fixture("2x2")
        egress = next(p for p in packets if p.src == SBC_IP and p.sport == 30000)
        uac, uas, _ = PEERS[0]
        for label, unexpected in (
            ("cruzado", replace(egress, sport=65000, dst=PEERS[1][1])),
            ("direto", replace(egress, src=uac, dst=uas, sport=65000, dport=65001)),
            ("após DELETE", replace(egress, time=3.1)),
            ("160 bytes", replace(egress, data=egress.data[:12])),
        ):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, label):
                verify_trace([*packets, unexpected], layout, overlap, survivor)

    def test_rejects_second_call_without_overlapping_media(self):
        packets, layout, overlap, survivor = fixture("2x2")
        second = set(PEERS[1][:2])
        packets = [p for p in packets
                   if not (p.time < 3 and p.data.startswith(b"\x80\x08")
                           and ({p.src, p.dst} & second))]
        with self.assertRaisesRegex(ValueError, "simultâneo"):
            verify_trace(packets, layout, overlap, survivor)

    def test_rejects_another_ng_cycle_and_error_response_for_same_cookie(self):
        packets, layout, overlap, survivor = fixture("2x2")
        operations = [p for p in packets if p.src == p.dst == "127.0.0.1"
                      and 22231 in (p.sport, p.dport)]
        second_cycle = [replace(p, time=p.time + 20, data=b"replay-" + p.data) for p in operations]
        with self.assertRaisesRegex(ValueError, "lifecycle NG repetido"):
            verify_trace([*packets, *second_cycle], layout, overlap, survivor)
        reply = next(p for p in operations if p.sport == 22231)
        self.assertEqual(len(verify_trace([*packets, reply], layout, overlap, survivor)), 2)
        error = replace(reply, time=reply.time + 20,
                        data=reply.data.split(b" ", 1)[0] + b" " + bencode({b"result": b"error"}))
        with self.assertRaisesRegex(ValueError, "resposta NG com erro"):
            verify_trace([*packets, error], layout, overlap, survivor)

    def test_controls_have_correlated_refusals_and_no_ng(self):
        packets, *_ = fixture("2x2")
        controls = []
        for index, probe in enumerate(CONTROLS):
            start = 0.1 + index * 0.2
            headers = b"\r\nCall-ID: " + probe.call_id + b"\r\nCSeq: 1 INVITE\r\n\r\n"
            controls.extend((
                Packet(start, probe.caller, SBC_IP, 5060, 5060,
                       f"INVITE sip:{probe.number}@{SBC_IP}:5060 SIP/2.0".encode() + headers),
                Packet(start + 0.05, SBC_IP, probe.caller, 5060, 5060,
                       f"SIP/2.0 {probe.status} Control".encode() + headers),
            ))
        verify_controls([*packets, *controls], CONTROLS)
        wrong_uri = replace(controls[0], data=controls[0].data.replace(b"sip:7999@", b"sip:7998@"))
        with self.assertRaisesRegex(ValueError, "R-URI"):
            verify_controls([*packets, wrong_uri, *controls[1:]], CONTROLS)
        contradiction = replace(controls[1], time=0.5,
                                data=controls[1].data.replace(b"SIP/2.0 404", b"SIP/2.0 200"))
        with self.assertRaisesRegex(ValueError, "final contraditória"):
            verify_controls([*packets, *controls, contradiction], CONTROLS)
        for replacement in (b"Call-ID: other-id", b"CSeq: 2 INVITE"):
            field = replacement.split(b":")[0]
            failure = replace(controls[-1], data=b"\r\n".join(
                replacement if line.startswith(field + b":") else line for line in controls[-1].data.split(b"\r\n")))
            with self.assertRaisesRegex(ValueError, "recusa correlacionada"):
                verify_controls([*packets, *controls[:-1], failure], CONTROLS)
        ng_leak = Packet(0.4, "127.0.0.1", "127.0.0.1", 49200, 22230,
                         b"cookie " + bencode({b"command": b"offer"}))
        with self.assertRaisesRegex(ValueError, "operação NG"):
            verify_controls([*packets, *controls, ng_leak], CONTROLS)
        with self.assertRaisesRegex(ValueError, "operação NG"):
            verify_controls([*packets, *controls, replace(ng_leak, dport=22233)], CONTROLS,
                            (22230, 22231, 22232, 22233))

    def test_teardown_requires_no_residual_namespace_processes(self):
        with tempfile.TemporaryDirectory() as scratch, mock.patch("run_bridge.os.WNOHANG", 1, create=True):
            out = Path(scratch)
            with mock.patch("run_bridge.os.waitpid", side_effect=[(42, 0), ChildProcessError]):
                with mock.patch("run_bridge.namespace_processes", return_value={43: (42, "S")}):
                    with self.assertRaisesRegex(RuntimeError, "processos no namespace"):
                        verify_teardown(out, {"engine": {"pid_namespace_local": 42}})
            self.assertEqual(json.loads((out / "teardown.json").read_text())["residual_processes"],
                             {"43": [42, "S"]})
            self.assertFalse((out / "result.json").exists())
            with mock.patch("run_bridge.os.waitpid", side_effect=ChildProcessError):
                with mock.patch("run_bridge.namespace_processes", return_value={}):
                    verify_teardown(out, {"engine": {"pid_namespace_local": 42}})
            self.assertEqual(json.loads((out / "teardown.json").read_text())["residual_processes"], {})

    def test_rejects_duplicates_gaps_bursts_and_discontinuous_rtp(self):
        packets, layout, overlap, survivor = fixture("2x2")
        egress = next(p for p in packets if p.src == SBC_IP and p.sport == 30000)
        ingress = next(p for p in packets if p.dst == SBC_IP and p.dport == 30002)
        for duplicate in (ingress, egress):
            with self.assertRaisesRegex(ValueError, "RTP duplicado"):
                verify_trace([*packets, replace(duplicate, time=duplicate.time + 0.002)],
                             layout, overlap, survivor)
        paired_removed = [p for p in packets if not (p.data == egress.data and p.sport in (21000, 30000))]
        with self.assertRaisesRegex(ValueError, "descontínuo"):
            # Drop a middle packet at both observation points.
            missing = next(p for p in paired_removed if p.src == SBC_IP and p.sport == 30000 and p.time > 2.4)
            verify_trace([p for p in packets if not (p.data == missing.data and p.sport in (21000, 30000))],
                         layout, overlap, survivor)

        def compress(packet):
            if packet.data.startswith(b"\x80\x08") and packet.sport in (21000, 30000):
                return replace(packet, time=2 + (packet.time - 2) / 10)
            return packet

        with self.assertRaisesRegex(ValueError, "cadência RTP"):
            verify_trace([compress(p) for p in packets], layout, overlap, survivor)

    def test_rejects_out_of_order_ng_confirmation(self):
        packets, layout, overlap, survivor = fixture("2x2")
        offer_ack = next(p for p in packets if p.sport == 22230 and b"-offer " in p.data)
        answer_request = next(p for p in packets if p.dport == 22230 and b"-answer " in p.data)
        reordered = [replace(p, time=answer_request.time + 0.005) if p == offer_ack else p
                     for p in packets]
        with self.assertRaisesRegex(ValueError, "confirmações NG fora da ordem"):
            verify_trace(reordered, layout, overlap, survivor)

    def test_capture_tail_keeps_second_bye_and_ng_delete_mandatory(self):
        packets, layout, overlap, survivor = fixture("2x2")
        marker = b"luminor-p4-capture-tail:synthetic"
        tail = Packet(6.35, "127.0.0.1", "127.0.0.1", 49000, 49000, marker)
        self.assertEqual(verify_capture_tail([*packets, tail], 49000, marker), 6.35)
        truncated = [packet for packet in packets if packet.time < 5.8]
        with self.assertRaisesRegex(ValueError, "barreira UDP"):
            verify_capture_tail(truncated, 49000, marker)
        with self.assertRaisesRegex(ValueError, "ACK ou BYE"):
            verify_trace([*truncated, *(p for p in packets if p.time >= 5.8 and p.src == p.dst == "127.0.0.1")],
                         layout, overlap, survivor)

    def test_parses_tshark_rows_and_bencode(self):
        packet = parse_rows("1.5\t127.0.0.1\t127.0.0.1\t22230\t49200\t613a62")[0]
        self.assertEqual(packet.data, b"a:b")
        self.assertEqual(read_ng(b'json {"result":"pong","extra":[1]}')[1][b"result"], b"pong")
        with self.assertRaises(ValueError):
            read_ng(b"cookie d3:foo3:baretrailing")


if __name__ == "__main__":
    unittest.main()
