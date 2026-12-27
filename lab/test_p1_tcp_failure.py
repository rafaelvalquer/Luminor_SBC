from pathlib import Path
from runpy import run_path
import unittest
from unittest.mock import patch


oracle = run_path(str(Path(__file__).with_name("check-p1-tcp-failure.py")))
refused_handshake = oracle["refused_handshake"]


class TCPRefusalTest(unittest.TestCase):
    syn = "10\t192.168.56.20\t192.168.56.30\t49000\t5060\t0x0002\t3\n"
    rst = "11\t192.168.56.30\t192.168.56.20\t5060\t49000\t0x0014\t3\n"

    @patch("subprocess.check_output")
    def test_refusal_matches_the_original_connection(self, tshark):
        tshark.return_value = self.syn + self.rst
        self.assertEqual(refused_handshake("fixture.pcap"), 11)
        for unmatched in (self.rst.replace("49000", "49001"), self.rst.replace("\t3\n", "\t4\n")):
            tshark.return_value = self.syn + unmatched
            with self.assertRaisesRegex(AssertionError, "missing SYN/RST"):
                refused_handshake("fixture.pcap")

    @patch("subprocess.check_output")
    def test_an_accepted_tcp_connection_is_not_a_refusal(self, tshark):
        tshark.return_value = self.syn + self.rst + self.rst.replace("0x0014", "0x0012")
        with self.assertRaisesRegex(AssertionError, "primary accepted TCP"):
            refused_handshake("fixture.pcap")

    @patch("subprocess.check_output")
    def test_close_must_follow_the_invite_on_its_connection(self, tshark):
        established = "11\t192.168.56.30\t192.168.56.20\t5060\t49000\t0x0012\t3\n"
        invite = "13\t192.168.56.20\t192.168.56.30\t49000\t5060\t0x0018\t3\n"
        fin = "15\t192.168.56.30\t192.168.56.20\t5060\t49000\t0x0011\t3\n"
        packets = [{"frame": "13", "src": "192.168.56.20", "dst": "192.168.56.30", "method": "INVITE"}]
        tshark.return_value = self.syn + established + invite + fin
        self.assertEqual(oracle["closed_invite"]("fixture.pcap", packets), 15)
        tshark.return_value = self.syn + established + invite + fin.replace("\t3\n", "\t4\n")
        with self.assertRaisesRegex(AssertionError, "expected FIN after INVITE"):
            oracle["closed_invite"]("fixture.pcap", packets)


    @patch("subprocess.check_output")
    def test_tls_retry_requires_alternate_connection_after_refusal(self, tshark):
        ingress = "5\t192.168.56.10\t192.168.56.20\t0x0018\t1\n"
        alternate_syn = "13\t192.168.56.20\t192.168.56.31\t0x0002\t4\n"
        alternate_hello = "16\t192.168.56.20\t192.168.56.31\t0x0018\t4\n"
        check = oracle["check_tls_handshakes"]

        tshark.return_value = ingress
        self.assertEqual(check("fixture.pcap", False, 11), [5])
        tshark.return_value = ingress + alternate_syn + alternate_hello
        self.assertEqual(check("fixture.pcap", True, 11), [5, 16])
        with self.assertRaises(AssertionError):
            check("fixture.pcap", True, 14)
        tshark.return_value = ingress + alternate_syn
        with self.assertRaisesRegex(AssertionError, "unexpected connection"):
            check("fixture.pcap", False, 11)


    @patch("subprocess.check_output")
    def test_tls_close_must_follow_plaintext_endpoint_on_matching_flow(self, tshark):
        accepted = "23\t192.168.56.30\t192.168.56.20\t5061\t49000\t0x0012\t3\n"
        tls_fin = "40\t192.168.56.30\t192.168.56.20\t5061\t49000\t0x0011\t3\n"
        check = oracle["primary_tls_close"]

        tshark.return_value = accepted + tls_fin
        self.assertEqual(check("fixture.pcap", 38), (40, "3"))
        with self.assertRaisesRegex(AssertionError, "FIN after endpoint FIN"):
            check("fixture.pcap", 41)
        tshark.return_value = accepted + tls_fin.replace("\t3\n", "\t4\n")
        with self.assertRaisesRegex(AssertionError, "FIN after endpoint FIN"):
            check("fixture.pcap", 38)

    @patch("subprocess.check_output")
    def test_primary_handshake_matches_the_closed_stream(self, tshark):
        tshark.return_value = (
            "5\t192.168.56.10\t192.168.56.20\t0x0018\t1\n"
            "25\t192.168.56.20\t192.168.56.30\t0x0018\t3\n"
        )
        check = oracle["check_tls_handshakes"]
        self.assertEqual(check("fixture.pcap", False, 40, primary_stream="3"), [5, 25])
        with self.assertRaises(AssertionError):
            check("fixture.pcap", False, 40, primary_stream="4")
