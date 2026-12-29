import dataclasses
import hashlib
import json
from pathlib import Path
import socket
import struct
import tempfile
import unittest

from audit_sip_process_order import Capture, Datagram, Event, audit, audit_rows


SBC = "192.168.56.20"
CALLER = "192.168.56.10"
CALLEE = "192.168.56.30"


def sdp(ip, port, pt=8, rtpmap=None):
    body = f"c=IN IP4 {ip}\r\nm=audio {port} RTP/AVP {pt}\r\n"
    if rtpmap:
        body += f"a=rtpmap:{pt} {rtpmap}\r\n"
    return body.encode()


def invite(body, call, link=None, answer=False):
    line = "SIP/2.0 200 OK" if answer else "INVITE sip:peer SIP/2.0"
    header = f"{line}\r\nCall-ID: {call}\r\nCSeq: 1 INVITE\r\n"
    if link:
        header += f"X-Luminor-Inbound-Call-ID: {link}\r\n"
    return header.encode() + b"\r\n" + body


def ng(port, cookie, *, command=None, body, session="same-ng-session"):
    if command:
        payload = {"command": command, "call-id": session, "sdp": body.decode()}
        src, dst = 44444, port
    else:
        payload = {"result": "ok", "sdp": body.decode()}
        src, dst = port, 44444
    return Datagram("127.0.0.1", "127.0.0.1", src, dst, cookie.encode() + b" " + json.dumps(payload).encode())


def dialogue(offset=0, *, reuse_rewritten=False, pt=8, rtpmap=None):
    a, b = f"left-{offset}", f"right-{offset}"
    ingress = sdp(CALLER, 10000 + offset, pt, rtpmap)
    egress = sdp(CALLEE, 12000 + offset, pt, rtpmap)
    offer_sdp = sdp(SBC, 21000 + (0 if reuse_rewritten else offset), pt, rtpmap)
    answer_sdp = sdp(SBC, 22000 + (0 if reuse_rewritten else offset), pt, rtpmap)
    offer = ng(22250, f"offer-{offset}", command="offer", body=ingress)
    offer_ack = ng(22250, f"offer-{offset}", body=offer_sdp)
    answer = ng(22250, f"answer-{offset}", command="answer", body=egress)
    answer_ack = ng(22250, f"answer-{offset}", body=answer_sdp)
    sent_invite = Datagram(SBC, CALLEE, 5060, 5060, invite(offer_sdp, b, a))
    sent_200 = Datagram(SBC, CALLER, 5060, 5060, invite(answer_sdp, a, b, answer=True))
    received_invite = Datagram(CALLER, SBC, 5060, 5060, invite(ingress, a))
    received_200 = Datagram(CALLEE, SBC, 5060, 5060, invite(egress, b, answer=True))
    packets = [offer, offer_ack, sent_invite, answer, answer_ack, sent_200]
    events = [Event(p, 10, 11, 100 + offset * 100 + i * 10, 101 + offset * 100 + i * 10)
              for i, p in enumerate(packets)]
    # The OFFER ACK appears after the outbound INVITE on the capture clock.
    captured = [Capture(p, t + offset * 100, offset * 100 + i)
                for i, (p, t) in enumerate(zip([received_invite, *packets[:3], received_200, *packets[3:]],
                                                (90, 100, 121, 120, 128, 130, 140, 150)), 1)]
    return events, captured


def ethernet(p):
    return (bytes(12) + b"\x08\x00"
            + struct.pack("!BBHHHBBH4s4s", 0x45, 0, 28 + len(p.payload), 0, 0, 64, 17, 0,
                          socket.inet_aton(p.src), socket.inet_aton(p.dst))
            + struct.pack("!HHHH", p.sport, p.dport, 8 + len(p.payload), 0)
            + p.payload)


def artifacts(root, events, captured, *, drops=0):
    (root / "bridge").mkdir()
    (root / "clock-control").mkdir()
    with (root / "bridge/sip-process-order.jsonl").open("w", encoding="utf-8") as stream:
        for row in events:
            p = row.packet
            if p.src == SBC:
                kind, peer, local_port, peer_port = "sip_send", p.dst, p.sport, p.dport
            elif p.dport == 22250:
                kind, peer, local_port, peer_port = "ng_send", p.dst, p.sport, p.dport
            else:
                kind, peer, local_port, peer_port = "ng_recv", p.src, p.dport, p.sport
            stream.write(json.dumps({"kind": kind, "pid": row.pid, "tid": row.tid,
                                     "start_ns": row.start, "end_ns": row.end,
                                     "local_port": local_port, "peer_port": peer_port,
                                     "peer_ip": peer, "payload_hex": p.payload.hex()}) + "\n")
    with (root / "clock-control/monotonic.bin").open("wb") as stream:
        stream.write(b"LMRCTL1\n")
        for row in captured:
            frame = ethernet(row.packet)
            stream.write(struct.pack("<QI", row.stamp, len(frame)) + frame)
        stream.write(struct.pack("<QIQ", 0, 0, drops))


