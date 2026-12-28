import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


spec = importlib.util.spec_from_file_location("sampler", Path(__file__).with_name("docker-mixed-sample.py"))
sampler = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sampler)


def complete_summary():
    return {
        scenario: {leg: {"completed": 240, "failed": 0, "retransmissions": 0}
                   for leg in ("uac", "uas")}
        for scenario in ("bridge", "transcode")
    }


class SoakSamplerTest(unittest.TestCase):
    def run_observer(self, observations, *, exit_at=None, repeat_last=False, exit_code=0,
                     ended_at="2026-12-14T00:01:00Z", summary_text=json.dumps(complete_summary())):
        with tempfile.TemporaryDirectory() as directory:
            results = Path(directory)
            ticks = 0
            ordered = iter(observations)
            observations_seen = []

            def sleep(seconds):
                nonlocal ticks
                ticks += seconds
                if exit_at is not None and ticks >= exit_at and not (results / "run-exit-code.txt").exists():
                    (results / "started-utc.txt").write_text("2026-12-14T00:00:00Z")
                    if ended_at is not None:
                        (results / "ended-utc.txt").write_text(ended_at)
                    if exit_code == 0 and summary_text is not None:
                        (results / "summary.json").write_text(summary_text)
                    (results / "run-exit-code.txt").write_text(str(exit_code))

            def probe():
                if repeat_last:
                    return next(ordered, observations[-1])
                return next(ordered)

            result = sampler.observe(
                60, results, {}, probe=probe, clock=lambda: ticks, sleep=sleep,
                resources=lambda _: {"oom": 0, "oom_kill": 0}, read_memory=lambda: 1024,
                record=lambda raw, **_: observations_seen.append(json.loads(raw)))
            return result, observations_seen

    def test_socket_timeout_is_distinguished_from_ping(self):
        def timeout(command):
            if command == "list":
                raise TimeoutError()
            return {"result": "pong"}

        self.assertEqual(sampler.probe_ng(timeout),
                         {"sessions": None, "ng_error": "TimeoutError", "ng_ping": "pong"})

    def test_timeout_recovers_and_fresh_zero_is_required(self):
        timeout = {"sessions": None, "ng_error": "TimeoutError", "ng_ping": "TimeoutError"}
        result, observed = self.run_observer(
            [timeout, {"sessions": 28}, timeout, {"sessions": 2}, {"sessions": 0}], exit_at=60)
        self.assertTrue(result["passed"])
        self.assertEqual(result["reason"], "drained")
        self.assertEqual(result["ng_errors"], {"TimeoutError": 2})
        self.assertIsNone(observed[0]["sessions"])
        self.assertIn("processes", observed[0])

    def test_persistent_timeout_is_reported_without_zero_sessions(self):
        timeout = {"sessions": None, "ng_error": "TimeoutError", "ng_ping": "TimeoutError"}
        result, _ = self.run_observer([timeout] * 3)
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "ng_unavailable")
        self.assertIsNone(result["sessions_after"])

    def test_failed_generator_preserves_elapsed_duration(self):
        result, _ = self.run_observer([{"sessions": 0}] * 3, exit_at=60, exit_code=1,
                                      ended_at="2026-12-14T00:00:43Z")
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "generator_failed")
        self.assertEqual(result["generator_exit_code"], 1)
        self.assertEqual(result["traffic_seconds"], 43)
        self.assertIsNone(result["calls"])

    def test_failed_generator_without_end_timestamp_keeps_duration_unknown(self):
        result, _ = self.run_observer([{"sessions": 0}] * 3, exit_at=60, exit_code=124,
                                      ended_at=None)
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "generator_failed")
        self.assertIsNone(result["traffic_seconds"])

    def test_successful_generator_with_invalid_timing_is_rejected(self):
        for ended_at in (None, "malformed", "2026-12-13T23:59:59Z", "2026-12-14T00:01:00"):
            with self.subTest(ended_at=ended_at):
                result, _ = self.run_observer([{"sessions": 0}] * 3, exit_at=60, ended_at=ended_at)
                self.assertFalse(result["passed"])
                self.assertEqual(result["reason"], "generator_timing_unavailable")
                self.assertIsNone(result["traffic_seconds"])

    def test_successful_exit_requires_readable_summary(self):
        for summary in (None, "{"):
            with self.subTest(summary=summary):
                result, _ = self.run_observer([{"sessions": 0}] * 3, exit_at=60, summary_text=summary)
                self.assertFalse(result["passed"])
                self.assertEqual(result["reason"], "generator_summary_unavailable")
                self.assertEqual(result["traffic_seconds"], 60)
                self.assertIsNone(result["calls"])

    def test_successful_exit_requires_complete_counts_on_all_legs(self):
        for field, value in (("completed", 239), ("failed", 1), ("failed", False), ("retransmissions", -1)):
            with self.subTest(field=field, value=value):
                summary = complete_summary()
                summary["transcode"]["uas"][field] = value
                result, _ = self.run_observer([{"sessions": 0}] * 3, exit_at=60,
                                              summary_text=json.dumps(summary))
                self.assertFalse(result["passed"])
                self.assertEqual(result["reason"], "generator_summary_invalid")
                self.assertEqual(result["generator_exit_code"], 0)
        incomplete = complete_summary()
        del incomplete["bridge"]["uac"]
        result, _ = self.run_observer([{"sessions": 0}] * 3, exit_at=60,
                                      summary_text=json.dumps(incomplete))
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "generator_summary_invalid")

    def test_invalid_summary_preserves_the_current_ng_sample(self):
        result, _ = self.run_observer([{"sessions": 0}, {"sessions": 2}, {"sessions": 2}],
                                      exit_at=60, summary_text="{}")
        self.assertEqual(result["reason"], "generator_summary_invalid")
        self.assertEqual(result["sessions_after"], 2)
        self.assertFalse(result["passed"])

    def test_valid_summary_preserves_pilot_evidence_and_requires_a_fresh_drain(self):
        summary = complete_summary()
        summary["pcap_sha256"] = "a" * 64
        summary["transcode"]["uas"]["matching_rtp"] = 24000
        result, _ = self.run_observer(
            [{"sessions": 0}, {"sessions": 2}, {"sessions": 2}, {"sessions": 0}],
            exit_at=60, summary_text=json.dumps(summary))
        self.assertTrue(result["passed"])
        self.assertEqual(result["sessions_after"], 0)
        self.assertEqual(result["calls"], summary)

    def test_full_soak_requires_72_hours_of_calls_on_each_leg(self):
        summary = complete_summary()
        self.assertFalse(sampler.complete_call_summary(summary, 259200))
        for legs in summary.values():
            for leg in legs.values():
                leg["completed"] = 1036800
        self.assertTrue(sampler.complete_call_summary(summary, 259200))

    def test_short_successful_generator_run_is_not_approved(self):
        result, _ = self.run_observer([{"sessions": 0}] * 3, exit_at=60,
                                      ended_at="2026-12-14T00:00:59Z")
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "short_run")
        self.assertEqual(result["traffic_seconds"], 59)

    def test_last_good_zero_is_not_a_drained_sample(self):
        timeout = {"sessions": None, "ng_error": "TimeoutError", "ng_ping": "TimeoutError"}
        result, _ = self.run_observer([{"sessions": 0}, {"sessions": 0}, timeout],
                                      exit_at=60, repeat_last=True)
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "drain_timeout")
        self.assertIsNone(result["sessions_after"])


if __name__ == "__main__":
    unittest.main()
