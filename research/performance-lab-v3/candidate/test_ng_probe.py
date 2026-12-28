"""Controles de correlação e prazo da sonda NG, com UDP somente local."""
import socket
from threading import Thread
from time import monotonic_ns
import unittest
from unittest.mock import patch

import ng_probe


class NgProbeTest(unittest.TestCase):
    def exchange(self, responses):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as daemon, socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM
        ) as probe:
            daemon.bind(("127.0.0.1", 0))
            daemon.settimeout(1)
            port = daemon.getsockname()[1]
            probe.connect(("127.0.0.1", port))
            probe.setblocking(False)
            observed = []

            def reply():
                message, peer = daemon.recvfrom(1024)
                cookie, command = message.split(b" ", 1)
                observed.append(command)
                for data in responses(cookie):
                    daemon.sendto(data, peer)

            server = Thread(target=reply, daemon=True)
            server.start()
            start = monotonic_ns()
            with patch.object(ng_probe, "DEADLINE_NS", 100_000_000):
                row, = ng_probe.probe_round({probe: port}, start, start)
            server.join(timeout=1)
            self.assertEqual(observed, [b'{"command":"ping"}'])
            self.assertEqual(row["port"], port)
            return row

    def test_ignores_wrong_cookie_before_valid_response(self):
        row = self.exchange(lambda cookie: [b'wrong {"result":"pong"}', cookie+b' {"result":"pong"}'])
        self.assertEqual(row["status"], "pong")
        self.assertEqual(row["ignored"], 1)
        self.assertGreaterEqual(row["rtt_ns"], 0)

    def test_rejects_truncated_oversize_datagram(self):
        def large(cookie):
            prefix = cookie + b' {"result":"pong"}'
            return [prefix.ljust(ng_probe.MAX_READ_BYTES, b" ") + b"x"]

        row = self.exchange(large)
        self.assertEqual(row["status"], "timeout")
        self.assertEqual(row["ignored"], 1)

    def test_does_not_treat_silence_as_a_pong(self):
        row = self.exchange(lambda _: [])
        self.assertEqual(row["status"], "timeout")
        self.assertNotIn("rtt_ns", row)

    def test_pong_parser_rejects_wrong_result_and_malformed_json(self):
        self.assertFalse(ng_probe.parse_pong(b'test {"result":"ok"}', b"test"))
        self.assertFalse(ng_probe.parse_pong(b'test [}', b"test"))


if __name__ == "__main__":
    unittest.main()
