import unittest
from unittest.mock import patch

from assess_g729_prospective_c2000 import assess


class ProspectiveC2000Test(unittest.TestCase):
    @patch("assess_g729_prospective_c2000.arm_result")
    def test_keeps_the_arm_gates_and_forbids_eligibility(self, audit):
        for status in ("PASS", "FAIL"):
            with self.subTest(status=status):
                criteria = {"rtp_payload_flow_p95": status}
                audit.return_value = (
                    {"duration_s": 300},
                    {"revision": "verified-runtime"},
                    {"requested_calls": 2000, "requested_caps": 10, "duration_s": 300,
                     "status": status, "criteria": criteria, "replay_sha256": "bound-replay"},
                )
                result = assess("run", b"strict replay")
                audit.assert_called_with("run", b"strict replay", "cpu6")
                self.assertIs(result["capacity_eligible"], False)
                self.assertEqual(result["status"], status)
                self.assertEqual(result["criteria"], criteria)
                self.assertEqual(result["replay_sha256"], "bound-replay")
                self.assertEqual(result["runtime_revision"], "verified-runtime")

    @patch("assess_g729_prospective_c2000.arm_result")
    def test_rejects_other_call_rates_targets_and_windows(self, audit):
        normal = {"requested_calls": 2000, "requested_caps": 10, "duration_s": 300}
        for change in ({"requested_calls": 1720}, {"requested_caps": 20}, {"duration_s": 600}):
            with self.subTest(change=change):
                audit.return_value = ({}, {}, normal | change)
                with self.assertRaisesRegex(ValueError, "prova exploratória"):
                    assess("run", b"replay")
