from dataclasses import replace
import json
import unittest

from bridge_capture import Packet
from bridge_config import SBC_IP
from bridge_lifecycle_wire import parse_sip, relay, verify_lifecycle


UAC, UAS, NG = "192.168.56.11", "192.168.56.31", 22230
LANE = {"uac": UAC, "uas": UAS, "ng_port": NG, "media_ports": (30000, 30099),
        "active_sip": ("active-in", "active-out"),
        "active_ng": "active", "cancelled_sip": ("cancel-in", "cancel-out"), "cancelled_ng": "cancel"}
TAIL = 31.0


def sdp(addr, port, version=1):
    return f"v=0\r\no=lab 9000 {version} IN IP4 {addr}\r\nc=IN IP4 {addr}\r\nm=audio {port} RTP/AVP 8\r\n".encode()


def sip(at, call, method, sequence, branch, to_tag, status=0, body=b""):
    outbound = call.endswith("-out")
    source, target = (SBC_IP, UAS) if outbound else (UAC, SBC_IP)
    line = f"SIP/2.0 {status} Test" if status else f"{method} sip:123@{target}:5060 SIP/2.0"
    header = (
        f"{line}\r\nVia: SIP/2.0/UDP {source}:5060;branch=z9hG4bK{branch}\r\n"
        f"Call-ID: {call}\r\nCSeq: {sequence} {method}\r\n"
        f"From: <sip:from@{source}>;tag=from-{call}\r\nTo: <sip:to@{target}>{to_tag}\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    )
    return Packet(at, target if status else source, source if status else target, 5060, 5060,
                  header.encode() + body)


def ng(at, call, command, before=None, after=None, port=NG):
    def wire(msg):
        def bstr(value):
            raw = value if isinstance(value, bytes) else value.encode()
            return str(len(raw)).encode() + b":" + raw

        return f"cookie-{at} ".encode() + b"d" + b"".join(bstr(k) + bstr(v) for k, v in sorted(msg.items())) + b"e"

    request = {"call-id": call, "command": command}
    response = {"result": "ok"}
    if before is not None:
        request["sdp"] = before
        response["sdp"] = after
    return [
        Packet(at, "127.0.0.1", "127.0.0.1", 40000, port, wire(request)),
        Packet(at + 0.1, "127.0.0.1", "127.0.0.1", port, 40000, wire(response)),
    ]


def negotiation(start, number, tagged, port, *, version=None):
    branch = f"-invite-{number}"
    to_tag = ";tag=dest"
    version = number if version is None else version
    original_offer, original_answer = sdp(UAC, 6000, version), sdp(UAS, 7000, version)
    forwarded_offer, forwarded_answer = sdp(SBC_IP, port, version), sdp(SBC_IP, port + 2, version)
    return [
        sip(start, "active-in", "INVITE", number, branch, to_tag if tagged else "", body=original_offer),
        *ng(start + 1, "active", "offer", original_offer, forwarded_offer),
        sip(start + 2, "active-out", "INVITE", number + 20, branch, to_tag if tagged else "",
            body=forwarded_offer),
        sip(start + 3, "active-out", "INVITE", number + 20, branch, to_tag, 200, original_answer),
        *ng(start + 4, "active", "answer", original_answer, forwarded_answer),
        sip(start + 5, "active-in", "INVITE", number, branch, to_tag, 200, forwarded_answer),
        sip(start + 6, "active-out", "ACK", number + 20, branch + "-ack", to_tag),
        sip(start + 7, "active-in", "ACK", number, branch + "-ack", to_tag),
    ]


def fixture(*, reoffer_version=None):
    before, after = sdp(UAC, 6002), sdp(SBC_IP, 30006)
    packets = [
        *negotiation(1, 1, False, 30000),
        sip(9, "cancel-in", "INVITE", 5, "-cancel-in", "", body=before),
        *ng(10, "cancel", "offer", before, after),
        sip(11, "cancel-out", "INVITE", 9, "-cancel-out", "", body=after),
    ]
    for side, cseq, delta in (("out", 9, 0.0), ("in", 5, 0.2)):
        call, branch, tag = f"cancel-{side}", f"-cancel-{side}", ";tag=early"
        packets.extend([
            sip(12 + delta, call, "INVITE", cseq, branch, tag, 180),
            sip(13 - delta, call, "CANCEL", cseq, branch, ""),
            sip(14 + delta, call, "CANCEL", cseq, branch, tag, 200),
            sip(15 + delta, call, "INVITE", cseq, branch, tag, 487),
            sip(16 + delta, call, "ACK", cseq, branch, tag),
        ])
    return [
        *packets,
        *ng(14.5, "cancel", "delete"),
        *ng(17, "active", "query"),
        *negotiation(19, 3, True, 30000, version=reoffer_version),
        sip(27, "active-in", "BYE", 4, "-bye", ";tag=dest"),
        sip(28, "active-out", "BYE", 24, "-bye", ";tag=dest"),
        sip(29, "active-out", "BYE", 24, "-bye", ";tag=dest", 200),
        sip(29.5, "active-in", "BYE", 4, "-bye", ";tag=dest", 200),
        *ng(30, "active", "delete"),
    ]


class LifecycleWireTests(unittest.TestCase):
    def test_rc2_requires_codec_on_both_negotiated_legs(self):
        original = sdp(UAC, 6000)
        rewritten = sdp(SBC_IP, 30000).replace(b"AVP 8\r\n", b"AVP 18\r\n") + b"a=rtpmap:18 G729/8000\r\n"
        source = parse_sip(sip(1, "active-in", "INVITE", 1, "-origin", "", body=original))
        target = parse_sip(sip(3, "active-out", "INVITE", 2, "-relay", "", body=rewritten))
        request, reply = ng(2, "active", "offer", original, rewritten)
        op = request, {b"sdp": original}, reply, {b"sdp": rewritten}
        found = relay(op, source, target, LANE["media_ports"], ("PCMA", "G729"))
        self.assertEqual(found["endpoint"], [UAC, 6000])
        self.assertEqual(found["relay_port"], 30000)
        with self.assertRaisesRegex(ValueError, "PT 8"):
            relay(op, source, target, LANE["media_ports"])

    def test_lifecycle_with_retransmit_and_inventory_query(self):
        packets = fixture()
        result = verify_lifecycle([*reversed(packets), packets[9]], [LANE], TAIL)[0]
        self.assertEqual(result["ng_port"], NG)
        self.assertEqual(result["cancelled"]["delete_at"], 14.5)
        self.assertEqual(result["active"]["cycles"][1]["cseq"], [3, 23])
        self.assertEqual(result["active"]["delete_confirmed_at"], 30.1)
        json.dumps(result)

    def test_rejects_wrong_cancel_branch_or_cseq_and_missing_ack(self):
        for at, old, new in ((13, b"z9hG4bK-cancel-out", b"z9hG4bK-wrong"),
                             (12.8, b"5 CANCEL", b"6 CANCEL"),
                             (16, None, None)):
            with self.subTest(at=at):
                packets = [replace(p, data=p.data.replace(old, new)) if p.time == at and old else p
                           for p in fixture() if p.time != at or old]
                with self.assertRaises(ValueError):
                    verify_lifecycle(packets, [LANE], TAIL)

    def test_rejects_early_media_in_cancel_path_and_contradictory_final(self):
        def leg(status, body=b""):
            return sip(12, "cancel-out", "INVITE", 9, "-cancel-out", ";tag=early", status, body)

        cases = [
            [leg(180, sdp(UAS, 7002)) if p.time == 12 else p for p in fixture()],
            [*fixture(), leg(200, sdp(UAS, 7002))],
        ]
        for packets in cases:
            with self.subTest():
                with self.assertRaises(ValueError):
                    verify_lifecycle(packets, [LANE], TAIL)

    def test_rejects_changed_dialog_tag_or_reused_invite_branch(self):
        for old, new in ((b"tag=dest", b"tag=wrong"), (b"-invite-3", b"-invite-1")):
            with self.subTest(old=old):
                packets = [replace(p, data=p.data.replace(old, new)) if 19 <= p.time <= 26 else p
                           for p in fixture()]
                with self.assertRaises(ValueError):
                    verify_lifecycle(packets, [LANE], TAIL)

    def test_rejects_reoffer_on_another_socket_or_wrong_sdp(self):
        for port, sdp_port in ((22231, 30000), (NG, 30018)):
            with self.subTest(port=port, sdp_port=sdp_port):
                packets = [p for p in fixture() if p.time not in (20, 20.1)]
                packets.extend(ng(20, "active", "offer", sdp(UAC, 6000, 3), sdp(SBC_IP, sdp_port, 3), port))
                with self.assertRaises(ValueError):
                    verify_lifecycle(packets, [LANE], TAIL)

    def test_rejects_delete_before_bye_or_without_matching_reply(self):
        early = [p for p in fixture() if p.time not in (30, 30.1)] + ng(26.5, "active", "delete")
        wrong_reply = [replace(p, dport=40001) if p.time == 30.1 else p for p in fixture()]
        for packets in (early, wrong_reply):
            with self.subTest():
                with self.assertRaises(ValueError):
                    verify_lifecycle(packets, [LANE], TAIL)

    def test_rejects_confirmation_after_tail_or_cancel_timeout(self):
        with self.assertRaises(ValueError):
            verify_lifecycle(fixture(), [LANE], 30.05)
        with self.assertRaises(ValueError):
            verify_lifecycle(fixture(), [{**LANE, "cancel_timeout_s": 1}], TAIL)

    def test_rejects_same_ports_with_stale_sdp_version(self):
        with self.assertRaisesRegex(ValueError, "versão SDP"):
            verify_lifecycle(fixture(reoffer_version=1), [LANE], TAIL)

    def test_rejects_a_leg_outside_the_daemon_pool(self):
        with self.assertRaisesRegex(ValueError, "fora do pool"):
            verify_lifecycle(fixture(), [{**LANE, "media_ports": (30008, 30099)}], TAIL)


if __name__ == "__main__":
    unittest.main()
