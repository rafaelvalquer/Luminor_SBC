"""Admission of the opt-in Bridge c1000 diagnostic without starting the SBC."""

import contextlib
import io
import os
import sys
import unittest
from unittest.mock import patch

import experiment


ENVIRONMENT = {
    "LUMINOR_DOCKER_UDP_STAGE_PROFILE": "bridge-c1000",
    "LUMINOR_DOCKER_CLOCK_CONTROL": "1",
    "LUMINOR_DOCKER_WIRE": "1",
}
ARGUMENTS = [
    "--mode", "bridge", "--machine", "ryzen-wsl2-native", "--calls", "1000", "--window", "120",
    "--caps", "10", "--out", "/fixture/out", "--runtime", "/fixture/runtime", "--compile-trunks", "/fixture/trunks.py",
    "--sbc-cpus", "16,18,20,22", "--gen-cpus", "24,26,28,30", "--tcpdump-cpu", "14",
    "--p4-instances", "4", "--shards", "8", "--p4-full-services", "--p4-rtp-quiet", "--p4-sample-guard",
    "--bridge-udp-stage-so", "/clock-bin/bridge-udp-stage.so", "--bridge-udp-stage-records", "131072",
    "--bridge-engine-sched", "/fixture/tracefs", "/fixture/helper", "trace-instance",
    "--bridge-sched-rtp-sample", "1", "--bridge-sched-cpu-occupancy", "--bridge-sched-buffer-kib", "8192",
    "--rtp-capture", "sample", "--rtp-sample-seconds", "1.2", "--rtp-sample-packets", "1200000",
    "--rtp-sample-count", "3", "--capture", "sip", "--keep-full-pcap", "--strict-measurement", "--exploration",
]


def replace_option(arguments, option, value):
    modified = arguments.copy()
    modified[modified.index(option) + 1] = value
    return modified


class BridgeDiagnosticAdmissionTest(unittest.TestCase):
    def assert_admission(self, arguments, environment, allowed):
        output = io.StringIO()
        with (
            patch.dict(os.environ, environment, clear=True),
            patch.object(sys, "argv", ["experiment.py", *arguments]),
            patch.object(experiment, "run_cmd", side_effect=RuntimeError("verificação de loopback")) as run,
            contextlib.redirect_stderr(output),
        ):
            if allowed:
                with self.assertRaisesRegex(RuntimeError, "verificação de loopback"):
                    experiment.main()
                run.assert_called_once_with(["ip", "-j", "link", "show"], capture_output=True)
            else:
                with self.assertRaises(SystemExit) as error:
                    experiment.main()
                self.assertEqual(error.exception.code, 2)
                self.assertIn("error:", output.getvalue())
                run.assert_not_called()

    def test_admits_only_opt_in_c1000_above_the_legacy_tracefs_ceiling(self):
        self.assert_admission(ARGUMENTS, ENVIRONMENT, allowed=True)
        self.assert_admission(ARGUMENTS, {}, allowed=False)
        self.assert_admission(ARGUMENTS, {**ENVIRONMENT, "LUMINOR_DOCKER_UDP_STAGE_PROFILE": "unknown"}, allowed=False)

    def test_preserves_opt_in_free_c32_probe(self):
        small = replace_option(ARGUMENTS, "--calls", "32")
        small = replace_option(small, "--window", "30")
        small = replace_option(small, "--machine", "ryzen-docker-wsl2")
        self.assert_admission(small, {}, allowed=True)
        self.assert_admission(small, ENVIRONMENT, allowed=False)

    def test_rejects_c1000_profile_drift_before_starting_processes(self):
        replacements = (
            ("--mode", "passthrough_g711"), ("--machine", "ryzen-docker-wsl2"), ("--window", "119"),
            ("--calls", "1008"), ("--caps", "11"), ("--shards", "4"), ("--p4-instances", "2"),
            ("--sbc-cpus", "16,18,20,21"), ("--gen-cpus", "24,26,28,29"), ("--tcpdump-cpu", "15"),
            ("--bridge-udp-stage-records", "8192"), ("--rtp-sample-packets", "800000"),
            ("--bridge-sched-rtp-sample", "2"), ("--rtp-sample-seconds", "1"), ("--rtp-sample-count", "1"),
        )
        for option, value in replacements:
            with self.subTest(option=option, value=value):
                self.assert_admission(replace_option(ARGUMENTS, option, value), ENVIRONMENT, allowed=False)
        for flag in ("--p4-sample-guard", "--bridge-sched-cpu-occupancy", "--p4-rtp-quiet"):
            with self.subTest(flag=flag):
                self.assert_admission([arg for arg in ARGUMENTS if arg != flag], ENVIRONMENT, allowed=False)
        self.assert_admission(
            ARGUMENTS, {**ENVIRONMENT, "LUMINOR_DOCKER_WIRE": "0"}, allowed=False,
        )


if __name__ == "__main__":
    unittest.main()
