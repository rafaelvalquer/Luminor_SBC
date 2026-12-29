from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audit_bridge_engine_sched import anchors_covering_capture, audit, bounded_coverage, correlate_trial_services, first_rtp_window, verify_roster


class BridgeEngineSchedAuditTest(unittest.TestCase):
    def setUp(self):
        self.meta = {
            "sampling_plan_s": [2, 3],
            "sampling": {"armed_ns": 1_000_000_000, "target_start_ns": 3_000_000_000,
                         "tracing_on_ns": 3_001_000_000, "target_end_ns": 6_001_000_000, "complete": True},
            "tracing_end_ns": 6_002_000_000,
            "anchors": [{"wall_ns": 100_000_000_000}, {"wall_ns": 103_000_000_000}],
        }

    def test_bounds_are_inside_observed_anchors(self):
        self.assertEqual(bounded_coverage(self.meta), (Decimal("100.005"), Decimal("102.995")))

    def test_capture_anchors_bound_guards_and_reject_ambiguous_wall_order(self):
        anchors = [{"wall_ns": t * 1_000_000_000} for t in range(1, 7)]
        capture = (Decimal("2.25"), Decimal("3.75"))
        self.assertEqual(anchors_covering_capture(anchors, capture), anchors[1:4])
        with self.assertRaisesRegex(ValueError, "não cobrem"):
            anchors_covering_capture(anchors[2:], capture)
        with self.assertRaisesRegex(ValueError, "ambígua"):
            anchors_covering_capture(anchors + [anchors[-2]], capture)

    def test_early_shutdown_never_counts_as_completed_slice(self):
        self.meta["sampling"]["complete"] = False
        with self.assertRaisesRegex(ValueError, "não completou"):
            bounded_coverage(self.meta)

    def test_target_must_match_launch_offset(self):
        self.meta["sampling"]["target_start_ns"] -= 1000
        with self.assertRaisesRegex(ValueError, "não completou"):
            bounded_coverage(self.meta)

    def test_checks_each_p4_port_and_original_process_generation(self):
        roles = {"opensips": [201, 202], "rtpengine": [301, 302]}
        ports = {"301": 22250, "302": 22251}
        roster = {role: [{"local_pid": pid, "start_ticks": pid*2,
                         "tasks": [{"local_tid": pid, "start_ticks": pid*2, "comm": role}]}
                         for pid in pids] for role,pids in roles.items()}
        tasks = []
        for role, pids in roles.items():
            for pid in pids:
                tasks.append({"process_pid": pid, "local_tid": pid, "start_ticks": pid*2, "comm": role, "role": role})
                if str(pid) in ports:
                    tasks[-1]["ng_port"] = ports[str(pid)]
        meta = {"engines": roster, "tasks": tasks, "relay_ports": ports}
        p4 = {"daemons": [{"ng_port": port} for port in ports.values()],
              "processes": {str(port): [int(pid), int(pid)*2] for pid,port in ports.items()}}
        self.assertEqual(verify_roster(meta,p4), {22250,22251})
        with self.assertRaisesRegex(ValueError, "gerações"):
            p4["processes"]["22251"][1] -= 1
            verify_roster(meta,p4)

    def test_first_capture_requires_hash_and_full_trace_coverage(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            raw = b"test-capture"
            (root / "rtp_sample.pcap").write_bytes(raw)
            sample = {"start_epoch": 2.05, "end_epoch": 3.3,
                      "payload_window_epoch": [2.1,3.2], "capture_log_dropped": "0 packets dropped by kernel",
                      "available": True, "packet_cap_hit": False,
                      "capture_file": {"path": "rtp_sample.pcap", "sha256": sha256(raw).hexdigest(), "bytes":len(raw)}}
            result = {"rtp_samples": [sample],
                      "rtp_capture_attempts": [{"path":"rtp_sample.pcap","exit_status":0,"start":2.03,"end":3.34}]}
            self.assertEqual(first_rtp_window(root,result,(Decimal("2"),Decimal("4")))[0],
                             (Decimal("2.1"),Decimal("3.2")))
            with self.assertRaisesRegex(ValueError,"não cobre integralmente"):
                first_rtp_window(root,result,(Decimal("2.06"),Decimal("4")))
            sample["packet_cap_hit"] = True
            with self.assertRaisesRegex(ValueError,"incompleto"):
                first_rtp_window(root,result,(Decimal("2"),Decimal("4")))
            sample["packet_cap_hit"] = False
            (root / "rtp_sample.pcap").write_bytes(b"other")
            with self.assertRaisesRegex(ValueError,"divergente"):
                first_rtp_window(root,result,(Decimal("2"),Decimal("4")))


class BridgeRTPSampleSelectionTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "bridge"
        self.root.mkdir()
        self.result = {
            "bridge_engine_sched_diagnostic": True, "run_id": "trial", "classification": "diagnostic",
            "window": {"start_epoch": 100, "end_epoch": 105},
            "p4": {}, "rtp_samples": [], "rtp_capture_attempts": [],
        }
        for name, guard, payload in (
            ("rtp_sample.pcap", (101.05, 101.65), (101.1, 101.6)),
            ("rtp_sample_2.pcap", (103.2, 104.3), (103.65, 103.95)),
        ):
            raw = name.encode()
            (self.root / name).write_bytes(raw)
            self.result["rtp_samples"].append({
                "payload_window_epoch": payload, "capture_log_dropped": "0 packets dropped by kernel",
                "available": True, "packet_cap_hit": False,
                "capture_file": {"path": name, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)},
            })
            self.result["rtp_capture_attempts"].append({
                "path": name, "exit_status": 0, "start": guard[0], "end": guard[1],
            })
        self.meta = {
            "engines": {"opensips": [], "rtpengine": []},
            "sampling_plan_s": [0, 5],
            "sampling": {"armed_ns": 0, "target_start_ns": 0, "tracing_on_ns": 0,
                         "target_end_ns": 5_000_000_000, "complete": True},
            "tracing_start_ns": 0, "tracing_end_ns": 5_500_000_000,
            "anchors": [{"wall_ns": 100_000_000_000 + ns, "mono_start_ns": ns, "mono_end_ns": ns}
                        for ns in range(0, 5_500_000_000, 500_000_000)],
        }
        (self.root / "bridge-sched-trace.txt").touch()
        roster = patch("audit_bridge_engine_sched.verify_roster", return_value={22250})
        self.roster = roster.start()
        self.addCleanup(roster.stop)
        analyze = patch("audit_bridge_engine_sched.analyze", return_value={"tasks": [
            {"role": "opensips", "running": {"total_ns": 1}},
            {"role": "rtpengine", "ng_port": 22250, "running": {"total_ns": 1}},
        ]})
        self.analyze = analyze.start()
        self.addCleanup(analyze.stop)

    def save(self):
        (self.root / "result.json").write_text(json.dumps(self.result), encoding="utf-8")
        (self.root / "bridge-sched-meta.json").write_text(json.dumps(self.meta), encoding="utf-8")

    def test_only_sealed_g729_c2000_may_select_ready_intervals(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "seleção da NG exige"):
            audit(self.root, rtp_sample=1, ready_ng_port=22250)

        ports = {22250, 22251, 22252, 22253}
        self.roster.return_value = ports
        self.meta["occupancy_cpus"] = [16, 18, 20, 22]
        self.result.update(
            sched_diagnostic_profile="g729-c2000", clock_control_profile="passive-c2000",
            machine="ryzen-wsl2-native", mode="passthrough_g729", bridge_sched_rtp_sample=1,
            parameters={"target_calls": 2000, "window_s": 300, "caps": 10, "shard_count": 4,
                        "sbc_cpus": [16, 18, 20, 22]},
        )
        self.analyze.return_value["tasks"] += [
            {"role": "rtpengine", "ng_port": port, "running": {"total_ns": 1}} for port in (22251, 22252, 22253)
        ]
        (self.root.parent / "native-inputs.txt").write_text(
            "sched_diagnostic_profile g729-c2000\nclock_control_profile passive-c2000\n")
        self.save()
        names = ("result.json", "bridge-sched-meta.json", "bridge-sched-trace.txt")
        (self.root / "manifest.sha256").write_text("".join(
            f"{sha256((self.root / name).read_bytes()).hexdigest()}  {name}\n" for name in names
        ))
        with self.assertRaisesRegex(ValueError, "observação do host ausente"):
            audit(self.root, rtp_sample=1, ready_ng_port=22252)
        timestamps = [datetime.fromtimestamp(epoch, timezone.utc).isoformat() for epoch in (99, 101, 103, 106)]
        local = self.root.parent / "native-host-observations.tsv"
        external = self.root.parent / "native-external-host-observations.tsv"
        local.write_text("".join(f"{stamp}\tquiet\t\n" for stamp in timestamps))
        external.write_text("".join(f"{stamp}\tquiet\t\twindows+other-wsl\n" for stamp in timestamps))
        for path, suffix in ((local, ""), (external, "\twindows+other-wsl")):
            quiet = path.read_text()
            path.write_text(quiet.replace(f"{timestamps[2]}\tquiet\t{suffix}",
                                          f"{timestamps[2]}\tbusy\t8905{suffix}"))
            with self.assertRaisesRegex(ValueError, "concorrência de laboratório"):
                audit(self.root, rtp_sample=1, ready_ng_port=22252)
            path.write_text(quiet)
        report = audit(self.root, rtp_sample=1, ready_ng_port=22252)
        self.assertFalse(report["capacity_eligible"])
        self.assertEqual(report["ready_ng_port"], 22252)
        self.assertEqual(self.analyze.call_args.kwargs["ready_intervals_ng_port"], 22252)

        capture = self.result["rtp_samples"][0]["capture_file"]
        pause = self.root / "pause.json"
        data = {"ng_port": 22252, "capture": capture["path"], "capture_sha256": capture["sha256"],
                "result_sha256": sha256((self.root / "result.json").read_bytes()).hexdigest(),
                "egress_window_epoch_ns": [101_200_000_000, 101_300_000_000]}
        pause.write_text(json.dumps(data), encoding="utf-8")
        report = audit(self.root, rtp_sample=1, pause=pause, ready_ng_port=22252)
        self.assertEqual(list(report["windows"]), ["first_rtp_sample", "rtp_egress_pause"])
        self.assertEqual(self.analyze.call_args.args[2],
                         {"host_window_start": Decimal("101.2"), "host_window_end": Decimal("101.3")})
        self.assertEqual(self.analyze.call_args.kwargs["ready_intervals_ng_port"], 22252)
        data["ng_port"] = 22250
        pause.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "outra instância, captura ou rodada"):
            audit(self.root, rtp_sample=1, pause=pause, ready_ng_port=22252)
        with self.assertRaisesRegex(ValueError, "seleção da NG exige"):
            audit(self.root, rtp_sample=1, ready_ng_port=22253)
        with self.assertRaisesRegex(ValueError, "inventário de TIDs deve pertencer"):
            audit(self.root, rtp_sample=1, ready_ng_port=22252, lab_tids=self.root/"external.jsonl")
        (self.root / "bridge-sched-trace.txt").write_text("trilha divergente")
        with self.assertRaisesRegex(ValueError, "Hash de bridge-sched-trace.txt"):
            audit(self.root, rtp_sample=1, ready_ng_port=22250)

    def test_binds_service_generation_to_the_selected_ng_only(self):
        lab_tids = self.root.parent / "native-service-tids.jsonl"
        identity = {"pidns": 17, "namespace_tid": 8, "start_ticks": 123, "tid": 45,
                    "tgid": 43, "class": "cdr-spool"}
        lab_tids.write_text("\n".join(json.dumps({"monotonic_ns": start,
                                                   "scan_end_monotonic_ns": end,
                                                   "status": "ok", "threads": [identity]})
                                      for start, end in [(1, 10), (40, 41)]) + "\n")
        wait = {"host_tid": 100, "ng_port": 22252, "window_clipped": False, "window_monotonic_ns": [20, 30],
                "untracked_tid_scheduled_ns": {"45": 5}}
        window = {"cpu_occupancy": {"poller_longest_waits": [wait, {**wait, "ng_port": 22250}]}}
        calibration = [{"host_tid": 45, "pidns": 17, "local_tid": 8, "start_ticks": 123}]
        result, = correlate_trial_services(self.root, lab_tids, window, calibration, 22252)
        self.assertEqual(result["ng_port"], 22252)
        self.assertEqual(result["occupants"][0]["class"], "cdr-spool")
        self.assertTrue(result["occupants"][0]["same_trial_generation_at_both_edges"])

    def test_selects_second_sample_and_preserves_legacy_output(self):
        self.save()
        normal = audit(self.root)
        self.assertEqual(list(normal["windows"]), ["trace_slice", "first_rtp_sample"])
        self.assertNotIn("rtp_sample", normal)
        first = audit(self.root, first_rtp_only=True)
        self.assertEqual(list(first["windows"]), ["first_rtp_sample"])
        self.assertTrue(first["first_rtp_only"])
        report = audit(self.root, rtp_sample=2)
        self.assertEqual(list(report["windows"]), ["rtp_sample_2"])
        self.assertFalse(report["first_rtp_only"])
        self.assertEqual(report["rtp_sample"], 2)
        self.assertIn("rtp_sample_2.pcap", report["inputs_sha256"])
        self.assertNotIn("rtp_sample.pcap", report["inputs_sha256"])
        _, metadata, window = self.analyze.call_args.args
        self.assertEqual(metadata["anchors"], self.meta["anchors"][6:10])
        self.assertEqual(window, {"host_window_start": Decimal("103.65"), "host_window_end": Decimal("103.95")})

    def test_uses_attempt_number_when_first_analysis_is_missing(self):
        self.result["rtp_samples"].pop(0)
        self.result["rtp_capture_attempts"][0]["exit_status"] = 1
        third = "rtp_sample_3.pcap"
        raw = third.encode()
        (self.root / third).write_bytes(raw)
        self.result["rtp_samples"].append({
            **self.result["rtp_samples"][0],
            "payload_window_epoch": (104.5, 104.7),
            "capture_file": {"path": third, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)},
        })
        self.result["rtp_capture_attempts"].append({
            "path": third, "exit_status": 0, "start": 104.4, "end": 104.8,
        })
        self.save()
        report = audit(self.root, rtp_sample=2)
        self.assertIn("rtp_sample_2.pcap", report["inputs_sha256"])
        self.assertNotIn(third, report["inputs_sha256"])

    def test_rejects_selection_different_from_launcher_marker(self):
        self.result["bridge_sched_rtp_sample"] = 2
        self.save()
        with self.assertRaisesRegex(ValueError, "diverge do seletor"):
            audit(self.root, first_rtp_only=True)
        self.assertEqual(audit(self.root, rtp_sample=2)["rtp_sample"], 2)

    def test_rejects_out_of_range_sample_and_discontinuity_in_selected_capture_guard(self):
        self.save()
        for sample_number in (0, 3):
            with self.subTest(sample_number=sample_number), self.assertRaisesRegex(ValueError, "fora da rodada"):
                audit(self.root, rtp_sample=sample_number)
        # The payload is covered by continuous anchors, but the capture's closing guard is not.
        self.meta["anchors"][9]["mono_start_ns"] += 100_000_000
        self.meta["anchors"][9]["mono_end_ns"] += 100_000_000
        self.save()
        with self.assertRaisesRegex(ValueError, "descontinuidade"):
            audit(self.root, rtp_sample=2)

    def test_rejects_second_sample_corruption_and_guard_outside_trace(self):
        self.save()
        capture = self.root / "rtp_sample_2.pcap"
        original = capture.read_bytes()
        capture.write_bytes(b"x" * len(original))
        with self.assertRaisesRegex(ValueError, "divergente"):
            audit(self.root, rtp_sample=2)
        capture.write_bytes(original)
        self.meta["sampling_plan_s"][1] = 4
        self.meta["sampling"]["target_end_ns"] = 4_000_000_000
        self.meta["tracing_end_ns"] = 4_100_000_000
        self.save()
        with self.assertRaisesRegex(ValueError, "trace monotônico não cobre"):
            audit(self.root, rtp_sample=2)

    def test_pause_report_is_bound_to_selected_sample_hash_and_payload_window(self):
        self.save()
        capture = self.result["rtp_samples"][1]["capture_file"]
        pause = self.root / "pause.json"
        data = {"ng_port": 22250, "capture": capture["path"], "capture_sha256": capture["sha256"],
                "result_sha256": sha256((self.root / "result.json").read_bytes()).hexdigest(),
                "egress_window_epoch_ns": [103_700_000_000, 103_800_000_000]}
        pause.write_text(json.dumps(data), encoding="utf-8")
        report = audit(self.root, rtp_sample=2, pause=pause)
        self.assertEqual(list(report["windows"]), ["rtp_sample_2", "rtp_egress_pause"])
        with self.assertRaisesRegex(ValueError, "outra instância, captura ou rodada"):
            audit(self.root, first_rtp_only=True, pause=pause)
        data["egress_window_epoch_ns"][0] = 103_500_000_000
        pause.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "fora da janela RTP"):
            audit(self.root, rtp_sample=2, pause=pause)
