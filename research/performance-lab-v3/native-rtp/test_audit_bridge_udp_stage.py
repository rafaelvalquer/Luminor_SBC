"""Exercita o vínculo exato e as rejeições do auditor do canário UDP."""

from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from audit_bridge_udp_stage import audit, audit_lifecycle

PEERS = (41000, 41001)
RELAY = 42000
OFFSET_NS = 1_798_463_323_000_000_000
BUFFER_PORTS = (RELAY, RELAY + 1)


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

    def binary_fixture(self, *, version=1, stride=216, capacity=8192, slots=4, overflow=0,
                       published=1, bad_port=False, extra_record=False, padding=b"\0" * 4):
        self.fixture(relay_ports=BUFFER_PORTS)
        records = []
        for slot, line in enumerate(self.events.read_text(encoding="ascii").splitlines()):
            stage, before, after, realtime, tid, fd, encoded = line.split("\t")
            local = BUFFER_PORTS[0 if slot in (0, 3) else 1]
            if bad_port and slot == 1:
                local = BUFFER_PORTS[0]
            records.append(struct.pack("<QQQIIIBBH172s4s", *map(int, (before, after, realtime, tid, fd)),
                                       published if slot == 2 else 1, 1 if stage == "recv" else 2,
                                       0, local, bytes.fromhex(encoded), padding))
        header = struct.pack("<8sIIIIII", b"LURTPB1\0", version, stride, capacity, slots, overflow, 0)
        # A ordem de reserva dos slots pode intercalar direções diferentes.
        payload = b"".join(records[slot] for slot in (2, 0, 3, 1))
        if extra_record:
            payload += records[0]
        self.events.write_bytes(header + payload.ljust(8192 * 216, b"\0"))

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

    def test_binary_matches_both_pcap_directions_without_requiring_slot_time_order(self):
        self.fixture(relay_ports=BUFFER_PORTS)
        reference = self.run_audit(BUFFER_PORTS)
        self.binary_fixture()
        report = self.run_audit(BUFFER_PORTS)
        self.assertEqual(report["packets"], reference["packets"])
        self.assertEqual(report["directions"], reference["directions"])
        self.assertEqual(report["event_buffer"], {
            "version": 1, "record_size": 216, "capacity": 8192, "reserved_slots": 4, "overflow": 0,
        })

    def test_rejects_invalid_buffer_header_and_size(self):
        for options in ({"version": 2}, {"stride": 215}, {"capacity": 8191}):
            with self.subTest(**options):
                self.binary_fixture(**options)
                with self.assertRaisesRegex(ValueError, "cabeçalho.*inválido"):
                    self.run_audit(BUFFER_PORTS)
        for change in (lambda raw: raw[:-1], lambda raw: raw + b"\0"):
            self.binary_fixture()
            self.events.write_bytes(change(self.events.read_bytes()))
            with self.assertRaisesRegex(ValueError, "tamanho.*capacidade"):
                self.run_audit(BUFFER_PORTS)

    def test_rejects_buffer_overflow_or_invalid_reservation_total(self):
        for options in ({"overflow": 1}, {"slots": 8193}):
            with self.subTest(**options):
                self.binary_fixture(**options)
                with self.assertRaisesRegex(ValueError, "capacidade.*perdas"):
                    self.run_audit(BUFFER_PORTS)

    def test_rejects_unpublished_or_excess_slots(self):
        self.binary_fixture(published=0)
        with self.assertRaisesRegex(ValueError, "sem publicação"):
            self.run_audit(BUFFER_PORTS)
        self.binary_fixture(extra_record=True)
        with self.assertRaisesRegex(ValueError, "além dos slots"):
            self.run_audit(BUFFER_PORTS)

    def test_rejects_binary_send_from_the_wrong_relay_port(self):
        self.binary_fixture(bad_port=True)
        with self.assertRaisesRegex(ValueError, "porta local.*diverge"):
            self.run_audit(BUFFER_PORTS)

    def test_rejects_nonzero_binary_record_padding(self):
        self.binary_fixture(padding=b"\0\0\0\x01")
        with self.assertRaisesRegex(ValueError, "campos.*inválidos"):
            self.run_audit(BUFFER_PORTS)


class BridgeUdpLifecycleTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.pcap, self.events, self.log = (root / name for name in ("wire.pcap", "events.bin", "tcpdump.log"))
        self.batches = [
            {"label": "initial", "peer_ports": PEERS, "relay_ports": BUFFER_PORTS,
             "first_ordinal": 5, "expected_per_direction": 1},
            {"label": "reoffer", "peer_ports": (PEERS[0], 41002), "relay_ports": BUFFER_PORTS[::-1],
             "first_ordinal": 6, "expected_per_direction": 1},
        ]

    def fixture(self, *, old_peer=False, old_local_port=False, skip_second_side=False, reverse=False,
                new_phase_offset=0, wire_rewind=0, monotonic_rewind=0):
        records, events = [], []
        for batch in self.batches[::-1] if reverse else self.batches:
            changed = batch["label"] == "reoffer"
            for side in (0, 1):
                if changed and side and skip_second_side:
                    continue
                peers, relays, ordinal = batch["peer_ports"], batch["relay_ports"], batch["first_ordinal"]
                sequence = (65530 + ordinal) & 0xFFFF
                timestamp = (0xFFFFFF00 + ordinal * 160) & 0xFFFFFFFF
                packet = struct.pack("!BBHII", 0x80, 8, sequence, timestamp, 0x50433600 + side) + bytes(160)
                destination = PEERS[1] if changed and not side and old_peer else peers[1 - side]
                t = 100_000 + len(records) * 1000
                wall = OFFSET_NS + t - (wire_rewind if changed else 0)
                realtime = wall + (new_phase_offset if changed else 0)
                mono = t - (monotonic_rewind if changed else 0)
                ingress = frame(peers[side], relays[side], packet)
                egress = frame(relays[1 - side], destination, packet)
                records.extend(((wall + 17, ingress), (wall + 48, egress)))
                measured_send = BUFFER_PORTS[1] if changed and not side and old_local_port else relays[1 - side]
                events.append(struct.pack("<QQQIIIBBH172s4s", mono + 10, mono + 25, realtime + 25,
                                          9, 3, 1, 1, 0, relays[side], packet, bytes(4)))
                events.append(struct.pack("<QQQIIIBBH172s4s", mono + 40, mono + 60, realtime + 60,
                                          9, 4, 1, 2, 0, measured_send, packet, bytes(4)))
        data = bytearray(bytes.fromhex("4d3cb2a1") + struct.pack("<HHIIII", 2, 4, 0, 0, 65535, 1))
        for at, raw in records:
            sec, fraction = divmod(at, 10**9)
            data.extend(struct.pack("<IIII", sec, fraction, len(raw), len(raw)))
            data.extend(raw)
        self.pcap.write_bytes(data)
        header = struct.pack("<8sIIIIII", b"LURTPB1\0", 1, 216, 8192, len(events), 0, 0)
        self.events.write_bytes(header + b"".join(events[::-1]).ljust(8192 * 216, b"\0"))
        self.log.write_text(f"{len(records)} packets captured\n0 packets dropped by kernel\n", encoding="ascii")

    def run_audit(self):
        return audit_lifecycle(self.pcap, self.events, self.batches, capture_log=self.log)

    def test_matches_reused_ports_across_reoffer_through_sequence_wrap(self):
        self.fixture()
        report = self.run_audit()
        self.assertEqual(report["status"], "PASS")
        self.assertEqual([(batch["label"], batch["packets"]) for batch in report["batches"]],
                         [("initial", 2), ("reoffer", 2)])
        self.assertEqual([row["sequence"] for row in report["packets"]], [65535, 65535, 0, 0])
        self.assertEqual(report["packets"][2]["batch"], "reoffer")
        self.assertEqual(report["packets"][2]["ingress_relay_port"], RELAY + 1)
        self.assertEqual(report["packets"][2]["destination_peer_port"], 41002)

    def test_rejects_egress_to_old_peer_on_reoffer_even_with_matching_payload(self):
        self.fixture(old_peer=True)
        with self.assertRaisesRegex(ValueError, "tupla RTP incorreta"):
            self.run_audit()

    def test_rejects_event_using_previous_generation_local_port(self):
        self.fixture(old_local_port=True)
        with self.assertRaisesRegex(ValueError, "porta local.*diverge"):
            self.run_audit()

    def test_rejects_incomplete_phase_even_when_wire_and_events_agree(self):
        self.fixture(skip_second_side=True)
        with self.assertRaisesRegex(ValueError, "quantidade de pacotes inválida"):
            self.run_audit()

    def test_rejects_out_of_order_phases_and_cross_phase_clock_change(self):
        self.fixture(reverse=True)
        with self.assertRaisesRegex(ValueError, "ordem PCAP incompatível entre fases"):
            self.run_audit()
        self.fixture(new_phase_offset=200_001)
        with self.assertRaisesRegex(ValueError, "offset"):
            self.run_audit()

    def test_rejects_cross_phase_timestamp_rewind_despite_valid_record_order_and_packet_delays(self):
        for rewinds, error in (
            ({"wire_rewind": 6000, "monotonic_rewind": 6000}, "relógio PCAP retrocede"),
            ({"wire_rewind": 6000}, "relógio PCAP retrocede"),
            ({"monotonic_rewind": 6000}, "relógio monotônico da sonda retrocede"),
        ):
            with self.subTest(**rewinds):
                self.fixture(**rewinds)
                with self.assertRaisesRegex(ValueError, error):
                    self.run_audit()

    def test_rejects_ambiguous_manifest_ordinal_and_global_capture_drop(self):
        self.fixture()
        self.log.write_text("8 packets captured\n1 packets dropped by kernel\n", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "com descartes"):
            self.run_audit()
        self.batches[1]["first_ordinal"] = 5
        with self.assertRaisesRegex(ValueError, "ordinais sobrepostos"):
            self.run_audit()


if __name__ == "__main__":
    unittest.main()