def write_wall(root, captured):
    with (root / "clock-control/wall.pcap").open("wb") as stream:
        stream.write(struct.pack("<IHHIIII", 0xA1B23C4D, 2, 4, 0, 0, 8192, 1))
        for i, row in enumerate(captured):
            frame = ethernet(row.packet)
            stream.write(struct.pack("<IIII", 100, i * 100, len(frame), len(frame)) + frame)
    (root / "clock-control/tcpdump.log").write_text("0 packets dropped by kernel\n")


def g729_result(root, *, capacity_eligible=False):
    trace = (root / "bridge/sip-process-order.jsonl").read_bytes()
    (root / "bridge/result.json").write_text(json.dumps({
        "mode": "passthrough_g729",
        "sip_process_order": {
            "trace_sha256": hashlib.sha256(trace).hexdigest(),
            "capacity_eligible": capacity_eligible,
        },
    }))


class SIPProcessOrderTest(unittest.TestCase):
    def test_g729_links_causal_answer_in_process_despite_bpf_inversion(self):
        events, captured = dialogue(pt=18, rtpmap="G729/8000")
        captured[-2] = dataclasses.replace(captured[-2], stamp=170)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifacts(root, events, captured)
            write_wall(root, captured)
            g729_result(root)
            report = audit(root)
        self.assertEqual(report["codec"], "G729")
        self.assertEqual(report["payload_type"], 18)
        self.assertFalse(report["capacity_eligible"])
        self.assertEqual(report["pcap_inversions"]["pcap_sip_minus_reply_ns"], 0)
        self.assertIn("pcap", report["inputs_sha256"])
        answer = next(item for item in report["evidence"] if item["operation"] == "answer")
        self.assertLess(answer["process_ns"]["reply_end"], answer["process_ns"]["sip_start"])
        self.assertLess(answer["bpf_sip_minus_reply_ns"], 0)
        self.assertGreater(answer["pcap_sip_minus_reply_ns"], 0)

    def test_g729_early_tap_requires_matching_native_and_protocol_manifests(self):
        events, captured = dialogue(pt=18, rtpmap="G729/8000")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifacts(root, events, captured)
            write_wall(root, captured)
            g729_result(root)
            clock = root / "clock-control"
            collector = {"tap_protocol": "ETH_P_ALL", "executable_sha256": "a" * 64}
            (clock / "collector.json").write_text(json.dumps(collector))
            with self.assertRaisesRegex(ValueError, "manifesto do canário"):
                audit(root)
            (root / "native-inputs.txt").write_text("clock_control_tap ETH_P_IP\n")
            with self.assertRaisesRegex(ValueError, "identificação do tap"):
                audit(root)
            (root / "native-inputs.txt").write_text("clock_control_tap ETH_P_ALL\n")
            protocol = {
                "status": "PASS",
                "collector": collector,
                "inputs_sha256": {
                    name: hashlib.sha256((clock / name).read_bytes()).hexdigest()
                    for name in ("monotonic.bin", "wall.pcap", "tcpdump.log")
                },
            }
            report_path = clock / "protocol-report.json"
            report_path.write_text(json.dumps(protocol))
            report = audit(root)
            self.assertEqual(report["clock_collector"], collector)
            self.assertIn("clock_protocol", report["inputs_sha256"])
            self.assertFalse(report["capacity_eligible"])
            protocol["inputs_sha256"]["wall.pcap"] = "b" * 64
            report_path.write_text(json.dumps(protocol))
            with self.assertRaisesRegex(ValueError, "qualificação de capturas"):
                audit(root)

    def test_g729_rejects_other_payload_type_or_mapping(self):
        for pt, mapping in ((8, "PCMA/8000"), (18, "G729/16000")):
            with self.subTest(pt=pt, mapping=mapping):
                events, captured = dialogue(pt=pt, rtpmap=mapping)
                with self.assertRaisesRegex(ValueError, "PT 18"):
                    audit_rows(events, captured, codec="G729")

    def test_g729_rejects_missing_wall_match_and_capture_drops(self):
        events, captured = dialogue(pt=18, rtpmap="G729/8000")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifacts(root, events, captured)
            g729_result(root)
            write_wall(root, captured[:-1])
            with self.assertRaisesRegex(ValueError, "sem par exato"):
                audit(root)
            write_wall(root, captured)
            (root / "clock-control/tcpdump.log").write_text("1 packet dropped by kernel\n")
            with self.assertRaisesRegex(ValueError, "zero descartes"):
                audit(root)

    def test_g729_rejects_diagnostic_marked_as_capacity_eligible(self):
        events, captured = dialogue(pt=18, rtpmap="G729/8000")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifacts(root, events, captured)
            write_wall(root, captured)
            g729_result(root, capacity_eligible=True)
            with self.assertRaisesRegex(ValueError, "inelegibilidade"):
                audit(root)

    def test_reports_capture_inversion_despite_order_in_process(self):
        events, captured = dialogue()
        with tempfile.TemporaryDirectory() as tmp:
            artifacts(Path(tmp), events, captured)
            report = audit(Path(tmp))
        self.assertEqual(report["scope"], "diagnostic_sip_process_order")
        self.assertEqual(report["dialog_pairs"], 1)
        self.assertEqual(report["transactions"], 2)
        self.assertEqual(report["bpf_inversions"]["bpf_sip_minus_reply_ns"], 1)
        self.assertEqual(set(report["inputs_sha256"]), {"process", "bpf"})

    def test_rejects_trace_hash_mismatch_with_saved_result(self):
        events, captured = dialogue()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifacts(root, events, captured)
            result = root / "bridge/result.json"
            result.write_text(json.dumps({"sip_process_order": {"trace_sha256": "divergente"}}))
            with self.assertRaisesRegex(ValueError, "SHA-256 do trace diverge"):
                audit(root)

    def test_uses_reciprocal_sip_links_when_relay_reuses_sdp(self):
        events, captured = dialogue(reuse_rewritten=True)
        more, wire_more = dialogue(10, reuse_rewritten=True)
        report = audit_rows(events + more, captured + wire_more)
        self.assertEqual(report["dialog_pairs"], 2)
        self.assertEqual(report["transactions"], 4)

    def test_answer_can_start_while_other_worker_returns_from_invite_send(self):
        events, captured = dialogue()
        events[2] = dataclasses.replace(events[2], end=135)
        events[3:] = [dataclasses.replace(row, pid=20, tid=21) for row in events[3:]]
        self.assertEqual(audit_rows(events, captured)["overlapping_offer_send_returns"], 1)

    def test_rejects_ambiguous_original_sdp(self):
        events, captured = dialogue()
        p = Datagram(CALLER, SBC, 5060, 5060, invite(sdp(CALLER, 10000), "shadow"))
        with self.assertRaisesRegex(ValueError, "original sem perna SIP"):
            audit_rows(events, captured + [Capture(p, 92, 9)])

    def test_rejects_ambiguous_capture_of_exact_same_bytes(self):
        events, captured = dialogue()
        with self.assertRaisesRegex(ValueError, "ACK NG sem BPF de identidade única"):
            audit_rows(events, captured + [dataclasses.replace(captured[2], position=9)])

    def test_rejects_send_before_recv_returns_or_wrong_tid(self):
        for change in ({"end": 122}, {"tid": 29}):
            with self.subTest(change=change):
                events, captured = dialogue()
                events[1] = dataclasses.replace(events[1], **change)
                with self.assertRaisesRegex(ValueError, "ordem de processo|TID"):
                    audit_rows(events, captured)

    def test_rejects_unmatched_reciprocal_call_or_cseq(self):
        for line in (b"Call-ID: impostor", b"CSeq: 9 INVITE"):
            with self.subTest(line=line):
                events, captured = dialogue()
                source = captured[4].packet
                data = (source.payload.replace(b"Call-ID: right-0", line)
                        if line.startswith(b"Call-ID") else source.payload.replace(b"CSeq: 1 INVITE", line))
                captured[4] = dataclasses.replace(captured[4], packet=dataclasses.replace(source, payload=data))
                with self.assertRaisesRegex(ValueError, "vinculada inequívoca|recíproco"):
                    audit_rows(events, captured)

    def test_rejects_process_and_wire_byte_mismatch_or_missing_send(self):
        events, captured = dialogue()
        packet = dataclasses.replace(events[2].packet, payload=events[2].packet.payload + b"\r\n")
        with self.assertRaisesRegex(ValueError, "cobertura de envios SIP"):
            audit_rows([*events[:2], dataclasses.replace(events[2], packet=packet), *events[3:]], captured)
        with self.assertRaisesRegex(ValueError, "cobertura de envios SIP"):
            audit_rows(events[:-1], captured)

    def test_rejects_bpf_drops(self):
        events, captured = dialogue()
        with tempfile.TemporaryDirectory() as tmp:
            artifacts(Path(tmp), events, captured, drops=1)
            with self.assertRaisesRegex(ValueError, "descartes"):
                audit(Path(tmp))


if __name__ == "__main__":
    unittest.main()
