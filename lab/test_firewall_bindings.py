"""Check separate media binds and explicit SIP socket policy."""

from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from runpy import run_path
import unittest


FIREWALL = run_path(str(Path(__file__).resolve().parents[1] / "infrastructure/nftables/render-firewall.py"))
render = FIREWALL["render"]
sip_listener = FIREWALL["sip_listener"]


class FirewallBindingsTest(unittest.TestCase):
    primary = IPv4Address("192.168.56.20")
    media = IPv4Address("192.168.56.21")
    sip_peers = [IPv4Network("192.168.56.10/32")]
    media_peers = [IPv4Network("192.168.56.30/32")]

    def test_default_listeners_match_the_standalone_policy(self):
        config = render(self.primary, self.sip_peers, self.media_peers, "10000-39999")
        self.assertIn("ip daddr 192.168.56.20 udp dport 5060 ", config)
        self.assertIn("ip daddr 192.168.56.20 tcp dport { 5060, 5061 } ", config)
        self.assertIn("ip daddr 192.168.56.20 udp dport 10000-39999 ", config)
        self.assertIn("ip daddr { 192.168.56.20, 127.0.0.1 } udp dport 2223 ", config)

    def test_explicit_listeners_and_separate_media(self):
        sockets = [sip_listener("udp:192.168.56.20:5080"), sip_listener("tls:192.168.56.22:5081")]
        config = render(self.primary, self.sip_peers, self.media_peers, "10000-39999",
                        media_bind=self.media, sip_listeners=sockets)
        self.assertIn("ip daddr 192.168.56.20 udp dport 5080 ip saddr != @sip_peers", config)
        self.assertIn("ip daddr 192.168.56.22 tcp dport 5081 ip saddr != @sip_peers", config)
        self.assertIn("ip daddr 192.168.56.21 udp dport 10000-39999 ip saddr != @media_peers", config)
        self.assertIn("ip daddr { 192.168.56.20, 192.168.56.21, 192.168.56.22, 127.0.0.1 } udp dport 2223 ", config)
        self.assertNotIn("dport 5060", config)

    def test_udp_media_ports_cannot_overlap_signaling_on_the_same_bind(self):
        sockets = [sip_listener("udp:192.168.56.20:20000")]
        with self.assertRaisesRegex(ValueError, "conflicts with the UDP media range"):
            render(self.primary, self.sip_peers, self.media_peers, "10000-39999", sip_listeners=sockets)
        config = render(self.primary, self.sip_peers, self.media_peers, "10000-39999",
                        media_bind=self.media, sip_listeners=sockets)
        self.assertIn("ip daddr 192.168.56.20 udp dport 20000 ip saddr != @sip_peers", config)
