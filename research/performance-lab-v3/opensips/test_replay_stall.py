import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).with_name("replay_stall.py")


class ReplayStallTests(unittest.TestCase):
    def run_fixture(self, *, progress_at=(), edit=None, offered=lambda i: 2 * i):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sampler, uac = root / "sampler.jsonl", root / "entrada-interna.csv"
            rows = []
            with uac.open("w", encoding="utf-8", newline="") as calls:
                writer = csv.writer(calls, delimiter=";")
                writer.writerow(("CurrentTime", "OutgoingCall(C)", "SuccessfulCall(C)"))
                for i in range(12):
                    wall = 1_000 + i
                    progress = sum(tick <= i for tick in progress_at)
                    writer.writerow((f"ignorado\t{wall}", offered(i), progress))
                    rows.append({
                        "ts_mono": 50 + i,
                        "ts_wall": wall,
                        "ng": {"current": {"sessionsown": 2}, "total": {"managedsessions": progress}},
                        "processes": [
                            {"pid": 11, "start_ticks": 51, "comm": "sipp", "cmdline": "campo-sigiloso"},
                            {"pid": 21, "start_ticks": 42, "comm": "rtpengine"},
                            {"pid": 22, "start_ticks": 43, "comm": "rtpengine", "cmdline": "outro-processo"},
                        ],
                    })
            if edit:
                edit(rows)
            sampler.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            proc = subprocess.run([
                sys.executable, str(TOOL), "--sampler", str(sampler),
                "--uac", f"11:51={uac}", "--rtpengine", "21:42",
                "--duration", "4", "--min-attempts", "8", "--max-gap", "1.5",
            ], capture_output=True, encoding="utf-8", check=False)
            self.assertEqual(proc.stderr, "")
            for private in ("campo-sigiloso", "entrada-interna", "outro-processo", str(root)):
                self.assertNotIn(private, proc.stdout)
            return proc.returncode, json.loads(proc.stdout)

    def test_alert_and_recovery(self):
        code, result = self.run_fixture(progress_at=(7, 8, 9, 10, 11))
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "STALL_SUSPECT")
        self.assertEqual(result["eventos"], [{
            "inicio_s": 0.0, "alerta_s": 4.0, "sessoes_ng": 2, "fim": "progresso",
            "ultimo_s": 6.0, "tentativas": 12,
        }])

    def test_progress_keeps_workload_eligible(self):
        code, result = self.run_fixture(progress_at=(2, 4, 6, 8, 10))
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "NO_STALL_OBSERVED")
        self.assertEqual(result["eventos"], [])

    def test_quiescence_and_short_distinct_bursts_are_insufficient(self):
        for offered in (lambda i: 0, lambda i: 10 * (i >= 1) + 10 * (i >= 9)):
            code, result = self.run_fixture(offered=offered)
            self.assertEqual(code, 2)
            self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")

    def test_same_pid_reused_breaks_identity(self):
        def edit(rows):
            for row in rows[4:]:
                row["processes"][1]["start_ticks"] += 1

        code, result = self.run_fixture(edit=edit)
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["amostras_com_identidade_e_contadores"], 4)

    def test_missing_ng_samples_break_continuity(self):
        def edit(rows):
            for i in (3, 7, 10):
                rows[i].pop("ng")

        code, result = self.run_fixture(edit=edit)
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")

    def test_wall_step_is_filtered(self):
        def edit(rows):
            for row in rows[3:]:
                row["ts_wall"] += 1.0

        code, result = self.run_fixture(edit=edit)
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["amostras_com_identidade_e_contadores"], 3)

    def test_monotonic_regression_is_input_error(self):
        def edit(rows):
            rows[4]["ts_mono"] -= 2

        code, result = self.run_fixture(edit=edit)
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "INPUT_ERROR")


if __name__ == "__main__":
    unittest.main()
