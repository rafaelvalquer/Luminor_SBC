import runpy
import tempfile
import unittest
from pathlib import Path


helpers = runpy.run_path(str(Path(__file__).with_name("inspect-mixed-sipp-sockets.py")))
socket_trace = helpers["socket_trace"]
probe_errors = helpers["probe_errors"]
probe_lifetime = helpers["probe_lifetime"]


class SIPpSocketTraceTest(unittest.TestCase):
    def test_correlates_failed_resumed_send_across_threads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signaling = root / "socket-trace-uas.1"
            worker = root / "socket-trace-uas.2"
            signaling.write_text(
                '1000.000001 socket(AF_INET, SOCK_DGRAM, IPPROTO_IP) = 5<UDP:[42]>\n'
                '1000.000002 bind(5<UDP:[42]>, {sin_port=htons(32000), sin_addr=inet_addr("192.168.57.30")}, 16) = 0\n'
            )
            worker.write_text(
                '1000.015000 sendto(5<UDP:[42]>, ""..., 172, 0, NULL, 0 <unfinished ...>\n'
                '1000.015005 <... sendto resumed>) = -1 EDESTADDRREQ (Destination address required)\n'
                '1000.015006 close(5<UDP:[42]>) = 0\n'
                '1000.015007 close(5<UDP:[43]>) = 0\n'
            )
            gap = {"endpoint": "192.168.57.30", "port": 32000, "sdp_epoch": "1000.010000", "bye-200_epoch": "1004"}
            events = socket_trace([signaling, worker], gap)
            self.assertEqual([event["syscall"] for event in events], ["socket", "bind", "sendto", "close"])
            self.assertEqual(events[2]["epoch"], "1000.015000")
            self.assertIn("EDESTADDRREQ", events[2]["result"])


    def test_probe_errors_do_not_mix_other_ports_or_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "uac.log"
            row = "SIPP_UDP_ERROR epoch={} pid=3 tid=4 op=send fd=5 errno=89 local={} peer=-\n"
            log.write_text(
                row.format("1000.02", "192.168.57.10:31000")
                + row.format("1000.03", "192.168.57.10:31002")
                + row.format("1004.01", "192.168.57.10:31000")
            )
            gap = {"endpoint": "192.168.57.10", "port": 31000, "sdp_epoch": "1000.01", "bye-200_epoch": "1004"}
            errors = probe_errors(log, gap)
            self.assertEqual([(event["epoch"], event["errno"]) for event in errors], [("1000.02", "89")])


    def test_probe_lifetime_keeps_cookie_and_orders_cross_thread_events(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "uac.log"
            row = ("SIPP_UDP_LIFETIME epoch={0} end={1} pid=3 tid={2} op={3} fd=5 cookie={4} "
                   "local=192.168.57.10:{5} peer={6} result=0 errno=0\n")
            peer = "192.168.57.20:20000"
            log.write_text(
                row.format("1000.04", "1000.041", 8, "close", 31, 31000, peer)
                + row.format("1000.01", "1000.01", 3, "bind", 31, 31000, "-")
                + row.format("1000.02", "1000.02", 8, "connect", 31, 31000, peer)
                + row.format("1000.05", "1000.05", 3, "bind", 32, 31002, "-")
            )
            gap = {"endpoint": "192.168.57.10", "port": 31000, "sdp_epoch": "1000.011", "bye-200_epoch": "1004"}
            events = probe_lifetime(log, gap)
            self.assertEqual([event["operation"] for event in events], ["bind", "connect", "close"])
            self.assertEqual({event["cookie"] for event in events}, {"31"})
            self.assertEqual(events[1]["peer"], peer)


if __name__ == "__main__":
    unittest.main()
