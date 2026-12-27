from contextlib import ExitStack
from pathlib import Path
from runpy import run_path
import socket
import unittest


SIP = run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
LADDER = run_path(str(Path(__file__).with_name("verify-p4-listener-publication.py")))
CYCLE = run_path(str(Path(__file__).with_name("verify-p4-ladder-package-cycle.py")))


class TCPPeerTest(unittest.TestCase):
    def test_accepts_secure_contacts(self):
        self.assertEqual(SIP["contact"]({"contact": "<sips:peer@192.0.2.30:5061>"}), "sips:peer@192.0.2.30:5061")

    def test_bounds_the_handshake_on_an_accepted_socket(self):
        class Context:
            def wrap_socket(self, channel, *, server_side):
                assert server_side and 0 < channel.gettimeout() <= 4
                return channel

        with ExitStack() as stack:
            peer = SIP["TCPPeer"](stack, ("127.0.0.1", 0), tls_context=Context())
            client = stack.enter_context(socket.create_connection(peer.getsockname(), timeout=1))
            message = b"ACK sips:example.test SIP/2.0\r\nContent-Length: 0\r\n\r\n"
            client.sendall(message)
            self.assertEqual(peer.recv(1024), message)

    def test_keeps_sequential_messages_on_one_stream(self):
        with ExitStack() as stack:
            peer = SIP["TCPPeer"](stack, ("127.0.0.1", 0))
            client = stack.enter_context(socket.create_connection(peer.getsockname(), timeout=1))
            client.sendall(b"INVITE sip:example.test SIP/2.0\r\nContent-Len")
            client.sendall(b"gth: 4\r\n\r\nSDP!ACK sip:example.test SIP/2.0\r\nContent-Length: 0\r\n\r\n")
            first = SIP["Message"].receive(peer, 1)
            second = SIP["Message"].receive(peer, 1)
            self.assertEqual((first.method, first.body, second.method, second.body), ("INVITE", "SDP!", "ACK", ""))

    def test_rejects_a_message_without_stream_length(self):
        with ExitStack() as stack:
            peer = SIP["TCPPeer"](stack, ("127.0.0.1", 0))
            client = stack.enter_context(socket.create_connection(peer.getsockname(), timeout=1))
            client.sendall(b"ACK sip:example.test SIP/2.0\r\nCall-ID: fixture\r\n\r\n")
            with self.assertRaisesRegex(AssertionError, "Content-Length"):
                SIP["Message"].receive(peer, 1)


class TLSLadderTest(unittest.TestCase):
    def test_matches_hep_to_both_tls_flows_and_rejects_an_unrelated_port(self):
        ip = "192.168.56.21"
        ingress = ("192.168.56.10", "5061", ip, "5061")
        egress = (ip, "45213", "192.168.56.30", "5061")
        endpoints = [ingress] * 3 + [ingress[2:] + ingress[:2]] * 2
        endpoints += [egress] * 3 + [egress[2:] + egress[:2]] * 2
        check = LADDER["check_tls_hep"]
        check(ip, {ingress, egress}, endpoints)
        endpoints[-1] = egress[2:] + (ip, "45313")
        with self.assertRaises(AssertionError):
            check(ip, {ingress, egress}, endpoints)


class TCPPackageCycleTest(unittest.TestCase):
    def test_downgrade_checks_message_directions_even_when_totals_match(self):
        messages = [
            dict(leg=leg, direction=direction if leg == "ingress" else "unknown", method=method, status=status)
            for (leg, direction, method, status), count in LADDER["EXPECTED_LADDER"].items()
            for _ in range(count)
        ]
        result = {"partial": True, "directions": {"in": 3, "out": 2, "unknown": 5}, "messages": messages}
        check = CYCLE["ensure_cycle_directions"]
        check(LADDER, result, "legacy", "tcp")

        request = next(row for row in messages if row["leg"] == "ingress" and row["method"] == "INVITE"
                       and row["status"] is None)
        response = next(row for row in messages if row["leg"] == "ingress" and row["method"] == "INVITE"
                        and row["status"] == 200)
        request["direction"], response["direction"] = response["direction"], request["direction"]
        with self.assertRaises(AssertionError):
            check(LADDER, result, "legacy", "tcp")
