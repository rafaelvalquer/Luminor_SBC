from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audit_clock_lifecycle import BEGIN, END, epoch_from_pcap_ns, lifecycle_datagrams, media_replay, replay, reuse_wire_report, sip_setup, split_rc1_startup
from audit_clock_lifecycle import passive_clock_profile, passive_clock_proof
from protocol_canary import Datagram


class ClockLifecycleTest(unittest.TestCase):
    def test_rc1_startup_refusal_requires_exact_transaction_and_no_offer(self):
        source, sbc = "192.168.56.10", "192.168.56.20"
        uri = b"sip:7000@192.168.56.20:5060"
        common = b"Via: SIP/2.0/UDP 192.168.56.10:5060;branch=z9hG4bKone\r\nCall-ID: rc1\r\n"
        to = b"To: <" + uri + b">;tag=closed\r\n"
        invite = Datagram(source, sbc, 5060, 5060, b"INVITE " + uri + b" SIP/2.0\r\n" +
                          common + b"CSeq: 1 INVITE\r\n\r\nm=audio 23000 RTP/AVP 18\r\n")
        reply = Datagram(sbc, source, 5060, 5060,
                         b"SIP/2.0 503 RC.1 Admission Closed\r\n" + common + to + b"CSeq: 1 INVITE\r\n\r\n")
        ack = Datagram(source, sbc, 5060, 5060, b"ACK " + uri + b" SIP/2.0\r\n" +
                       common + to + b"CSeq: 1 ACK\r\n\r\n")
        launch = Datagram(source, sbc, 5060, 5060, b"INVITE load")
        offer = Datagram("127.0.0.1", "127.0.0.1", 33333, 22250, b"abc d7:command5:offere")
        records = [(0, invite), (1, reply), (2, ack), (3, launch)]
        with patch("audit_clock_lifecycle.parse_udp", side_effect=lambda frame: frame):
            load, proof = split_rc1_startup(records, (22250,), source, "7000")
            self.assertEqual(load, [(3, launch)])
            self.assertEqual(proof["sip_datagrams"], 3)
            with self.assertRaisesRegex(ValueError, "OFFER NG"):
                split_rc1_startup([*records[:2], (1, offer), *records[2:]], (22250,), source, "7000")

    def test_passive_profile_rejects_unbound_or_duplicate_manifest(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            marker = "clock_control_profile passive-c2000\nclock_control_tap ETH_P_ALL\n"
            manifest = root / "native-inputs.txt"
            result = {"clock_control_profile": "passive-c2000"}
            self.assertFalse(passive_clock_profile(root, {}))
            with self.assertRaisesRegex(ValueError, "manifesto nativo"):
                passive_clock_profile(root, result)
            manifest.write_text(marker + marker)
            with self.assertRaisesRegex(ValueError, "manifesto nativo"):
                passive_clock_profile(root, result)
            manifest.write_text(marker)
            with self.assertRaisesRegex(ValueError, "manifesto nativo"):
                passive_clock_profile(root, {})

    def test_passive_clock_binds_collector_and_current_capture_hashes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            control = root / "clock-control"
            control.mkdir()
            result = {"clock_control_profile": "passive-c2000"}
            collector = {"tap_protocol": "ETH_P_ALL", "timestamp": "bpf_ktime_get_ns", "packet_ignore_outgoing": True,
                         "build_definitions": ["-DFULL_DATAGRAM", "-DCONTROL_ONLY", "-DEARLY_INGRESS_TAP_EXPERIMENT"]}
            hashes = {"wall.pcap": "pcap", "monotonic.bin": "bpf", "tcpdump.log": "log"}
            protocol = {"status": "PASS", "collector": collector, "inputs_sha256": hashes}
            path = control / "collector.json"
            path.write_text(json.dumps(collector))
            (control / "protocol-report.json").write_text(json.dumps(protocol))
            proof = passive_clock_proof(root, result, hashes)
            self.assertFalse(proof["capacity_eligible"])
            self.assertEqual(proof["collector_sha256"], sha256(path.read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError, "hashes de controle"):
                passive_clock_proof(root, result, {**hashes, "wall.pcap": "mismatch"})
            path.write_text(json.dumps({**collector, "tap_protocol": "ETH_P_IP"}))
            with self.assertRaisesRegex(ValueError, "ETH_P_ALL"):
                passive_clock_proof(root, result, hashes)

    def test_control_diagnostic_requires_original_capture_and_excludes_other_gates(self):
        invalid = ({}, {"bind_original": True, "include_media": True},
                   {"bind_original": True, "verify_cdr": True},
                   {"bind_original": True, "validate_payload": True},
                   {"bind_original": True, "wire_report": Path("wire.json")})
        for options in invalid:
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "uso exclusivo de SIP/NG"):
                replay(Path("inexistente"), control_diagnostic=True, **options)

    def test_cdr_replay_requires_binding_to_original_capture(self):
        with self.assertRaisesRegex(ValueError, "vínculo com o PCAP original"):
            replay(Path("inexistente"), verify_cdr=True)

    def test_sidecar_epoch_matches_fractional_conversion_of_pcap_parser(self):
        timestamp = 1_798_579_000_000_002_000
        self.assertEqual(epoch_from_pcap_ns(timestamp), 1_798_579_000.000002)
        self.assertNotEqual(epoch_from_pcap_ns(timestamp), timestamp / 1e9)

    def test_wire_reuse_requires_identical_projected_dialogues_and_input_hashes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "wire.out"
            session = {"ng_port": 22250, "offered": 1.0, "deleted": 2.0, "first_bye": 1.5}
            result = {"p4": {"wire": {"media_sessions": [session]}}, "capture_file": {"sha256": "control"}}
            recorder = {"recorder.json": "recording"}
            report = {"status": "PASS", "scope": "p4_bridge_wire_rtp_headers_only", "codec": "PCMA",
                      "records": 10, "window_epoch": [1.0, 2.0],
                      "inputs_sha256": {"bridge": {"capture.pcap": "control", "result.json": "result"},
                                        "recorder": recorder}}
            path.write_text(json.dumps(report))
            projected = {(22250, 2.0): {**session, "bye_frames": [2, 3]}}
            marker_frames = {BEGIN: b"ethernet-begin", END: b"ethernet-end"}

            def reuse(count=10, frames=marker_frames):
                return reuse_wire_report(root, result, projected, (1.0, 2.0), count, recorder, "PCMA", path, frames)

            with patch("audit_clock_lifecycle.digest", return_value="result"):
                self.assertIsNone(reuse())  # Relatório histórico sem vínculo dos quadros.
                report["recorder_marker_identity"] = {
                    name.decode(): {"linktype": 1, "sha256": sha256(frame).hexdigest()}
                    for name, frame in marker_frames.items()
                }
                path.write_text(json.dumps(report))
                self.assertEqual(reuse(), (report, sha256(path.read_bytes()).hexdigest()))
                projected[(22250, 2.0)]["offered"] = 1.000001
                self.assertIsNone(reuse())
                projected[(22250, 2.0)]["offered"] = session["offered"]
                with self.assertRaisesRegex(ValueError, "diverge dos insumos"):
                    reuse(count=11)
                with self.assertRaisesRegex(ValueError, "bytes ou enlace"):
                    reuse(frames={**marker_frames, BEGIN: b"another-ethernet-frame"})
                report["recorder_marker_identity"][END.decode()]["linktype"] = 113
                path.write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, "bytes ou enlace"):
                    reuse()
                projected[(22250, 2.0)]["first_bye"] = 1.6
                self.assertIsNone(reuse())

    def test_sip_setup_filters_the_cohort_without_losing_monotonic_delays(self):
        inbound = Datagram("192.168.56.10", "192.168.56.20", 5060, 5060, b"a")
        answered_inbound = Datagram(inbound.dst, inbound.src, 5060, 5060, b"b")
        outbound = Datagram("192.168.56.20", "192.168.56.30", 5060, 5060, b"c")
        answered_outbound = Datagram(outbound.dst, outbound.src, 5060, 5060, b"d")
        packets = [inbound, outbound, answered_outbound, answered_inbound] * 2
        times = (100, 200, 400, 500, 1000, 1100, 1800, 2000)
        sip = [(b"a", 1, b"INVITE", None), (b"b", 1, b"INVITE", None),
               (b"b", 1, b"INVITE", 200), (b"a", 1, b"INVITE", 200),
               (b"c", 1, b"INVITE", None), (b"d", 1, b"INVITE", None),
               (b"d", 1, b"INVITE", 200), (b"c", 1, b"INVITE", 200)]
        with patch("audit_clock_lifecycle.parse_udp", side_effect=packets), \
             patch("audit_clock_lifecycle.parser_sip", side_effect=sip):
            result = sip_setup(list(zip(times, [b"frame"] * len(times))), 2, invite_ticks={100, 200})
        self.assertEqual(result["inbound"]["p99_ms"], 400 / 1e6)
        self.assertEqual(result["outbound"]["p99_ms"], 200 / 1e6)

    def test_capture_binding_preserves_retransmission_counts_and_excludes_ng_probes(self):
        request = Datagram("127.0.0.1", "127.0.0.1", 33333, 22250, b"abc d7:command5:offere")
        reply = Datagram("127.0.0.1", "127.0.0.1", 22250, 33333, b"abc d6:result2:oke")
        ping = Datagram("127.0.0.1", "127.0.0.1", 33333, 22250, b"probe d7:command4:pinge")
        pong = Datagram("127.0.0.1", "127.0.0.1", 22250, 33333, b"probe d6:result4:ponge")
        sip = Datagram("192.168.56.10", "192.168.56.20", 5060, 5060, b"INVITE")
        original = lifecycle_datagrams([sip, sip, request, reply, ping, pong], {22250})
        recorded = lifecycle_datagrams([reply, request, sip, sip], {22250})
        self.assertEqual(original, recorded)
        self.assertEqual({name: values.total() for name, values in original.items()},
                         {"sip": 2, "ng_requests": 1, "ng_replies": 1})
        self.assertNotEqual(original, lifecycle_datagrams([sip, request, reply], {22250}))

    def test_media_anchors_use_exact_bye_frames_when_sip_timestamps_tie(self):
        frames = (b"begin", b"offer", b"answer", b"bye-1", b"bye-other-shard", b"bye-2",
                  b"delete", b"delete-reply", b"bye-reply-1", b"bye-reply-other-shard", b"bye-reply-2", b"end")
        ticks = (1000, 1100, 1200, 1300, 1300, 1400, 1500, 1600, 1700, 1700, 1800, 2000)
        wall = (1_000_000_000, 1_100_000_000, 1_200_000_000, 1_300_000_000, 1_350_000_000,
                1_400_000_000, 1_500_000_000, 1_600_000_000, 1_900_000_000, 1_950_000_000,
                1_800_000_000, 2_000_000_000)
        result = {"window": {"start_epoch": 1, "end_epoch": 2}, "schedule": {}}
        session = {"ng_port": 22250, "caller": ("192.168.56.10", 10000), "callee": ("192.168.56.30", 10002),
                   "offer": ("192.168.56.20", 32000), "answer": ("192.168.56.20", 32002),
                   "offered": 100e-9, "answered": 200e-9, "delete_request": 500e-9, "deleted": 600e-9,
                   "bye_frames": (4, 6), "bye_reply_frames": (9, 11)}
        with (patch("audit_clock_lifecycle.pcap_records", return_value=list(zip(wall, frames))),
              patch("audit_clock_lifecycle.reconcile", return_value={"differences": []}),
              patch("audit_clock_lifecycle.recorder_evidence", return_value=(2, {}, (1, 2), Path("rtp.pcap"))),
              patch("audit_clock_lifecycle.audit_headers",
                    return_value={"status": "PASS", "recorder_marker_epochs": [1.0, 2.0]}) as audit):
            proof = media_replay(Path("run"), result, Path("clock"), list(zip(ticks, frames)), 1000, [session], "PCMA")
            audit.return_value = {"status": "PASS", "recorder_marker_epochs": [float("nan"), 2.0]}
            with self.assertRaisesRegex(ValueError, "Marcadores da captura RTP"):
                media_replay(Path("run"), result, Path("clock"), list(zip(ticks, frames)), 1000, [session], "PCMA")
        projected = audit.call_args.args[1][22250, 1.6]
        self.assertEqual(projected["first_bye"], 1.3)
        self.assertEqual(projected["closed"], 2.15)
        self.assertEqual(proof["status"], "PASS")
