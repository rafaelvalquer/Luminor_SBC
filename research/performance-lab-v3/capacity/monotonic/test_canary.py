import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from canary import PACKETS, PORT, SNAP, payload, verify


def frame(index, sport=38452):
    data = bytearray(42)
    data[12:15] = b"\x08\x00\x45"
    data[23] = 17
    data[26:34] = b"\x7f\x00\x00\x01" * 2
    struct.pack_into("!HHH", data, 34, sport, PORT, 40)
    return bytes(data) + payload(index)


class CanaryTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        (self.directory / "probe.json").write_text("{}")
        (self.directory / "tcpdump.log").write_text("0 packets dropped by kernel\n")
        self.timestamps = [1000 + index * 10 for index in range(PACKETS)]
        (self.directory / "sender.json").write_text(json.dumps({
            "source_port": 38452,
            "packets": [{"index": index, "before_ns": ts - 1, "before_realtime_ns": ts + 4000,
                         "after_ns": ts + 1} for index, ts in enumerate(self.timestamps)],
        }))
        self.write_monotonic()
        self.write_pcap()

    def write_monotonic(self, drops=0, order=range(PACKETS)):
        trace = ["ready", *(f"{self.timestamps[n]},{frame(n)[:SNAP].hex()}" for n in order),
                 f"dropped,{drops}"]
        (self.directory / "monotonic.log").write_text("\n".join(trace) + "\n")

    def write_pcap(self, changed=False, backstep=False):
        data = bytearray(bytes.fromhex("d4c3b2a1") + struct.pack("<HHIIII", 2, 4, 0, 0, 96, 1))
        for index in range(PACKETS):
            packet = frame(index, sport=1 if changed and index == 3 else 38452)
            timeval = index - 2 if backstep and index == 3 else index
            data.extend(struct.pack("<IIII", 7, timeval, len(packet), len(packet)))
            data.extend(packet)
        (self.directory / "wall.pcap").write_bytes(data)

    def test_accepts_matching_records_even_with_capture_realtime_backstep(self):
        self.write_pcap(backstep=True)
        result = verify(self.directory)
        self.assertEqual(result["packets"], PACKETS)
        self.assertEqual(result["capture_realtime_backsteps"], 1)
        self.assertEqual(len(result["inputs_sha256"]), 5)

    def test_rejects_ringbuf_drop(self):
        self.write_monotonic(drops=1)
        with self.assertRaisesRegex(ValueError, "descartes"):
            verify(self.directory)

    def test_rejects_duplicate_and_missing_datagram(self):
        self.write_monotonic(order=[0, 0, *range(2, PACKETS)])
        with self.assertRaisesRegex(ValueError, "duplicado"):
            verify(self.directory)

    def test_rejects_wrong_packet_tuple(self):
        self.write_pcap(changed=True)
        with self.assertRaisesRegex(ValueError, "tupla"):
            verify(self.directory)

    def test_rejects_timestamp_outside_the_sender_receiver_window(self):
        self.timestamps[3] += 3
        self.write_monotonic()
        with self.assertRaisesRegex(ValueError, "janela"):
            verify(self.directory)

    def test_rejects_truncated_pcap_record(self):
        pcap = self.directory / "wall.pcap"
        pcap.write_bytes(pcap.read_bytes()[:-2])
        with self.assertRaisesRegex(ValueError, "incompleto"):
            verify(self.directory)

    def test_rejects_tcpdump_kernel_drop(self):
        (self.directory / "tcpdump.log").write_text("1 packets dropped by kernel\n")
        with self.assertRaisesRegex(ValueError, "descartes"):
            verify(self.directory)


if __name__ == "__main__":
    unittest.main()
