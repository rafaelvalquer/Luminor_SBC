import unittest

from audit_g729_sipp_delete_binding import EvidenceError, wire_leg


class WireLegTest(unittest.TestCase):
    def setUp(self):
        self.row = {
            "ng_port": 22251, "delete_ack_epoch": 250.0002, "direction": "reverse",
            "ingress": 10000, "egress": 10000,
            "ingress_without_egress": 0, "egress_without_ingress": 0,
            "pre_bye_quiet": {"last_media_to_bye_ms": -16.811, "passed": False},
        }

    def test_reports_header_counts_without_promoting_failed_quiet_gate(self):
        unrelated = dict(self.row, direction="forward")
        data = wire_leg({"directions": [self.row, unrelated]}, 22251, 250.0, "reverse")
        self.assertEqual(data["egress_in_sustained_window"], 10000)
        self.assertFalse(data["pre_bye_quiet"]["passed"])

    def test_rejects_multiple_possible_deletes_on_same_port(self):
        ambiguous = dict(self.row, delete_ack_epoch=250.001)
        with self.assertRaisesRegex(EvidenceError, "ambígua"):
            wire_leg({"directions": [self.row, ambiguous]}, 22251, 250.0, "reverse")

    def test_reports_missing_pre_bye_scope_as_missing(self):
        self.row.pop("pre_bye_quiet")
        result = wire_leg({"directions": [self.row]}, 22251, 250.0, "reverse")
        self.assertIsNone(result["pre_bye_quiet"])
