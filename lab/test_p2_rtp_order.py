from pathlib import Path
from queue import Queue
from runpy import run_path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


AUDIT = run_path(str(Path(__file__).with_name("check-p2-rtp-order.py")))
ANALYZE = AUDIT["analyze"]


class RTPOrderTest(unittest.TestCase):
    def test_egress_reorder_with_complete_delivery(self):
        result = ANALYZE(
            "8053\t88.986156\t192.168.56.10\t21000\t192.168.56.20\t20058\t132\t5120\t0x00417000\t0\n"
            "8056\t89.005787\t192.168.56.10\t21000\t192.168.56.20\t20058\t133\t5280\t0x00417000\t0\n"
            "8058\t89.008918\t192.168.56.20\t20150\t192.168.56.31\t22000\t133\t5520\t0x00417000\t18\n"
            "8059\t89.009672\t192.168.56.20\t20150\t192.168.56.31\t22000\t132\t5360\t0x00417000\t18\n"
        )["pcmu-to-g729"]["settled"]
        self.assertEqual(result["ingress_inversions"], 0)
        self.assertEqual(result["egress_inversions"], [[133, 132, 8058, 8059]])
        self.assertEqual(result["relay_inversions"], result["egress_inversions"])
        self.assertEqual(result["missing_egress"], [])
        self.assertEqual(result["timestamp_offsets"], [240])
        self.assertEqual(result["ingress_gap_ms"], [19.631, 19.631])
        self.assertEqual(result["transit_max_ms"], 23.516)

    def test_missing_and_duplicate_are_independent(self):
        result = ANALYZE(
            "1\t0.1\t192.168.56.31\t22000\t192.168.56.20\t20058\t100\t0\t0x00417001\t18\n"
            "2\t0.12\t192.168.56.31\t22000\t192.168.56.20\t20058\t101\t160\t0x00417001\t18\n"
            "3\t0.125\t192.168.56.20\t20150\t192.168.56.10\t21000\t100\t0\t0x00417001\t0\n"
            "4\t0.13\t192.168.56.20\t20150\t192.168.56.10\t21000\t100\t0\t0x00417001\t0\n"
        )["g729-to-pcmu"]["before"]
        self.assertEqual(result["missing_egress"], [101])
        self.assertEqual(result["egress_duplicates"], 1)
        self.assertEqual(result["egress_inversions"], [])
        self.assertIsNone(result["transit_max_ms"])


    def test_reorder_can_cross_nominal_window_boundaries(self):
        result = ANALYZE(
            "1\t0.08\t192.168.56.10\t21000\t192.168.56.20\t20058\t111\t1760\t0x00417000\t0\n"
            "2\t0.10\t192.168.56.10\t21000\t192.168.56.20\t20058\t112\t1920\t0x00417000\t0\n"
            "3\t0.11\t192.168.56.20\t20150\t192.168.56.31\t22000\t112\t1920\t0x00417000\t18\n"
            "4\t0.12\t192.168.56.20\t20150\t192.168.56.31\t22000\t111\t1760\t0x00417000\t18\n"
        )["pcmu-to-g729"]
        self.assertEqual(result["before"]["relay_inversions"], [])
        self.assertEqual(result["pending"]["relay_inversions"], [])
        self.assertEqual(result["whole_call"]["relay_inversions"], [[112, 111, 3, 4]])


class PacingTest(unittest.TestCase):
    def test_min_spacing_does_not_catch_up_after_a_delayed_send(self):
        transmit = run_path(str(Path(__file__).with_name("check-p2-ng-rollback.py")))["transmit"]

        class Clock:
            now = 0

            def monotonic(self):
                return self.now

            def sleep(self, elapsed):
                self.now += elapsed

        class Peer:
            def __init__(self, clock, first_send_delay):
                self.clock = clock
                self.first_send_delay = first_send_delay
                self.sent_at = []

            def sendto(self, packet, address):
                self.sent_at.append(self.clock.now)
                if len(self.sent_at) == 1:
                    self.clock.now += self.first_send_delay

            def recvfrom(self, size):
                raise BlockingIOError

        gaps = {}
        for min_spacing in (False, True):
            clock = Clock()
            peers = [Peer(clock, .031), Peer(clock, 0)]
            with patch.dict(transmit.__globals__, {"time": clock}):
                transmit(peers, (20000, 20002), (bytes(480), bytes(60)), Queue(),
                         frames=3, min_spacing=min_spacing)
            gaps[min_spacing] = [
                [round(b - a, 3) for a, b in zip(peer.sent_at, peer.sent_at[1:])]
                for peer in peers
            ]
        self.assertEqual(gaps[False], [[.031, .009], [.000, .009]])
        self.assertEqual(gaps[True], [[.051, .020], [.020, .020]])


class SchedulerPressureTest(unittest.TestCase):
    def test_readiness_timeout_terminates_and_reaps_child(self):
        runner = run_path(str(Path(__file__).with_name("verify-p2-rtp-worker-order.py")))
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = [subprocess.TimeoutExpired("worker", 5), 0]
        with TemporaryDirectory() as scope, patch("os.sched_getaffinity", return_value={0, 1}, create=True), \
                patch("subprocess.Popen", return_value=child), patch("select.select", return_value=([], [], [])):
            with self.assertRaises(AssertionError):
                with runner["cpu_contention"](Path(scope)):
                    self.fail("pressure must not begin before the child is ready")
        child.terminate.assert_called_once()
        child.kill.assert_called_once()
        self.assertEqual(child.wait.call_count, 2)
        child.stdout.close.assert_called_once()
