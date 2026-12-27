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


class LateFinalTest(unittest.TestCase):
    def setUp(self):
        self.final = packet(20, ALTERNATE, SBC, "late", "INVITE", status=200, to_tag="late-tag")
        self.ack = packet(21, SBC, ALTERNATE, "late", "ACK", to_tag="late-tag")
        self.ack["branch"] = "ack-branch"
        self.bye = packet(22, SBC, ALTERNATE, "late", "BYE", to_tag="late-tag")
        self.bye.update(cseq="2", branch="bye-branch")
        ok = packet(23, ALTERNATE, SBC, "late", "BYE", status=200, to_tag="late-tag")
        ok.update(cseq="2", branch="bye-branch")
        self.capture = [
            packet(10, CALLER, SBC, "ingress", "INVITE"),
            packet(11, SBC, PRIMARY, "primary", "INVITE"),
            packet(12, PRIMARY, SBC, "primary", "INVITE", status=503, to_tag="declined"),
            packet(13, SBC, PRIMARY, "primary", "ACK", to_tag="declined"),
            packet(14, SBC, ALTERNATE, "late", "INVITE"),
            packet(16, SBC, CALLER, "ingress", "INVITE", status=408, to_tag="expired"),
            packet(17, CALLER, SBC, "ingress", "ACK", to_tag="expired"),
            packet(18, SBC, ALTERNATE, "late", "CANCEL"),
            packet(19, ALTERNATE, SBC, "late", "CANCEL", status=200, to_tag="late-tag"),
            self.final, self.ack, self.bye, ok,
        ]

    def test_recognizes_the_ordered_teardown(self):
        self.assertEqual(WIRE["check"](self.capture, "late-2xx")[1], [])

    def test_retransmitted_late_final_requires_another_ack_but_only_one_bye(self):
        repeated = {**self.final, "frame": 24}
        ack = {**self.ack, "frame": 25}
        capture = [*self.capture, repeated, ack]
        frames, errors = WIRE["check"](capture, "late-2xx")
        self.assertEqual(errors, [])
        self.assertEqual(frames["alternate_ack"], [21, 25])
        self.assertEqual(frames["alternate_bye"], [22])
        self.assertIn("missing alternate ACK for final at frame 24",
                      WIRE["check"](capture[:-1], "late-2xx")[1])

        another_bye = {**self.bye, "frame": 26, "branch": "another-bye"}
        self.assertIn("expected one BYE transaction for final at frame 20",
                      WIRE["check"]([*capture, another_bye], "late-2xx")[1])

    def test_rejects_a_final_that_precedes_the_ingress_timeout(self):
        self.final["frame"] = 15
        self.assertIn("alternate 2xx preceded the ingress 408", WIRE["check"](self.capture, "late-2xx")[1])

    def test_rejects_a_2xx_ack_reusing_the_invite_branch(self):
        self.ack["branch"] = self.final["branch"]
        self.assertIn("missing alternate ACK for final at frame 20", WIRE["check"](self.capture, "late-2xx")[1])

    def test_rejects_a_bye_sent_before_the_ack(self):
        self.ack["frame"] = 24
        self.assertIn("BYE must follow the ACK and use a new branch and next CSeq for final at frame 20",
                      WIRE["check"](self.capture, "late-2xx")[1])

    def test_rejects_a_bye_reusing_the_ack_branch(self):
        self.bye["branch"] = self.capture[-1]["branch"] = self.ack["branch"]
        self.assertIn("BYE must follow the ACK and use a new branch and next CSeq for final at frame 20",
                      WIRE["check"](self.capture, "late-2xx")[1])

    def test_rejects_a_bye_reusing_the_invite_sequence(self):
        self.bye["cseq"] = self.capture[-1]["cseq"] = self.final["cseq"]
        self.assertIn("BYE must follow the ACK and use a new branch and next CSeq for final at frame 20",
                      WIRE["check"](self.capture, "late-2xx")[1])

    def test_rejects_a_bye_without_a_matching_200(self):
        self.capture[-1]["branch"] = "another-transaction"
        self.assertIn("missing BYE 200 for final at frame 20", WIRE["check"](self.capture, "late-2xx")[1])

    def test_487_ack_reuses_the_invite_branch(self):
        self.final["status"] = 487
        capture = self.capture[:-2]
        self.ack["branch"] = self.final["branch"]
        self.assertEqual(WIRE["check"](capture, "487")[1], [])
        self.ack["branch"] = "another-transaction"
        self.assertIn("missing alternate ACK for final at frame 20", WIRE["check"](capture, "487")[1])
