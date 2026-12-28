"""Exercita o vínculo exato e as rejeições do auditor do canário UDP."""

from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from audit_bridge_udp_stage import audit

PEERS = (41000, 41001)
RELAY = 42000
OFFSET_NS = 1_798_463_323_000_000_000


def frame(sport, dport, packet):
    ethernet = bytes(12) + b"\x08\x00"
    ipv4 = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 28 + len(packet), 0, 0, 64, 17, 0,
                       b"\x7f\x00\x00\x01", b"\x7f\x00\x00\x01")
    udp = struct.pack("!HHHH", sport, dport, 8 + len(packet), 0)
    return ethernet + ipv4 + udp + packet


class BridgeUdpStageTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.pcap = root / "wire.pcap"
        self.events = root / "events.tsv"
        self.tcpdump_log = root / "tcpdump.log"
        self.tcpdump_log.write_text("4 packets captured\n0 packets dropped by kernel\n", encoding="ascii")

    def fixture(self, *, relay_ports=(RELAY,), wrong_egress=False, changed_payload=False,
                duplicate=False, send_early=False, offset_change_ns=0, truncated=False):
        data = bytearray(bytes.fromhex("4d3cb2a1") + struct.pack("<HHIIII", 2, 4, 0, 0, 65535, 1))
        lines = []
        relays = relay_ports if len(relay_ports) == 2 else relay_ports * 2
        for side in (0, 1):
            t = 100_000 + side * 1000
            ssrc = 10 + side
            packet = struct.pack("!BBHII", 0x80, 8, 1, 160, ssrc) + bytes([ssrc] * 160)
            ingress = frame(PEERS[side], relays[side], packet)
            egress = frame(relays[1 - side], PEERS[side if wrong_egress else 1 - side], packet)
            for at, raw in ((OFFSET_NS + t + 17, ingress), (OFFSET_NS + t + 48, egress)):
                sec, fraction = divmod(at, 10**9)
                data.extend(struct.pack("<IIII", sec, fraction, len(raw), len(raw)))
                data.extend(raw)
            send_packet = packet[:-1] + b"\xff" if changed_payload else packet
            wall_offset = OFFSET_NS + offset_change_ns * side
            recv = f"recv\t{t + 10}\t{t + 25}\t{wall_offset + t + 25}\t9\t3\t{packet.hex()}"
            send = (f"send\t{t + (20 if send_early else 40)}\t{t + 60}\t{wall_offset + t + 60}"
                    f"\t9\t4\t{send_packet.hex()}")
            lines.extend((recv, send))
            if duplicate:
                lines.append(send)
        self.pcap.write_bytes(data[:-1] if truncated else data)
        self.events.write_text("\n".join(lines) + "\n", encoding="ascii")

    def run_audit(self, relay_ports=(RELAY,)):
        return audit(self.pcap, self.events, PEERS, relay_ports, capture_log=self.tcpdump_log,
                     expected_per_direction=1)

    def test_exact_nanoseconds_and_both_directions(self):
        self.fixture()
        report = self.run_audit()
        self.assertEqual(report["status"], "PASS")
        self.assertEqual([d["packets"] for d in report["directions"]], [1, 1])
        first = report["packets"][0]
        self.assertEqual(first["delays_ns"]["ingress_to_recv_return"], 8)
        self.assertEqual(first["delays_ns"]["recv_return_to_send_entry"], 15)
        self.assertEqual(first["delays_ns"]["send_entry_to_egress"], 8)
        self.assertEqual(first["delays_ns"]["ingress_to_egress"], 31)
        self.assertTrue(report["capture_kernel_drops_verified"])

    def test_distinct_relay_ports(self):
        relay_ports = (RELAY, RELAY + 1)
        self.fixture(relay_ports=relay_ports)
        report = self.run_audit(relay_ports)
        self.assertEqual(report["directions"][0]["egress_relay_port"], RELAY + 1)

    def test_rejects_payload_change_at_equal_rtp_identity(self):
        self.fixture(changed_payload=True)
        with self.assertRaisesRegex(ValueError, "cardinalidade ou conteúdo"):
            self.run_audit()

    def test_rejects_duplicate_event(self):
        self.fixture(duplicate=True)
        with self.assertRaisesRegex(ValueError, "duplicado"):
            self.run_audit()

    def test_rejects_a_nonempty_log_with_only_a_receive_event(self):
        self.fixture()
        first_receive = self.events.read_text(encoding="ascii").splitlines()[0]
        self.events.write_text(first_receive + "\n", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "cardinalidade ou conteúdo"):
            self.run_audit()

    def test_rejects_early_send(self):
        self.fixture(send_early=True)
        with self.assertRaisesRegex(ValueError, "antes do retorno"):
            self.run_audit()

    def test_rejects_packet_forwarded_back_to_source(self):
        self.fixture(wrong_egress=True)
        with self.assertRaisesRegex(ValueError, "perna de saída"):
            self.run_audit()

    def test_rejects_wall_clock_change(self):
        self.fixture(offset_change_ns=200_001)
        with self.assertRaisesRegex(ValueError, "offset"):
            self.run_audit()

    def test_rejects_truncated_pcap(self):
        self.fixture(truncated=True)
        with self.assertRaisesRegex(ValueError, "PCAP incompleto"):
            self.run_audit()

    def test_rejects_tcpdump_drops(self):
        self.fixture()
        self.tcpdump_log.write_text("1 packets dropped by kernel\n", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "descartes"):
            self.run_audit()

    def test_rejects_a_pcap_with_fewer_records_than_tcpdump(self):
        self.fixture()
        self.tcpdump_log.write_text("5 packets captured\n0 packets dropped by kernel\n", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "final coerente"):
            self.run_audit()


if __name__ == "__main__":
    unittest.main()
