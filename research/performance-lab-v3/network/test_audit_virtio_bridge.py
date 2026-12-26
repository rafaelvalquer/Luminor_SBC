from dataclasses import asdict
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import audit_virtio_bridge as bridge
import audit_pcma_payload as pcma
from sip_analysis import SipMessage
from virtio_bridge_host import (
    DRAIN_PROFILE, SHARDED_DRAIN_PROFILE, SHARDED_PROFILE, LOADS, prepare, recorded_load, recorded_shards, shard_plan,
)


class VirtioBridgeAuditTest(unittest.TestCase):
    def test_sharded_drain_preserves_media_duration_and_stagger(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            stage = root / "stage"
            with patch("virtio_bridge_host.compile_sbc_config"), patch("virtio_bridge_host.digest", return_value="stub"):
                prepare(root, stage, root / "runtime", SHARDED_DRAIN_PROFILE)
            guest = json.loads((stage / "load.json").read_text())
            self.assertEqual(guest["call_ms"], 12960)
            self.assertEqual(guest["expected_calls"], 480)
            self.assertEqual(guest["shards"], shard_plan(LOADS[SHARDED_PROFILE]))
            self.assertEqual(recorded_shards(root), guest["shards"])
            for role in ("uac", "uas"):
                self.assertEqual((stage / f"{role}.alaw").stat().st_size, 640 * 160)
                self.assertEqual(len(list(stage.glob(f"{role}_*.xml"))), 4)
            inputs = root / "bridge-inputs.json"
            stale = json.loads(inputs.read_text())
            stale["rtp_quiet_ms"] = 80
            inputs.write_text(json.dumps(stale))
            with self.assertRaisesRegex(ValueError, "drenagem RTP por shard"):
                recorded_load(root)

    def test_media_cannot_be_swapped_between_dialogues_of_one_shard(self):
        def sdp(ip, port):
            return f"c=IN IP4 {ip}\r\nm=audio {port} RTP/AVP 8\r\n".encode()

        cycles = {}
        records = []
        for index in range(2):
            offset = index * 2
            cycles[bytes([index])] = [
                (1, 1.1, {b"sdp": sdp(bridge.UAC_IP, 21000 + offset)},
                 {b"sdp": sdp(bridge.SBC_IP, 12000 + offset)}),
                (1.2, 1.3, {b"sdp": sdp(bridge.UAS_IP, 25140 + offset)},
                 {b"sdp": sdp(bridge.SBC_IP, 12004 + offset)}),
                (3, 3.1, {}, {}),
            ]
            payload = struct.pack("!BBHII", 0x80, 8, 1, 160, index + 10) + b"A" * 160
            records += [
                (2, (bridge.UAC_IP, bridge.SBC_IP, 21000 + offset, 12004 + offset, payload, 172), 1),
                (2.1, (bridge.SBC_IP, bridge.UAS_IP, 12002 - offset, 25142 - offset, payload, 172), 1),
            ]
        with patch.object(pcma, "_iter_pcap", return_value=records), patch.object(
            pcma, "_ipv4_udp", side_effect=lambda packet, _: packet
        ):
            row = pcma.audit(Path("fixture.pcap"), [{"uac_ip": bridge.UAC_IP, "uas_ip": bridge.UAS_IP}],
                             packet_owner=bridge.negotiated_media_owner(cycles))[0]
        self.assertEqual((row["matched"], row["ingress_only"], row["egress_only"]), (0, 2, 2))

    def test_sustained_stagger_detects_cohorts_which_sync_after_start(self):
        shards = shard_plan(LOADS[SHARDED_PROFILE])
        starts = [[(400 * ordinal + row["offset_ms"]) / 1000 for ordinal in range(120)] for row in shards]
        self.assertEqual(bridge.sustained_stagger(starts, (18.1, 48.1), shards)["complete_cohorts"], 74)
        synchronized = [[times[0], *starts[0][1:]] for times in starts]
        with self.assertRaisesRegex(ValueError, "fases SIPp"):
            bridge.sustained_stagger(synchronized, (18.1, 48.1), shards)

    def test_four_shards_use_veth_ports_and_stagger(self):
        load = LOADS[SHARDED_PROFILE]
        shards = shard_plan(load)
        self.assertEqual([(row["uac_ip"], row["uas_ip"], row["called_number"]) for row in shards], [
            ("192.168.56.10", "192.168.56.30", "7000"),
            ("192.168.56.101", "192.168.56.151", "7001"),
            ("192.168.56.102", "192.168.56.152", "7002"),
            ("192.168.56.103", "192.168.56.153", "7003"),
        ])
        self.assertEqual([(row["calls"], row["period_ms"], row["offset_ms"]) for row in shards],
                         [(120, 400, offset) for offset in (0, 100, 200, 300)])
        self.assertEqual([shards[0][key] for key in ("uac_rtp_min", "uac_rtp_max", "uas_rtp_min", "uas_rtp_max")],
                         [21000, 25128, 25228, 29356])
        self.assertEqual(bridge.check_phases([1000, 1100, 1200, 1300], shards, 25), [0, 100, 200, 300])
        with self.assertRaisesRegex(ValueError, "fases SIPp divergentes"):
            bridge.check_phases([1000, 1001, 1002, 1003], shards, 25)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = root / "bridge-inputs.json"
            plan = {**asdict(load), "load_profile": SHARDED_PROFILE, "shards": shards}
            inputs.write_text(json.dumps(plan))
            self.assertEqual(recorded_shards(root), shards)
            shards[0]["uas_ip"] = shards[1]["uas_ip"]
            inputs.write_text(json.dumps(plan))
            with self.assertRaisesRegex(ValueError, "manifesto de shards"):
                recorded_shards(root)

    def test_archived_c10_without_profile_still_replays(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "bridge-inputs.json").write_text(json.dumps(asdict(LOADS["c10"])))
            self.assertEqual(recorded_load(root), ("c10", LOADS["c10"]))

    def test_c128_requires_consistent_recorded_window(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = root / "bridge-inputs.json"
            recorded = {**asdict(LOADS["c128"]), "load_profile": "c128"}
            inputs.write_text(json.dumps(recorded))
            self.assertEqual(recorded_load(root), ("c128", LOADS["c128"]))
            inputs.write_text(json.dumps({**recorded, "window_seconds": 60}))
            with self.assertRaisesRegex(ValueError, "perfil Bridge VirtIO divergente"):
                recorded_load(root)

    def test_drain_replay_requires_recorded_interval(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = root / "bridge-inputs.json"
            recorded = {**asdict(LOADS[DRAIN_PROFILE]), "load_profile": DRAIN_PROFILE}
            for milliseconds in (80, 160):
                inputs.write_text(json.dumps({**recorded, "rtp_quiet_ms": milliseconds}))
                self.assertEqual(recorded_load(root), (DRAIN_PROFILE, LOADS[DRAIN_PROFILE]))
            inputs.write_text(json.dumps({**recorded, "rtp_quiet_ms": 0}))
            with self.assertRaisesRegex(ValueError, "intervalo de drenagem RTP"):
                recorded_load(root)

    def test_c128_rejects_underfilled_and_intermittent_load(self):
        wire = {
            "attempts_total": 480, "established_total": 480, "completed_total": 480,
            "caps_observed": 10, "active_calls": {"avg": 116, "min": 116},
        }
        frames = [self.sip(1, "INVITE", 1, tag=None)]
        with patch.object(bridge, "recorded_load", return_value=("c128", LOADS["c128"])), patch.object(
            bridge.sip_analysis, "read_messages", return_value=frames
        ), patch.object(bridge.sip_analysis, "analyze_leg", return_value=wire), patch.object(
            bridge, "data", return_value={"uac_exit": 0, "uas_exit": 0}
        ), patch.object(bridge, "parse_sipp_csv", return_value={"successful_cumulative": 480, "failed_cumulative": 0}), patch.object(
            bridge, "sip_dialogues", return_value=480
        ):
            with self.assertRaisesRegex(ValueError, "carga ou ciclo SIP"):
                bridge.verify_load(Path("."), Path("fixture.pcap"))
            wire["active_calls"] = {"avg": 128, "min": 110}
            with self.assertRaisesRegex(ValueError, "carga ou ciclo SIP"):
                bridge.verify_load(Path("."), Path("fixture.pcap"))
            wire["active_calls"] = {"avg": 128, "min": 127}
            window, _, _ = bridge.verify_load(Path("."), Path("fixture.pcap"))
            self.assertEqual(window, (18.8, 48.8))

    def sip(self, at, method, sequence, response=False, tag="callee", branch=None):
        caller, callee = bridge.UAC_IP, bridge.SBC_IP
        return SipMessage(
            at, callee if response else caller, caller if response else callee, 5060, 5060,
            "response" if response else "request", None if response else method,
            200 if response else None, "call", sequence, method, "caller", tag,
            branch if branch is not None else "b" + str(sequence), 100,
        )

    def test_sip_requires_ack_and_matching_cseq_and_tags(self):
        messages = [
            self.sip(1, "INVITE", 1, tag=None),
            self.sip(2, "INVITE", 1, response=True),
            self.sip(3, "ACK", 1),
            self.sip(4, "BYE", 2),
            self.sip(5, "BYE", 2, response=True),
        ]
        self.assertEqual(bridge.sip_dialogues(messages, bridge.UAC_IP, bridge.SBC_IP), 1)
        self.assertEqual(bridge.sip_dialogues(messages[:2] + messages[3:], bridge.UAC_IP, bridge.SBC_IP), 0)
        messages[-1] = self.sip(5, "BYE", 3, response=True, branch="b2")
        self.assertEqual(bridge.sip_dialogues(messages, bridge.UAC_IP, bridge.SBC_IP), 0)

    def ng_trace(self, commands, expected_records=None):
        frames = []
        host = "127.0.0.1"
        for seq, op in enumerate(commands):
            local_port, cookie = 30000 + seq, f"cookie{seq}".encode()
            request = cookie, {b"command": op, b"call-id": b"session"}
            response = cookie, {b"result": b"ok"}
            frames.append((seq * 2, (host, host, local_port, 2223, request, 0), 1))
            frames.append((seq * 2 + 1, (host, host, 2223, local_port, response, 0), 1))
        with patch.object(bridge, "_iter_pcap", return_value=iter(frames)), patch.object(
            bridge, "_ipv4_udp", side_effect=lambda frame, _: frame
        ), patch.object(bridge, "read_ng", side_effect=lambda payload: payload):
            return bridge.ng_dialogues(Path("fixture.pcap"), expected_records=expected_records)

    def test_ng_rejects_out_of_order_lifecycle_for_the_same_call(self):
        self.assertEqual(list(self.ng_trace((b"offer", b"answer", b"delete"))), [b"session"])
        with self.assertRaisesRegex(ValueError, "fora de ordem"):
            self.ng_trace((b"offer", b"delete", b"answer"))

    def test_ng_requires_the_full_pcap_when_the_log_count_is_supplied(self):
        lifecycle = (b"offer", b"answer", b"delete")
        self.assertEqual(list(self.ng_trace(lifecycle, expected_records=6)), [b"session"])
        with self.assertRaisesRegex(ValueError, "contagem do PCAP NG"):
            self.ng_trace(lifecycle, expected_records=7)

    def test_tail_is_excluded_only_after_the_last_allocation_delete(self):
        def sdp(ip, port):
            return f"c=IN IP4 {ip}\r\nm=audio {port} RTP/AVP 8\r\n".encode()

        def cycle(start, finish):
            return [
                (start, start + .1, {b"sdp": sdp(bridge.UAC_IP, 21000)}, {b"sdp": sdp(bridge.SBC_IP, 12000)}),
                (start + .2, start + .3, {b"sdp": sdp(bridge.UAS_IP, 25140)}, {b"sdp": sdp(bridge.SBC_IP, 12002)}),
                (finish - .1, finish, {}, {}),
            ]

        closed = bridge.closed_ingress({b"first": cycle(1, 3), b"second": cycle(4, 6)})
        flow = bridge.UAC_IP, 21000, bridge.SBC_IP, 12002
        self.assertIsNone(closed(flow, 2.99))
        self.assertAlmostEqual(closed(flow, 3.02), 20)
        self.assertIsNone(closed(flow, 4.5))
        self.assertIsNone(closed((bridge.UAC_IP, 21002, bridge.SBC_IP, 12002), 6.02))
