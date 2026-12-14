"""Contrato do opt-in CDR no mesmo compilador usado pelas revisões."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ENGINE = Path(__file__).resolve().parents[1] / "engines/opensips"
PROFILE = ENGINE / "templates/p1-trunks.example.json"
OPTIONS = ["--cdr-node", "local-opensips", "--cdr-generation", "a" * 32,
           "--cdr-socket", "/run/luminor/cdr.sock"]


class CDRCompilerTests(unittest.TestCase):
    def compile(self, options):
        with TemporaryDirectory() as directory:
            artifact = Path(directory) / "opensips.cfg"
            command = [sys.executable, "-B", ENGINE / "compile-trunks.py", PROFILE, "--out", artifact, *options]
            result = subprocess.run(command, capture_output=True, text=True)
            return result, artifact.read_text(encoding="utf-8") if artifact.exists() else None

    def test_opt_in(self):
        default, baseline = self.compile([])
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertNotIn("E_LUMINOR_P7_CDR", baseline)
        self.assertNotIn("event_datagram.so", baseline)
        enabled, candidate = self.compile(OPTIONS)
        self.assertEqual(enabled.returncode, 0, enabled.stderr)
        self.assertIn('subscribe_event("E_LUMINOR_P7_CDR", "unix:/run/luminor/cdr.sock")', candidate)
        self.assertEqual(candidate.count('loadmodule "cfgutils.so"'), 1)
        self.assertEqual(candidate.count("local_route {"), 1)
        self.assertIn('t_on_reply("luminor_cdr_reply")', candidate)

    def test_partial_and_invalid_settings_leave_no_artifact(self):
        for options in (OPTIONS[:2], [*OPTIONS[:-1], "../cdr.sock"], [*OPTIONS[:-1], "/run/../cdr.sock"],
                        [*OPTIONS[:-1], "/run/" + "s" * 103], [*OPTIONS[:-1], '/run/"socket'],
                        [*OPTIONS[:3], "0" * 31, *OPTIONS[4:]], [OPTIONS[0], "node\nname", *OPTIONS[2:]]):
            with self.subTest(options=options):
                result, artifact = self.compile(options)
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(artifact)


if __name__ == "__main__":
    unittest.main()
