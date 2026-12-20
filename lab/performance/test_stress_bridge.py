from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from hold_plan import RYZEN_PCMA_PROFILE, ResourceLimit, SafetyBudget, hold_plan
from stress_bridge import CAPTURE, GEN, INVALID, NETWORK, PASS, RESOURCE, SBC, capture_proof_valid, classify, classify_local, next_load, qualify


def leg():
    return {
        "flows": 100, "min_frames_per_flow": 4000, "max_frames_per_flow": 4000,
        "window_continuous": True, "sequence_sha256": "same",
        "duplicates": 0, "payload_errors": 0, "cadence_errors": 0, "offset_errors": 0, "sequence_gaps": 0,
    }


def report():
    side = {"capture_complete": True, "sip": {"caps_observed": 20}, "caps_configured": 20,
            "metrics": {"cgroup": {"memoria": {"delta_eventos": {"oom": 0}}}},
            "rtp": {"legs": {name: leg() for name in ("uac_sbc", "uas_sbc", "sbc_uac", "sbc_uas")}}}
    return {"quality_valid": False, "status": "provisorio",
            "hold": dict(deepcopy(side), calls=100, media_s=80), "sbc": deepcopy(side)}


class StressBridgeTest(unittest.TestCase):
    def test_local_window_is_passed_and_persisted(self):
        with tempfile.TemporaryDirectory() as private:
            metadata = Path(private) / "checkpoint.json"
            command = ["stress_bridge.py", "--diagnostico-local", "--janela-local", "300",
                       "--sbc-runtime", "index.json", "--evidencias", private]
            with patch("sys.argv", command), patch("stress_bridge.runtime_index", return_value=b"index"), \
                    patch("stress_bridge.qualify", return_value=(PASS, "job")) as qualify:
                from stress_bridge import main
                self.assertEqual(main(), 0)
                self.assertEqual(qualify.call_args.args[4], 300)
            self.assertEqual(json.loads(metadata.read_bytes())["janela_s"], 300)

    def test_warmup_requires_a_separate_proof_and_preserves_measured_cohort(self):
        measured = {"metrics": report()["hold"]["metrics"], "capture_complete": True,
                    "sip": {"caps_observed": 4}, "caps_configured": 4,
                    "rtp": {"valid": True}, "uac_status": 0, "uas_status": 0}
        proof = {"chamadas": 1, "sessoes_ng_finais": 0, "sha256": {"pilot.pcap": "a"*64}}
        for marker, status in ((None, INVALID), (proof, PASS)):
            with tempfile.TemporaryDirectory() as private:
                folder = Path(private)

                def fake_process(*args, **options):
                    lines = [] if marker is None else ["WARMUP PROOF " + json.dumps(marker)]
                    lines += [json.dumps({"hold": measured}), "NG DRAINED", "TEARDOWN OK"]
                    options["stdout"].write(("\n".join(lines) + "\n").encode("ascii"))
                    launcher = MagicMock()
                    process = launcher.__enter__.return_value
                    process.wait.return_value = 0
                    process.poll.return_value = 0
                    return launcher

                with (patch("stress_bridge.command", return_value=(["ssh"], "payload")),
                      patch("stress_bridge.subprocess.Popen", side_effect=fake_process)):
                    actual, _ = qualify(folder, "lightsail", 12, 4, 30, SafetyBudget(),
                                        local_runtime=b"index", local_sbc_vcpus=1, warmup=True)
                self.assertEqual(actual, status)
                if status == PASS:
                    diagnostic = json.loads((folder / "diagnostico.json").read_bytes())
                    self.assertEqual(diagnostic["relatorio"], measured)
                    self.assertEqual(diagnostic["aquecimento"], proof)
                else:
                    self.assertFalse((folder / "diagnostico.json").exists())

    def test_native_capture_requires_successful_writer_and_disk_byte_evidence(self):
        measured = {"metrics": report()["hold"]["metrics"], "capture_complete": True, "pcap_bytes": 200,
                    "sip": {"caps_observed": 30}, "caps_configured": 30, "uac_status": 0, "uas_status": 0,
                    "rtp": {"valid": True, "legs": {name: {"destination_ports": [port]} for name, port in
                            (("uac_sbc", 20000), ("uas_sbc", 20002))}},
                    "kernel_status": 0, "kernel": {"valid": True, "ports": [20000, 20002]}}
        stats = {"bytes": 200, "bytes_recebidos": 200, "bytes_por_lote": 8 * 1024**2,
                 "limite_lotes_pendentes": 8, "pico_fila_lotes": 2}
        valid = {"method": "fifo_writeback", "writer_status": 0, "bytes_verified": True, "stats": stats}
        attempts = ((valid, True, PASS), (None, True, CAPTURE), (valid, False, CAPTURE),
                    (dict(valid, writer_status=1), True, CAPTURE),
                    (dict(valid, stats=dict(stats, bytes=199)), True, CAPTURE))
        for evidence, complete, expected in attempts:
            with self.subTest(evidence=evidence, complete=complete), tempfile.TemporaryDirectory() as private:
                folder = Path(private)
                payload = dict(measured, capture_sink=evidence, capture_complete=complete)

                def fake_process(*args, **options):
                    lines = [json.dumps({"hold": payload}), "NG DRAINED", "TEARDOWN OK"]
                    options["stdout"].write(("\n".join(lines) + "\n").encode("ascii"))
                    launcher = MagicMock()
                    process = launcher.__enter__.return_value
                    process.wait.return_value = process.poll.return_value = 0
                    return launcher

                with (patch("stress_bridge.command", return_value=(["ssh"], "payload")),
                      patch("stress_bridge.subprocess.Popen", side_effect=fake_process)):
                    actual, _ = qualify(folder, "lightsail", 150, 30, 60, SafetyBudget(),
                                        local_runtime=b"index", local_sbc_vcpus=1, forwarding="kernel",
                                        capture_sink=True)
                self.assertEqual(actual, expected)
                diagnostic = json.loads((folder / "diagnostico.json").read_bytes())
                self.assertEqual(diagnostic["relatorio"]["capture_sink"], evidence)
                self.assertEqual(diagnostic["status"], expected)

    def test_gzip_proof_matches_both_planned_limits_and_original_capture(self):
        mib = 1024**2
        plan = hold_plan(125, 25, 300)
        decoded = {"pcap_bytes": 120*mib, "pcap_sha256": "a"*64}
        raw_limit = plan.file_mib*mib
        proof = {"method": "fifo_gzip", "writer_status": 0, "bytes_verified": True, "stored_bytes": 12*mib,
                 "stored_sha256": "b"*64, "stored_limit_bytes": 640*mib, "raw_limit_bytes": raw_limit,
                 "stats": {"pcap_sha256": "a"*64, "bytes": 12*mib, "bytes_recebidos": 120*mib,
                           "bytes_por_lote": 8*mib, "limite_lotes_pendentes": 8, "pico_fila_lotes": 8}}
        result = {"capture_complete": True, "pcap_bytes": 120*mib, "rtp": decoded, "capture_sink": proof}
        self.assertTrue(capture_proof_valid(result, plan, "gzip", 640))
        self.assertFalse(capture_proof_valid(result, plan, "gzip", None))
        for key, invalid in (("raw_limit_bytes", raw_limit + 1), ("stored_limit_bytes", 639*mib),
                             ("stored_sha256", ("b"*64,)), ("writer_status", 1)):
            self.assertFalse(capture_proof_valid({**result, "capture_sink": {**proof, key: invalid}},
                                                 plan, "gzip", 640))
        broken = {**result, "capture_complete": False, "metrics": None, "rtp": None}
        for teardown, expected in ((True, CAPTURE), (False, INVALID)):
            with tempfile.TemporaryDirectory() as private:
                def fake_process(*args, **options):
                    lines = [json.dumps({"hold": broken}), "NG DRAINED"]
                    if teardown:
                        lines.append("TEARDOWN OK")
                    options["stdout"].write(("\n".join(lines) + "\n").encode("ascii"))
                    launcher = MagicMock()
                    process = launcher.__enter__.return_value
                    process.wait.return_value = process.poll.return_value = 0
                    return launcher

                with (patch("stress_bridge.command", return_value=(["ssh"], "payload")),
                      patch("stress_bridge.subprocess.Popen", side_effect=fake_process)):
                    status, _ = qualify(Path(private), "lightsail", 125, 25, 300, SafetyBudget(),
                                        local_runtime=b"index", local_sbc_vcpus=1, forwarding="kernel",
                                        capture_sink="gzip", stored_capture_mib=640)
                self.assertEqual(status, expected)

    def test_socket_trace_needs_trace_proof_without_changing_timed_report(self):
        measured = {"metrics": report()["hold"]["metrics"], "capture_complete": True,
                    "sip": {"caps_observed": 12}, "caps_configured": 12,
                    "rtp": {"valid": True}, "uac_status": 0, "uas_status": 0,
                    "routing": {"latency_ms": {"ingress_to_egress": {"p99": 14}}}}
        proof = {"instrumentacao": "strace_socket_bind_epoll_ctl", "strace_sha256": "a"*64,
                 "sha256": {"syscalls.log": "b"*64}, "fdsize_ready": 64, "fdsize_before_stop": 512}
        for marker, status in ((None, INVALID), (dict(proof, strace_sha256="c"*64), INVALID), (proof, PASS)):
            with tempfile.TemporaryDirectory() as private:
                folder = Path(private)

                def fake_process(*args, **options):
                    lines = [json.dumps({"hold": measured}), "NG DRAINED", "TEARDOWN OK"]
                    if marker is not None:
                        lines.append("SOCKET TRACE PROOF " + json.dumps(marker))
                    options["stdout"].write(("\n".join(lines) + "\n").encode("ascii"))
                    launcher = MagicMock()
                    process = launcher.__enter__.return_value
                    process.wait.return_value = 0
                    process.poll.return_value = 0
                    return launcher

                with (patch("stress_bridge.command", return_value=(["ssh"], "payload")),
                      patch("stress_bridge.subprocess.Popen", side_effect=fake_process)):
                    actual, _ = qualify(folder, "lightsail", 64, 12, 30, SafetyBudget(), local_runtime=b"index",
                                        local_sbc_vcpus=1, trace_socket="/var/tmp/luminor-strace.X/strace",
                                        trace_socket_sha256="a"*64)
                self.assertEqual(actual, status)
                if status == PASS:
                    diagnostics = json.loads((folder / "diagnostico.json").read_bytes())
                    self.assertEqual(diagnostics["escopo"], "bridge_userspace_local_strace")
                    self.assertEqual(diagnostics["relatorio"], measured)
                    self.assertEqual(diagnostics["trace_socket"], proof)

    def test_only_proven_sbc_failure_brackets_refinement(self):
        self.assertEqual(next_load([], 50, 400, 2), (50, 60))
        passed = [{"carga": 50, "status": PASS}, {"carga": 100, "status": PASS}]
        self.assertEqual(next_load(passed, 50, 400, 2), (200, 60))
        self.assertEqual(next_load(passed + [{"carga": 200, "status": NETWORK}], 50, 400, 2), (200, 60))
        self.assertEqual(next_load(passed + [{"carga": 200, "status": SBC}], 50, 400, 2), (150, 300))
        self.assertIsNone(next_load(passed + [{"carga": 105, "status": SBC}], 50, 400, 2))

    def test_localizes_corruption_with_four_observable_segments(self):
        row = report()
        self.assertEqual(classify(row)[0], INVALID)
        row["hold"]["rtp"]["legs"]["uac_sbc"]["payload_errors"] = 1
        self.assertEqual(classify(row)[0], GEN)
        row = report()
        row["sbc"]["rtp"]["legs"]["uac_sbc"]["sequence_sha256"] = "loss"
        self.assertEqual(classify(row)[0], NETWORK)
        row = report()
        row["sbc"]["rtp"]["legs"]["sbc_uas"]["sequence_gaps"] = 1
        self.assertEqual(classify(row)[0], SBC)
        row["sbc"]["rtp"]["legs"]["uac_sbc"]["window_continuous"] = False
        self.assertEqual(classify(row)[0], INVALID)
        row["hold"]["capture_complete"] = False
        self.assertEqual(classify(row)[0], CAPTURE)
        row["sbc"]["metrics"]["cgroup"]["memoria"]["delta_eventos"]["oom"] = 1
        self.assertEqual(classify(row)[0], RESOURCE)

    def test_uses_resource_bounds_instead_of_legacy_call_caps(self):
        p = hold_plan(200, 20, 60)
        self.assertEqual(p.media_ports[0], (20000, 20799))
        self.assertGreater(p.file_mib, 512)
        self.assertGreaterEqual(p.media_ports[1][1], 21399)
        with self.assertRaisesRegex(ResourceLimit, "select"):
            hold_plan(500, 20, 60)
        with self.assertRaisesRegex(ResourceLimit, "Captura"):
            hold_plan(200, 20, 60, SafetyBudget(capture_mib=512))

    def test_ryzen_sipp_profile_budgets_ethernet_and_keeps_default_fd_guard(self):
        budget = SafetyBudget(capture_mib=4096)
        plan = hold_plan(800, 160, 60, budget, profile=RYZEN_PCMA_PROFILE)
        self.assertEqual(plan.file_mib, 3059)
        self.assertEqual(plan.media_ports[0], (20000, 23199))
        with self.assertRaisesRegex(ResourceLimit, "select"):
            hold_plan(800, 160, 60, budget)
        self.assertGreater(hold_plan(992, 200, 60, budget, profile=RYZEN_PCMA_PROFILE).file_mib, plan.file_mib)
        with self.assertRaisesRegex(ResourceLimit, "select"):
            hold_plan(993, 200, 60, budget, profile=RYZEN_PCMA_PROFILE)
        with self.assertRaisesRegex(ResourceLimit, "Captura"):
            hold_plan(800, 160, 60, SafetyBudget(), profile=RYZEN_PCMA_PROFILE)
        with self.assertRaisesRegex(ResourceLimit, "select"):
            hold_plan(800, 160, 60, SafetyBudget(capture_mib=4096, generator_fds=820), profile=RYZEN_PCMA_PROFILE)

    def test_rc2_long_window_reserves_g729_capture_and_sbc_decode_scratch(self):
        bridge = hold_plan(10, 2, 1800)
        generator = hold_plan(10, 2, 1800, profile="rc2-routed-generator")
        sbc = hold_plan(10, 2, 1800, profile="rc2-routed-sbc")
        self.assertEqual(generator.media_s, bridge.media_s)
        self.assertEqual(generator.file_mib, sbc.file_mib)
        self.assertLess(generator.file_mib, bridge.file_mib)
        self.assertEqual(generator.free_kib, 1693696)
        self.assertEqual(sbc.free_kib, 1837056)
        self.assertGreater(generator.free_kib, (generator.file_mib + 1024) * 1024)

    def test_pass_requires_offered_rate(self):
        row = report()
        row.update(quality_valid=True, status="preliminar")
        self.assertEqual(classify(row)[0], PASS)
        row["hold"]["sip"]["caps_observed"] = 12
        self.assertEqual(classify(row)[0], GEN)

    def test_local_diagnostic_requires_drain_and_preserves_ambiguous_media_failure(self):
        row = report()["hold"]
        row.update(uac_status=0, uas_status=0)
        row["rtp"]["valid"] = True
        self.assertEqual(classify_local(row, True), PASS)
        self.assertEqual(classify_local(row, False), INVALID)
        row["rtp"]["valid"] = False
        self.assertEqual(classify_local(row, True), INVALID)
        row["sip"]["caps_observed"] = 12
        self.assertEqual(classify_local(row, True), GEN)
