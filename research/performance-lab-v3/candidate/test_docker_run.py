"""Contract of the passive clock capture, with recorder and generator stubs."""

from contextlib import nullcontext
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import os
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

SPEC = spec_from_file_location("docker_run", Path(__file__).with_name("docker-run.py"))
docker_run = module_from_spec(SPEC)
SPEC.loader.exec_module(docker_run)

ARGS = [
    "--mode", "passthrough_g729", "--machine", "ryzen-wsl2-native", "--calls", "2000",
    "--window", "300", "--caps", "10", "--p4-instances", "4", "--shards", "4",
    "--p4-cdr-nice", "5", "--p4-full-services", "--p4-rc1-ports",
    "--p4-rc1-mi-module", "/scratch/mi_datagram.so", "--p4-rtp-quiet", "--p4-sample-guard",
    "--capture", "sip", "--keep-full-pcap", "--rtp-capture", "sample",
    "--rtp-sample-packets", "2000000", "--rtp-sample-count", "3", "--rtp-sample-seconds", "1.2",
    "--strict-measurement", "--exploration",
]
ENV = {
    "LUMINOR_DOCKER_WIRE": "1", "LUMINOR_DOCKER_CLOCK_CONTROL": "1",
    "LUMINOR_DOCKER_WIRE_FORMAT": "gzip", "LUMINOR_DOCKER_WIRE_BUFFER_KIB": "131072",
    "LUMINOR_DOCKER_CLOCK_EARLY_INGRESS": "passive-c2000",
}


SCHED_ARGS = [
    *ARGS, "--sbc-cpus", "16,18,20,22", "--gen-cpus", "24,26,28,30", "--tcpdump-cpu", "14", "--settle", "5",
    "--bridge-engine-sched", "/clock-bin/tracefs", "/clock-bin/trace-tid", "luminor_bridge_0123456789ab",
    "--bridge-sched-rtp-sample", "1", "--bridge-sched-buffer-kib", "8192", "--bridge-sched-cpu-occupancy",
]
SCHED_ENV = dict(ENV, LUMINOR_DOCKER_SCHED_PROFILE="g729-c2000")


def replace_option(argv, name, value):
    updated = argv.copy()
    updated[updated.index(name) + 1] = value
    return updated


