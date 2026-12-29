import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_docker_pair import clock_identity, compare, inspect, inspect_rc1_revision, reject_observed_host_contention


class DockerPairTest(unittest.TestCase):
    def test_rc1_seal_cannot_be_hidden_by_disabling_opt_in(self):
        with TemporaryDirectory() as directory:
            bridge = Path(directory)
            (bridge / "opensips.cfg").write_bytes(b"# luminor-requires: rc1-g729-lab-v1\n")
            with self.assertRaisesRegex(ValueError, "incompatível"):
                inspect_rc1_revision(bridge, {"p4": {"rc1_ports": False}})
            (bridge / "opensips.cfg").write_bytes(b"# ordinary config\n")
            self.assertEqual(inspect_rc1_revision(bridge, {"p4": {"rc1_ports": True}}), {})
            (bridge / "rc1-revision.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "incompatível"):
                inspect_rc1_revision(bridge, {"p4": {"rc1_ports": True}})

    def test_rc1_expanded_uses_no_legacy_path_without_seal(self):
        with TemporaryDirectory() as directory:
            bridge = Path(directory)
            for calls in (1640, 2000):
                with self.subTest(calls=calls), self.assertRaisesRegex(ValueError, "selo"):
                    inspect_rc1_revision(bridge, {"p4": {"rc1_ports": True}, "parameters": {"target_calls": calls}})
            result = {"p4": {"rc1_ports": True}, "parameters": {"target_calls": 1500}}
            self.assertEqual(inspect_rc1_revision(bridge, result), {})

    def test_rc1_c2000_rejects_different_capture_budget_before_binding_seal(self):
        with TemporaryDirectory() as directory:
            bridge = Path(directory)
            (bridge / "opensips.cfg").write_bytes(b"# luminor-requires: rc1-g729-lab-v1\n")
            (bridge / "rc1-revision.json").write_text("{}")
            result = {"p4": {"rc1_ports": True, "rc1_revision_sha256": "digest",
                             "rc1_effective_config_sha256": "effective"},
                      "parameters": {"target_calls": 2000, "caps": 10}, "machine": "ryzen-wsl2-native",
                      "window": {"duration_s": 300}, "rtp_samples": [{"packet_cap": 800000}] * 3}
            with self.assertRaisesRegex(ValueError, "parâmetros observados"):
                inspect_rc1_revision(bridge, result)

    def test_native_coverage_requires_order_and_rejects_contention(self):
        with TemporaryDirectory() as directory:
            log = Path(directory) / "native-host-observations.tsv"
            start = 1766836800
            window = {"start_epoch": start + 1, "end_epoch": start + 5}
            samples = (
                "2025-12-27T12:00:00+00:00\tquiet\t\n"
                "2025-12-27T12:00:03+00:00\tquiet\t\n"
                "2025-12-27T12:00:06+00:00\tquiet\t\n"
            )
            log.write_text(samples)
            reject_observed_host_contention(log, window, require_coverage=True, native=True)
            with self.assertRaisesRegex(ValueError, "deve incluir Windows"):
                reject_observed_host_contention(log, window, require_coverage=True, native=True, external=True)
            log.write_text(samples.replace("\n", "\twindows+other-wsl\n"))
            reject_observed_host_contention(log, window, require_coverage=True, native=True, external=True)
            log.write_text(samples.replace("03+00:00\tquiet\t", "03+00:00\tbusy\twindows:15"))
            with self.assertRaisesRegex(ValueError, "concorrência"):
                reject_observed_host_contention(log, window, require_coverage=True, native=True)
            for second in ("00", "06"):
                with self.subTest(second=second):
                    log.write_text(samples.replace(f"{second}+00:00\tquiet\t", f"{second}+00:00\tunknown\t"))
                    with self.assertRaisesRegex(ValueError, "nos limites da janela"):
                        reject_observed_host_contention(log, window, require_coverage=True, native=True)
            log.write_text(samples.splitlines()[0] + "\n")
            with self.assertRaisesRegex(ValueError, "insuficientes"):
                reject_observed_host_contention(log, window, require_coverage=True, native=True)

    def test_rejects_launcher_invalidation_before_accepting_media(self):
        for marker in ("docker-control-interrupted.json", "invalidated-host-observation.txt"):
            with self.subTest(marker=marker), TemporaryDirectory() as directory:
                root = Path(directory)
                (root / marker).touch()
                with self.assertRaisesRegex(ValueError, "execução invalidada pelo lançador"):
                    inspect(root / "audit")

    def test_rejects_ng_diagnostic_even_without_probe_output(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "launch-profile.json").write_text(json.dumps({"ng_diagnostic": True}))
            with self.assertRaisesRegex(ValueError, "lançamento com sonda NG"):
                inspect(root / "audit")

    def test_rejects_partial_ng_probe_even_without_launch_profile(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "ng-diagnostic.jsonl").touch()
            with self.assertRaisesRegex(ValueError, "rodada diagnóstica com sonda NG"):
                inspect(root / "audit")

    def test_rejects_packet_udp_diagnostic_from_each_marker(self):
        markers = {
            "launch-profile.json": {"udp_stage_diagnostic": True},
            "bridge/bridge-udp-events.bin": {},
            "bridge/result.json": {"bridge_udp_stage": {}},
        }
        for name, content in markers.items():
            with self.subTest(name=name), TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(content))
                with self.assertRaisesRegex(ValueError, "diagnóstico UDP"):
                    inspect(root / "audit")

    def test_rejects_passive_clock_diagnostic_in_either_manifest(self):
        markers = {
            "bridge/result.json": {"clock_control_profile": "passive-c2000"},
            "clock-control/collector.json": {"tap_protocol": "ETH_P_ALL"},
        }
        for name, content in markers.items():
            with self.subTest(name=name), TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(content))
                with self.assertRaisesRegex(ValueError, "coletor diagnóstico"):
                    inspect(root / "audit")

    def test_clock_identity_refuses_control_diagnostic_before_using_any_timing(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "clock-audit.json").write_text(json.dumps({"status": "PASS", "capacity_eligible": False}))
            with self.assertRaisesRegex(ValueError, "replay diagnóstico"):
                clock_identity(root, {}, "result")

    def test_rejects_process_order_diagnostic_from_each_marker(self):
        markers = {
            "launch-profile.json": {"sip_process_order": True},
            "bridge/sip-process-order.jsonl": {},
            "bridge/result.json": {"sip_process_order": {"library_sha256": "probe"}},
        }
        for name, content in markers.items():
            with self.subTest(name=name), TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(content))
                with self.assertRaisesRegex(ValueError, "ordem SIP/NG fora da comparação"):
                    inspect(root / "audit")

    def test_rejects_tracefs_from_launch_marker_artifact_or_result(self):
        markers = {
            "launch-profile.json": {"sched_diagnostic": True},
            "sched-diagnostic.json": {},
            "bridge/bridge-sched-meta.json": {},
            "bridge/result.json": {"bridge_engine_sched_diagnostic": True},
        }
        for name, content in markers.items():
            with self.subTest(name=name), TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(content))
                with self.assertRaisesRegex(ValueError, "tracefs fora da comparação"):
                    inspect(root / "audit")

    def test_rejects_tracefs_from_launch_marker_artifact_or_result(self):
        markers = {
            "launch-profile.json": {"sched_diagnostic": True},
            "sched-diagnostic.json": {},
            "bridge/bridge-sched-meta.json": {},
            "bridge/result.json": {"bridge_engine_sched_diagnostic": True},
        }
        for name, content in markers.items():
            with self.subTest(name=name), TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(content))
                with self.assertRaisesRegex(ValueError, "tracefs fora da comparação"):
                    inspect(root / "audit")

    def test_requires_clock_binding_media_samples_and_separate_postgres_cpu(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            sidecar = root / "clock-control"
            sidecar.mkdir()
            hashes = {}
            for name in ("monotonic.bin", "wall.pcap", "tcpdump.log"):
                data = name.encode()
                (sidecar / name).write_bytes(data)
                hashes[name] = hashlib.sha256(data).hexdigest()
            protocol = {"status": "PASS", "collector": {"cpu": 8, "source_sha256": "a", "executable_sha256": "b"},
                        "inputs_sha256": hashes}
            (sidecar / "protocol-report.json").write_text(json.dumps(protocol))
            report = {"status": "PASS", "result_sha256": "result", "control_sha256": hashes,
                      "original_capture_binding": {"status": "PASS", "capture_sha256": "capture"},
                      "supplemental_media": {"status": "PASS", "payload_samples": [{"complete": True}] * 3}}
            clock = root / "clock-audit.json"
            clock.write_text(json.dumps(report))
            resources = root / "postgres-resources-sample.txt"
            resources.write_text("cpuset.cpus.effective\n4\n")
            result = {"capture_file": {"sha256": "capture"}, "system": {"cpu": {"cpus_allowed": [16, 18, 20, 22]}}}
            self.assertEqual(clock_identity(root, result, "result")["postgres_cpu"], 4)
            resources.write_text("cpuset.cpus.effective\n8\n")
            with self.assertRaisesRegex(ValueError, "PostgreSQL sem CPU própria"):
                clock_identity(root, result, "result")
            resources.write_text("cpuset.cpus.effective\n4\n")
            report["supplemental_media"]["payload_samples"][0]["complete"] = False
            clock.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "mídia incompleto"):
                clock_identity(root, result, "result")

    def arms(self):
        dual = {"instances": 2, "start": "2026-12-27T12:00:00+00:00", "end": "2026-12-27T12:05:00+00:00",
                "active_calls_avg": 501.0, "caps": 10.0, "ng_packets_per_second": 50000, "cpu_us_per_packet": 16.0}
        control = dict(dual, instances=1, start="2026-12-27T12:10:00+00:00", end="2026-12-27T12:15:00+00:00",
                       cpu_us_per_packet=20.0)
        return (dual, {"quiet_ms": 160}), (control, {"quiet_ms": 160})

    def test_reports_dual_cost_relative_to_control_regardless_of_order(self):
        self.assertAlmostEqual(compare(self.arms()), -20.0)

    def test_allows_four_instance_candidate_only_against_control(self):
        dual, control = self.arms()
        quad = (dict(dual[0], instances=4), dual[1])
        self.assertAlmostEqual(compare((quad, control)), -20.0)
        with self.assertRaisesRegex(ValueError, "controle 1×4"):
            compare((quad, (dict(control[0], instances=2), control[1])))

    def test_requires_same_postgres_image_when_recorded(self):
        first, second = self.arms()
        representative = (dict(first[0], postgres_image="a"), first[1])
        self.assertAlmostEqual(compare((representative, (dict(second[0], postgres_image="a"), second[1]))), -20.0)
        for image in ("b", None):
            with self.subTest(image=image), self.assertRaisesRegex(ValueError, "postgres_image"):
                compare((representative, (dict(second[0], postgres_image=image), second[1])))

    def test_requires_same_tmpfs_sizes_when_recorded(self):
        first, second = self.arms()
        for field in ("scratch_mib", "postgres_tmp_mib"):
            representative = (dict(first[0], **{field: 512}), first[1])
            same_size = (dict(second[0], **{field: 512}), second[1])
            with self.subTest(field=field):
                self.assertAlmostEqual(compare((representative, same_size)), -20.0)
            for size in (256, None):
                with self.subTest(field=field, size=size), self.assertRaisesRegex(ValueError, field):
                    compare((representative, (dict(second[0], **{field: size}), second[1])))

    def test_requires_same_postgres_long_snapshot_profile(self):
        first, second = self.arms()
        representative = (dict(first[0], postgres_long_snapshot=True), first[1])
        other = (dict(second[0], postgres_long_snapshot=True), second[1])
        self.assertAlmostEqual(compare((representative, other)), -20.0)
        with self.assertRaisesRegex(ValueError, "postgres_long_snapshot"):
            compare((representative, second))

    def test_rejects_profile_drift_load_drift_and_overlap(self):
        first, second = self.arms()
        with self.assertRaisesRegex(ValueError, "perfis diferentes.*quiet_ms"):
            compare((first, (second[0], {"quiet_ms": 0})))
        with self.assertRaisesRegex(ValueError, "carga entregue: ng_packets_per_second"):
            compare((first, (dict(second[0], ng_packets_per_second=49000), second[1])))
        with self.assertRaisesRegex(ValueError, "sobrepostas"):
            compare((second, first))

    def test_host_observations_are_scoped_to_sustained_window(self):
        window = {"start_epoch": 0, "end_epoch": 10}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "host-observations.tsv"
            reject_observed_host_contention(path, window)
            path.write_text("1969-12-31T23:59:59+00:00\tbench\t0\t123\n"
                            "1970-01-01T00:00:00+00:00\tbench\t1\t\n"
                            "1970-01-01T00:00:10+00:00\tbench\t0\t123\n", encoding="utf-8")
            reject_observed_host_contention(path, window)
            for row, message in (("bench\t0\t123", "concorrência"),
                                 ("bench,outro\t1\t", "concorrência"),
                                 ("bench\t2\t", "incompleta")):
                path.write_text(f"1969-12-31T21:00:05.5000000-03:00\t{row}\n", encoding="utf-8-sig")
                with self.subTest(row=row), self.assertRaisesRegex(ValueError, message):
                    reject_observed_host_contention(path, window)

    def test_requires_host_coverage_only_when_requested(self):
        window = {"start_epoch": 5, "end_epoch": 28}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "host-observations.tsv"
            with self.assertRaisesRegex(ValueError, "ausente"):
                reject_observed_host_contention(path, window, require_coverage=True)

            for seconds, expected in (((0, 8, 16, 24, 30), None),
                                      ((6, 10, 20, 30), "insuficientes"),
                                      ((0, 5, 25, 30), "insuficientes"),
                                      ((0, 8, 16, 24), "insuficientes"),
                                      ((0, 8, 16, 15, 30), "fora de ordem")):
                path.write_text("".join(f"1970-01-01T00:00:{s:02d}+00:00\tbench\t1\t\n" for s in seconds),
                                encoding="utf-8")
                with self.subTest(seconds=seconds):
                    if expected is None:
                        reject_observed_host_contention(path, window, require_coverage=True)
                    else:
                        with self.assertRaisesRegex(ValueError, expected):
                            reject_observed_host_contention(path, window, require_coverage=True)
