import unittest
from types import SimpleNamespace

from audit_sip_setup import activity_during_trying, count_relative_to_boundary, first_delete_transaction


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
                         {"request_epoch": 10.0, "reply_epoch": 11.0, "duration_ms": 1000.0})
        events["first"][reply].append(12.0)
        self.assertIsNone(first_delete_transaction(deletes, events)["reply_epoch"])