class ClockLaunchTest(unittest.TestCase):
    def run_wrapper(self, args, env):
        scenarios = ModuleType("scenarios")
        scenarios.P4_CODEC_BY_MODE = {"passthrough_g729": "G729"}
        with (
            patch.dict(sys.modules, {"scenarios": scenarios}),
            patch.dict(os.environ, env, clear=True),
            patch.object(sys, "argv", ["docker-run.py", "experiment.py", *args]),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(docker_run, "record_control", return_value=nullcontext()) as clock,
            patch.object(docker_run, "record_wire", return_value=nullcontext({"complete": True})) as wire,
            patch.object(docker_run, "record_ng_diagnostic") as active_ng,
            patch.object(docker_run.runpy, "run_path", side_effect=SystemExit(0)) as experiment,
            patch.object(Path, "is_dir", return_value=False),
        ):
            with self.assertRaises(SystemExit) as exc:
                docker_run.main()
        active_ng.assert_not_called()
        return exc.exception.code, clock, wire, experiment

    def test_passive_profile_selects_early_capture_and_labels_result(self):
        code, clock, wire, experiment = self.run_wrapper(ARGS, ENV)
        self.assertEqual(code, 0)
        clock.assert_called_once_with(4, docker_run.MARKER_PORT, immediate=False, early_ingress=True)
        wire.assert_called_once_with(2000, 300, True, True, 131072)
        experiment.assert_called_once_with(
            "experiment.py", init_globals={"CLOCK_CONTROL_PROFILE": "passive-c2000"}, run_name="__main__",
        )

    def test_c2000_sched_keeps_passive_capture_and_labels_experiment(self):
        code, clock, wire, experiment = self.run_wrapper(SCHED_ARGS, SCHED_ENV)
        self.assertEqual(code, 0)
        clock.assert_called_once_with(4, docker_run.MARKER_PORT, immediate=False, early_ingress=True)
        wire.assert_called_once_with(2000, 300, True, True, 131072)
        experiment.assert_called_once_with(
            "experiment.py",
            init_globals={"CLOCK_CONTROL_PROFILE": "passive-c2000", "SCHED_DIAGNOSTIC_PROFILE": "g729-c2000"},
            run_name="__main__",
        )

    def test_sched_profile_rejects_drift_before_recorders(self):
        cases = [
            (SCHED_ARGS, ENV),
            (ARGS, SCHED_ENV),
            (SCHED_ARGS, dict(SCHED_ENV, LUMINOR_DOCKER_CLOCK_EARLY_INGRESS="0")),
            (SCHED_ARGS, dict(SCHED_ENV, LUMINOR_DOCKER_SCHED_PROFILE="other")),
            (SCHED_ARGS, dict(SCHED_ENV, LUMINOR_DOCKER_NG_DIAGNOSTIC="1")),
            (replace_option(SCHED_ARGS, "--sbc-cpus", "18,16,20,22"), SCHED_ENV),
            (replace_option(SCHED_ARGS, "--bridge-sched-buffer-kib", "4096"), SCHED_ENV),
            (replace_option(SCHED_ARGS, "--bridge-sched-rtp-sample", "2"), SCHED_ENV),
            (replace_option(SCHED_ARGS, "--bridge-engine-sched", "/sys/kernel/tracing"), SCHED_ENV),
            ([*SCHED_ARGS, "--bridge-sched-slice", "1", "6"], SCHED_ENV),
            ([*SCHED_ARGS, "--p4-rotate-relay-cpus"], SCHED_ENV),
            ([*SCHED_ARGS, "--sample-sipp-tasks"], SCHED_ENV),
            ([*SCHED_ARGS, "--sip-process-order", "/clock-bin/sip.so"], SCHED_ENV),
            ([*SCHED_ARGS, "--bridge-udp-stage-so", "/clock-bin/udp.so"], SCHED_ENV),
        ]
        for args, env in cases:
            with self.subTest(args=args, env=env):
                code, clock, wire, experiment = self.run_wrapper(args, env)
                self.assertRegex(code, "tracefs|tap passivo")
                clock.assert_not_called()
                wire.assert_not_called()
                experiment.assert_not_called()

    def test_existing_taps_keep_their_original_selection_and_no_new_marker(self):
        canary = replace_option(replace_option(ARGS, "--calls", "32"), "--window", "30")
        canary += ["--sip-process-order", "/clock-bin/sip-process-order.so"]
        for value, args, early in (("0", ARGS, False), ("1", canary, True)):
            with self.subTest(tap=value):
                env = dict(ENV, LUMINOR_DOCKER_CLOCK_EARLY_INGRESS=value)
                code, clock, _, experiment = self.run_wrapper(args, env)
                self.assertEqual(code, 0)
                clock.assert_called_once_with(4, docker_run.MARKER_PORT, immediate=False, early_ingress=early)
                experiment.assert_called_once_with("experiment.py", init_globals=None, run_name="__main__")

    def test_passive_profile_mismatch_stops_before_recorders(self):
        bad_values = {
            "--mode": "bridge", "--machine": "ryzen-docker-wsl2", "--calls": "32", "--window": "600",
            "--caps": "12", "--p4-instances": "2", "--shards": "8", "--p4-cdr-nice": "0",
            "--p4-rc1-mi-module": "/other/mi_datagram.so", "--rtp-sample-packets": "800000",
        }
        cases = [(replace_option(ARGS, name, value), ENV) for name, value in bad_values.items()]
        cases.extend([
            ([arg for arg in ARGS if arg != "--p4-rc1-ports"], ENV),
            ([*ARGS, "--sip-process-order=/clock-bin/sip-process-order.so"], ENV),
            ([*ARGS, "--bridge-udp-stage-so", "/clock-bin/bridge-udp-stage.so"], ENV),
            ([*ARGS, "--bridge-engine-sched", "tracefs", "helper", "test"], ENV),
            ([*ARGS, "--p4-cdr-nice=0"], ENV),
            ([*ARGS, "--p4-cdr", "0"], ENV),
            (ARGS, dict(ENV, LUMINOR_DOCKER_NG_DIAGNOSTIC="1")),
            (ARGS, dict(ENV, LUMINOR_DOCKER_CLOCK_CONTROL="0")),
            (ARGS, dict(ENV, LUMINOR_DOCKER_WIRE="0")),
            (ARGS, dict(ENV, LUMINOR_DOCKER_WIRE_FORMAT="raw")),
            (ARGS, dict(ENV, LUMINOR_DOCKER_WIRE_BUFFER_KIB="8192")),
        ])
        for args, env in cases:
            with self.subTest(args=args, env=env):
                code, clock, wire, experiment = self.run_wrapper(args, env)
                self.assertIn("tap passivo", code)
                clock.assert_not_called()
                wire.assert_not_called()
                experiment.assert_not_called()
