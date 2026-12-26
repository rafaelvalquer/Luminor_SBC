from pathlib import Path
import unittest
from unittest.mock import patch

import audit_virtio_bridge as bridge
from sip_analysis import SipMessage


class VirtioBridgeAuditTest(unittest.TestCase):
    def sip(self, at, method, sequence, response=False, tag="callee", branch=None):
        caller, callee = bridge.UAC_IP, bridge.SBC_IP
        return SipMessage(
            at, callee if response else caller, caller if response else callee, 5060, 5060,
            "response" if response else "request", None if response else method,
            200 if response else None, "call", sequence, method, "caller", tag,
            branch if branch is not None else "b" + str(sequence), 100,
        )

    def test_sip_requires_ack_and_matching_cseq_and_tags(self):
        messages = [
            self.sip(1, "INVITE", 1, tag=None),
            self.sip(2, "INVITE", 1, response=True),
            self.sip(3, "ACK", 1),
            self.sip(4, "BYE", 2),
            self.sip(5, "BYE", 2, response=True),
        ]
        self.assertEqual(bridge.sip_dialogues(messages, bridge.UAC_IP, bridge.SBC_IP), 1)
        self.assertEqual(bridge.sip_dialogues(messages[:2] + messages[3:], bridge.UAC_IP, bridge.SBC_IP), 0)
        messages[-1] = self.sip(5, "BYE", 3, response=True, branch="b2")
        self.assertEqual(bridge.sip_dialogues(messages, bridge.UAC_IP, bridge.SBC_IP), 0)

    def ng_trace(self, commands):
        frames = []
        host = "127.0.0.1"
        for seq, op in enumerate(commands):
            local_port, cookie = 30000 + seq, f"cookie{seq}".encode()
            request = cookie, {b"command": op, b"call-id": b"session"}
            response = cookie, {b"result": b"ok"}
            frames.append((seq * 2, (host, host, local_port, 2223, request, 0), 1))
            frames.append((seq * 2 + 1, (host, host, 2223, local_port, response, 0), 1))
        with patch.object(bridge, "_iter_pcap", return_value=iter(frames)), patch.object(
            bridge, "_ipv4_udp", side_effect=lambda frame, _: frame
        ), patch.object(bridge, "read_ng", side_effect=lambda payload: payload):
            return bridge.ng_dialogues(Path("fixture.pcap"))

    def test_ng_rejects_out_of_order_lifecycle_for_the_same_call(self):
        self.assertEqual(list(self.ng_trace((b"offer", b"answer", b"delete"))), [b"session"])
        with self.assertRaisesRegex(ValueError, "fora de ordem"):
            self.ng_trace((b"offer", b"delete", b"answer"))

    def test_tail_is_excluded_only_after_the_last_allocation_delete(self):
        def sdp(ip, port):
            return f"c=IN IP4 {ip}\r\nm=audio {port} RTP/AVP 8\r\n".encode()

        def cycle(start, finish):
            return [
                (start, start + .1, {b"sdp": sdp(bridge.UAC_IP, 21000)}, {b"sdp": sdp(bridge.SBC_IP, 12000)}),
                (start + .2, start + .3, {b"sdp": sdp(bridge.UAS_IP, 25140)}, {b"sdp": sdp(bridge.SBC_IP, 12002)}),
                (finish - .1, finish, {}, {}),
            ]

        closed = bridge.closed_ingress({b"first": cycle(1, 3), b"second": cycle(4, 6)})
        flow = bridge.UAC_IP, 21000, bridge.SBC_IP, 12002
        self.assertIsNone(closed(flow, 2.99))
        self.assertAlmostEqual(closed(flow, 3.02), 20)
        self.assertIsNone(closed(flow, 4.5))
        self.assertIsNone(closed((bridge.UAC_IP, 21002, bridge.SBC_IP, 12002), 6.02))
