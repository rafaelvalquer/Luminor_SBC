from pathlib import Path
import tempfile
import unittest

from compare_p5_links import bridge_metrics, compare_pair, occupancy, summarize


class P5LinkComparisonTest(unittest.TestCase):
    def test_excludes_other_activity_and_unobserved_boundaries(self):
        samples = [{"at": at, "foreign": 0, "local_pids": set()} for at in (1, 2, 3, 4, 5)]
        self.assertTrue(occupancy(samples, (2.2, 4.8), "veth")["eligible"])
        self.assertFalse(occupancy(samples, (0.9, 4.8), "veth")["eligible"])
        self.assertFalse(occupancy(samples[:2] + samples[-1:], (2.2, 4.8), "veth")["eligible"])
        samples[2]["foreign"] = 1
        self.assertFalse(occupancy(samples, (2.2, 4.8), "veth")["eligible"])

    def test_qemu_pid_must_match_link_and_remain_stable(self):
        samples = [{"at": at, "foreign": 0, "local_pids": {10}} for at in (1, 2, 3, 4, 5)]
        self.assertTrue(occupancy(samples, (2.2, 4.8), "virtio")["eligible"])
        self.assertFalse(occupancy(samples, (2.2, 4.8), "veth")["eligible"])
        samples[2]["local_pids"].add(20)
        self.assertFalse(occupancy(samples, (2.2, 4.8), "virtio")["eligible"])
        samples[2]["local_pids"].clear()
        self.assertFalse(occupancy(samples, (2.2, 4.8), "virtio")["eligible"])

    def test_rejects_overlapping_arms(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "occupancy.log").write_text("")
            (root / "1-V-runtime.json").write_text(
                '{"arm": "1-V", "link": "veth", "archive_status": 1, "ng_call_envelope": null}'
            )
            (root / "arm-status").write_text(
                "1-V veth 10 20 1\n2-Q virtio 19 30 1\n3-Q virtio 30 40 1\n4-V veth 40 50 1\n"
            )
            with self.assertRaisesRegex(ValueError, "ABBA inválida no braço 2-Q"):
                summarize(root)

    def test_same_cpu_denominator_for_both_links(self):
        base = {"calls": 480, "capture_packets_each_side": 1234080, "pcma": [{"matched": 384000}],
                "rtp": {"forwarding_delay_ms": {"p99": 0.125}, "directions": {"a": {"jitter_ms_max_per_flow": 5}}}}
        drain = {"egress_packets": 614400, "minimum_observed_quiet_us": 70000}
        v = bridge_metrics("veth", {
            **base, "sip": {"setup_p99_ms": 4, "rtpengine_core_avg_pct": 32,
                            "rtpengine_cpu_avg_pct": 8, "sbc_rss_peak_mb": 120,
                            "caps_observed": 9.9333, "active_avg": 129},
            "phase_proof": {"stagger": {"max_period_error_ms": 2}},
        }, drain)
        q = bridge_metrics("virtio", {
            **base, "sip": {"ingress": {"setup_latency_ms": {"p99": 10},
                                        "caps_observed": 9.9333, "active_calls": {"avg": 129}},
                            "stagger": {"max_period_error_ms": 9}},
            "system": {"cpu": {"rtpengine_process_core_avg_pct": 28}, "sbc_rss_peak_bytes": 125829120},
        }, drain)
        clean = {"status": 0, "occupancy": {"eligible": True}, "identity": {"hashes": ["same"]}}
        result = compare_pair({**clean, "metrics": v}, {**clean, "metrics": q})
        self.assertEqual(result["virtio_minus_veth"]["rtpengine_cpu_core_pct"], -4)
        self.assertEqual(result["virtio_minus_veth"]["sbc_rss_mib"], 0)
        excluded = compare_pair({**clean, "metrics": v}, {**clean, "metrics": {**q, "pcma_window_pairs": 370000}})
        self.assertEqual(excluded, {"eligible": False, "excluded_by": ["carga_de_midia"]})
