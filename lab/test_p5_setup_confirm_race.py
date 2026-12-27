import runpy
import unittest
from pathlib import Path


SCRIPT = runpy.run_path(str(Path(__file__).with_name("check-p5-setup-confirm-race.py")))
check_capture = SCRIPT["check_capture"]
CALLER, SBC, PEER = (f"192.168.56.{octet}" for octet in (10, 20, 31))


def packet(frame, origin, peer, method, *, status="", cseq="17", to="remote", branch="invite"):
    call = "ingress" if origin == CALLER else "alternate"
    src, dst = (peer, origin) if status else (origin, peer)
    return {
        "frame": str(frame), "src": src, "dst": dst, "method": "" if status else method,
        "status": status, "cseq_method": method, "call": call, "cseq": cseq,
        "from": f"{call}-local", "to": to, "branch": f"{call}-{branch}",
    }


def canceled_capture():
    return [
        packet(1, CALLER, SBC, "INVITE", to=""),
        packet(18, SBC, PEER, "INVITE", to=""),
        packet(21, SBC, PEER, "INVITE", status="200"),
        packet(24, CALLER, SBC, "CANCEL", to=""),
        packet(26, CALLER, SBC, "CANCEL", status="200"),
        packet(28, SBC, PEER, "ACK", branch="ack"),
        packet(32, CALLER, SBC, "INVITE", status="487"),
        packet(34, CALLER, SBC, "ACK"),
        packet(36, SBC, PEER, "BYE", cseq="18", branch="bye"),
        packet(38, SBC, PEER, "BYE", status="200", cseq="18", branch="bye"),
    ]


class SetupConfirmRaceTest(unittest.TestCase):
    def setUp(self):
        self.packets = canceled_capture()

    def row(self, frame):
        return next(p for p in self.packets if p["frame"] == str(frame))

    def must_fail(self, error):
        result = check_capture(self.packets, "canceled")
        self.assertFalse(result["passed"])
        self.assertIn(error, result["errors"])

    def test_canceled_with_confirmation_on_alternate_leg(self):
        result = check_capture(reversed(self.packets), "canceled")
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["frames"], {
            "ingress": {"final": [32], "ack": [34], "cancel": [24], "cancel_200": [26]},
            "alternate": {"final": [21], "ack": [28], "bye": [36], "bye_200": [38]},
        })

    def test_preserved_call(self):
        self.packets.remove(self.row(24))
        self.packets.remove(self.row(26))
        self.row(32)["status"] = "200"
        self.row(34)["branch"] = "ingress-ack"
        self.packets.extend((
            packet(40, CALLER, SBC, "BYE", cseq="18", branch="bye"),
            packet(41, CALLER, SBC, "BYE", status="200", cseq="18", branch="bye"),
        ))
        result = check_capture(self.packets, "preserved")
        self.assertTrue(result["passed"], result)
        self.assertFalse(check_capture(self.packets, "canceled")["passed"])

    def test_expired_call(self):
        self.packets.remove(self.row(24))
        self.packets.remove(self.row(26))
        self.row(32)["status"] = "408"
        result = check_capture(self.packets, "expired")
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["frames"]["alternate"]["bye_200"], [38])
        self.assertFalse(check_capture(self.packets, "canceled")["passed"])

        missing_bye = [p for p in self.packets if p["frame"] != "36"]
        self.assertIn("alternate: missing dialog BYE or its 200",
                      check_capture(missing_bye, "expired")["errors"])
        self.row(38)["branch"] = "unrelated"
        self.assertIn("alternate: missing dialog BYE or its 200",
                      check_capture(self.packets, "expired")["errors"])

    def test_cancel_requires_invite_branch(self):
        self.row(24)["branch"] = "unrelated"
        self.must_fail("ingress: missing CANCEL of the INVITE transaction")

    def test_cancel_requires_invite_cseq(self):
        self.row(24)["cseq"] = "18"
        self.must_fail("ingress: missing CANCEL of the INVITE transaction")

    def test_cancel_requires_matching_response(self):
        self.row(26)["branch"] = "unrelated"
        self.must_fail("ingress: missing correlated 200 CANCEL")

    def test_cancel_must_precede_487(self):
        self.row(24)["frame"] = "33"
        self.must_fail("ingress: 487 must follow CANCEL")

    def test_ack_487_requires_invite_branch(self):
        self.row(34)["branch"] = "unrelated"
        self.must_fail("ingress: missing transaction ACK for 487")

    def test_canceled_ingress_cannot_have_a_successful_invite(self):
        self.packets.append(packet(39, CALLER, SBC, "INVITE", status="200", cseq="18"))
        self.must_fail("ingress: unexpected 200 INVITE or BYE on canceled leg")

    def test_canceled_ingress_cannot_have_bye(self):
        self.packets.append(packet(39, CALLER, SBC, "BYE", cseq="18", branch="bye"))
        self.must_fail("ingress: unexpected 200 INVITE or BYE on canceled leg")

    def test_alternate_confirmed_before_ingress_cancel(self):
        self.row(21)["frame"] = "25"
        self.must_fail("alternate: 200 INVITE must precede ingress CANCEL")

    def test_alternate_has_only_one_bye_transaction(self):
        self.packets.append(packet(37, SBC, PEER, "BYE", cseq="18", branch="another-bye"))
        self.must_fail("alternate: expected one BYE transaction")

    def test_alternate_bye_response_identifies_transaction(self):
        self.row(38)["branch"] = "unrelated"
        self.must_fail("alternate: missing dialog BYE or its 200")


if __name__ == "__main__":
    unittest.main()
