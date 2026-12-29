from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bridge_capture import Packet
from bridge_config import SBC_IP
from bridge_rc2 import (CODECS, FRAME_BYTES, INITIAL_SEQUENCE, PAYLOAD_TYPES, SPEECH_FRAMES, SPEECH_INPUTS,
                        MediaSampler, SpeechMedia, capture_bytes, verify_speech)


INPUTS = tuple(bytes([side + 9]) * (SPEECH_FRAMES * size) for side, size in enumerate(FRAME_BYTES))
SEALED = tuple((name, sha256(data).hexdigest()) for (name, _), data in zip(SPEECH_INPUTS, INPUTS, strict=True))


def frame(packet, codec):
    version, pt, seq, timestamp, ssrc = struct.unpack_from("!BBHII", packet)
    side = CODECS.index(codec)
    if version != 0x80 or pt != PAYLOAD_TYPES[side] or len(packet[12:]) != FRAME_BYTES[side]:
        return None
    return (seq, timestamp, ssrc), packet[12:]


def contiguous(frames):
    if any(((right[0][0] - left[0][0]) % 65536, (right[0][1] - left[0][1]) % (1 << 32)) != (1, 160)
           for left, right in zip(frames, frames[1:])):
        return []
    return frames


def voice_evidence(sampler):
    packets, lifecycle, flows = [], [], []
    for index in range(4):
        uac, uas = f"192.168.56.{10+index}", f"192.168.56.{40+index}"
        local = [(uac, 20000), (uas, 21000)]
        relay = [(SBC_IP, 30000 + index * 4), (SBC_IP, 30002 + index * 4)]
        cycle = {"offer": {"endpoint": local[0], "relay_port": relay[1][1]},
                 "answer": {"endpoint": local[1], "relay_port": relay[0][1]}, "ack_at": [1, 2]}
        lifecycle.append({"active": {"cycles": [cycle, cycle], "bye_at": 14, "delete_confirmed_at": 15},
                          "cancelled": {"invite_at": 13}})
        for side, width in enumerate(FRAME_BYTES):
            tx, rx = [], []
            for ordinal in range(SPEECH_FRAMES):
                sequence = INITIAL_SEQUENCE + ordinal
                for sending, datagrams in ((True, tx), (False, rx)):
                    source, dest = (local[side], relay[side]) if sending else (relay[side], local[side])
                    payload = INPUTS[side][ordinal * width:(ordinal + 1) * width] if sending else bytes([12]) * width
                    ssrc = index * 4 + side * 2 + (0 if sending else 1)
                    data = struct.pack("!BBHII", 0x80, PAYLOAD_TYPES[side], sequence, sequence * 160, ssrc) + payload
                    datagrams.append(data)
                    packets.append(Packet(3 + ordinal * 0.02 + (0 if sending else 0.003),
                                          source[0], dest[0], source[1], dest[1], data))
            flows.append({"lane": index, "side": side, "local": local[side], "relay": relay[side],
                          "tx_count": len(tx), "rx_count": len(rx),
                          "tx_sha256": capture_bytes(tx), "rx_sha256": capture_bytes(rx)})
        sampler.sequences[index] = INITIAL_SEQUENCE + SPEECH_FRAMES
    sampler.phases.append({"name": "before-cancel", "start_epoch": 3, "end_epoch": 12, "flows": flows})
    return packets, lifecycle, sampler.evidence()


class SpeechMediaTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        for (name, _), content in zip(SEALED, INPUTS, strict=True):
            (self.directory / name).write_bytes(content)
        sealed = patch("bridge_rc2.SPEECH_INPUTS", SEALED)
        sealed.start()
        self.addCleanup(sealed.stop)
        self.decoder_calls = []

        def decode(codec, data):
            self.decoder_calls.append((codec, len(data)))
            return [400, -400] * (len(data) // FRAME_BYTES[CODECS.index(codec)] * 80)

        self.auditor = {"rtp_frame": frame, "longest_contiguous": contiguous, "decode": decode}
        auditor = patch("bridge_rc2.media_auditor", return_value=self.auditor)
        auditor.start()
        self.addCleanup(auditor.stop)

    def fixture(self):
        return voice_evidence(SpeechMedia(self.directory))

    def test_only_samples_the_unique_established_phase(self):
        sampler = SpeechMedia(self.directory)
        calls = list(enumerate([object()] * 4))

        def save_phase(stage, active):
            self.assertEqual(active, calls)
            sampler.phases.append({"name": stage})

        with patch.object(MediaSampler, "sample", side_effect=save_phase) as sampler_logic:
            sampler.sample("after-reoffer-lane1", calls)
            sampler.sample("before-cancel", calls)
            with self.assertRaisesRegex(ValueError, "janela única"):
                sampler.sample("before-cancel", calls)
            sampler.sample("after-bye-lane1", calls[1:], calls[:1])
            sampler_logic.assert_called_once_with("before-cancel", calls)

    def test_rejects_same_size_unsealed_input(self):
        fixture = self.directory / SEALED[0][0]
        fixture.write_bytes(bytes([7]) * len(INPUTS[0]))
        with self.assertRaisesRegex(ValueError, "fixture de voz RC.2 divergente"):
            SpeechMedia(self.directory)

    def test_verifies_full_speech_once_per_direction_from_ordered_bitrate_frames(self):
        packets, lifecycle, evidence = self.fixture()
        result = verify_speech(packets, lifecycle, evidence, 16)
        self.assertEqual(result["status"], "PASS")
        self.assertFalse(result["capacity_eligible"])
        self.assertFalse(result["tonal_gate_evaluated"])
        self.assertFalse(result["payload_isolation_evaluated"])
        flows = result["phases"][0]["flows"]
        self.assertEqual(len(flows), 8)
        self.assertEqual(self.decoder_calls, [(flow["codec"], SPEECH_FRAMES * FRAME_BYTES[flow["side"]])
                                             for flow in flows for _ in range(2)])
        for flow in flows:
            for name in ("tx_voice", "rx_voice"):
                stats = flow[name]
                self.assertEqual((stats["rtp_packets"], stats["pcm_samples"], stats["clipped_samples"]),
                                 (444, 71040, 0))

    def test_rejects_tx_payload_even_if_live_and_capture_hashes_agree(self):
        packets, lifecycle, evidence = self.fixture()
        packet = packets[0]
        packets[0] = replace(packet, data=packet.data[:-1] + b"x")
        evidence["phases"][0]["flows"][0]["tx_sha256"] = capture_bytes([
            p.data for p in packets if (p.src, p.sport, p.dst, p.dport) ==
            (packet.src, packet.sport, packet.dst, packet.dport)
        ])
        with self.assertRaisesRegex(ValueError, "payload TX PCMA"):
            verify_speech(packets, lifecycle, evidence, 16)

    def test_rejects_late_rtp_outside_voice_window_after_delete(self):
        packets, lifecycle, evidence = self.fixture()
        with self.assertRaisesRegex(ValueError, "residual após DELETE"):
            verify_speech([*packets, replace(packets[1], time=15.25)], lifecycle, evidence, 16)

    def test_rejects_window_after_cancel(self):
        packets, lifecycle, evidence = self.fixture()
        lifecycle[0]["cancelled"]["invite_at"] = 10
        with self.assertRaisesRegex(ValueError, "fora do intervalo ACK"):
            verify_speech(packets, lifecycle, evidence, 16)

    def test_rejects_short_silent_or_clipped_pcm(self):
        packets, lifecycle, evidence = self.fixture()
        count = SPEECH_FRAMES * 160
        for decoded, diagnostic in (([44], "duração PCM"), ([0] * count, "silêncio"),
                                    ([44] * count, "sinal constante"), ([32767] + [44] * (count - 1), "limite PCM")):
            with self.subTest(diagnostic=diagnostic):
                self.auditor["decode"] = lambda *_: decoded
                with self.assertRaisesRegex(ValueError, diagnostic):
                    verify_speech(packets, lifecycle, evidence, 16)


if __name__ == "__main__":
    unittest.main()
