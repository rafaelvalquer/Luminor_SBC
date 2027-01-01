from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from check_g729_c2000_readiness import EXPECTED_MEDIA_FRAMES, PROFILE, RECEIVERS, REQUIRED, check, digest


REVISION = "5e33f1c747915d581e1a2a6975cd806c1e50a034"


class C2000ReadinessTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        parent = Path(temporary.name)
        self.isolated, isolated = self.create_arm(parent, "cpu6")
        self.control, control = self.create_arm(parent, "shared")
        control["criteria"]["rtp_payload_flow_p95"] = "FAIL"
        control.update(status="FAIL", capacity_eligible=False)
        self.report = dict(scope="p4_rc1_api_affinity_prospective_pair", profile=PROFILE,
                           isolated=isolated, control=control)
        self.verdict = self.isolated / "prospective-pair-exact-verdict.json"
        self.write_verdict(self.report)

    def create_arm(self, parent, arm):
        run = parent / f"g729-c1720-w300-4x1-rc1-prospective-{arm}-20270101-082000"
        bridge = run / "bridge"
        bridge.mkdir(parents=True)
        raw = bridge / "result.json"
        raw.write_text(arm, encoding="utf-8")
        (bridge / "manifest.sha256").write_text(f"{digest(raw)}  result.json\n", encoding="utf-8")
        inputs = {
            "revision": REVISION,
            "p4_capacity_pair_profile": PROFILE,
            "p4_management_api_arm": arm,
            "p4_console_delay_s": "148",
            "sipp_receive_stats": "1",
        }
        (run / "native-inputs.txt").write_text(
            "\n".join(f"{key} {value}" for key, value in inputs.items()), encoding="utf-8",
        )
        replay = run / "prospective-pair-replay.json"
        replay.write_text(f"{arm} replay", encoding="utf-8")
        return run, {
            "arm": arm, "scope": "p4_rc1_prospective_capacity_arm", "requested_calls": 1720,
            "duration_s": 300, "requested_caps": 10, "result_sha256": digest(raw),
            "replay_sha256": digest(replay), "criteria": dict.fromkeys(REQUIRED, "PASS"),
            "status": "PASS", "capacity_eligible": True,
            "sipp_application_receive": {
                "status": "PASS", "udp_receive_buffer_errors": 0, "expected_packets_per_call": EXPECTED_MEDIA_FRAMES,
                "processes": {name: {"status": "PASS", "packet_count_mismatches": 0, "calls": 1,
                                    "expected_calls": 1, "packets": EXPECTED_MEDIA_FRAMES}
                              for name in RECEIVERS},
            },
        }

    def write_verdict(self, verdict):
        self.verdict.write_text(json.dumps(verdict), encoding="utf-8")

    def test_accepts_a_bound_and_fully_sampled_pair(self):
        self.assertTrue(check(self.isolated, REVISION))

    def test_accepts_bound_startup_replay_and_rejects_the_wrong_artifact(self):
        for arm in (self.isolated, self.control):
            legacy = arm / "prospective-pair-replay.json"
            startup = legacy.with_name("prospective-pair-startup-replay.json")
            legacy.rename(startup)
            legacy.write_text("different replay", encoding="utf-8")
        self.assertTrue(check(self.isolated, REVISION))
        (self.isolated / "prospective-pair-startup-replay.json").write_text("altered", encoding="utf-8")
        self.assertFalse(check(self.isolated, REVISION))

    def test_rejects_missing_incomplete_and_failed_gates(self):
        for arm, missing in (("isolated", False), ("control", False), ("control", True)):
            with self.subTest(arm=arm, missing=missing):
                report = deepcopy(self.report)
                criteria = report[arm]["criteria"]
                if missing:
                    del criteria["console_login_sampled"]
                else:
                    criteria["console_login_sampled"] = "FAIL"
                self.write_verdict(report)
                self.assertFalse(check(self.isolated, REVISION))

    def test_rejects_capture_without_application_receive_and_udp_drops(self):
        for role in ("control", "isolated"):
            with self.subTest(role=role):
                report = deepcopy(self.report)
                del report[role]["sipp_application_receive"]
                self.write_verdict(report)
                self.assertFalse(check(self.isolated, REVISION))
                report = deepcopy(self.report)
                report[role]["sipp_application_receive"]["udp_receive_buffer_errors"] = 1
                self.write_verdict(report)
                self.assertFalse(check(self.isolated, REVISION))
                report = deepcopy(self.report)
                report[role]["sipp_application_receive"]["processes"]["uas_0"]["packets"] -= 1
                self.write_verdict(report)
                self.assertFalse(check(self.isolated, REVISION))

    def test_rejects_changed_artifacts_and_old_revision(self):
        self.assertFalse(check(self.isolated, "1" * 40))
        (self.control / "prospective-pair-replay.json").write_text("altered", encoding="utf-8")
        self.assertFalse(check(self.isolated, REVISION))
