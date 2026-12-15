import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


spec = importlib.util.spec_from_file_location("sampler", Path(__file__).with_name("docker-mixed-sample.py"))
sampler = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sampler)


class SoakSamplerTest(unittest.TestCase):
    def run_observer(self, observations, *, exit_at=None, repeat_last=False):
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
                    (results / "ended-utc.txt").write_text("2026-12-14T00:01:00Z")
                    (results / "summary.json").write_text("{}")
                    (results / "run-exit-code.txt").write_text("0")

            def probe():
                if repeat_last:
                    return next(ordered, observations[-1])
                return next(ordered)

            result = sampler.observe(
                60, results, {}, probe=probe, clock=lambda: ticks, sleep=sleep,
                resources=lambda _: {"oom": 0, "oom_kill": 0},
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

    def test_last_good_zero_is_not_a_drained_sample(self):
        timeout = {"sessions": None, "ng_error": "TimeoutError", "ng_ping": "TimeoutError"}
        result, _ = self.run_observer([{"sessions": 0}, {"sessions": 0}, timeout],
                                      exit_at=60, repeat_last=True)
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "drain_timeout")
        self.assertIsNone(result["sessions_after"])


if __name__ == "__main__":
    unittest.main()
