import runpy
import unittest
from pathlib import Path


SCRIPT = runpy.run_path(str(Path(__file__).with_name("check-p5-setup-confirm-race.py")))
check_capture = SCRIPT["check_capture"]
check_concurrent_teardown = SCRIPT["check_concurrent_teardown"]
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


class ConcurrentExpiryTest(unittest.TestCase):
    def prepare_calls(self, mode="expired"):
        self.packets = [
            packet(1, CALLER, SBC, "INVITE", to=""),
            packet(2, SBC, PEER, "INVITE", to=""),
            packet(3, SBC, PEER, "INVITE", status="200"),
            packet(4, CALLER, SBC, "INVITE", status="200"),
            packet(5, CALLER, SBC, "ACK", branch="ack"),
            packet(6, SBC, PEER, "ACK", branch="ack"),
            packet(60, CALLER, SBC, "BYE", cseq="18", branch="bye"),
            packet(61, SBC, PEER, "BYE", cseq="18", branch="bye"),
            packet(62, SBC, PEER, "BYE", cseq="18", branch="bye", status="200"),
            packet(63, CALLER, SBC, "BYE", cseq="18", branch="bye", status="200"),
        ]
        for row in canceled_capture():
            if mode == "expired" and row["cseq_method"] == "CANCEL":
                continue
            row["frame"] = str(int(row["frame"]) + 10)
            row["call"] += f"-{mode}"
            if mode == "expired" and row["status"] == "487":
                row["status"] = "408"
            self.packets.append(row)
        self.probe = {"sessions_after_teardown": 1, "sessions_remaining": 0, "calls": [
            {"mode": "preserved", "ingress": "ingress", "alternate": "alternate"},
            {"mode": mode, "ingress": f"ingress-{mode}", "alternate": f"alternate-{mode}"},
        ]}

    def test_survivor_remains_active_through_expired_dialog_teardown(self):
        self.prepare_calls()
        self.probe["sessions_after_expiry"] = self.probe.pop("sessions_after_teardown")
        result = check_concurrent_teardown(self.packets, self.probe, "expired")
        self.assertTrue(result["passed"], result)

    def test_sequential_calls_are_not_a_concurrency_proof(self):
        self.prepare_calls()
        survivor_bye = next(row for row in self.packets if row["frame"] == "60")
        survivor_bye["frame"] = "30"
        result = check_concurrent_teardown(self.packets, self.probe, "expired")
        self.assertEqual(result["errors"], ["preserved call must outlive the expired dialog"])

    def test_call_ids_must_be_distinct(self):
        self.prepare_calls()
        self.probe["calls"][1]["alternate"] = "alternate"
        result = check_concurrent_teardown(self.packets, self.probe, "expired")
        self.assertEqual(result["errors"], ["expected four distinct Call-IDs in the probe"])

    def test_survivor_remains_active_through_canceled_dialog_teardown(self):
        self.prepare_calls("canceled")
        result = check_concurrent_teardown(self.packets, self.probe, "canceled")
        self.assertTrue(result["passed"], result)

    def test_preserved_dialog_can_be_checked_on_the_primary_trunk(self):
        self.prepare_calls("canceled")
        primary = "192.168.56.30"
        preserved = [p for p in self.packets if p["call"] in {"ingress", "alternate"}]
        for row in preserved:
            for endpoint in ("src", "dst"):
                if row[endpoint] == PEER:
                    row[endpoint] = primary
        self.assertTrue(check_capture(preserved, "preserved", egress_peer=primary)["passed"])
        self.assertFalse(check_capture(preserved, "preserved")["passed"])

    def test_cancel_requires_a_correlated_ack(self):
        self.prepare_calls("canceled")
        self.packets = [row for row in self.packets if row["frame"] != "44"]
        result = check_concurrent_teardown(self.packets, self.probe, "canceled")
        self.assertIn("canceled: ingress: missing transaction ACK for 487", result["errors"])

    def test_survivor_must_acknowledge_both_legs_before_the_canceled_2xx(self):
        self.prepare_calls("canceled")
        alternate_ack = next(row for row in self.packets if row["frame"] == "6")
        alternate_ack["frame"] = "32"
        result = check_concurrent_teardown(self.packets, self.probe, "canceled")
        self.assertEqual(result["errors"], ["preserved call must be established before the canceled dialog's 2xx"])


