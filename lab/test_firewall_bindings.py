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

    def test_standard_relay_has_a_separate_media_range_and_private_ng(self):
        config = render(self.primary, self.sip_peers, self.media_peers, "20000-20199",
                        media_bind=self.media, standard_ports="20400-20599")
        self.assertIn("ip daddr 192.168.56.21 udp dport { 20000-20199, 20400-20599 } ip saddr != @media_peers", config)
        self.assertIn('iifname != "lo" ip daddr { 192.168.56.20, 192.168.56.21, 127.0.0.1 }'
                      ' udp dport { 2223, 2224 } counter drop', config)

    def test_additional_media_bind_gets_rtp_and_ng_policy(self):
        external = IPv4Address("192.168.56.22")
        args = self.primary, self.sip_peers, self.media_peers, "20000-20199"
        options = {"media_bind": self.media, "additional_media_binds": [external], "standard_ports": "20400-20599"}
        config = render(*args, **options)
        self.assertIn("ip daddr { 192.168.56.21, 192.168.56.22 } udp dport { 20000-20199, 20400-20599 }"
                      " ip saddr != @media_peers", config)
        self.assertIn('iifname != "lo" ip daddr { 192.168.56.20, 192.168.56.21, 192.168.56.22, 127.0.0.1 }'
                      ' udp dport { 2223, 2224 } counter drop', config)
        with self.assertRaisesRegex(ValueError, "UDP media range"):
            render(*args, **options, sip_listeners=[sip_listener("udp:192.168.56.20:5060"),
                                                   sip_listener("udp:192.168.56.22:20401")])

    def test_dual_relay_rejects_conflicting_ranges_and_listeners(self):
        addresses = self.primary, self.sip_peers, self.media_peers
        for standard in ("19900-20000", "20199-20299", "20001-20009"):
            with self.subTest(standard=standard), self.assertRaisesRegex(ValueError, "overlap"):
                render(*addresses, "20000-20199", standard_ports=standard)
        for standard in ("20399-20200", "1023-1030", "65500-65536", "2220-2223", "5059-5062"):
            with self.subTest(standard=standard), self.assertRaisesRegex(ValueError, "signaling and NG"):
                render(*addresses, "20000-20199", standard_ports=standard)
        for primary, standard in (("2224-2250", "20000-20199"), ("20000-20199", "2224-2250")):
            with self.subTest(primary=primary), self.assertRaisesRegex(ValueError, "Standard NG control port"):
                render(*addresses, primary, standard_ports=standard)
        for listener, message in (("udp:192.168.56.20:2224", "Standard NG control port"),
                                  ("udp:192.168.56.20:20399", "UDP media range")):
            with self.subTest(listener=listener), self.assertRaisesRegex(ValueError, message):
                render(*addresses, "20000-20199", standard_ports="20200-20399",
                       sip_listeners=[sip_listener(listener)])
        config = render(*addresses, "20000-20199", standard_ports="20200-20399",
                        sip_listeners=[sip_listener("tcp:192.168.56.20:2224")])
        self.assertIn("ip daddr 192.168.56.20 tcp dport 2224 ip saddr != @sip_peers", config)
