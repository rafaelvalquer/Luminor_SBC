import unittest
from types import SimpleNamespace

from audit_sip_setup import (activity_during_trying, count_relative_to_boundary,
                             delete_core_intervals, first_delete_transaction, linked_bye_timing)


class SipSetupAuditTest(unittest.TestCase):
    def test_half_open_setup_intervals_relative_to_teardown(self):
        setups = [
            {"at": 8.0, "answer_at": 10.0},
            {"at": 9.0, "answer_at": 11.0},
            {"at": 10.0, "answer_at": 12.0},
        ]
        self.assertEqual(count_relative_to_boundary(setups, 10.0),
                         {"before": 1, "crossing": 1, "after": 1})

    def test_activity_excludes_events_at_the_first_trying(self):
        setup = {"at": 10.0, "trying_ms": 1000.0}
        byes = [SimpleNamespace(time=10.0), SimpleNamespace(time=11.0)]
        ledger = {"a": {("delete", "Received command"): [9.0, 10.5, 11.0]}}
        self.assertEqual(activity_during_trying(setup, byes, [], ledger),
                         {"epoch": [10.0, 11.0], "sip": {"paired_bye_requests": 1, "paired_bye_replies": 0},
                          "ng": {"Received command delete": 1}})

    def test_first_delete_reply_requires_one_transaction_for_the_same_call(self):
        received = ("delete", "Received command")
        reply = ("delete", "Replying to")
        events = {"first": {received: [10.0], reply: [11.0]},
                  "second": {received: [10.2], reply: [10.3]}}
        deletes = {"second": [10.2], "first": [10.0]}
        self.assertEqual(first_delete_transaction(deletes, events),
                         {"call": "first", "request_epoch": 10.0, "reply_epoch": 11.0, "duration_ms": 1000.0})
        events["first"][reply].append(12.0)
        self.assertIsNone(first_delete_transaction(deletes, events)["reply_epoch"])

    def test_delete_core_uses_only_ordered_markers_for_same_call_inside_transaction(self):
        lines = [
            "[0.500] INFO: [a]: [core] --------- Port before the request",
            "[1.125] INFO: [a]: [core] Deleting entire call",
            "[1.250] INFO: [a]: [core] Final packet stats:",
            "[1.375] INFO: [a]: [core] --------- Port one",
            "[1.500] INFO: [a]: [core] --------- Port two",
            "[1.750] INFO: [b]: [core] --------- Port other call",
            "[2.500] INFO: [a]: [core] --------- Port after the reply",
        ]
        self.assertEqual(delete_core_intervals(lines, "a", 1.0, 2.0), {
            "port_lines": 2, "request_to_deleting": 125.0, "deleting_to_final_stats": 125.0,
            "final_stats_to_last_port": 250.0, "last_port_to_reply": 500.0,
        })
        self.assertIsNone(delete_core_intervals(lines + [lines[2]], "a", 1.0, 2.0))
        self.assertIsNone(delete_core_intervals(lines, "a", 1.0, None))

    def test_linked_bye_keeps_sip_reply_before_ng_reply(self):
        legs = [(None, None, SimpleNamespace(frame=101, time=1.0), SimpleNamespace(frame=104, time=1.25)),
                (None, None, SimpleNamespace(frame=102, time=1.125), SimpleNamespace(frame=105, time=1.75))]
        self.assertEqual(linked_bye_timing(legs, 1.25, 1.5), {
            "inbound_leg": {"request_frame": 101, "reply_frame": 104, "request_to_ng_delete_ms": 250.0,
                            "ng_reply_to_sip_reply_ms": -250.0},
            "outbound_leg": {"request_frame": 102, "reply_frame": 105, "request_to_ng_delete_ms": 125.0,
                             "ng_reply_to_sip_reply_ms": 250.0},
        })