class SetupConfirmRaceTest(unittest.TestCase):
    def test_cancel_journal_requires_487_during_the_matching_reply_suspension(self):
        packets = canceled_capture()
        for row in packets:
            row["epoch"] = str(100 + int(row["frame"]) / 1000)
        result = check_capture(packets, "canceled")
        self.assertTrue(result["passed"])
        journal = [
            {"MESSAGE": "LAB async reply suspend tag=remote", "__REALTIME_TIMESTAMP": "100022000"},
            {"MESSAGE": "LAB async reply resume tag=remote", "__REALTIME_TIMESTAMP": "104022000"},
        ]
        check = SCRIPT["check_suspended_reply"]
        timing, errors = check(packets, result["frames"], journal, "canceled")
        self.assertEqual(errors, [])
        self.assertEqual(timing, {"cancel_after_suspend_ms": 2.0, "final_after_suspend_ms": 10.0,
                                  "resume_after_final_ms": 3990.0})
        expiry = [{**row, "status": "408" if row["status"] == "487" else row["status"]}
                  for row in packets if row["cseq_method"] != "CANCEL"]
        expired = check_capture(expiry, "expired")
        self.assertTrue(expired["passed"], expired)
        timing, errors = check(expiry, expired["frames"], journal, "expired")
        self.assertEqual(errors, [])
        self.assertEqual(timing, {"final_after_suspend_ms": 10.0, "resume_after_final_ms": 3990.0})
        late_final = next(row for row in packets if row["frame"] == "32")
        late_final["epoch"] = "104.1"
        self.assertIn("ingress must terminate while the alternate reply is suspended",
                      check(packets, result["frames"], journal, "canceled")[1])
        journal[1]["MESSAGE"] = "LAB async reply resume tag=other"
        self.assertIn("journal: missing suspension or resumption of the alternate dialog",
                      check(packets, result["frames"], journal, "canceled")[1])

    def test_cancel_requires_the_invite_reply_to_tag_when_enabled(self):
        packets = canceled_capture()
        self.assertTrue(check_capture(packets, "canceled", require_cancel_to_tag=True)["passed"])
        cancel_ok = next(row for row in packets if row["frame"] == "26")
        cancel_ok["to"] = "different-tag"
        result = check_capture(packets, "canceled", require_cancel_to_tag=True)
        self.assertFalse(result["passed"])
        self.assertIn("ingress: 200 CANCEL and 487 INVITE have different To tags", result["errors"])

    def test_cancel_budget_measures_first_487_after_cancel(self):
        packets = canceled_capture()
        for row in packets:
            row["time"] = str(int(row["frame"]) / 1000)
        result = check_capture(packets, "canceled", cancel_budget_ms=1000)
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["frames"]["ingress"]["cancel_to_487_ms"], 8.0)

    def test_cancel_budget_rejects_final_delayed_until_timeout(self):
        packets = canceled_capture()
        for row in packets:
            row["time"] = "12.2" if row["frame"] == "32" else str(int(row["frame"]) / 1000)
        result = check_capture(packets, "canceled", cancel_budget_ms=1000)
        self.assertFalse(result["passed"])
        self.assertIn("ingress: 487 exceeded the 1000 ms CANCEL budget", result["errors"])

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
        for row in self.packets:
            row["epoch"] = str(100 + int(row["frame"]) / 1000)
        journal = [
            {"MESSAGE": "P5 managed preserved suspend tag=remote", "__REALTIME_TIMESTAMP": "100022000"},
            {"MESSAGE": "P5 managed preserved resume tag=remote", "__REALTIME_TIMESTAMP": "100031000"},
        ]
        check = SCRIPT["check_suspended_reply"]
        timing, errors = check(self.packets, result["frames"], journal, "preserved")
        self.assertEqual(errors, [])
        self.assertEqual(timing, {"suspended_ms": 9.0, "final_after_resume_ms": 1.0})
        journal[0]["__REALTIME_TIMESTAMP"] = "100020000"
        self.assertIn("ingress 200 must follow resumption of the alternate reply",
                      check(self.packets, result["frames"], journal, "preserved")[1])
        journal[0]["__REALTIME_TIMESTAMP"] = "100022000"
        journal[0]["MESSAGE"] = "LAB async reply suspend tag=remote"
        self.assertIn("journal: suspension and resumption use different marker prefixes",
                      check(self.packets, result["frames"], journal, "preserved")[1])
        journal[0]["MESSAGE"] = "P5 managed CANCEL suspend tag=remote"
        self.assertIn("journal: missing suspension or resumption of the alternate dialog",
                      check(self.packets, result["frames"], journal, "preserved")[1])
        journal[0]["MESSAGE"] = "P5 managed preserved suspend tag=remote"
        journal[1]["__REALTIME_TIMESTAMP"] = "100033000"
        self.assertIn("ingress 200 must follow resumption of the alternate reply",
                      check(self.packets, result["frames"], journal, "preserved")[1])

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


class InitialCancelTest(unittest.TestCase):
    def test_requires_the_same_tag_on_both_finals_and_ack(self):
        packets = canceled_capture()
        check = SCRIPT["check_initial_cancel"]
        self.assertTrue(check(packets, ringing=False)["passed"])
        cancel_ok = next(row for row in packets if row["status"] == "200" and row["cseq_method"] == "CANCEL")
        cancel_ok["to"] = "unrelated"
        self.assertFalse(check(packets, ringing=False)["passed"])

    def test_correlates_early_ringing_before_cancel(self):
        packets = canceled_capture()
        early = packet(5, CALLER, SBC, "INVITE", status="180")
        packets.insert(1, early)
        check = SCRIPT["check_initial_cancel"]
        self.assertTrue(check(packets, ringing=True)["passed"])
        self.assertFalse(check(packets, ringing=False)["passed"])
        early["to"] = "different-dialog"
        self.assertFalse(check(packets, ringing=True)["passed"])

    def test_ringing_in_flight_does_not_become_early_ringing(self):
        packets = canceled_capture()
        packets.append(packet(25, CALLER, SBC, "INVITE", status="180"))
        self.assertTrue(SCRIPT["check_initial_cancel"](packets, ringing=False)["passed"])

    def test_rejects_a_competing_final(self):
        packets = canceled_capture()
        packets.append(packet(33, CALLER, SBC, "INVITE", status="408"))
        self.assertFalse(SCRIPT["check_initial_cancel"](packets, ringing=False)["passed"])


if __name__ == "__main__":
    unittest.main()
