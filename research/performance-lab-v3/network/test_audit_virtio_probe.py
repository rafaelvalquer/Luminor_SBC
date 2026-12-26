import unittest
from pathlib import Path
from unittest.mock import patch

import audit_virtio_probe as probe


class VirtioCaptureTest(unittest.TestCase):
    nonce = bytes.fromhex("00112233445566778899aabbccddeeff")
    capture_log = "200 packets captured\n0 packets dropped by kernel\n"

    def read_frames(self, frames, nonce):
        with patch.object(probe, "_iter_pcap", return_value=iter(frames)), patch.object(
            probe, "_ipv4_udp", side_effect=lambda packet, _: packet
        ):
            return probe.capture(Path("fixture.pcap"), self.capture_log, nonce)

    def frames(self):
        for sequence in range(100):
            payload = sequence.to_bytes(4, "big") + self.nonce
            yield sequence, (probe.HOST, probe.GUEST, 38000, probe.PORT, payload, 0), 1
            yield sequence + .1, (probe.GUEST, probe.HOST, probe.PORT, 38000, payload, 0), 1

    def test_correlates_ordered_echo_with_the_run_nonce(self):
        self.assertEqual(self.read_frames(self.frames(), self.nonce), (200, 38000))
        with self.assertRaisesRegex(ValueError, "sequência, payload ou socket divergente"):
            self.read_frames(self.frames(), bytes(16))

    def test_rejects_response_before_request(self):
        frames = list(self.frames())
        frames[0], frames[1] = frames[1], frames[0]
        with self.assertRaisesRegex(ValueError, "sequência, payload ou socket divergente"):
            self.read_frames(frames, self.nonce)
