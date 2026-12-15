import struct
import tempfile
from pathlib import Path
import unittest

from hold_rtp import LEGS, inspect, tone_frames


def write_capture(path, *, crowded=False, dropped=False):
    header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 101)
    with path.open("wb") as out:
        out.write(header)
        for i in range(100):
            for leg, ((source, destination), (_, src, dst, hz)) in enumerate(LEGS.items()):
                if dropped and leg == 0 and i == 23:
                    continue
                seq = (65500 + i) % 65536
                rtp_time = (2**32 - 320 + i * 160) % 2**32
                udp = struct.pack("!HHHH", src[0], dst[0], 180, 0)
                ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 200, 0, 0, 64, 17, 0, source, destination)
                datagram = ip + udp + struct.pack("!BBHII", 128, 8, seq, rtp_time, 1000 + leg)
                datagram += tone_frames(hz)[i % 5]
                delta_us = 1000 * i if crowded else 20000 * i
                out.write(struct.pack("<IIII", 10 + delta_us // 1_000_000, delta_us % 1_000_000,
                                      len(datagram), len(datagram)))
                out.write(datagram)


class HoldRtpTest(unittest.TestCase):
    def test_stable_tones_and_wrapped_sequence(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "media.pcap"
            write_capture(capture)
            result = inspect(capture, 1, 2, (10_000_000_000, 12_000_000_000))
            self.assertTrue(result["valid"])
            self.assertEqual(result["legs"]["uac_sbc"]["max_arrival_gap_ms"], 20)
            self.assertEqual(result["legs"]["uac_sbc"]["max_jitter_ms"], 0)

    def test_burst_cannot_satisfy_continuity_by_count_alone(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "media.pcap"
            write_capture(capture, crowded=True)
            result = inspect(capture, 1, 2, (10_000_000_000, 12_000_000_000))
            self.assertFalse(result["valid"])
            self.assertEqual(result["legs"]["uac_sbc"]["window_frames"], 100)
            self.assertFalse(result["legs"]["uac_sbc"]["window_continuous"])

    def test_missing_packet_counts_as_loss(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "media.pcap"
            write_capture(capture, dropped=True)
            result = inspect(capture, 1, 2)
            self.assertFalse(result["valid"])
            self.assertEqual(result["legs"]["uac_sbc"]["sequence_gaps"], 1)


if __name__ == "__main__":
    unittest.main()
