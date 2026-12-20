import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from rc2_routed_series import run_local


class LocalRc2SeriesTest(unittest.TestCase):
    def run_fixture(self, directory, ordered):
        output = {"hold": {"capture_complete": True, "uac_status": 0, "uas_status": 0,
                           "sip": {"completed": 2}, "rtp": {"valid": True}, "metrics": {"sample": True}}}
        closing = ['RC2 PROOF {"variant":"reference"}', "NG DRAINED", "TEARDOWN OK"]
        if not ordered:
            closing[0], closing[1] = closing[1], closing[0]

        def process(_, *, stdin, stdout, stderr):
            child = MagicMock()
            child.__enter__.return_value = child
            child.stdin = io.BytesIO()
            child.poll.return_value = 0

            def wait(timeout):
                self.assertEqual(child.stdin.getvalue(), b"bundle\n")
                stdout.write(("\n".join([json.dumps(output), *closing]) + "\n").encode("ascii"))
                return 0

            child.wait.side_effect = wait
            return child

        with (
            patch("rc2_routed_series.command", return_value=(["ssh"], "bundle")),
            patch("rc2_routed_series.hold_plan", return_value=SimpleNamespace(runtime_s=360,
                                                                             scope="concorrencia_exploratoria")),
            patch("rc2_routed_series.subprocess.Popen", side_effect=process),
        ):
            run_local("0123456789ab", directory, 2, 2, 60, b"index",
                      SimpleNamespace(variant="reference", codec="PCMA"))

    def test_local_record_requires_proof_before_teardown(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            self.run_fixture(path, ordered=True)
            result = json.loads((path / "hold-2-2-60.json").read_bytes())
            self.assertTrue(result["quality_valid"])
            self.assertEqual(result["topologia"], "local-bridge")
            self.assertEqual(result["sessions_after"], 0)
        with TemporaryDirectory() as directory:
            path = Path(directory)
            with self.assertRaisesRegex(RuntimeError, "prova completa"):
                self.run_fixture(path, ordered=False)
            self.assertTrue((path / "hold-2-2-60.provisorio.json").is_file())
            self.assertFalse((path / "hold-2-2-60.json").exists())
