#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile
import time
import unittest

SAMPLER = Path(__file__).with_name("sample-cli-load-window.py")


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.candidate = self.work / "candidate"
        self.output = self.work / "window.jsonl"
        self.calls = self.work / "calls"
        self.child = self.work / "child"
        self.environment = dict(os.environ, TEST_CALLS=str(self.calls), TEST_CHILD=str(self.child))

    def command(self, condition="diagnostics", duration=2, interval=2, timeout=1, start_at=None, digest=None):
        self.candidate.chmod(0o700)
        return [sys.executable, "-B", str(SAMPLER), "--binary", str(self.candidate), "--output", str(self.output),
                "--sha256", digest or hashlib.sha256(self.candidate.read_bytes()).hexdigest(), "--window-id", "fixture",
                "--condition", condition, "--duration", str(duration), "--interval", str(interval),
                "--timeout", str(timeout), "--start-at", str(start_at or int(time.time()) + 2)]

    def run_window(self, **options):
        result = subprocess.run(self.command(**options), env=self.environment, capture_output=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.events()

    def events(self):
        return [json.loads(line) for line in self.output.read_text().splitlines()]

    def test_baseline(self):
        self.candidate.write_text('#!/bin/sh\nprintf reached >"$TEST_CALLS"\n')
        events = self.run_window(condition="baseline", duration=1)
        self.assertEqual([entry["event"] for entry in events], ["scheduled", "started", "finished"])
        self.assertEqual(events[-1]["probes"], 0)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.calls.exists())

    def test_diagnostics_serial_and_sanitized(self):
        self.candidate.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >>"$TEST_CALLS"\nprintf private-marker\nprintf private-marker >&2\nexit 1\n')
        events = self.run_window()
        self.assertEqual(self.calls.read_text().splitlines(), ["--json health", "--json doctor", "--json media sessions"])
        probes = [entry for entry in events if entry["event"] == "probe"]
        self.assertEqual([p["exit_code"] for p in probes], [1, 1, 1])
        self.assertTrue(all(p["outcome"] == "exited" and p["slot"] == 0 for p in probes))
        self.assertNotIn("private-marker", self.output.read_text())
        self.assertTrue(events[-1]["candidate_verified"])

    def test_staged_descriptor_survives_path_replacement(self):
        self.candidate.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >>"$TEST_CALLS"\n')
        replacement = self.work / "replacement"
        replacement.write_text('#!/bin/sh\nprintf replaced >"$TEST_CALLS"\n')
        replacement.chmod(0o700)
        with subprocess.Popen(self.command(start_at=int(time.time()) + 3), env=self.environment) as process:
            until = time.monotonic() + 2
            while (not self.output.exists() or not self.output.stat().st_size) and time.monotonic() < until:
                time.sleep(0.03)
            self.assertTrue(self.output.exists())
            self.assertEqual(self.events()[0]["event"], "scheduled")
            replacement.replace(self.candidate)
            self.assertEqual(process.wait(timeout=8), 0)
        self.assertEqual(self.calls.read_text().splitlines(), ["--json health", "--json doctor", "--json media sessions"])
        self.assertTrue(self.events()[-1]["candidate_verified"])

    def test_invalid_inputs_never_execute(self):
        self.candidate.write_text('#!/bin/sh\nprintf reached >"$TEST_CALLS"\n')
        for args in ({"digest": "0" * 64}, {"duration": 0}, {"interval": -1}, {"start_at": 1}):
            outcome = subprocess.run(self.command(**args), env=self.environment, capture_output=True, timeout=4)
            self.assertNotEqual(outcome.returncode, 0)
            self.assertFalse(self.output.exists())
        self.output.write_text("existing evidence")
        outcome = subprocess.run(self.command(), env=self.environment, capture_output=True, timeout=4)
        self.assertNotEqual(outcome.returncode, 0)
        self.assertEqual(self.output.read_text(), "existing evidence")
        self.assertFalse(self.calls.exists())

    def test_slow_round_skips_missed_slots(self):
        self.candidate.write_text('#!/bin/sh\nsleep 0.8\n')
        events = self.run_window(duration=3, interval=1, timeout=3)
        self.assertEqual(events[-1]["skipped_slots"], 2)
        self.assertTrue(all(entry["slot"] == 0 for entry in events if entry["event"] == "probe"))

    def test_pcap_window_correlation_rejects_shifted_and_overlapping_probes(self):
        verify = runpy.run_path(str(SAMPLER.with_name("verify-vm-parallel-audio.py")))["verify_window"]
        labels = ("health", "doctor", "media sessions")
        records = [
            {"event": "scheduled", "schema_version": 1, "window_id": "qemu-diagnostics",
             "condition": "diagnostics", "binary_sha256": "fixture", "duration_s": 4},
            {"event": "started", "utc_ns": 11_000_000_000},
            *[{"event": "probe", "command": label, "outcome": "exited", "exit_code": 0, "slot": 0,
               "started_utc_ns": tick * 1_000_000_000, "utc_ns": tick * 1_000_000_000 + 100_000_000}
              for label, tick in zip(labels, (11, 12, 13))],
            {"event": "finished", "utc_ns": 15_000_000_000, "elapsed_ns": 4_000_000_000,
             "outcome": "completed", "candidate_verified": True, "probes": 3, "skipped_slots": 0},
        ]
        def validate():
            self.output.write_text("\n".join(map(json.dumps, records)))
            verify(self.output, "diagnostics", 10, 16, "fixture")

        validate()
        records[2]["started_utc_ns"] = 9_900_000_000
        with self.assertRaisesRegex(AssertionError, "diagnóstico fora da janela"):
            validate()
        records[2]["started_utc_ns"] = 11_000_000_000
        records[3]["started_utc_ns"] = 11_050_000_000
        with self.assertRaisesRegex(AssertionError, "sobreposto"):
            validate()

    def assert_child_stopped(self):
        pid = int(self.child.read_text().splitlines()[0])
        status = Path(f"/proc/{pid}/stat")
        until = time.monotonic() + 2
        while time.monotonic() < until:
            try:
                state = status.read_text().split(") ", 1)[1].split()[0]
            except FileNotFoundError:
                return
            if state == "Z":
                return
            time.sleep(0.03)
        self.fail("descendente do diagnóstico continuou executando")

    def test_probe_deadline_terminates_descendants(self):
        self.candidate.write_text('#!/bin/sh\nsleep 30 &\necho "$!" >>"$TEST_CHILD"\nwait\n')
        events = self.run_window(duration=1, timeout=5)
        probe, = [entry for entry in events if entry["event"] == "probe"]
        self.assertEqual((probe["command"], probe["outcome"], probe["exit_code"]), ("health", "timed_out", None))
        self.assertEqual(events[-1]["outcome"], "completed")
        self.assert_child_stopped()

    def test_interrupt_terminates_descendants(self):
        self.candidate.write_text('#!/bin/sh\nsleep 30 &\necho "$!" >>"$TEST_CHILD"\nwait\n')
        with subprocess.Popen(self.command(duration=10, timeout=10), env=self.environment) as process:
            end = time.monotonic() + 6
            while not self.child.exists() and time.monotonic() < end:
                time.sleep(0.03)
            self.assertTrue(self.child.exists())
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=5), 1)
        events = self.events()
        self.assertEqual(events[-2]["outcome"], "cancelled")
        self.assertEqual(events[-1]["outcome"], "cancelled")
        self.assert_child_stopped()


if __name__ == "__main__":
    unittest.main()
