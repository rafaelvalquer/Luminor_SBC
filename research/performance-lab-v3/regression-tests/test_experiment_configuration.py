import argparse
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from experiment import measurement_classification, rtp_sample_offsets, rtpengine_extra_args, rtpengine_tuning_args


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


if __name__ == "__main__":
    unittest.main()
