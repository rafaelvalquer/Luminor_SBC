import runpy
import unittest
from pathlib import Path


WIRE = runpy.run_path(str(Path(__file__).with_name("check-p5-setup-expiry-wire.py")))
CALLER, SBC, PRIMARY, ALTERNATE = (WIRE[name] for name in ("CALLER", "SBC", "PRIMARY", "ALTERNATE"))


def packet(frame, source, destination, call_id, method, *, status=0, to_tag=""):
    return {"frame": frame, "time": frame, "source": source, "destination": destination, "call_id": call_id,
            "method": "" if status else method, "status": status, "cseq_method": method,
            "from_tag": "from-" + call_id, "to_tag": to_tag, "cseq": "1", "branch": "branch-" + call_id,
            "number": "7001"}


def timeout_packets():
    packets = [packet(10, CALLER, SBC, "ingress", "INVITE"),
               packet(11, SBC, ALTERNATE, "silent", "INVITE"),
               packet(12, SBC, ALTERNATE, "silent", "INVITE"),
               packet(13, SBC, CALLER, "ingress", "INVITE", status=408, to_tag="expired"),
               packet(14, CALLER, SBC, "ingress", "ACK", to_tag="expired")]
    packets[3]["time"] = 40
    packets[4]["time"] = 41
    return packets


class SilentTimeoutTest(unittest.TestCase):
    def test_checks_the_ingress_ack_branch(self):
        capture = timeout_packets()
        check = WIRE["check_silent_timeout"]
        self.assertEqual(check(capture, concurrent=False)[1], [])
        capture[-1]["branch"] = "wrong-transaction"
        self.assertTrue(check(capture, concurrent=False)[1])

    def test_requires_silent_egress(self):
        capture = timeout_packets()
        capture.append(packet(15, ALTERNATE, SBC, "silent", "INVITE", status=200, to_tag="confirmed"))
        self.assertTrue(WIRE["check_silent_timeout"](capture, concurrent=False)[1])

    def test_requires_the_direct_number(self):
        capture = timeout_packets()
        capture[0]["number"] = "7002"
        self.assertTrue(WIRE["check_silent_timeout"](capture, concurrent=False)[1])

    def test_rejects_an_early_408(self):
        capture = timeout_packets()
        capture[3]["time"] = 38
        self.assertTrue(WIRE["check_silent_timeout"](capture, concurrent=False)[1])

    def test_rejects_a_competing_ingress_final(self):
        capture = timeout_packets()
        capture.append(packet(15, SBC, CALLER, "ingress", "INVITE", status=486, to_tag="expired"))
        self.assertTrue(WIRE["check_silent_timeout"](capture, concurrent=False)[1])

    def test_checks_ordering_of_the_concurrent_dialog(self):
        confirmed = packet(3, PRIMARY, SBC, "established", "INVITE", status=200, to_tag="live")
        ack = packet(4, SBC, PRIMARY, "established", "ACK", to_tag="live")
        bye = packet(15, SBC, PRIMARY, "established", "BYE", to_tag="live")
        capture = [confirmed, ack, *timeout_packets(), bye]
        check = WIRE["check_silent_timeout"]
        self.assertEqual(check(capture, concurrent=True)[1], [])
        ack["frame"] = 11
        self.assertTrue(check(capture, concurrent=True)[1])
        ack["frame"] = 4
        bye["frame"] = 9
        self.assertTrue(check(capture, concurrent=True)[1])
