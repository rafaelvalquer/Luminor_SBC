"""Provas sintéticas de escopo, perdas e multiplicidade do auditor UDP P4."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
import unittest

from audit_p4_udp_stage import P4WirePacket, audit, digest, egress_from_other_daemons, event_observations, longest_active_egress_gap, verify_c1000_profile
from audit_p4_udp_wait import correlate
from audit_bridge_udp_stage import BUFFER_CAPACITY, BUFFER_HEADER, BUFFER_MAGIC, BUFFER_RECORD


OFFSET = 1_790_000_000_000_000_000
PEER = "192.168.56.102"
RELAY = "192.168.56.20"
LOCAL = 32080
RTP = struct.pack("!BBHII", 0x80, 8, 71, 375, 14) + bytes(160)


def frame(src, dst, sport, dport, payload=RTP):
    ethernet = bytes(12) + b"\x08\x00"
    ipv4 = struct.pack("!BBHHHBBH", 0x45, 0, 28 + len(payload), 0, 0, 64, 17, 0)
    udp = struct.pack("!HHHH", sport, dport, 8 + len(payload), 0)
    return ethernet + ipv4 + socket.inet_aton(src) + socket.inet_aton(dst) + udp + payload


class P4UdpAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.pcap = self.directory / "rtp_sample.pcap"
        self.log = self.directory / "rtp_capture.log"
        self.buffer = self.directory / "bridge-udp-events.bin"
        self.result_path = self.directory / "result.json"
        self.meta_path = self.directory / "bridge-sched-meta.json"
        self.records = [
            (890_000_000, frame(PEER, RELAY, 20000, LOCAL)),  # Guarda sem evento correspondente.
            (912_000_000, frame(PEER, RELAY, 20000, LOCAL)),
            (912_500_000, frame(RELAY, PEER, LOCAL + 2, 20000)),
            (930_000_000, frame(PEER, RELAY, 20000, LOCAL)),  # Mesma identidade na mesma porta.
            (933_000_000, frame(RELAY, PEER, LOCAL + 3, 20000)),  # Mesmo payload em outra porta.
        ]
        self.events = [
            (912_100_000, 912_200_000, 1, LOCAL),
            (912_480_000, 912_520_000, 2, LOCAL + 2),
            (930_010_000, 930_020_000, 1, LOCAL),
            (932_980_000, 933_010_000, 2, LOCAL + 3),
            (995_000_000, 995_010_000, 1, LOCAL),  # Borda sem quadro correspondente.
        ]
        lo, hi = "1790000000.9", "1790000001.0"
        self.result = {
            "mode": "bridge",
            "bridge_udp_stage": {
                "ng_port": 22252, "sample": 1, "address": RELAY, "relay_port_min": LOCAL,
                "relay_port_max": LOCAL + 19, "relay_pid": 91, "relay_start_ticks": 42,
                "events_file": self.buffer.name, "arm_start_monotonic_ns": 880_000_000,
                "arm_end_monotonic_ns": 1_150_000_000,
            },
            "p4": {
                "daemons": [{"ng_port": 22252, "set_id": 52, "port_min": LOCAL, "port_max": LOCAL + 19},
                            {"ng_port": 22253, "set_id": 53, "port_min": LOCAL + 20, "port_max": LOCAL + 39}],
                "ingress_trunk_sets": {"pbx_2": 52},
            },
            "parameters": {"shards": [{"index": 2, "uac_ip": PEER, "uas_ip": "192.168.56.152"}]},
            "rtp_samples": [{"available": True, "packet_cap_hit": False,
                             "capture_log_dropped": "0 packets dropped by kernel",
                             "payload_window_epoch": [lo, hi]}],
            "rtp_capture_attempts": [{"start": "1790000000.8", "end": "1790000001.1", "exit_status": 0,
                                       "path": self.pcap.name, "log": self.log.name}],
        }
        self.meta = {
            "engines": {"rtpengine": [{"local_pid": 91, "start_ticks": 42,
                                       "tasks": [{"local_tid": 100, "start_ticks": 43}]}]},
            "clock": "mono", "relay_ports": {"91": 22252},
            "tasks": [{"local_tid": 100, "host_tid": 84866, "comm": "poller", "start_ticks": 43,
                       "process_pid": 91, "role": "rtpengine", "ng_port": 22252}],
            "overruns": {"cpu20": {"overrun": 0, "commit_overrun": 0, "dropped_events": 0}},
            "anchors": [{"mono_start_ns": value, "mono_end_ns": value, "wall_ns": OFFSET + value}
                        for value in (800_000_000, 950_000_000, 1_100_000_000)],
            "tracing_start_ns": 800_000_000, "tracing_end_ns": 1_100_000_000,
        }

    def write(self, *, published=1, overflow=0, tid=100, drops=0, capacity=BUFFER_CAPACITY):
        contents = bytes.fromhex("4d3cb2a1") + struct.pack("<HHIIII", 2, 4, 0, 0, 65535, 1)
        for at, data in self.records:
            seconds, fraction = divmod(OFFSET + at, 10**9)
            contents += struct.pack("<IIII", seconds, fraction, len(data), len(data)) + data
        self.pcap.write_bytes(contents)
        self.log.write_text(f"{len(self.records)} packets captured\n{drops} packets dropped by kernel\n")
        body = b"".join(BUFFER_RECORD.pack(before, after, OFFSET + after, tid, 9, published,
                                          stage, 0, port, RTP, bytes(4))
                        for before, after, stage, port in self.events)
        self.buffer.write_bytes(BUFFER_HEADER.pack(BUFFER_MAGIC, 1, BUFFER_RECORD.size, capacity,
                                                  len(self.events), overflow, 0)
                                + body + bytes((capacity - len(self.events)) * BUFFER_RECORD.size))
        self.result["rtp_samples"][0]["capture_file"] = {
            "path": self.pcap.name, "bytes": len(contents), "sha256": digest(self.pcap),
        }
        self.result["bridge_udp_stage"]["events_sha256"] = digest(self.buffer)
        self.result_path.write_text(json.dumps(self.result), encoding="utf-8")
        self.meta_path.write_text(json.dumps(self.meta), encoding="utf-8")

    def test_c1000_cannot_use_the_historical_unmarked_profile(self):
        self.result["parameters"]["target_calls"] = 1000
        self.write()
        with self.assertRaisesRegex(ValueError, "perfil diagnóstico Bridge c1000"):
            audit(self.directory)

    def test_c1000_requires_sealed_native_evidence_and_both_observers(self):
        bridge = self.directory / "bridge"
        bridge.mkdir()
        result_path = bridge / "result.json"
        arm = {"profile": "bridge-c1000", "buffer_capacity": 131072,
               "arm_start_monotonic_ns": 100, "arm_end_monotonic_ns": 1_700_000_100}
        start = 1_790_000_000
        self.result.update(
            machine="ryzen-wsl2-native", p4={"daemons": [{}] * 4}, rtp_samples=[{"packet_cap": 1_200_000}] * 3,
            parameters={"target_calls": 1000, "window_s": 120, "caps": 10, "shard_count": 8,
                        "sbc_cpus": [16, 18, 20, 22]},
            window={"start_epoch": start, "end_epoch": start + 120},
        )
        result_path.write_text(json.dumps(self.result, sort_keys=True))
        (bridge / "manifest.sha256").write_text(f"{digest(result_path)}  result.json\n")
        (self.directory / "native-inputs.txt").write_text(
            "udp_stage_diagnostic 1\nudp_stage_profile bridge-c1000\n")
        samples = [datetime.fromtimestamp(start + second, timezone.utc).isoformat()
                   for second in range(-5, 126, 5)]
        (self.directory / "native-host-observations.tsv").write_text(
            "".join(f"{stamp}\tquiet\t\n" for stamp in samples))
        with self.assertRaisesRegex(ValueError, "observação do host ausente"):
            verify_c1000_profile(bridge, self.result, arm)
        (self.directory / "native-external-host-observations.tsv").write_text(
            "".join(f"{stamp}\tquiet\t\twindows+other-wsl\n" for stamp in samples))
        verify_c1000_profile(bridge, self.result, arm)
        with self.assertRaisesRegex(ValueError, "perfil diagnóstico Bridge c1000"):
            verify_c1000_profile(bridge, self.result, {**arm, "buffer_capacity": 8192})
        result_path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "diverge do manifesto"):
            verify_c1000_profile(bridge, self.result, arm)

    def test_largest_active_gap_excludes_guard_and_idle_intervals(self):
        end = 120_000_000
        wires = {
            ("send", LOCAL, RTP): [P4WirePacket(ns * 1_000_000, frame, PEER)
                                   for ns, frame in ((5, 1), (15, 2), (65, 3), (100, 6))],
            ("recv", LOCAL, RTP): [P4WirePacket(ns * 1_000_000, frame, PEER)
                                   for ns, frame in ((8, 7), (65, 4), (66, 5))],
        }
        gap = longest_active_egress_gap(wires, (0, end))
        self.assertEqual(gap["duration_ns"], 35_000_000)
        self.assertEqual(gap["egress_pcap_records"], [3, 6])
        self.assertEqual(gap["ingress_packets"], 1)

    def test_gap_counts_other_egress_only_inside_same_capture_interval(self):
        self.records = [
            (910_000_000, frame(RELAY, PEER, LOCAL + 20, 20000)),
            (920_000_000, frame(PEER, RELAY, 20000, LOCAL)),
            (930_000_000, frame(RELAY, PEER, LOCAL + 21, 20000)),
            (950_000_000, frame(RELAY, PEER, LOCAL + 22, 20000)),
        ]
        self.write()
        gap = {"realtime_ns": [OFFSET + 910_000_000, OFFSET + 950_000_000]}
        self.assertEqual(egress_from_other_daemons(self.pcap, self.result["p4"]["daemons"], gap), {22253: 1})

    def test_c1000_correlation_marks_gap_with_missing_ready_wait(self):
        hashes = {name: name for name in ("result.json", "rtp_sample.pcap", "bridge-sched-meta.json")}
        packet = {"host_tid": 7, "ingress_realtime_ns": 120, "recv_enter_monotonic_ns": 40,
                  "recv_return_monotonic_ns": 50}
        gap = {"longest_ingress_to_recv_return": [packet], "duration_ns": 20}
        udp = {"status": "PASS", "scope": "first_bridge_p4_pcma_window_ng22252", "ng_port": 22252,
               "inputs_sha256": hashes, "diagnostic_profile": "bridge-c1000",
               "trace_payload_window_monotonic_ns": [0, 100], "trace_clock_uncertainty_ns": [1, 1],
               "wall_clock_offset_ns": [100, 100], "longest_unique_ingress_to_recv_return": [packet],
               "longest_active_egress_gap": gap}
        window = {"status": "PASS", "window_host_monotonic_ns": [0, 100],
                  "window_boundary_uncertainty_ns": [1, 1], "cpu_occupancy": {"poller_longest_waits": []}}
        sched = {"inputs_sha256": hashes, "windows": {"first_rtp_sample": window}}
        report = correlate(udp, sched)
        self.assertEqual(report["longest_active_egress_gap"]["packets_without_wait"], 1)
        self.assertFalse(report["capacity_eligible"])
        wait = {"host_tid": 7, "ng_port": 22252, "window_clipped": False, "window_monotonic_ns": [30, 40]}
        window["cpu_occupancy"]["poller_longest_waits"].append(wait)
        report = correlate(udp, sched)
        row, = report["longest_active_egress_gap"]["packets_with_wait"]
        self.assertEqual(row["overlap_lower_bound_ns"], 10)

    def test_accepts_larger_sealed_buffer_only_with_matching_manifest(self):
        self.write(capacity=131072)
        with self.assertRaisesRegex(ValueError, "cabeçalho"):
            audit(self.directory)
        self.result["bridge_udp_stage"]["buffer_capacity"] = 131072
        self.write(capacity=131072)
        self.assertEqual(audit(self.directory)["event_buffer"]["capacity"], 131072)

    def test_rejects_manifest_capacity_outside_supported_range(self):
        for capacity in (8191, 131073):
            with self.subTest(capacity=capacity):
                self.result["bridge_udp_stage"]["buffer_capacity"] = capacity
                self.write()
                with self.assertRaisesRegex(ValueError, "buffer_capacity|acima do limite"):
                    audit(self.directory)

    def test_rejects_truncation_and_nonzero_tail_at_larger_capacity(self):
        arm = self.result["bridge_udp_stage"]
        arm["buffer_capacity"] = 131072
        for damage in ("truncate", "unreserved"):
            with self.subTest(damage=damage):
                self.write(capacity=131072)
                with self.buffer.open("r+b") as stream:
                    stream.seek(-1, 2)
                    if damage == "truncate":
                        stream.truncate()
                    else:
                        stream.write(b"\x01")
                with self.assertRaisesRegex(ValueError, "truncado ou com dados"):
                    event_observations(self.buffer, arm, range(LOCAL, LOCAL + 20))

    def test_reconciles_repeated_identity_without_ambiguous_latency(self):
        self.write()
        report = audit(self.directory)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["tid_mapping"][0]["host_tid"], 84866)
        self.assertEqual(report["stages"]["recv"]["interior_repeated_identity_matched"], 2)
        self.assertEqual(report["stages"]["recv"]["wire_outside_interior_unpaired"], 1)
        self.assertEqual(report["stages"]["recv"]["events_outside_interior_unpaired"], 1)
        self.assertNotIn("ingress_to_recv_return", report["delays_ns"])
        self.assertEqual(report["delays_ns"]["send_entry_to_egress"]["samples"], 2)

    def test_tracks_unique_payload_between_shard_peers_and_reports_times(self):
        self.records = [(920_000_000, frame(PEER, RELAY, 20000, LOCAL)),
                        (923_000_000, frame(RELAY, "192.168.56.152", LOCAL + 2, 20010))]
        self.events = [(921_100_000, 921_200_000, 1, LOCAL),
                       (922_990_000, 923_010_000, 2, LOCAL + 2)]
        self.write()
        report = audit(self.directory)
        self.assertEqual(report["unique_payload_pipeline"]["measured"], 1)
        self.assertEqual(report["delays_ns"]["recv_return_to_send_entry"]["p99"], 1_790_000)
        worst, = report["longest_unique_ingress_to_recv_return"]
        self.assertEqual(worst["recv_return_monotonic_ns"], 921_200_000)
        self.assertEqual(worst["ingress_realtime_ns"], OFFSET + 920_000_000)
        self.assertEqual(worst["host_tid"], 84866)

    def test_rejects_missing_and_extra_interior_events(self):
        fixtures = [self.events[:2] + self.events[3:], self.events + [(940_000_000, 940_010_000, 1, LOCAL)]]
        for events in fixtures:
            with self.subTest(events=len(events)):
                self.events = events
                self.write()
                with self.assertRaisesRegex(ValueError, "divergem no interior"):
                    audit(self.directory)

    def test_rejects_wrong_local_port(self):
        self.events[0] = (*self.events[0][:3], LOCAL + 1)
        self.write()
        with self.assertRaisesRegex(ValueError, "divergem no interior"):
            audit(self.directory)

    def test_rejects_wrong_send_clock_order(self):
        self.events[1] = (920_000_000, 920_010_000, 2, LOCAL + 2)
        self.write()
        with self.assertRaisesRegex(ValueError, "divergem no interior"):
            audit(self.directory)

    def test_rejects_arm_covering_inner_but_not_full_useful_window(self):
        self.result["bridge_udp_stage"]["arm_start_monotonic_ns"] = 905_000_000
        self.write()
        with self.assertRaisesRegex(ValueError, "não cobre toda"):
            audit(self.directory)

    def test_rejects_ambiguous_relay_generation_and_unbound_tid(self):
        arm = self.result["bridge_udp_stage"]
        arm["relay_start_ticks"] += 1
        self.write()
        with self.assertRaisesRegex(ValueError, "identidade do daemon"):
            audit(self.directory)
        arm["relay_start_ticks"] -= 1
        self.write(tid=101)
        with self.assertRaisesRegex(ValueError, "TID observado"):
            audit(self.directory)

    def test_rejects_capture_drop_event_overflow_or_unpublished_slot(self):
        for options, error in (({"drops": 1}, "tcpdump"), ({"overflow": 1}, "perdas"),
                               ({"published": 0}, "evento inválido")):
            with self.subTest(options=options):
                self.write(**options)
                with self.assertRaisesRegex(ValueError, error):
                    audit(self.directory)

    def test_rejects_stale_pcap_and_malformed_trace_clock(self):
        self.write()
        pristine = self.pcap.read_bytes()
        self.pcap.write_bytes(pristine[:-1] + b"q")
        with self.assertRaisesRegex(ValueError, "SHA-256 da amostra"):
            audit(self.directory)
        self.meta = deepcopy(self.meta)
        self.meta["tracing_end_ns"] = 990_000_000
        self.write()
        with self.assertRaisesRegex(ValueError, "não cobre a janela"):
            audit(self.directory)


if __name__ == "__main__":
    unittest.main()
