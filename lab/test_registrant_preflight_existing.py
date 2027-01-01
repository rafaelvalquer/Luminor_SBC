"""Contracts for a REGISTER transition plan on an already installed SBC."""

import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = runpy.run_path(ROOT / "installer/registrant-preflight-existing.py")
BASELINE = (
    b"socket=udp:192.168.56.20:5060\n"
    + SOURCE["MODULE_ANCHOR"]
    + SOURCE["PARAMETER_ANCHOR"]
    + b'route { send_reply(403, "Forbidden"); }\n'
)


class RegistrantTransitionTest(unittest.TestCase):
    def test_only_registration_directives_are_inserted(self):
        candidate = SOURCE["stage_candidate"](BASELINE)
        self.assertEqual(candidate.splitlines()[0] + b"\n", SOURCE["MARKER"])
        for key in ("MARKER", "MODULES", "PARAMETERS"):
            self.assertEqual(candidate.count(SOURCE[key]), 1)
            candidate = candidate.replace(SOURCE[key], b"", 1)
        self.assertEqual(candidate, BASELINE)

    def test_candidate_matches_compiler_output_for_the_same_profile(self):
        compiler = ROOT / "engines/opensips/compile-trunks.py"
        profile = ROOT / "engines/opensips/templates/p1-trunks.example.json"
        with TemporaryDirectory() as folder:
            baseline = Path(folder) / "baseline.cfg"
            registered = Path(folder) / "register.cfg"
            subprocess.run([sys.executable, "-B", compiler, profile, "--out", baseline], check=True, capture_output=True)
            subprocess.run(
                [sys.executable, "-B", compiler, profile, "--register-unix", "--out", registered],
                check=True, capture_output=True,
            )
            self.assertEqual(SOURCE["stage_candidate"](baseline.read_bytes()), registered.read_bytes())

    def test_source_requires_an_unambiguous_regular_udp_artifact(self):
        cases = (
            BASELINE.replace(b"socket=udp", b"socket=tcp"),
            BASELINE.replace(b"192.168.56.20:5060", b"127.0.0.1:15060"),
            BASELINE + SOURCE["MODULE_ANCHOR"],
            BASELINE + b'loadmodule "uac_auth.so"\n',
            b"  # luminor-requires: registrant-alternate\n" + BASELINE,
        )
        for artifact in cases:
            with self.subTest(artifact=artifact), self.assertRaises(SOURCE["TransitionError"]):
                SOURCE["stage_candidate"](artifact)

    def test_preflight_rejects_drift_in_the_installed_compiler(self):
        compile_profile = SOURCE["verify_agent_compiler"]
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, BASELINE, b"")) as run:
            compile_profile(b"{}", BASELINE)
            self.assertEqual(run.call_args.kwargs["input"], b"{}")
        for status, result in ((0, BASELINE + b"\n"), (1, BASELINE)):
            with self.subTest(status=status), patch(
                "subprocess.run", return_value=subprocess.CompletedProcess([], status, result, b"")
            ), self.assertRaises(SOURCE["TransitionError"]):
                compile_profile(b"{}", BASELINE)

    def test_signal_environment_carries_only_operational_values(self):
        settings = b"LUMINOR_SIP_PBX_SECRET=test-secret\0LUMINOR_RTCP_W2_DEFERRED=1\0"
        settings += b"LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=/var/lib/luminor/window\0"
        self.assertEqual(SOURCE["runtime_environment_flags"](settings), [
            "--setenv=LUMINOR_RTCP_W2_DEFERRED=1",
            "--setenv=LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=/var/lib/luminor/window",
        ])
        with self.assertRaises(SOURCE["TransitionError"]):
            SOURCE["runtime_environment_flags"](b"LUMINOR_PATCHED_MODULE_DIR=/a b\0")

    def test_source_requires_matching_revisions_and_profile_bytes(self):
        profile = b'{ "trunks": [{"direction": "outbound", "transport": "udp"}] }\n'
        digest = SOURCE["digest"]
        state = [1, 2, digest(profile), digest(BASELINE), profile.hex()]
        self.assertEqual(SOURCE["verify_source"](json.dumps(state), BASELINE)[-1], profile)
        with self.assertRaises(SOURCE["TransitionError"]):
            SOURCE["verify_source"](json.dumps(state), BASELINE + b"\n")
        state[-1] = (profile + b"\n").hex()
        with self.assertRaises(SOURCE["TransitionError"]):
            SOURCE["verify_source"](json.dumps(state), BASELINE)
        with self.assertRaises(SOURCE["TransitionError"]):
            SOURCE["verify_source"]("", BASELINE)


if __name__ == "__main__":
    unittest.main()
