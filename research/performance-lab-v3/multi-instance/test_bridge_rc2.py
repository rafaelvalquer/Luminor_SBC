from dataclasses import replace
from hashlib import sha256
import math
from pathlib import Path
from runpy import run_path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bridge_capture import Packet
from bridge_config import REPO, SBC_IP
from bridge_rc2 import (CODECS, FRAMES, FRAME_BYTES, FREQUENCIES, INITIAL_SEQUENCE, PAYLOAD_TYPES, STIMULUS_VERSION,
                        ToneMedia, capture_bytes, decode_track, fixture_frame, verify_media, verify_phase_plan)


FRACTION = run_path(str(REPO / "lab/sipp/check-pcma-tones.py"))["tone_fraction"]


def pcm(frequency):
    return [round(4000 * math.sin(math.tau * frequency * i / 8000)) for i in range(FRAMES * 160)]


def tones(samples, frequency):
    windows = [samples[start:start + 1600] for start in range(0, len(samples), 1600)]
    return len(windows), sum(FRACTION(window, frequency, sum(x*x for x in window)) >= 0.8 for window in windows)


def frame(packet, codec):
    header = struct.unpack_from("!BBHII", packet)
    side = CODECS.index(codec)
    if header[1] != PAYLOAD_TYPES[side] or len(packet[12:]) != FRAME_BYTES[side]:
        return None
    return header[2:], packet[12:]


def datagrams(side, tone):
    return [struct.pack("!BBHII", 0x80, PAYLOAD_TYPES[side], seq, seq * 160, 123)
            + bytes([tone]) * FRAME_BYTES[side] for seq in range(FRAMES)]


def fixture(*, foreign_tone=False):
    packets, lanes, flows = [], [], []
    for lane in range(2):
        endpoints, relays = [], []
        for side in range(len(CODECS)):
            local = [f"192.168.56.{10 + 20 * side + lane}", 21000 + 1000 * side]
            relay = [SBC_IP, 30000 + lane * 4 + side * 2]
            endpoints.append(local)
            relays.append(relay[1])
            tone = lane * 2 + side
            other_tone = lane * 2 + (1 - side)
            active = lane == 0
            tx = datagrams(side, tone) if active else []
            rx = datagrams(side, 3 if foreign_tone else other_tone) if active else []
            flows.append({"lane": lane, "side": side, "local": local, "relay": relay,
                          "tx_count": len(tx), "tx_sha256": capture_bytes(tx),
                          "rx_count": len(rx), "rx_sha256": capture_bytes(rx)})
            for idx, data in enumerate(tx):
                packets.append(Packet(10 + idx / 50, local[0], relay[0], local[1], relay[1], data))
            for idx, data in enumerate(rx):
                packets.append(Packet(10.005 + idx / 50, relay[0], local[0], relay[1], local[1], data))
        cycle = {"offer": {"endpoint": endpoints[0], "relay_port": relays[1]},
                 "answer": {"endpoint": endpoints[1], "relay_port": relays[0]}}
        lanes.append({"active": {"cycles": [cycle, {op: dict(binds) for op, binds in cycle.items()}],
                                 "bye_at": 20 if lane == 0 else 8,
                                 "delete_confirmed_at": 20.1 if lane == 0 else 8.1}})
    return packets, lanes, {"phases": [{"name": "after-bye", "start_epoch": 9.9, "end_epoch": 11.1, "flows": flows}]}


def phase_plan_fixture():
    lifecycle = []
    for index in range(2):
        cancel, offer, bye = 10 + index * 10, 30 + index * 10, 50 + index * 10
        lifecycle.append({
            "uac": f"lane{index}",
            "active": {"cycles": [{"ack_at": [2, 3]}, {"invite_at": offer, "answer_at": offer + 4,
                       "offer": {"confirmed_at": offer + 1}, "ack_at": [offer + 5, offer + 6]}],
                       "bye_at": bye, "delete_confirmed_at": bye + 2},
            "cancelled": {"invite_at": cancel, "cancel_at": cancel + 2, "delete_confirmed_at": cancel + 3,
                          "ack_at": [cancel + 3, cancel + 4], "legs": [{"cancel_ok_at": cancel + 2}]},
        })
    phases = [
        ("before-cancel", 4, 5), ("after-cancel-lane0", 15, 16), ("after-cancel-lane1", 25, 26),
        ("reoffer-pending-lane0", 32, 33), ("after-reoffer-lane0", 37, 38),
        ("reoffer-pending-lane1", 42, 43), ("after-reoffer-lane1", 47, 48),
        ("after-bye-lane0", 53, 54), ("after-bye-lane1", 63, 64),
    ]
    return [{"name": name, "start_epoch": start, "end_epoch": end} for name, start, end in phases], lifecycle


