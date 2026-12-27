from contextlib import ExitStack
from pathlib import Path
from runpy import run_path
import socket
import unittest


SIP = run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))


class TCPPeerTest(unittest.TestCase):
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
