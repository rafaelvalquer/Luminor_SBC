import gzip
import struct
import tempfile
from pathlib import Path
import unittest

from hold_rtp import LEGS, Stream, inspect, tone_frames


def write_capture(path, *, crowded=False, dropped=False, duplicate=False, corrupt=False, cadence=False):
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
                if leg == 0 and i == 23:
                    if corrupt:
                        datagram = datagram[:-1] + bytes([datagram[-1] ^ 1])
                    if cadence:
                        datagram = datagram[:32] + struct.pack("!I", rtp_time + 1) + datagram[36:]
                delta_us = 1000 * i if crowded else 20000 * i
                record = struct.pack("<IIII", 10 + delta_us // 1_000_000, delta_us % 1_000_000,
                                     len(datagram), len(datagram)) + datagram
                out.write(record)
                if duplicate and leg == 0 and i == 23:
                    out.write(record)


class HoldRtpTest(unittest.TestCase):
    def test_stable_tones_and_wrapped_sequence(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "media.pcap"
            write_capture(capture)
            result = inspect(capture, 1, 2, (10_000_000_000, 12_000_000_000))
            self.assertTrue(result["valid"])
            self.assertEqual(result["legs"]["uac_sbc"]["max_arrival_gap_ms"], 20)
            self.assertEqual(result["legs"]["uac_sbc"]["max_jitter_ms"], 0)

    def test_gzip_preserves_all_rtp_detector_results(self):
        cases = (None, "dropped", "duplicate", "corrupt", "cadence", "crowded")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                capture = Path(directory) / "media.pcap"
                archive = capture.with_suffix(".pcap.gz")
                write_capture(capture, **({case: True} if case else {}))
                raw = capture.read_bytes()
                archive.write_bytes(gzip.compress(raw))
                window = (10_000_000_000, 12_000_000_000)
                baseline = inspect(capture, 1, 2, window)
                compressed = inspect(archive, 1, 2, window)
                self.assertEqual(compressed.pop("pcap_bytes"), len(raw))
                self.assertEqual(compressed, baseline)
                self.assertEqual(compressed["valid"], case is None)
                with self.assertRaisesRegex(ValueError, "limite de bytes"):
                    inspect(archive, 1, 2, window, max_pcap_bytes=len(raw) - 1)

    def test_gzip_requires_integral_trailer(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "media.pcap"
            archive = capture.with_suffix(".pcap.gz")
            write_capture(capture)
            payload = gzip.compress(capture.read_bytes())
            for corrupt in (payload[:-1], payload[:-8] + b"\x00" * 8):
                archive.write_bytes(corrupt)
                with self.assertRaises((EOFError, gzip.BadGzipFile)):
                    inspect(archive, 1, 2)

    def test_distinguishes_packets_across_multiple_sequence_cycles(self):
        expected = 131_100
        start_seq, start_ts = 65530, 2**32 - 320
        tones = tone_frames(440)
        stream = Stream(start_seq, start_ts, 0, expected)
        for i in range(expected):
            seq, ts = (start_seq + i) % 65536, (start_ts + 160 * i) % 2**32
            stream.add(seq, ts, tones[i % 5], tones, i * 20_000_000, True)
        self.assertEqual((stream.unique, stream.high, stream.in_window), (expected, expected - 1, expected))
        self.assertEqual((stream.duplicate, stream.wrong_timestamp, stream.wrong_payload), (0, 0, 0))
        stream.add(start_seq, start_ts, tones[0], tones, expected * 20_000_000, True)
        stream.add(start_seq + 1, start_ts + 1, tones[0], tones, expected * 20_000_000, True)
        self.assertEqual((stream.duplicate, stream.wrong_timestamp), (1, 1))
        self.assertLess(len(stream.bits), 17_000)

    def test_burst_cannot_satisfy_continuity_by_count_alone(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "media.pcap"
            write_capture(capture, crowded=True)
            result = inspect(capture, 1, 2, (10_000_000_000, 12_000_000_000))
            self.assertFalse(result["valid"])
            self.assertEqual(result["legs"]["uac_sbc"]["window_frames"], 100)
            self.assertFalse(result["legs"]["uac_sbc"]["window_continuous"])

    def test_valid_packets_on_unnegotiated_ports_fail_sdp_check(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "media.pcap"
            write_capture(capture)
            expected = {name: {(src[0], dst[0])} for name, src, dst, _ in LEGS.values()}
            self.assertTrue(inspect(capture, 1, 2, allowed_ports=expected)["valid"])
            expected["uac_sbc"] = {(21002, 20000)}
            result = inspect(capture, 1, 2, allowed_ports=expected)
            self.assertFalse(result["valid"])
            self.assertFalse(result["legs"]["uac_sbc"]["sdp_ports_match"])
            self.assertEqual(result["legs"]["uac_sbc"]["frames"], 100)

    def test_missing_packet_counts_as_loss(self):
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "media.pcap"
            write_capture(capture, dropped=True)
            result = inspect(capture, 1, 2)
            self.assertFalse(result["valid"])
            self.assertEqual(result["legs"]["uac_sbc"]["sequence_gaps"], 1)


if __name__ == "__main__":
    unittest.main()