class MediaRC2Test(unittest.TestCase):
    def setUp(self):
        auditor = {"WINDOW": 1600, "rtp_frame": frame, "TONE_FRACTION": FRACTION, "tones": tones,
                   "longest_contiguous": lambda seq: [payload for _, payload in seq]
                   if all(next_key[:2] == (key[0] + 1, key[1] + 160)
                          for (key, _), (next_key, _) in zip(seq, seq[1:])) else [],
                   "decode": lambda _, payload: pcm(FREQUENCIES[payload[0]])}
        self.auditor = auditor
        mocked = patch("bridge_rc2.media_auditor", return_value=auditor)
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_checks_alive_dialogue_and_silent_retired_sockets(self):
        rows = verify_media(*fixture(), 21)[0]["flows"]
        self.assertEqual([row["rx_tone"]["frequency_hz"] for row in rows[:2]], [560, 440])
        self.assertTrue(all(row["silence_after_delete"] for row in rows[2:]))

    def test_binds_each_endpoint_to_the_relay_from_the_opposite_rewrite(self):
        packets, lanes, evidence = fixture()
        rows = verify_media(packets, lanes, evidence, 21)[0]["flows"]
        self.assertEqual([(row["local"], row["relay"]) for row in rows[:2]],
                         [(["192.168.56.10", 21000], [SBC_IP, 30000]),
                          (["192.168.56.30", 22000], [SBC_IP, 30002])])
        for operation in ("offer", "answer"):
            for field, wrong in (("endpoint", ["192.168.56.99", 29999]), ("relay_port", 30999)):
                with self.subTest(operation=operation, field=field):
                    _, altered, _ = fixture()
                    altered[0]["active"]["cycles"][1][operation][field] = wrong
                    with self.assertRaisesRegex(ValueError, "divergente do SDP/NG"):
                        verify_media(packets, altered, evidence, 21)

    def test_rejects_foreign_tone_even_with_consistent_socket_capture(self):
        with self.assertRaisesRegex(ValueError, "tom RC.2"):
            verify_media(*fixture(foreign_tone=True), 21)

    def test_rejects_wrong_relay_tuple_and_media_after_bye(self):
        packets, lanes, evidence = fixture()
        with self.assertRaisesRegex(ValueError, "tupla alheia"):
            verify_media([*packets[1:], replace(packets[0], dport=40000)], lanes, evidence, 21)
        with self.assertRaisesRegex(ValueError, "residual"):
            packet = Packet(10, SBC_IP, "192.168.56.11", 30004, 21000, datagrams(0, 2)[0])
            verify_media([*packets, packet], lanes, evidence, 21)

    def test_rejects_extra_copy_using_negotiated_relay_and_foreign_socket(self):
        packets, lanes, evidence = fixture()
        foreign = "192.168.56.99"
        ingress, egress = packets[0], packets[FRAMES]
        for clone in (replace(ingress, src=foreign, sport=29999), replace(egress, dst=foreign, dport=29999)):
            with self.subTest(clone=clone), self.assertRaisesRegex(ValueError, "tupla alheia"):
                verify_media([*packets, clone], lanes, evidence, 21)

    def test_rejects_reported_transmit_count_after_delete_even_with_empty_capture(self):
        packets, lanes, evidence = fixture()
        evidence["phases"][0]["flows"][2]["tx_count"] = 1
        with self.assertRaisesRegex(ValueError, "divergente do socket na lane 1"):
            verify_media(packets, lanes, evidence, 21)

    def test_rejects_missing_phase_or_leg(self):
        packets, lanes, evidence = fixture()
        with self.assertRaisesRegex(ValueError, "todas as fases"):
            _, lifecycle = phase_plan_fixture()
            verify_phase_plan(evidence["phases"], lifecycle, 70)
        evidence["phases"][0]["flows"].pop()
        with self.assertRaisesRegex(ValueError, "observação de uma perna"):
            verify_media(packets, lanes, evidence, 21)

    def test_ties_phase_windows_to_next_sip_operation(self):
        phases, lifecycle = phase_plan_fixture()
        verify_phase_plan(phases, lifecycle, 70)
        for index, start, end in ((0, 10.1, 11), (1, 20.1, 21), (4, 40.1, 41), (7, 62.1, 62.9)):
            with self.subTest(phase=phases[index]["name"]):
                shifted = phases.copy()
                shifted[index] = dict(phases[index], start_epoch=start, end_epoch=end)
                with self.assertRaisesRegex(ValueError, f'janela de mídia fora.*{phases[index]["name"]}'):
                    verify_phase_plan(shifted, lifecycle, 70)

    def test_records_separate_hashes_for_full_g729_file_and_sent_prefix(self):
        full = bytes([6]) * (FRAMES * 20) + b"tail"

        def generate_pcma(path, *_):
            path.write_bytes(bytes([2]) * FRAMES * 160)

        def generate_g729(path, *_):
            path.write_bytes(full)

        with (TemporaryDirectory() as tmp,
              patch("bridge_rc2.media.ensure_g711", side_effect=generate_pcma),
              patch("bridge_rc2.media.ensure_g729", side_effect=generate_g729)):
            stage = ToneMedia(Path(tmp), Path("unused"))
            stage.sequences[0] = INITIAL_SEQUENCE + FRAMES
            evidence = stage.evidence()
            g729 = evidence["fixtures"][1]
            self.assertEqual(evidence["stimulus_version"], STIMULUS_VERSION)
            self.assertEqual(g729["file_bytes"], len(full))
            self.assertEqual(g729["file_sha256"], sha256(full).hexdigest())
            self.assertEqual(g729["tx_bytes"], FRAMES * 20)
            self.assertEqual(g729["tx_sha256"], sha256(full[:FRAMES * 20]).hexdigest())

    def test_source_indexes_new_frames_instead_of_restarting_at_next_phase(self):
        phase_bytes = FRAMES * 20
        content = b"a" * phase_bytes + b"b" * phase_bytes
        self.assertEqual(fixture_frame(content, 1, INITIAL_SEQUENCE), b"a" * 20)
        self.assertEqual(fixture_frame(content, 1, INITIAL_SEQUENCE + FRAMES), b"b" * 20)
        with self.assertRaisesRegex(ValueError, "não cobre"):
            fixture_frame(content, 1, INITIAL_SEQUENCE + 2 * FRAMES)

    def test_decoder_carries_state_until_ssrc_changes_and_scores_continuation_from_start(self):
        auditor = self.auditor.copy()
        lengths = []

        def decode(_codec, data):
            lengths.append(len(data))
            return pcm(440) * (len(data) // (FRAMES * 20))

        auditor["decode"] = decode

        def block(first, ssrc):
            return [((seq, seq * 160, ssrc), bytes(20)) for seq in range(first, first + FRAMES)]

        first, middle, changed = {}, {}, {}
        decode_track(auditor, "G729", 440, [
            (first, "rx_tone", block(0, 1)), (middle, "rx_tone", block(FRAMES, 1)), (changed, "rx_tone", block(900, 2)),
        ], continuous=True)
        self.assertEqual(lengths, [FRAMES * 20 * 2, FRAMES * 20])
        self.assertEqual([row["rx_tone"]["decoder_generation"] for row in (first, middle, changed)], [0, 0, 1])
        self.assertEqual([row["rx_tone"]["windows"] for row in (first, middle, changed)], [4, 5, 4])
        self.assertEqual([row["rx_tone"]["preroll_samples"] for row in (first, middle, changed)], [1600, 0, 1600])
        with self.assertRaisesRegex(ValueError, "lacuna.*entre fases"):
            decode_track(auditor, "G729", 440, [(first, "rx_tone", block(0, 1)),
                                               (middle, "rx_tone", block(FRAMES + 1, 1))], continuous=True)

    def test_continuous_stimulus_rejects_tx_ssrc_switch_and_reused_rx_ssrc(self):
        first = [((1, 160, 1), bytes(20))]
        switched = [((1, 160, 2), bytes(20))]
        returned = [((2, 320, 1), bytes(20))]
        with self.assertRaisesRegex(ValueError, "emissor RC.2 trocou SSRC"):
            decode_track(self.auditor, "G729", 440, [({}, "tx_tone", first), ({}, "tx_tone", switched)],
                         continuous=True)
        with self.assertRaisesRegex(ValueError, "SSRC de recepção RC.2 reapareceu"):
            decode_track(self.auditor, "G729", 440, [
                ({}, "rx_tone", first), ({}, "rx_tone", switched), ({}, "rx_tone", returned),
            ], continuous=True)


if __name__ == "__main__":
    unittest.main()
