from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from protocol_canary import CONTROL_MAGIC, parse_udp, verify
from test_protocol_canary import SBC, packets, udp


def marker(body, port=31998):
    return udp("127.0.0.1", "127.0.0.1", 41998, port, body)


class ControlCanaryTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.frames = [marker(b"LUMINOR-P4-WIRE-BEGIN"), *packets()[:-4], marker(b"LUMINOR-P4-WIRE-END")]
        (self.out / "tcpdump.log").write_text("0 packets dropped by kernel\n")

    def save(self, *, dropped=0, append_bytes=b""):
        mono = bytearray(CONTROL_MAGIC)
        pcap = bytearray(bytes.fromhex("d4c3b2a1") + struct.pack("<HHIIII", 2, 4, 0, 0, 65535, 1))
        for n, frame in enumerate(self.frames):
            mono.extend(struct.pack("<QI", 1000 + 10 * n, len(frame)) + frame)
            pcap.extend(struct.pack("<IIII", 7, n, len(frame), len(frame)) + frame)
        mono.extend(struct.pack("<QIQ", 0, 0, dropped) + append_bytes)
        (self.out / "monotonic.bin").write_bytes(mono)
        (self.out / "wall.pcap").write_bytes(pcap)

    def check(self, **options):
        return verify(self.out, **({
            "sbc_ip": SBC, "sip_port": 5060, "ng_ports": {22250}, "rtp_pt": 8, "require_reinvite": True,
            "control_only": True, "marker_ports": {31998},
        } | options))

    def test_control_coverage_includes_two_ng_ports_and_a_large_reply_without_rtp(self):
        extra = []
        for frame in self.frames:
            row = parse_udp(frame)
            if 22250 in (row.sport, row.dport):
                extra.append(udp(row.src, row.dst, 22257 if row.sport == 22250 else row.sport,
                                 22257 if row.dport == 22250 else row.dport, row.payload))
        stats = b"stats d4:more5000:" + b"x" * 5000 + b"6:result2:oke"
        extra.append(udp("127.0.0.1", "127.0.0.1", 22257, 42000, stats))
        self.frames[-1:-1] = extra
        self.save()
        report = self.check(ng_ports={22250, 22257})
        self.assertEqual(report["scope"], "sip_ng_control_only")
        self.assertEqual(report["packets_by_protocol"], {"sip": 6, "ng": 13, "marker": 2})
        self.assertEqual(report["ng_by_port"]["22257"], {"answer": 1, "delete": 1, "offer": 1})
        self.assertEqual(report["markers"]["31998"]["count"], 2)
        self.assertNotIn("rtp", report)

    def test_requires_marker_on_every_configured_port(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "marcador em cada porta"):
            self.check(marker_ports={31998, 31999})

    def test_control_replays_the_projected_thirty_minute_record_count(self):
        projected_records = 325_000
        additional = projected_records - len(self.frames)
        self.frames[-1:-1] = (marker(struct.pack("<I", index)) for index in range(additional))
        self.save()

        report = self.check()

        self.assertEqual(report["packets"], projected_records)
        self.assertEqual(report["packets_by_protocol"]["marker"], additional + 2)
        self.assertEqual(report["ng_by_port"]["22250"], {"answer": 1, "delete": 1, "offer": 1})

    def test_requires_ng_cycle_on_every_configured_port(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "cada porta NG"):
            self.check(ng_ports={22250, 22257})

    def test_control_rejects_rtp_even_when_present_in_both_sources(self):
        self.frames.append(packets()[-1])
        self.save()
        with self.assertRaisesRegex(ValueError, "fora da captura seletiva"):
            self.check()

    def test_control_rejects_undeclared_marker(self):
        self.frames.append(marker(b"tail", 31997))
        self.save()
        with self.assertRaisesRegex(ValueError, "fora da captura seletiva"):
            self.check()

    def test_binary_drop_and_trailing_bytes_fail(self):
        for extra in ({"dropped": 1}, {"append_bytes": b"extra"}):
            with self.subTest(extra=extra):
                self.save(**extra)
                with self.assertRaisesRegex(ValueError, "descartes ou rodapé inválido"):
                    self.check()

    def test_binary_truncation_and_bad_magic_fail(self):
        self.save()
        trace = self.out / "monotonic.bin"
        trace.write_bytes(trace.read_bytes()[:25])
        with self.assertRaisesRegex(ValueError, "datagrama truncado"):
            self.check()
        trace.write_bytes(b"invalid!")
        with self.assertRaisesRegex(ValueError, "assinatura inválida"):
            self.check()

    def test_control_cannot_use_rtp_tie_policy(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "configuração incompatível"):
            self.check(allow_independent_rtp_ties=True)


if __name__ == "__main__":
    unittest.main()
