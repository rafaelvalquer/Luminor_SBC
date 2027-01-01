"""Exercise the source allowlist contract without live DNS or network access."""

from pathlib import Path
from runpy import run_path
import unittest


ENGINE = Path(__file__).resolve().parents[1] / "engines/opensips"
COMPILER = run_path(str(ENGINE / "compile-trunks.py"))
TEMPLATE = (ENGINE / "templates/p0.cfg").read_text(encoding="utf-8")


def profile():
    return {
        "listener": "198.51.100.20",
        "allow_public_sip_peers": True,
        "sip_listeners": {
            "access": {"bind": "198.51.100.20", "transport": "udp", "port": 5062,
                       "advertised_ip": "198.51.100.21", "advertised_port": 6062},
        },
        "network_groups": {"customers": ["192.0.2.13", "192.0.2.64/29", "edge.invalid"]},
        "ip_groups": {"customers": {"members": ["pbx"], "max_sessions": 4}},
        "resolved_endpoints": {"edge.invalid": "192.0.2.16", "carrier.invalid": "203.0.113.31"},
        "trunks": [
            {"id": "pbx", "direction": "inbound", "address": "192.0.2.10", "port": 5060,
             "listener": "access", "source_group": "customers",
             "digest": {"username": "pbx", "realm": "lab.invalid", "secret_env": "LUMINOR_SIP_PBX"}},
            {"id": "primary", "direction": "outbound", "address": "203.0.113.30", "port": 5060,
             "listener": "access"},
            {"id": "alternate", "direction": "outbound", "address": "carrier.invalid", "port": 5060,
             "listener": "access"},
        ],
        "route_groups": {"carrier": {
            "strategy": "least_cost", "currency": "BRL",
            "members": [
                {"trunk": "primary", "priority": 1, "cost_micros_per_minute": 1},
                {"trunk": "alternate", "priority": 2, "cost_micros_per_minute": 2},
            ],
            "failover": {"retries": 1, "responses": [503]},
        }},
        "routes": [{"inbound": "pbx", "number": "7000", "route_group": "carrier"}],
    }


def compile_profile(route_profile):
    return COMPILER["compile_profile"](route_profile, TEMPLATE)


