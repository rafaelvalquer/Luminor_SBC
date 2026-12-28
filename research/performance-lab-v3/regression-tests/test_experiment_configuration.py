import argparse
import os
from pathlib import Path
import signal
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from experiment import (
    limit_cause, measurement_classification, p4_measurement_classification, rtp_sample_offsets,
    rtpengine_extra_args, rtpengine_tuning_args, verify_engines_during_load,
)


class ConfigurationTest(unittest.TestCase):
    def test_legacy_flags_activate_uring(self):
        env = {"LUMINOR_RTPENGINE_EXTRA_ARGS": "--num-threads=4 --poller-per-thread",
               "LUMINOR_RTPENGINE_IO_URING_BUFFERS": "512"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(rtpengine_extra_args(2223, 1000, 60)[-4:],
                             ["--io-uring", "--io-uring-buffers=512", "--num-threads=4", "--poller-per-thread"])
            with self.assertRaises(ValueError):
                rtpengine_extra_args(2223, 1000, 60, ["--num-threads=2"])

    def test_buffers_require_explicit_uring(self):
        settings = argparse.Namespace(rtpengine_threads=4, rtpengine_poller_size=32,
                                      rtpengine_io_uring_buffers=512, rtpengine_io_uring=False,
                                      rtpengine_poller_per_thread=True)
        with self.assertRaises(ValueError):
            rtpengine_tuning_args(settings)
        settings.rtpengine_io_uring = True
        self.assertEqual(rtpengine_tuning_args(settings),
                         ["--num-threads=4", "--poller-size=32", "--io-uring-buffers=512",
                          "--io-uring", "--poller-per-thread"])

    def test_samples_span_window_without_overlap(self):
        self.assertEqual(rtp_sample_offsets(60, 2, 3), [1, 28.5, 56])
        with self.assertRaises(ValueError):
            rtp_sample_offsets(3, 2, 3)

    def test_p4_distinguishes_latency_breach_from_incomplete_evidence(self):
        samples = [
            {"capture": f"rtp_sample_{i}.pcap", "evidence_complete": True,
             "directional_p99_ms": {"forward": 4.0, "reverse": 5.0}}
            for i in range(1, 4)
        ]
        proof = {"topology_verified": True, "counters_verified": True, "media_audits": samples}
        self.assertEqual(p4_measurement_classification(proof, True), ("PASS", []))

        samples[2]["directional_p99_ms"]["forward"] = 5.389
        verdict, reasons = p4_measurement_classification(proof, True)
        self.assertEqual(verdict, "FAIL")
        self.assertEqual(reasons, ["p99 RTP de 5.389 ms acima de 5 ms em rtp_sample_3.pcap (forward)"])

        for change in ({"drain_complete": False}, {"missing_rtp": True}, {"missing_counter": True}):
            with self.subTest(change=change):
                samples[1]["evidence_complete"] = not change.get("missing_rtp", False)
                proof["counters_verified"] = not change.get("missing_counter", False)
                self.assertEqual(p4_measurement_classification(proof, change.get("drain_complete", True))[0],
                                 "INVALID_MEASUREMENT")

    def test_configuration_and_sample_count_are_gates(self):
        result = {"metrics_row": {"window_s": 60, "success_ratio": 1, "ng_calls_after_bye": 0},
                  "rtpengine_topology": {"verified": False},
                  "system": {"valid": True, "process_scope": "pid_start_ticks_tree_session",
                             "cpu": {"allocated_wall_s": 59}},
                  "window": {"start_epoch": 1000, "end_epoch": 1060},
                  "rtp_samples": [{"available": True, "capture_log_dropped": "0 packets dropped by kernel",
                                   "start_epoch": 1001, "end_epoch": 1003}]}

        def classify():
            return measurement_classification(result, "PASS", expected_topology=True,
                                              require_sip=False, require_rtp=True)[0]

        self.assertEqual(classify(), "INVALID_CONFIGURATION")
        result["rtpengine_topology"]["verified"] = True
        self.assertEqual(classify(), "PASS")
        result["parameters"] = {"rtp_sample_count": 3}
        self.assertEqual(classify(), "INVALID_MEASUREMENT")

    def test_uring_engine_exit_overrides_missing_sustained_topology(self):
        topology = {"expect_io_uring": True, "startup": {"io_uring_fds": [9]}, "verified": False}
        result = {"rtpengine_topology": topology, "metrics_row": {}}
        sip = Mock()
        sip.poll.return_value = None
        media = Mock()
        media.poll.return_value = -signal.SIGSEGV

        with self.assertRaisesRegex(RuntimeError, "RTPengine encerrou durante a carga"):
            verify_engines_during_load(result, opensips=sip, rtpengine=media)

        self.assertEqual(result["engine_exits_during_load"], {"rtpengine": -signal.SIGSEGV})
        self.assertIs(result["rtpengine_topology"], topology)
        self.assertNotIn("sustained", topology)
        self.assertFalse(topology["verified"])
        verdict, _ = measurement_classification(result, "FAIL", expected_topology=True,
                                                require_sip=True, require_rtp=True)
        self.assertEqual(verdict, "FAIL")
        self.assertEqual(limit_cause(result, verdict), "sbc")

    def test_reading_teardown_exit_does_not_validate_divergent_topology(self):
        result = {"process_rc": {"rtpengine": -signal.SIGTERM},
                  "rtpengine_topology": {"verified": False, "sustained": {"pollers": []}}}
        alive = Mock()
        alive.poll.return_value = None
        verify_engines_during_load(result, opensips=alive, rtpengine=alive)
        self.assertNotIn("engine_exits_during_load", result)
        verdict, _ = measurement_classification(result, "FAIL", expected_topology=True,
                                                require_sip=False, require_rtp=False)
        self.assertEqual(verdict, "INVALID_CONFIGURATION")

    def test_rc1_with_failed_calls_does_not_attribute_generator_limit(self):
        result = {"generator_exit_codes": {"uac": 1, "uas": -signal.SIGTERM},
                  "metrics_row": {"window_s": 60, "success_ratio": 0.8,
                                  "sipp_single_core_pct": 101},
                  "system": {"valid": True, "process_scope": "pid_start_ticks_tree_session",
                             "cpu": {"allocated_wall_s": 60}}}
        verdict, _ = measurement_classification(result, "FAIL", expected_topology=False,
                                                require_sip=False, require_rtp=False)
        self.assertEqual(verdict, "FAIL")
        self.assertEqual(limit_cause(result, verdict), "unresolved")

    def test_observed_residual_sessions_fail_with_cause_unresolved(self):
        result = {"metrics_row": {"window_s": 60, "success_ratio": 1, "ng_calls_after_bye": 674},
                  "system": {"valid": True, "process_scope": "pid_start_ticks_tree_session",
                             "cpu": {"allocated_wall_s": 59}}}
        for legacy in ("PASS", "DEGRADED"):
            verdict, reason = measurement_classification(
                result, legacy, expected_topology=False, require_sip=False, require_rtp=False,
            )
            self.assertEqual(verdict, "FAIL")
            self.assertIn("674 sessões NG", reason)
            self.assertEqual(limit_cause(result, verdict), "unresolved")

        del result["metrics_row"]["ng_calls_after_bye"]
        verdict, _ = measurement_classification(
            result, "PASS", expected_topology=False, require_sip=False, require_rtp=False,
        )
        self.assertEqual(verdict, "INCONCLUSIVE")

    def test_sip_capture_requires_zero_drops_for_current_artifacts(self):
        result = {"metrics_row": {"window_s": 60, "success_ratio": 1, "ng_calls_after_bye": 0},
                  "system": {"valid": True, "process_scope": "pid_start_ticks_tree_session",
                             "cpu": {"allocated_wall_s": 59}},
                  "sip_pcap": {"uac_sbc": {}}, "sip_capture_dropped": "1 packets dropped by kernel"}
        for evidence, expected in ((None, "INVALID_MEASUREMENT"),
                                   ("1 packets dropped by kernel", "INVALID_MEASUREMENT"),
                                   ("0 packets dropped by kernel", "PASS")):
            result["sip_capture_dropped"] = evidence
            verdict, _ = measurement_classification(
                result, "PASS", expected_topology=False, require_sip=True, require_rtp=False,
            )
            self.assertEqual(verdict, expected)

    def test_limit_attribution_requires_specific_evidence(self):
        result = {"generator_exit_codes": {"uac": 1}, "metrics_row": {}}
        self.assertEqual(limit_cause(result, "FAIL"), "unresolved")
        self.assertEqual(limit_cause(result, "ENVIRONMENT_LIMITED"), "external_or_none")
        result["sipp"] = {"uac": {"fd_setsize_error": True}}
        self.assertEqual(limit_cause(result, "FAIL"), "generator")
        result["metrics_row"]["sbc_cpu_avg_pct"] = 95
        self.assertEqual(limit_cause(result, "FAIL"), "generator_and_sbc")
        result["sipp"] = {}
        self.assertEqual(limit_cause(result, "FAIL"), "sbc")
        result["metrics_row"] = {}
        result["generator_exit_codes"]["uac"] = -signal.SIGSEGV
        self.assertEqual(limit_cause(result, "DEGRADED"), "generator")


if __name__ == "__main__":
    unittest.main()
