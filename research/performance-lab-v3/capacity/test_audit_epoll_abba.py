import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audit_epoll_abba import CALLS, ORDER, audit
from bridge_bracket import PLAN


class EpollAbbaAuditTest(unittest.TestCase):
    def exercise(self, control, candidate, *, changed_module=False, missing_capture=False):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            blocks = [list(ORDER[:2]), list(ORDER[2:])] * 3
            plan = {**PLAN, "calls": CALLS, "finalist": "f", "blocks": blocks}
            (root / "plan.json").write_text(json.dumps(plan))
            for pair, order in enumerate(blocks, 1):
                for index, arm in enumerate(order):
                    name = f"block{pair}-{arm}"
                    run = root / name
                    run.mkdir()
                    tick = (pair - 1) * 4 + index * 2
                    module = "different" if changed_module and name == "block3-f" else "module"
                    (run / "result.json").write_text(json.dumps({
                        "run_id": name, "started_utc": f"{tick:02d}", "ended_utc": f"{tick+1:02d}",
                        "hashes_inputs": {"rtpengine": "engine"}, "config_sha256": "config",
                        "opensips_rtpengine_module": {"sha256": module},
                        "environment": {"hostname": "lab", "kernel": "kernel", "cpu_model": "cpu"},
                        "parameters": {"sipp_no_stdin": True},
                    }))

            def inspect_fixture(run, calls, *, scenario):
                self.assertEqual(calls, CALLS)
                if missing_capture and run.name == "block3-f":
                    return {"status": "REVISAR", "reasons": ["amostra RTP ausente"]}
                value = control if scenario == "control" else candidate
                return {"status": "PASS_EXPLORATORIO", "cpu_single_core_pct": value, "reasons": []}

            with patch("audit_epoll_abba.inspect", side_effect=inspect_fixture):
                return audit(root)

    def test_gain_uses_three_complete_abba_blocks(self):
        result = self.exercise(200, 184)
        self.assertEqual(result["status"], "PASS_GAIN_GATE")
        self.assertEqual(result["eligible_pairs"], 6)
        self.assertEqual(len(result["block_delta_pct"]), 3)
        self.assertAlmostEqual(result["mean_delta_pct"], -8)
        self.assertLess(result["ci95_pct"][1], 0)

    def test_a_small_consistent_reduction_still_fails_gain_gate(self):
        self.assertEqual(self.exercise(200, 194)["status"], "NO_CONFIRMED_GAIN")

    def test_divergent_module_or_missing_capture_excludes_pair(self):
        for field in ("changed_module", "missing_capture"):
            with self.subTest(field=field):
                result = self.exercise(200, 184, **{field: True})
                self.assertEqual(result["status"], "INCONCLUSIVE")
                self.assertEqual(result["eligible_pairs"], 5)
                self.assertNotIn("ci95_pct", result)


if __name__ == "__main__":
    unittest.main()
