"""Verifique a atribuição das pernas claras e a evidência de TLS 1.3 dos proxies P1."""
from pathlib import Path
import shutil
import struct
import tempfile
import unittest

from hold_sip import SBC, UAC, UAS
from test_transport_cohort import capture_tcp, cohort, wire
from transport_cohort_proof import pair_dialogs, signaling
from transport_tls import endpoint, verify_tls_fixtures
from transport_tls_proof import check_handshakes, clear_messages, endpoints


def exchange_rows(stream, client, server):
    rows = []
    for origin, hello, version, data in ((client, "1", "0x0304,0x0303", ""), (server, "2", "0x0304", ""),
                                         (client, "", "", "23"), (server, "", "", "23")):
        forward = origin == client
        dst = server if forward else client
        sport, dport = ("40000", "5061") if forward else ("5061", "40000")
        rows.append("\t".join((str(stream), origin, dst, sport, dport, hello, version, data)))
    return rows


LOG = f"READY\nTLS TLSv1.3 ('{UAC}', 5061) -> {SBC}:5061\nTLS TLSv1.3 ('{SBC}', 42123) -> {UAS}:5071\n"


class TransportTlsTests(unittest.TestCase):
    def test_both_leg_handshakes_and_log_required(self):
        rows = exchange_rows(0, UAC, SBC) + exchange_rows(1, SBC, UAS)
        self.assertEqual(check_handshakes(rows, LOG)["streams_confirmados_por_perna"], dict(ingresso=1, egresso=1))
        for invalid, log in ((rows[:-1], LOG), (rows[:4], LOG), (rows, LOG.splitlines()[1]),
                             ([r.replace("2\t0x0304", "2\t0x0303") for r in rows], LOG)):
            with self.subTest(log=log), self.assertRaises(ValueError):
                check_handshakes(invalid, log)

    def test_clear_endpoint_identity(self):
        self.assertEqual(endpoints(UAC, SBC, 5061, 5070), (UAC, SBC))
        self.assertEqual(endpoints(SBC, UAC, 5070, 5061), (SBC, UAC))
        self.assertEqual(endpoints(UAS, UAS, 33333, 5071), (SBC, UAS))
        self.assertEqual(endpoints(UAS, UAS, 5071, 33333), (UAS, SBC))
        for invalid in ((UAC, UAS, 5061, 5071), (SBC, UAS, 45678, 5061)):
            with self.assertRaisesRegex(ValueError, "endpoints"):
                endpoints(*invalid)

    def test_proxy_timing_is_separate(self):
        _, ports, offers = signaling(cohort(), 2)
        sessions = {i: {"porta_uac": 20000+2*i, "relay_uac": 30000+2*i,
                        "relay_uas": 20100+2*i, "porta_uas": 30100+2*i} for i in range(2)}
        metric = pair_dialogs(sessions, ports, offers, proxy_timing=True)
        self.assertIn("5070", metric["definicao"])
        self.assertIn("5071", metric["definicao"])
        self.assertNotIn("invite_interno_ns", sessions[0])
        self.assertEqual(sessions[1]["invite_entre_proxies_ns"], 1000000)

    def test_proxy_fixtures_and_sipp_addresses(self):
        self.assertEqual(len(verify_tls_fixtures()), 2)
        for side, port in (("uac", "5061"), ("uas", "5071")):
            cmd = endpoint(side, 10, (0,))
            self.assertEqual(cmd[cmd.index("-p")+1], port)
            if side == "uac":
                self.assertIn(f"{SBC}:5070", cmd)

    @unittest.skipUnless(shutil.which("tshark"), "requer tshark")
    def test_clear_sip_dissector_at_proxy(self):
        with tempfile.TemporaryDirectory() as temp:
            capture = Path(temp) / "fixture.pcap"
            capture_tcp(capture, [wire("tls-clear").replace(b"SIP/2.0/TCP", b"SIP/2.0/TLS")])
            packet = bytearray(capture.read_bytes())
            struct.pack_into("!HH", packet, 24+16+14+20, 5061, 5070)
            capture.write_bytes(packet)
            rows = list(clear_messages(capture))
        self.assertEqual([(dst, p.source, p.call_id, port) for dst, p, port in rows], [(SBC, UAC, "tls-clear", 21000)])


if __name__ == "__main__":
    unittest.main()
