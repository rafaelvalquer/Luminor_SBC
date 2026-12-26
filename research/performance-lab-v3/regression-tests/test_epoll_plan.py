"""Teste offline da ordem ABBA e parâmetros efetivos do plano 3.0."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "performance-lab-v2/tools"))
import run_epoll_matrix as runner


class EpollPlanTest(unittest.TestCase):
    def test_abba_com_tres_amostras_por_rodada(self):
        with tempfile.TemporaryDirectory() as temp:
            bench = Path(temp)
            output = bench / "results" / "confirm"
            orders = []

            def simulate(cmd, **kwargs):
                name = cmd[cmd.index("--run-id") + 1]
                path = Path(cmd[cmd.index("--out") + 1])
                self.assertEqual(cmd[cmd.index("--rtp-sample-count") + 1], "3")
                self.assertNotIn("LUMINOR_RTPENGINE_EXTRA_ARGS", kwargs["env"])
                candidate = name.endswith("-h")
                self.assertEqual(cmd[cmd.index("--rtpengine-threads") + 1], "4" if candidate else "32")
                self.assertEqual("--rtpengine-poller-per-thread" in cmd, candidate)
                orders.append(name.rsplit("-", 1)[1])
                path.mkdir()
                (path / "result.json").write_text(json.dumps({
                    "classification": "PASS", "rtpengine_topology": {"verified": True}}))
                return subprocess.CompletedProcess(cmd, 0)

            with (patch.object(runner, "BENCH", bench),
                  patch.object(sys, "argv", ["runner", str(output), "--finalist", "h"]),
                  patch.object(subprocess, "run", side_effect=simulate), patch("builtins.print")):
                runner.main()
            self.assertEqual(orders, ["control", "h", "h", "control"] * 3)


if __name__ == "__main__":
    unittest.main()
