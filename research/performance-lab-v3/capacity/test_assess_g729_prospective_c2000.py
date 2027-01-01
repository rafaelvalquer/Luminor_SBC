import unittest
from unittest.mock import patch

from assess_g729_prospective_c2000 import assess


class ProspectiveC2000Test(unittest.TestCase):
    @patch("assess_g729_prospective_c2000.arm_result")
    def test_keeps_the_arm_gates_and_forbids_eligibility(self, audit):
        for status in ("PASS", "FAIL"):
            with self.subTest(status=status):
                criteria = {"rtp_payload_flow_p95": status, "sipp_application_receive": "PASS"}
                audit.return_value = (
                    {"duration_s": 300},
                    {"revision": "verified-runtime"},
                    {"requested_calls": 2000, "requested_caps": 10, "duration_s": 300,
                     "status": status, "criteria": criteria, "replay_sha256": "bound-replay",
                     "sipp_application_receive": {"expected_packets_per_call": 10_000}},
                )
                result = assess("run", b"strict replay")
                audit.assert_called_with("run", b"strict replay", "cpu6")
                self.assertIs(result["capacity_eligible"], False)
                self.assertEqual(result["status"], status)
                self.assertEqual(result["criteria"], criteria)
                self.assertEqual(result["replay_sha256"], "bound-replay")
                self.assertEqual(result["runtime_revision"], "verified-runtime")

    @patch("assess_g729_prospective_c2000.arm_result")
    def test_rejects_missing_or_incompatible_application_evidence(self, audit):
        normal = {"requested_calls": 2000, "requested_caps": 10, "duration_s": 300,
                  "criteria": {"sipp_application_receive": "PASS"}}
        for evidence in ({}, {"expected_packets_per_call": 8600}):
            with self.subTest(evidence=evidence):
                audit.return_value = ({}, {}, {**normal, "sipp_application_receive": evidence})
                with self.assertRaisesRegex(ValueError, "10.000 quadros"):
                    assess("run", b"replay")

    @patch("assess_g729_prospective_c2000.arm_result")
    def test_rejects_other_call_rates_targets_and_windows(self, audit):
        normal = {"requested_calls": 2000, "requested_caps": 10, "duration_s": 300}
        for change in ({"requested_calls": 1720}, {"requested_caps": 20}, {"duration_s": 600}):
            with self.subTest(change=change):
                audit.return_value = ({}, {}, normal | change)
                with self.assertRaisesRegex(ValueError, "prova exploratória"):
                    assess("run", b"replay")

    @patch("assess_g729_prospective_c2000.arm_result")
    def test_higher_patamar_requires_exact_media_and_an_explicit_window(self, audit):
        for window in (300, 600):
            with self.subTest(window=window):
                report = {"requested_calls": 2400, "requested_caps": 10, "duration_s": window,
                          "criteria": {"sipp_application_receive": "PASS"},
                          "sipp_application_receive": {"expected_packets_per_call": 12_000}}
                audit.return_value = ({"duration_s": window}, {"revision": "verified-runtime"}, report)
                verified = assess("run", b"replay", calls=2400, duration_s=window)
                self.assertEqual(verified["scope"], "p4_rc1_prospective_c2400_exploratory")
                self.assertFalse(verified["capacity_eligible"])
                report["sipp_application_receive"]["expected_packets_per_call"] = 10_000
                with self.assertRaisesRegex(ValueError, "12.000 quadros"):
                    assess("run", b"replay", calls=2400, duration_s=window)

    @patch("assess_g729_prospective_c2000.arm_result")
    def test_refinement_checks_the_9300_frames_per_leg(self, audit):
        report = {"requested_calls": 1860, "requested_caps": 10, "duration_s": 300,
                  "criteria": {"sipp_application_receive": "PASS"},
                  "sipp_application_receive": {"expected_packets_per_call": 9300}}
        audit.return_value = ({"duration_s": 300}, {"revision": "verified-runtime"}, report)
        verified = assess("run", b"replay", calls=1860)
        self.assertEqual(verified["scope"], "p4_rc1_prospective_c1860_exploratory")
        self.assertFalse(verified["capacity_eligible"])
        report["sipp_application_receive"]["expected_packets_per_call"] = 10_000
        with self.assertRaisesRegex(ValueError, "9.300 quadros"):
            assess("run", b"replay", calls=1860)

    @patch("assess_g729_prospective_c2000.arm_result")
    def test_c1720_confirmation_keeps_exact_reception_and_window(self, audit):
        report = {"requested_calls": 1720, "requested_caps": 10, "duration_s": 600,
                  "criteria": {"sipp_application_receive": "PASS"},
                  "sipp_application_receive": {"expected_packets_per_call": 8600}}
        audit.return_value = ({"duration_s": 600}, {"revision": "verified-runtime"}, report)
        verified = assess("run", b"replay", calls=1720, duration_s=600)
        self.assertEqual(verified["scope"], "p4_rc1_prospective_c1720_exploratory")
        self.assertFalse(verified["capacity_eligible"])
        report["duration_s"] = 300
        with self.assertRaisesRegex(ValueError, "600 s"):
            assess("run", b"replay", calls=1720, duration_s=600)