class NetworkGroupsTest(unittest.TestCase):
    def test_additional_origins_keep_socket_udp_source_port_digest_and_cac(self):
        config = compile_profile(profile())
        self.assertIn(
            'if (($si == "192.0.2.10" || $si == 192.0.2.13/32 || $si == 192.0.2.16/32 || $si == 192.0.2.64/29)'
            ' && $socket_in(proto) == "UDP" && $sp == 5060 && $socket_in(ip) == "198.51.100.20"'
            ' && $socket_in(port) == 5062) {',
            config,
        )
        self.assertIn('$var(ingress_trunk) = "pbx";', config)
        self.assertIn('proxy_authorize("lab.invalid")', config)
        self.assertIn("b2b_reserve_session(0, 4)", config)
        self.assertIn("sip:7000@203.0.113.30:5060", config)
        self.assertIn("@203.0.113.31:5060|", config)
        self.assertNotIn("edge.invalid", config)
        self.assertNotIn("carrier.invalid", config)

    def test_source_user_filter_follows_digest_and_default_preserves_legacy_bytes(self):
        settings = profile()
        original = compile_profile(settings)
        settings["trunks"][0].update(source_user_match="always", ignore_source_port=False)
        self.assertEqual(compile_profile(settings), original)
        settings["trunks"][0].update(source_user_match="from_or_to", ignore_source_port=True)
        config = compile_profile(settings)
        self.assertNotIn("$sp == 5060", config)
        self.assertIn('$si == 192.0.2.64/29', config)
        self.assertLess(config.index('proxy_authorize("lab.invalid")'),
                        config.index('send_reply(403, "SIP Source User Required")'))

    def test_hold_policy_keeps_admission_and_requires_uniform_group_egress(self):
        settings = profile()
        original = compile_profile(settings)
        settings["trunks"][0]["hold_forwarding"] = True
        self.assertEqual(compile_profile(settings), original)

        settings["trunks"][0]["hold_forwarding"] = False
        settings["response_code_map"] = {"503": 500}
        config = compile_profile(settings)
        self.assertIn('modparam("b2b_logic", "luminor_hold_policy", 1)', config)
        self.assertLess(config.index('proxy_authorize("lab.invalid")'), config.index('ctx(nap_hold_in) = "1"'))
        self.assertNotIn('ctx(nap_hold_out) = "1"', config)

        settings["trunks"][1]["hold_forwarding"] = False
        with self.assertRaisesRegex(ValueError, "same HOLD forwarding policy"):
            compile_profile(settings)
        settings["trunks"][2]["hold_forwarding"] = False
        self.assertIn('ctx(nap_hold_out) = "1"', compile_profile(settings))

    def test_rtcp_mux_tracks_group_attempt_and_keeps_digest_and_listener(self):
        settings = profile()
        original = compile_profile(settings)
        settings["trunks"][2]["rtcp_mux"] = False
        self.assertEqual(compile_profile(settings), original)

        settings["trunks"][2]["rtcp_mux"] = True
        config = compile_profile(settings)
        self.assertIn('"1access#" + "sip:7000" + "@203.0.113.31:5060|"', config)
        self.assertIn('$(var(retry_mux_target){s.select,0,#})', config)
        self.assertIn('$b2b_logic.ctx(failover_rtcp_mux) = $(var(retry_entry){s.substr,0,1});', config)
        self.assertIn('$rtp_relay_ctx(nap_rtcp_mux) = 1;', config)
        self.assertIn('$rtp_relay_ctx(nap_rtcp_mux) = 0;', config)
        self.assertIn('proxy_authorize("lab.invalid")', config)

    def test_rtcp_mux_follows_weighted_egress_selection(self):
        settings = profile()
        group = settings["route_groups"]["carrier"]
        group["strategy"] = "weighted"
        group.pop("failover")
        for member in group["members"]:
            member["weight"] = 1
        settings["trunks"][2]["rtcp_mux"] = True
        config = compile_profile(settings)
        self.assertIn('$var(weighted_target) = "@203.0.113.30:5060"; $var(nap_rtcp_mux) = 0;', config)
        self.assertIn('$var(weighted_target) = "@203.0.113.31:5060"; $var(nap_rtcp_mux) = 1;', config)
        self.assertIn('$rtp_relay_ctx(nap_rtcp_mux) = $var(nap_rtcp_mux);', config)

    def test_invalid_ingress_policy_is_rejected(self):
        for index, field, value in (
            (0, "source_user_match", ["from"]),
            (0, "source_user_match", "pai"),
            (1, "source_user_match", "from"),
            (0, "ignore_source_port", 1),
            (0, "hold_forwarding", 0),
            (0, "rtcp_mux", True),
            (1, "rtcp_mux", "true"),
            (1, "ignore_source_port", True),
        ):
            with self.subTest(trunk=index, field=field, value=value):
                settings = profile()
                settings["trunks"][index][field] = value
                with self.assertRaisesRegex(ValueError, field):
                    compile_profile(settings)

    def test_public_peers_require_the_boolean_opt_in_and_named_listeners(self):
        for value in (None, "true", 1, False):
            with self.subTest(value=value):
                settings = profile()
                settings["allow_public_sip_peers"] = value
                with self.assertRaisesRegex(ValueError, "Boolean|outside the private"):
                    compile_profile(settings)
        settings = profile()
        del settings["allow_public_sip_peers"]
        with self.assertRaisesRegex(ValueError, "outside the private"):
            compile_profile(settings)
        settings = profile()
        settings["listener"] = "192.168.56.20"
        del settings["sip_listeners"]
        with self.assertRaisesRegex(ValueError, "requires a Boolean and named listeners"):
            compile_profile(settings)
        settings = profile()
        settings["trunks"][2]["address"] = "203.0.113.31"
        settings["trunks"][1]["address"] = "224.0.0.15"
        with self.assertRaisesRegex(ValueError, "not a unicast IPv4 SIP peer"):
            compile_profile(settings)

    def test_refuses_empty_unpinned_or_overlapping_network_groups(self):
        for members, message in (
            ([], "non-empty list"),
            (["unknown.invalid"], "approved IPv4 address"),
            (["192.0.2.12/28"], "host bits set"),
            (["192.0.2.0/255.255.255.0"], "canonical IPv4 prefix"),
            (["0.0.0.0/0"], "only unicast IPv4"),
            (["192.0.2.13", "192.0.2.0/28"], "entries overlap"),
            (["edge.invalid", "192.0.2.16"], "entries overlap"),
            (["198.51.100.16/28"], "overlaps a listener"),
            (["198.51.100.21"], "overlaps a listener"),
            (["203.0.113.16/28"], "outbound SIP peer"),
            (["192.0.2.12"], "overlaps the inbound source of branch"),
        ):
            with self.subTest(members=members):
                settings = profile()
                settings["network_groups"]["customers"] = members
                if "edge.invalid" not in members:
                    del settings["resolved_endpoints"]["edge.invalid"]
                settings["trunks"].append({"id": "branch", "direction": "inbound", "address": "192.0.2.12",
                                           "port": 5060, "listener": "access"})
                with self.assertRaisesRegex(ValueError, message):
                    compile_profile(settings)

    def test_trunk_ownership_and_unused_source_groups(self):
        settings = profile()
        settings["network_groups"]["branch"] = ["192.0.2.64/30"]
        with self.assertRaisesRegex(ValueError, "every network group must be referenced"):
            compile_profile(settings)
        settings["trunks"].append({"id": "branch", "direction": "inbound", "address": "192.0.2.12",
                                   "port": 5060, "listener": "access", "source_group": "branch"})
        with self.assertRaisesRegex(ValueError, "overlaps the inbound source"):
            compile_profile(settings)
        outbound = profile()
        outbound["trunks"][1]["source_group"] = "customers"
        with self.assertRaisesRegex(ValueError, "requires an inbound trunk"):
            compile_profile(outbound)
        private = profile()
        private["allow_public_sip_peers"] = False
        private["resolved_endpoints"] = {"edge.invalid": "10.1.2.16", "carrier.invalid": "10.2.3.31"}
        private["trunks"][0]["address"] = "10.1.2.10"
        private["trunks"][1]["address"] = "10.2.3.30"
        private["network_groups"]["customers"] = ["10.1.2.0/28", "edge.invalid"]
        self.assertIn("$si == 10.1.2.0/28", compile_profile(private))

    def test_tls_source_group_requires_a_pinned_authenticated_connection(self):
        settings = profile()
        settings["trunks"][2]["address"] = settings["resolved_endpoints"].pop("carrier.invalid")
        settings["sip_listeners"]["access"]["transport"] = "tls"
        for trunk in settings["trunks"]:
            trunk["transport"] = "tls"
        settings["tls"] = {"certificate": "/test/host.pem", "private_key": "/test/key.pem",
                           "ingress_ca": "/test/ingress.pem", "egress_ca": "/test/egress.pem"}
        with self.assertRaisesRegex(ValueError, "requires reuse_tls_flow"):
            compile_profile(settings)
        settings["trunks"][0]["reuse_tls_flow"] = True
        config = compile_profile(settings)
        self.assertIn("b2b_pin_tls_flow()", config)
        self.assertNotIn("$sp == 5060", config)


if __name__ == "__main__":
    unittest.main()
