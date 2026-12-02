"""Check the optional CLI validation channel and the legacy exit contract."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


COMPILER = Path(__file__).resolve().parents[1] / "engines/opensips/compile-trunks.py"
EXAMPLE = COMPILER.parent / "templates/p1-trunks.example.json"


class CompilerDiagnosticsTest(unittest.TestCase):
    def test_structured_validation_is_opt_in_and_does_not_create_an_artifact(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        profile["routes"] = []
        with TemporaryDirectory() as directory:
            source = Path(directory) / "profile.json"
            artifact = Path(directory) / "opensips.cfg"
            source.write_text(json.dumps(profile), encoding="utf-8")
            args = [sys.executable, "-I", COMPILER, source, "--out", artifact]
            silent = subprocess.run(args, env=dict(os.environ, LUMINOR_COMPILER_DIAGNOSTICS="0"), capture_output=True)
            structured = subprocess.run(args, env=dict(os.environ, LUMINOR_COMPILER_DIAGNOSTICS="1"), capture_output=True)
            self.assertFalse(artifact.exists())
        self.assertEqual(silent.returncode, 1)
        self.assertEqual(structured.returncode, 1)
        self.assertEqual(silent.stderr.strip(), b"FAIL: routes must be a non-empty list")
        self.assertEqual(structured.stderr, silent.stderr)
        self.assertEqual(silent.stdout, b"")
        self.assertEqual(json.loads(structured.stdout), {
            "error": "profile rejected by compiler",
            "diagnostics": [{"field": "routes", "code": "invalid_routes", "message": "routes must be a non-empty list"}],
        })

    def test_runtime_path_stays_out_of_structured_output(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "missing.json"
            artifact = Path(directory) / "opensips.cfg"
            result = subprocess.run(
                [sys.executable, "-I", COMPILER, source, "--out", artifact],
                env=dict(os.environ, LUMINOR_COMPILER_DIAGNOSTICS="1"),
                capture_output=True,
            )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"missing.json", result.stderr)


if __name__ == "__main__":
    unittest.main()
