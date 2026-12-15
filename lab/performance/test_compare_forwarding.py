"""Regressões offline do comparador ABBA."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import compare_forwarding
from hold_series import INVALID, PASS, atomic_json, read_json


FAKE_EXECUTOR = """
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--sbc-host", required=True)
parser.add_argument("--forwarding", required=True)
parser.add_argument("--caps", required=True, type=int)
parser.add_argument("--hold-calls", required=True, type=int)
parser.add_argument("--window", required=True, type=int)
parser.add_argument("--evidencias", required=True, type=Path)
parser.add_argument("--sbc-runtime", required=True, type=Path)
options = parser.parse_args()
attempt = options.evidencias
number = int(attempt.name.split("-")[1])
runtime = json.loads(options.sbc_runtime.read_text())
assert options.sbc_host == "lightsail"
assert options.forwarding == ["userspace", "kernel", "kernel", "userspace"][number - 1]
assert (options.hold_calls, options.caps, options.window) == (10, 2, 60)
print(f"executor simulado {number}")
if number == runtime.get("fail"):
    raise SystemExit(1)
capture = attempt / "routed-fake"
capture.mkdir()
duration = options.window * 1_000_000_000
report = {
    "hosts": {"sbc": options.sbc_host, "generator": "hostinger"},
    "forwarding": options.forwarding,
    "scope": "concorrencia_exploratoria",
    "status": "preliminar",
    "quality_valid": True,
    "sessions_after": 0,
    "hold": {
        "calls": options.hold_calls,
        "caps_configured": options.caps,
        "window_s": options.window,
        "sip": {"min_established": options.hold_calls, "window_start_ns": 100, "window_end_ns": 100 + duration},
    },
    "sbc": {
        "kernel_status": 0,
        "kernel": {"valid": number != runtime.get("kernel_invalid")},
        "metrics": {"cgroup": {"cpu": {"equivalentes_de_nucleo": [0.3, 0.1, 0.2, 0.4][number - 1]}}},
    },
}
(capture / "hold-10-2-60.json").write_text(json.dumps(report), encoding="utf-8")
"""


class CompareForwardingTest(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.base = Path(workspace.name)
        self.runtime = self.base / "runtime.json"
        self.runtime.write_text("{}", encoding="utf-8")
        self.executor = self.base / "executor.py"
        self.executor.write_text(FAKE_EXECUTOR, encoding="utf-8")
        self.checkpoint = self.base / "comparacao.json"

    def run_series(self):
        return compare_forwarding.run(self.base, self.runtime, executor=self.executor)

    def test_compares_all_four_rounds_and_revalidates_on_resume(self):
        self.assertEqual(self.run_series(), 0)
        state = read_json(self.checkpoint)
        entries = state["tentativas"]
        self.assertEqual(state["status"], PASS)
        self.assertEqual([entry["modo"] for entry in entries], list(compare_forwarding.ORDER))
        self.assertTrue(all(entry["status"] == PASS for entry in entries))
        self.assertTrue(all((self.base / entry["diretorio"] / "executor.log").is_file() for entry in entries))
        cpu = state["cpu_cgroup_sbc"]
        self.assertAlmostEqual(cpu["media"]["userspace"], 0.35)
        self.assertAlmostEqual(cpu["media"]["kernel"], 0.15)
        self.assertAlmostEqual(cpu["kernel_menos_userspace"], -0.20)
        self.assertAlmostEqual(cpu["delta_percentual_relativo_ao_userspace"], -100 * 0.2 / 0.35)
        self.assertEqual(self.run_series(), 0)
        self.assertEqual(read_json(self.checkpoint), state)

    def test_stops_on_first_failed_executor_and_preserves_attempt(self):
        self.runtime.write_text('{"fail": 2}', encoding="utf-8")
        self.assertEqual(self.run_series(), 1)
        state = read_json(self.checkpoint)
        self.assertEqual([entry["status"] for entry in state["tentativas"]], [PASS, INVALID])
        self.assertNotIn("cpu_cgroup_sbc", state)
        self.assertEqual(self.run_series(), 1)
        self.assertEqual(read_json(self.checkpoint), state)
        self.assertEqual(len(list(self.base.glob("rodada-*"))), 2)

    def test_requires_kernel_evidence_even_if_executor_exits_successfully(self):
        self.runtime.write_text('{"kernel_invalid": 2}', encoding="utf-8")
        self.assertEqual(self.run_series(), 1)
        state = read_json(self.checkpoint)
        self.assertNotIn("cpu_cgroup_sbc", state)
        self.assertIn("kernel sem evidência", state["tentativas"][-1]["motivo"])

    def test_detects_altered_approved_report_and_removes_summary(self):
        self.assertEqual(self.run_series(), 0)
        first = read_json(self.checkpoint)["tentativas"][0]
        report = self.base / first["diretorio"] / first["relatorio"]["arquivo"]
        report.write_text(report.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        self.assertEqual(self.run_series(), 1)
        state = read_json(self.checkpoint)
        self.assertEqual(state["tentativas"][0]["status"], INVALID)
        self.assertNotIn("cpu_cgroup_sbc", state)

    def test_refuses_changed_runtime_without_new_attempts(self):
        self.assertEqual(self.run_series(), 0)
        self.runtime.write_text('{"fail": 2}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "runtime"):
            self.run_series()
        self.assertEqual(len(list(self.base.glob("rodada-*"))), 4)

    def test_refuses_changed_round_index(self):
        self.assertEqual(self.run_series(), 0)
        state = read_json(self.checkpoint)
        state["tentativas"][0]["indice"] = 3
        atomic_json(self.checkpoint, state)
        with self.assertRaisesRegex(ValueError, "ordem ABBA"):
            self.run_series()
        self.assertEqual(len(list(self.base.glob("rodada-*"))), 4)

    def test_resumes_after_last_completed_round(self):
        self.assertEqual(self.run_series(), 0)
        state = read_json(self.checkpoint)
        original = state["tentativas"]
        del state["cpu_cgroup_sbc"]
        state["tentativas"] = original[:2]
        state["status"] = compare_forwarding.RUNNING
        atomic_json(self.checkpoint, state)
        self.assertEqual(self.run_series(), 0)
        entries = read_json(self.checkpoint)["tentativas"]
        self.assertEqual(entries[:2], original[:2])
        self.assertNotEqual(entries[2:], original[2:])
        self.assertEqual(len(list(self.base.glob("rodada-*"))), 6)


if __name__ == "__main__":
    unittest.main()
