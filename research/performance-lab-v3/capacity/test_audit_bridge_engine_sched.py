from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_bridge_engine_sched import anchors_covering_capture, bounded_coverage, first_rtp_window, verify_roster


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
