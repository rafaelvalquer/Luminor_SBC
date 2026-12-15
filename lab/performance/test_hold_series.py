import json
import os
from pathlib import Path
import tempfile
import unittest

import hold_series


FAKE_EXECUTOR = r"""
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--caps", type=int)
parser.add_argument("--hold-calls", type=int)
parser.add_argument("--window", type=int)
parser.add_argument("--evidencias", type=Path)
parser.add_argument("--sbc-runtime", type=Path)
args = parser.parse_args()
here = Path(__file__).parent
print("executor simulado sem tráfego", flush=True)
fault = here / f"fail-{args.hold_calls}"
if fault.exists():
    raise SystemExit(17)
if (here / "sem-relatorio").exists():
    raise SystemExit(0)
out = args.evidencias / "routed-fake"
out.mkdir()
report = {
    "scope": "concorrencia_exploratoria", "status": "preliminar", "quality_valid": True, "sessions_after": 0,
    "hold": {"calls": args.hold_calls, "caps_configured": args.caps, "window_s": args.window,
             "sip": {"min_established": args.hold_calls,
                     "window_start_ns": 1, "window_end_ns": args.window * 1_000_000_000 + 1}},
}
(out / f"hold-{args.hold_calls}-{args.caps}-{args.window}.json").write_text(json.dumps(report), encoding="utf-8")
"""


class HoldSeriesTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.base = self.root / "evidence"
        self.base.mkdir()
        self.runtime = self.root / "runtime.json"
        self.runtime.write_text("{}", encoding="utf-8")
        self.executor = self.root / "executor.py"
        self.executor.write_text(FAKE_EXECUTOR, encoding="utf-8")
        self.checkpoint = self.base / "serie.json"

    def run_series(self, retry=False, caps=4):
        return hold_series.run(self.base, self.runtime, (10, 25), caps, 60, retry, executor=self.executor)

    def attempts(self):
        return hold_series.read_json(self.checkpoint)["tentativas"]

    def test_completed_stage_skipped_on_resume(self):
        self.assertEqual(self.run_series(), 0)
        self.assertEqual(self.run_series(), 0)
        attempts = self.attempts()
        self.assertEqual([entry["chamadas"] for entry in attempts], [10, 25])
        self.assertTrue(all(entry["status"] == hold_series.PASS for entry in attempts))
        for entry in attempts:
            attempt = self.base / entry["diretorio"]
            self.assertEqual(entry["retorno"], 0)
            self.assertIn("executor simulado", (attempt / "executor.log").read_text(encoding="utf-8"))
            self.assertEqual(hold_series.digest(attempt / entry["relatorio"]["arquivo"]),
                             entry["relatorio"]["sha256"])

    def test_resume_requires_explicit_retry_after_failure(self):
        fault = self.root / "fail-10"
        fault.touch()
        self.assertEqual(self.run_series(), 1)
        fault.unlink()
        self.assertEqual(self.run_series(), 1)
        self.assertEqual(self.run_series(retry=True), 0)
        entries = self.attempts()
        self.assertEqual([entry["chamadas"] for entry in entries], [10, 10, 25])
        self.assertEqual([entry["retorno"] for entry in entries], [17, 0, 0])
        self.assertEqual(entries[0]["status"], hold_series.INVALID)
        self.assertNotIn("satur", entries[0]["motivo"])

    def test_zero_exit_requires_final_report(self):
        (self.root / "sem-relatorio").touch()
        self.assertEqual(self.run_series(), 1)
        entry = self.attempts()[0]
        self.assertEqual(entry["status"], hold_series.INVALID)
        self.assertEqual(entry["retorno"], 0)

    def test_tampered_final_report_prevents_resume(self):
        self.assertEqual(self.run_series(), 0)
        first = self.attempts()[0]
        report = self.base / first["diretorio"] / first["relatorio"]["arquivo"]
        original = report.read_text(encoding="utf-8")
        report.write_text(original + "\n", encoding="utf-8")
        self.assertEqual(self.run_series(), 1)
        self.assertEqual(self.attempts()[0]["status"], hold_series.INVALID)

    def test_changed_plan_or_runtime_rejected(self):
        self.assertEqual(self.run_series(), 0)
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            self.run_series(caps=2)
        self.runtime.write_text('{"outro": true}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            self.run_series()

    def test_recorded_exit_recovers_checkpoint_after_interruption(self):
        self.assertEqual(self.run_series(), 0)
        state = hold_series.read_json(self.checkpoint)
        entry = state["tentativas"][0]
        entry.update(status=hold_series.RUNNING)
        hold_series.atomic_json(self.checkpoint, state)
        self.assertEqual(self.run_series(), 0)
        self.assertEqual(len(self.attempts()), 2)
        self.assertEqual(self.attempts()[0]["status"], hold_series.PASS)

    def test_retry_does_not_restart_a_live_executor(self):
        self.assertEqual(self.run_series(), 0)
        state = hold_series.read_json(self.checkpoint)
        first, entry = state["tentativas"]
        report = self.base / first["diretorio"] / first["relatorio"]["arquivo"]
        report.unlink()
        (self.base / entry["diretorio"] / "retorno.json").unlink()
        entry.update(status=hold_series.RUNNING, pid_executor=os.getpid())
        hold_series.atomic_json(self.checkpoint, state)
        with self.assertRaises(hold_series.BusyError):
            self.run_series(retry=True)
        self.assertEqual(self.attempts()[1]["status"], hold_series.RUNNING)
        self.assertEqual(len(self.attempts()), 2)

    def test_controller_lock_releases_only_after_owner_closes(self):
        lock = self.base / ".hold-series.lock"
        with hold_series.controller_lock(lock):
            with self.assertRaises(hold_series.BusyError):
                self.run_series()
        self.assertEqual(self.run_series(), 0)


if __name__ == "__main__":
    unittest.main()
