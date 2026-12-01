"""Verify a published routing artifact and the local compiler contract."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


OPEN_SIPS = Path(__file__).resolve().parents[1] / "engines/opensips"
COMPILER = OPEN_SIPS / "compile-trunks.py"
EXAMPLE = OPEN_SIPS / "templates/p1-trunks.example.json"
PUBLISHED_SHA256 = "6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870"


class RoutingCompilerTest(unittest.TestCase):
    def test_legacy_artifact_and_simulation_are_bound(self):
        with TemporaryDirectory() as folder:
            artifact = Path(folder) / "opensips.cfg"
            subprocess.run([sys.executable, COMPILER, EXAMPLE, "--out", artifact], check=True)
            self.assertEqual(sha256(artifact.read_bytes()).hexdigest(), PUBLISHED_SHA256)
            reply = subprocess.check_output([sys.executable, COMPILER, EXAMPLE, "--simulate", "pbx", "7000"])
        decision = json.loads(reply)
        self.assertEqual(decision["artifact_sha256"], PUBLISHED_SHA256)
        self.assertEqual(decision["profile_sha256"], sha256(EXAMPLE.read_bytes()).hexdigest())
        self.assertEqual(decision["selected"]["outbound"], "operator_a")
        self.assertEqual(decision["selected"]["uri"], "sip:7000@192.168.56.30:5060")

    def test_normalization_rejects_invalid_operators_configuration(self):
        with TemporaryDirectory() as folder:
            profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
            profile["ingress_number_normalization"] = {"operator_a": {"e164": {"country": "BR"}}}
            path = Path(folder) / "profile.json"
            path.write_text(json.dumps(profile), encoding="utf-8")
            artifact = Path(folder) / "opensips.cfg"
            result = subprocess.run([sys.executable, COMPILER, path, "--out", artifact], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"requires a configured inbound trunk", result.stderr)
            self.assertFalse(artifact.exists())
