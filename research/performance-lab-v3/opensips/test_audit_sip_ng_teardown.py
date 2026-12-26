from collections import defaultdict
from dataclasses import replace
import unittest

from audit_sip_ng_teardown import SIP, candidates, leg


class TeardownAuditTest(unittest.TestCase):
    def setUp(self):
        self.sbc = "192.168.56.20"
        self.uac = "192.168.56.10"
        self.uas = "192.168.56.30"
        path = ((self.uac, 5060), (self.sbc, 5060))
        self.invite = SIP(1, 1.0, path, "left", "INVITE", "", "1", "invite-a",
                          ("caller", ""), "", (self.uac, 20000))
        self.answer = SIP(4, 1.4, path[::-1], "left", "INVITE", "200", "1", "invite-a",
                          ("caller", "callee"), "", (self.sbc, 10000))
        self.bye = SIP(5, 2.0, path, "left", "BYE", "", "2", "bye-a",
                       ("caller", "callee"), "", None)
        self.ok = replace(self.bye, frame=6, time=2.1, path=path[::-1], code="200")

    def test_bye_response_requires_same_direction_reversed_and_same_transaction(self):
        wrong = [replace(self.ok, branch="other"), replace(self.ok, seq="3"),
                 replace(self.ok, tags=("caller", "other")), replace(self.ok, path=self.bye.path)]
        for reply in wrong:
            with self.subTest(reply=reply):
                self.assertEqual(leg([self.invite, self.answer, self.bye, reply])[2:], (None, None))
        self.assertEqual(leg([self.invite, self.answer, self.bye, self.ok])[2:], (self.bye, self.ok))

    def test_conflicting_invite_sdp_is_not_treated_as_a_retransmission(self):
        competing = replace(self.invite, sdp=(self.uac, 20004))
        self.assertIsNone(leg([self.invite, competing, self.answer]))

    def test_ng_match_requires_both_peer_addresses_and_lifetime(self):
        right_invite = replace(self.invite, frame=2, time=1.2, call="right",
                               path=((self.sbc, 5060), (self.uas, 5060)), sdp=(self.sbc, 10002))
        right_answer = replace(self.answer, frame=3, time=1.3, call="right",
                               path=right_invite.path[::-1], sdp=(self.uas, 30000))
        confirmed = defaultdict(list, {
            ("from_tag", self.uac, 20000, 10000): [(1.5, "candidate"), (1.6, "wrong-leg"), (1.7, "old")],
            ("to_tag", self.uas, 30000, 10002): [(1.6, "candidate"), (2.2, "wrong-leg"), (1.7, "old")],
        })
        offers = {"candidate": [1.1], "wrong-leg": [1.1], "old": [0.8]}
        self.assertEqual(candidates((self.invite, self.answer, self.bye, self.ok),
                                    (right_invite, right_answer, None, None),
                                    confirmed, offers, self.sbc), {"candidate"})


if __name__ == "__main__":
    unittest.main()
