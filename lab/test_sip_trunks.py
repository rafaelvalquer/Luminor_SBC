"""Compile production trunk profiles with per-peer probes and paired endpoints."""

from copy import deepcopy
import unittest

import test_routing_plan_v2 as routing


def compile_profile(profile, **options):
    template = (routing.ENGINE / "templates" / "p0.cfg").read_text()
    return routing.COMPILER["compile_profile"](profile, template, **options)


class TrunkProbeTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)
        self.probes = {"interval": 5, "trunks": ["operator_a", "operator_b"]}
        self.profile["trunk_probes"] = self.probes

    def test_grouped_cadences_and_trunk_specific_timeout(self):
        self.probes["intervals"] = {"operator_a": 1, "operator_b": 60}
        config = compile_profile(self.profile)
        first, second = config.split("timer_route[luminor_probe_1, 1] {\n")[1].split(
            "timer_route[luminor_probe_60, 60] {\n")
        self.assertIn('probe_state_operator_a) != -1 && $var(probe_age) >= 2', first)
        self.assertNotIn("probe:operator_b", first)
        self.assertIn('probe_state_operator_b) != -1 && $var(probe_age) >= 120', second)
        self.assertIn('probe:operator_b', second)
        self.assertEqual(config.count('    t_new_request("OPTIONS"'), 2)

    def test_legacy_shared_interval_is_unchanged_by_equal_overrides(self):
        expected = compile_profile(self.profile)
        self.probes["intervals"] = {"operator_b": 5, "operator_a": 5}
        self.assertEqual(compile_profile(self.profile), expected)
        self.assertEqual(expected.count("timer_route[luminor_probe, 5]"), 1)
        self.assertIn('"probe:operator_a"', expected)
        self.assertIn('"probe:operator_b"', expected)

    def test_override_does_not_replace_the_legacy_interval_of_other_peers(self):
        self.probes.update(interval=300, intervals={"operator_a": 1})
        config = compile_profile(self.profile)
        self.assertIn("timer_route[luminor_probe_1, 1]", config)
        self.assertIn("timer_route[luminor_probe, 300]", config)
        self.assertIn('probe_state_operator_b) != -1 && $var(probe_age) >= 600', config)

    def test_ingress_probe_uses_only_the_configured_peer_and_port(self):
        self.probes.update(trunks=["pbx"], intervals={"pbx": 5}, report_state=True)
        self.profile["trunks"][0]["ignore_source_port"] = True
        trunk = self.profile["trunks"][0]
        config = compile_profile(self.profile)
        uri = f"sip:{trunk['address']}:{trunk['port']}"
        self.assertIn(f't_new_request("OPTIONS", "{uri}"', config)
        self.assertIn('X-Luminor-Trunk-Probe: pbx up', config)
        self.assertIn(f'$sp == {trunk["port"]}', config)

    def test_rejects_invalid_cadence_and_overrides_for_unprobed_trunks(self):
        for invalid in ({"operator_a": 0}, {"operator_a": 61}, {"operator_a": True},
                        {"operator_a": 1.5}, {"operator_a": "5"}, {"pbx": 5},
                        {"unknown": 5}, [["operator_a", 1]]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "probe intervals"):
                self.probes["intervals"] = invalid
                compile_profile(self.profile)


class EgressProxyPoolTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)
        self.pool = {"interval": 3, "endpoints": [
            {"address": "192.168.56.40", "port": 5062},
            {"address": "192.168.56.41", "port": 5063},
        ]}
        self.profile["egress_proxy_pools"] = {"operator_a": self.pool}

    def test_probe_state_and_route_are_separate_from_the_trunk(self):
        self.profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a"], "report_state": True}
        for row in self.profile["trunks"]:
            row["transport"] = "tcp"
        self.profile["trunks"][1]["include_proxy_route"] = True
        config = compile_profile(self.profile)
        self.assertIn('$ru = "sip:7000@192.168.56.30:5060;transport=tcp";', config)
        self.assertIn('$du = "sip:192.168.56.40:5062;transport=tcp";', config)
        self.assertIn('$b2b_logic.ctx(nap_proxy_route) = $du + ";lr";', config)
        self.assertIn("luminor-nap-proxy-probes", config)
        self.assertIn("X-Luminor-Nap-Proxy: operator_a 192.168.56.41:5063 up", config)
        self.assertIn("X-Luminor-Trunk-Probe: operator_a up", config)
        self.assertNotIn("X-Luminor-Trunk-Probe: nap_proxy", config)
        self.assertEqual(config.count("onreply_route {"), 1)

    def test_simulator_keeps_trunk_uri_and_identifies_runtime_proxy_policy(self):
        profile = self.profile
        del profile["routes"]
        profile["trunks"][0]["caller_id"] = {"allowed": ["6000"]}
        profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
        profile["routing_v2"] = {"routes": [
            routing.route("pool", inbound="pbx", target={"trunk": "operator_a"}),
        ]}
        simulate = routing.COMPILER["simulate_v2"]
        with_pool = simulate(profile, "pbx", "6000", "7000", 1_700_000_000)
        attempt, = with_pool["attempts"]
        self.assertEqual(attempt["outbound"], "operator_a")
        self.assertEqual(attempt["uri"], "sip:7000@192.168.56.30:5060")
        self.assertEqual(attempt.pop("next_hop_policy"), "active_egress_proxy_pool")
        self.assertFalse(with_pool["runtime_health_applied"])
        del profile["egress_proxy_pools"]
        self.assertEqual(simulate(profile, "pbx", "6000", "7000", 1_700_000_000), with_pool)

    def test_invalid_pool_is_not_compiled(self):
        for field, value, expected in (
            ("address", "192.168.56.20", "differ from local addresses"),
            ("address", "192.168.56.30", "differ from local addresses"),
            ("address", "203.0.113.2", "outside the private laboratory"),
            ("port", True, "port must be"),
            ("port", 0, "port must be"),
        ):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, expected):
                profile = deepcopy(self.profile)
                profile["egress_proxy_pools"]["operator_a"]["endpoints"][0][field] = value
                compile_profile(profile)
        self.pool["endpoints"][1] = self.pool["endpoints"][0].copy()
        with self.assertRaisesRegex(ValueError, "endpoints must be distinct"):
            compile_profile(self.profile)

    def test_response_hmr_keeps_direct_client_when_no_proxy_is_selected(self):
        self.profile["response_code_map"] = {"503": 502}
        config = compile_profile(self.profile)
        self.assertIn('($du != NULL && !b2b_client_new("primary", $ru, $du))', config)
        self.assertIn('($du == NULL && !b2b_client_new("primary", $ru))', config)
        self.assertNotIn('if ($du == NULL) { $du = $ru; }', config)

    def test_pool_membership_in_route_group_is_refused(self):
        self.profile["routes"] = [{"inbound": "pbx", "number": "7000", "route_group": "commercial"}]
        self.profile["route_groups"] = {"commercial": {
            "strategy": "priority", "currency": "BRL",
            "members": [{"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 1}],
        }}
        with self.assertRaisesRegex(ValueError, "requires? a direct route"):
            compile_profile(self.profile)

    def test_priority_probe_group_uses_selected_hop_for_each_attempt(self):
        self.profile["routes"] = [{"inbound": "pbx", "number": "7000", "route_group": "commercial"}]
        self.profile["route_groups"] = {"commercial": {
            "strategy": "priority", "availability": "probe", "currency": "BRL",
            "members": [{"trunk": f"operator_{name}", "priority": rank, "cost_micros_per_minute": 1}
                        for rank, name in enumerate(("b", "a"), 1)],
            "failover": {"retries": 1, "responses": [503]},
        }}
        self.profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a", "operator_b"]}
        self.profile["trunks"][1]["include_proxy_route"] = True
        config = compile_profile(self.profile)
        self.assertIn('if ($shv(probe_state_operator_a) == 1 && $var(nap_proxy_hop_operator_a) != "")', config)
        self.assertIn('$du = $var(nap_proxy_hop_operator_a);', config)
        self.assertIn('$var(nap_proxy_hop_operator_a) + ";lr" + "&" + "sip:7000"', config)
        self.assertIn('"@192.168.56.30:5060^" + $var(nap_proxy_hop_operator_a) + "|"', config)
        self.assertIn('b2b_client_new("alternate", $var(retry_uri), $var(retry_proxy))', config)
        self.assertIn('b2b_client_new("alternate", $var(retry_uri))', config)
        self.assertIn('$b2b_logic.ctx(nap_proxy_route) = NULL;', config)

    def test_pool_disabled_preserves_legacy_bytes(self):
        self.profile["egress_proxy_pools"] = {}
        self.assertEqual(compile_profile(self.profile), compile_profile(routing.EXAMPLE))


class RTPInterfaceTests(unittest.TestCase):
    def test_bound_interface_is_checked_and_follows_retry(self):
        profile = {
            "listener": "192.168.56.20",
            "trunks": [
                {"id": "pbx", "direction": "inbound", "address": "192.168.56.10", "port": 5060},
                {"id": "first", "direction": "outbound", "address": "192.168.56.30", "port": 5060},
                {"id": "last", "direction": "outbound", "address": "192.168.56.40", "port": 5060},
            ],
            "routes": [{"inbound": "pbx", "number": "7000", "route_group": "providers"}],
            "route_groups": {"providers": {
                "strategy": "priority", "currency": "BRL",
                "members": [{"trunk": name, "priority": priority, "cost_micros_per_minute": priority}
                            for priority, name in enumerate(("first", "last"), start=1)],
                "failover": {"retries": 1, "responses": [503]},
            }},
        }
        paired = {"ng_context_identity": True, "negotiated_v5": True, "w2_standard_draft": True}
        inventory = {"rtp_interfaces": ("inside", "outside")}
        self.assertEqual(compile_profile(profile, **paired), compile_profile(profile, **paired, **inventory))
        profile["trunks"][2]["media_interface"] = "outside"
        config = compile_profile(profile, **paired, **inventory)
        self.assertIn("# luminor-requires: nap-rtp-interface-v1 inside,outside", config)
        self.assertIn('$rtp_relay(iface) = "inside";', config)
        self.assertIn('$b2b_logic.ctx(nap_rtp_egress) = "inside";', config)
        self.assertIn('"outside&" + "sip:', config)
        self.assertIn('$b2b_logic.ctx(nap_rtp_egress) = $var(retry_nap_identity);', config)
        self.assertIn('$rtp_relay(iface) = $b2b_logic.ctx(nap_rtp_egress);', config)
        with self.assertRaisesRegex(ValueError, "requires a provisioned named"):
            compile_profile(profile, **paired)
        for invalid, error in (("unknown", "is not provisioned"), ("foo;other", "logical interface"), (None, "logical interface")):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, error):
                profile["trunks"][2]["media_interface"] = invalid
                compile_profile(profile, **paired, **inventory)


class VoipMediaTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)
        rtp = {"caller": "rtp", "callee": "rtp"}
        self.profile["media_profiles"] = {
            "wide": {**rtp, "allowed_codecs": ["PCMU", "PCMA"], "preferred_codecs": ["PCMU"]},
            "only_alaw": {**rtp, "allowed_codecs": ["PCMA"]},
            "fixed": {**rtp, "allowed_codecs": ["PCMA"], "transcode_to": "G729", "telephone_event": False},
        }
        self.ingress, self.egress, _ = self.profile["trunks"]
        self.route = self.profile["routes"][0]

    def test_global_mode_preserves_legacy_bytes_without_new_associations(self):
        baseline = compile_profile(self.profile)
        for mode in ("bridge", "pass_through"):
            with self.subTest(mode=mode):
                self.profile["voip_mode"] = mode
                self.assertEqual(compile_profile(self.profile), baseline)

    def test_global_mode_refuses_reachable_fixed_pair(self):
        self.route["media_profile"] = "fixed"
        self.assertIn("codec-transcode-G729", compile_profile(self.profile))
        for mode in ("bridge", "pass_through"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "forbids transcoding"):
                self.profile["voip_mode"] = mode
                compile_profile(self.profile)

    def test_two_nap_profiles_constrain_an_explicit_route(self):
        self.profile["voip_mode"] = "pass_through"
        self.ingress["voip_profile"] = "wide"
        self.egress["voip_profile"] = "only_alaw"
        self.route["media_profile"] = "wide"
        config = compile_profile(self.profile)
        self.assertIn('        if (!stream_exists("^audio$") || !(codec_exists("PCMA"))) {', config)
        self.assertIn('codec-strip-all codec-except-PCMA', config)
        first = routing.COMPILER["simulate"](self.profile, "pbx", "7000", 100)["selected"]
        second = routing.COMPILER["simulate"](self.profile, "pbx", "7001", 100)["selected"]
        self.assertEqual(first["effective_voip"]["allowed_codecs"], ("PCMA",))
        self.assertEqual(second["effective_voip"]["allowed_codecs"], ("PCMU", "PCMA"))
        self.assertEqual(second["effective_voip"]["preferred_codecs"], ("PCMU",))

    def test_unconfigured_group_member_does_not_inherit_peer_filter(self):
        self.egress["voip_profile"] = "only_alaw"
        self.route.pop("outbound")
        self.route["route_group"] = "pair"
        members = [{"trunk": name, "weight": 1, "priority": priority, "cost_micros_per_minute": 1}
                   for priority, name in enumerate(("operator_a", "operator_b"), start=1)]
        self.profile["route_groups"] = {"pair": {"strategy": "weighted", "currency": "BRL", "members": members}}
        config = compile_profile(self.profile)
        self.assertIn('$var(routing_v2_selected_nap) == "operator_a"', config)
        outcomes = {}
        for index in range(32):
            selected = routing.COMPILER["simulate"](self.profile, "pbx", "7000", 100, f"voip-{index}")["selected"]
            outcomes[selected["outbound"]] = selected["effective_voip"]["allowed_codecs"]
        self.assertEqual(outcomes, {"operator_a": ("PCMA",), "operator_b": ()})

    def test_automatic_conversion_keeps_common_codec_first(self):
        settings = {"negotiated_v5": True, "w2_standard_draft": True, "ng_context_identity": True}
        self.profile["voip_mode"] = "transcoding"
        self.profile["media_profiles"]["carrier"] = {
            "caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMA", "G729"],
        }
        self.profile["media_profiles"]["audio_only"] = {
            "caller": "rtp", "callee": "rtp", "telephone_event": False,
        }
        self.ingress["voip_profile"] = "wide"
        self.egress["voip_profile"] = "carrier"
        self.route["media_profile"] = "audio_only"
        with self.assertRaisesRegex(ValueError, "paired Standard/W2"):
            compile_profile(self.profile)
        config = compile_profile(self.profile, **settings)
        self.assertLess(config.index('if (codec_exists("PCMA")) {'),
                        config.index('else if (codec_exists("PCMU", "8000")) {'))
        self.assertIn('codec-mask-PCMU codec-transcode-G729', config)
        decision = routing.COMPILER["simulate"](self.profile, "pbx", "7000", 100, negotiated_v5=True)["selected"]
        effective = decision["effective_voip"]
        self.assertEqual(effective["allowed_codecs"], ("PCMA",))
        self.assertEqual(effective["automatic_fallbacks"], [
            {"source": "PCMU", "target": "G729"}, {"source": "PCMA", "target": "G729"},
        ])
        self.profile["media_profiles"]["audio_only"]["telephone_event"] = True
        decision = routing.COMPILER["simulate"](self.profile, "pbx", "7000", 100, negotiated_v5=True)["selected"]
        self.assertEqual(decision["effective_voip"]["automatic_fallbacks"], [])

    def test_invalid_profile_or_static_mismatch_is_rejected(self):
        for selected in ("missing", "fixed", []):
            with self.subTest(selected=selected), self.assertRaisesRegex(ValueError, "voip_profile"):
                self.ingress["voip_profile"] = selected
                compile_profile(self.profile)
        self.profile["media_profiles"]["only_ulaw"] = {
            "caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMU"],
        }
        self.ingress["voip_profile"] = "only_ulaw"
        self.egress["voip_profile"] = "only_alaw"
        with self.assertRaisesRegex(ValueError, "no common audio codec"):
            compile_profile(self.profile)


class NamedListenerTests(unittest.TestCase):
    def test_unassigned_listener_cannot_duplicate_a_local_socket(self):
        profile = deepcopy(routing.EXAMPLE)
        primary = {"bind": profile["listener"], "port": 5060, "transport": "udp"}
        for trunk in profile["trunks"]:
            trunk["listener"] = "primary"
        profile["sip_listeners"] = {"primary": primary, "new": dict(primary)}
        with self.assertRaisesRegex(ValueError, "SIP listener bind or advertised endpoint overlaps"):
            compile_profile(profile)


class ProxyRouteTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)
        self.ingress, self.egress, _ = self.profile["trunks"]

    def test_explicit_false_preserves_default_config(self):
        baseline = compile_profile(self.profile)
        self.egress["include_proxy_route"] = False
        self.assertEqual(compile_profile(self.profile), baseline)

    def test_generates_proxy_from_the_configured_endpoint(self):
        ip = self.egress["address"]
        self.egress.update(address="proxy.invalid", include_proxy_route=True)
        self.profile["resolved_endpoints"] = {"proxy.invalid": ip}
        config = compile_profile(self.profile)
        self.assertIn(f'$b2b_logic.ctx(nap_proxy_route) = "sip:{ip}:5060;lr";', config)
        self.assertIn('append_hf("Route: <$b2b_logic.ctx(nap_proxy_route)>', config)
        self.assertNotIn("proxy.invalid", config)

    def test_rejects_options_on_invalid_trunks(self):
        self.ingress["include_proxy_route"] = True
        with self.assertRaisesRegex(ValueError, "include_proxy_route requires an outbound UDP/TCP trunk"):
            compile_profile(self.profile)
        del self.ingress["include_proxy_route"]
        for value, transport in (("true", "udp"), (True, "tls")):
            with self.subTest(value=value, transport=transport):
                self.egress.update(include_proxy_route=value, transport=transport)
                with self.assertRaisesRegex(ValueError, "include_proxy_route requires an outbound UDP/TCP trunk"):
                    compile_profile(self.profile)


class TrunkPairTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)
        self.ingress = {**self.profile["trunks"][1], "id": "operator_a_in", "direction": "inbound"}
        self.profile["trunks"].append(self.ingress)
        self.profile["trunk_pairs"] = {"operator_a": {"ingress": "operator_a_in", "egress": "operator_a"}}

    def test_bidirectional_pair_compiles_with_existing_routes_and_ingress_checks(self):
        self.profile["routes"].append({"inbound": "operator_a_in", "outbound": "operator_b", "number": "9000"})
        config = compile_profile(self.profile)
        self.assertIn('if ($si == "192.168.56.30" && $socket_in(proto) == "UDP" && $sp == 5060)', config)
        self.assertIn('$var(ingress_trunk) = "operator_a_in";', config)
        self.assertIn('192.168.56.30:5060', config)
        self.assertIn('192.168.56.31:5060', config)

    def test_pair_probes_the_shared_endpoint_once_by_egress_id(self):
        self.profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a"]}
        config = compile_profile(self.profile)
        self.assertEqual(config.count('t_new_request("OPTIONS"'), 1)
        self.profile["trunk_probes"]["trunks"].append("operator_a_in")
        with self.assertRaisesRegex(ValueError, "paired outbound trunk"):
            compile_profile(self.profile)

    def test_rejects_unpaired_overlap_or_extra_outbound_at_paired_address(self):
        pairs = self.profile.pop("trunk_pairs")
        with self.assertRaisesRegex(ValueError, "addresses overlap"):
            compile_profile(self.profile)
        self.profile["trunk_pairs"] = pairs
        self.profile["trunks"].append({**self.profile["trunks"][1], "id": "operator_other", "port": 5070})
        with self.assertRaisesRegex(ValueError, "overlaps another outbound trunk"):
            compile_profile(self.profile)

    def test_rejects_non_matching_endpoint_or_tls_trust(self):
        for key, value in (("port", 5070), ("transport", "tcp"), ("address", "192.168.56.32")):
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "same endpoint"):
                self.profile["trunks"][-1] = {**self.ingress, key: value}
                compile_profile(self.profile)
        self.profile["trunks"][-1] = {**self.ingress, "transport": "tls"}
        with self.assertRaisesRegex(ValueError, "separate trust"):
            compile_profile(self.profile)

    def test_rejects_bad_directions_duplicate_members_and_unrelated_ids(self):
        for pairs, message in (
            ({"operator_a": {"ingress": "operator_a", "egress": "operator_a_in"}}, "existing inbound"),
            ({"unrelated": {"ingress": "operator_a_in", "egress": "operator_a"}}, "use a member"),
            ({"operator_a": {"ingress": "operator_a_in", "egress": "operator_a"},
              "operator_a_in": {"ingress": "operator_a_in", "egress": "operator_b"}}, "unshared"),
        ):
            with self.subTest(pairs=pairs), self.assertRaisesRegex(ValueError, message):
                self.profile["trunk_pairs"] = pairs
                compile_profile(self.profile)

    def test_rejects_routing_back_through_paired_egress(self):
        self.profile["routes"].append({"inbound": "operator_a_in", "outbound": "operator_a", "number": "9000"})
        with self.assertRaisesRegex(ValueError, "paired outbound trunk"):
            compile_profile(self.profile)

    def test_rejects_paired_egress_as_fallback_in_legacy_and_v2_route_groups(self):
        self.profile["route_groups"] = {"both": {"strategy": "priority", "currency": "BRL", "members": [
            {"trunk": "operator_b", "priority": 1, "cost_micros_per_minute": 0},
            {"trunk": "operator_a", "priority": 2, "cost_micros_per_minute": 0},
        ], "failover": {"retries": 1, "responses": [503]}}}
        self.profile["routes"].append({"inbound": "operator_a_in", "route_group": "both", "number": "9000"})
        with self.assertRaisesRegex(ValueError, "paired outbound trunk"):
            compile_profile(self.profile)
        self.profile["routes"].pop()
        self.ingress["caller_id"] = {"allowed": ["6100"]}
        self.profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
        self.profile["routing_v2"] = {"routes": [
            routing.route(inbound="operator_a_in", target={"group": "both"})
        ]}
        with self.assertRaisesRegex(ValueError, "paired outbound trunk"):
            compile_profile(self.profile)


class TrunkFromTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)

    def test_empty_from_preserves_the_legacy_artifact(self):
        legacy = compile_profile(self.profile)
        self.profile["trunks"][1]["egress_from"] = ""
        self.assertEqual(compile_profile(self.profile), legacy)

    def test_from_cannot_bypass_the_inbound_caller_id_allowlist(self):
        self.profile["trunks"][0]["caller_id"] = {"allowed": ["1000"]}
        self.profile["trunks"][1]["egress_from"] = "sip:1001@carrier.example"
        with self.assertRaisesRegex(ValueError, "not authorized by the inbound caller ID policy"):
            compile_profile(self.profile)
        self.profile["trunks"][1]["egress_from"] = "sip:1000@carrier.example"
        self.assertIn('$b2b_logic.ctx(nap_egress_from) = "sip:1000@carrier.example";', compile_profile(self.profile))

    def test_from_is_explicit_per_direct_and_retry_peer(self):
        identity = "sip:551140001234@operadora.example"
        self.profile["trunks"][1]["egress_from"] = identity
        self.profile["route_groups"] = {"failover": {
            "strategy": "priority", "currency": "BRL",
            "members": [{"trunk": f"operator_{name}", "priority": rank, "cost_micros_per_minute": rank}
                        for rank, name in enumerate(("a", "b"), start=1)],
            "failover": {"retries": 1, "responses": [503]},
        }}
        self.profile["routes"].append({"inbound": "pbx", "route_group": "failover", "number": "9998"})
        artifact = compile_profile(self.profile)
        self.assertIn('modparam("b2b_logic", "luminor_nap_from_policy", 1)', artifact)
        self.assertIn(f'$b2b_logic.ctx(nap_egress_from) = "{identity}";', artifact)
        self.assertIn('$b2b_logic.ctx(nap_egress_from) = NULL;', artifact)
        self.assertIn('"&" + "sip:9998" + "@192.168.56.31:5060', artifact)
        self.profile["trunks"][2]["egress_from"] = "sip:551140009876@operadora.example"
        self.assertIn('"sip:551140009876@operadora.example&" + "sip:9998"', compile_profile(self.profile))

    def test_rejects_from_header_text_and_queue_delimiters(self):
        for value in (False, "sip:1000@carrier.example\r\nX-Injected: yes",
                      "sip:1000@carrier.example&destination", "<sip:1000@carrier.example>",
                      "sip:1000:secret@carrier.example", "sip:1000@carrier.example:65536",
                      "sip:1000@carrier.example;tag=inserted"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "egress_from"):
                self.profile["trunks"][1]["egress_from"] = value
                compile_profile(self.profile)
        del self.profile["trunks"][1]["egress_from"]
        self.profile["trunks"][0]["egress_from"] = "sip:1000@carrier.example"
        with self.assertRaisesRegex(ValueError, "egress_from"):
            compile_profile(self.profile)

    def test_dynamic_route_uses_the_winning_members_from(self):
        identity = "sips:6000@carrier.example:5061"
        self.profile["trunks"][2]["egress_from"] = identity
        self.profile["routes"].append({"inbound": "pbx", "route_group": "dynamic", "number": "9998"})
        self.profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a", "operator_b"]}
        for strategy, extra, members in (
            ("priority", {"availability": "probe"}, ({}, {})),
            ("weighted", {}, ({"weight": 1}, {"weight": 2})),
            ("least_cost", {}, ({}, {"tariffs": [{
                "prefix": "99", "cost_micros_per_minute": 1,
                "valid_from": "2026-01-01T00:00:00Z", "valid_until": "2027-02-01T00:00:00Z",
            }]})),
        ):
            with self.subTest(strategy=strategy):
                self.profile["route_groups"] = {"dynamic": {
                    "strategy": strategy, "currency": "BRL", **extra,
                    "members": [{"trunk": f"operator_{name}", "priority": rank, "cost_micros_per_minute": rank + 2,
                                 **policy} for rank, (name, policy) in enumerate(zip("ab", members, strict=True), start=1)],
                }}
                artifact = compile_profile(self.profile)
                self.assertIn('$var(nap_egress_from) = "";', artifact)
                self.assertIn(f'$var(nap_egress_from) = "{identity}";', artifact)
                self.assertIn('$b2b_logic.ctx(nap_egress_from) = $var(nap_egress_from);', artifact)


class TrunkUserAgentTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)

    def test_explicitly_disabled_policy_preserves_the_legacy_artifact(self):
        original = compile_profile(self.profile)
        self.profile["trunks"][0]["user_agent"] = {"forward": False, "received": "", "sent": ""}
        self.assertEqual(compile_profile(self.profile), original)

    def test_policy_is_validated_and_never_inserted_as_unescaped_script_text(self):
        policy = {"forward": True, "received": 'Modelo / "UM" & Outros', "sent": "Luminor SIP"}
        self.profile["trunks"][0]["user_agent"] = policy
        artifact = compile_profile(self.profile)
        self.assertNotIn(policy["received"], artifact)
        self.assertIn(f'nap_ua_ingress) = "1:{policy["received"].encode().hex()}:{policy["sent"].encode().hex()}";', artifact)
        self.assertIn('modparam("b2b_logic", "luminor_nap_ua_policy", 1)', artifact)
        for invalid in ({"sent": "Marca\r\nContact: sip:invalido"}, {"sent": "á"},
                        {"forward": 1}, {"other": "test"}, {"received": " "}, {"sent": "a" * 129}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "user_agent"):
                self.profile["trunks"][0]["user_agent"] = invalid
                compile_profile(self.profile)

    def test_retry_metadata_combines_from_user_agent_and_mux(self):
        identity = "sip:1000@carrier.example"
        self.profile["trunks"][1].update(egress_from=identity, rtcp_mux=True)
        self.profile["trunks"][2]["user_agent"] = {"sent": "Novo"}
        self.profile["route_groups"] = {"failover": {
            "strategy": "priority", "currency": "BRL",
            "members": [{"trunk": f"operator_{name}", "priority": rank, "cost_micros_per_minute": rank}
                        for rank, name in enumerate(("a", "b"), start=1)],
            "failover": {"retries": 1, "responses": [503]},
        }}
        self.profile["routes"].append({"inbound": "pbx", "route_group": "failover", "number": "9998"})
        artifact = compile_profile(self.profile)
        self.assertIn('"0&0::4e6f766f&" + "sip:9998"', artifact)
        self.assertIn('$b2b_logic.ctx(nap_ua_egress) = NULL;', artifact)
        self.assertIn('$var(retry_nap_endpoint) = $(var(retry_mux_target){s.select,2,&});', artifact)


class TrunkAssertedIdentityTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)
        self.ingress = self.profile["trunks"][0]
        self.ingress.update(caller_id={"allowed": ["6000", "+55116100"]},
                            digest={"username": "pbx", "realm": "provider", "secret_env": "LUMINOR_SIP_LAB"})

    def test_engine_uses_asserted_identity_only_after_from_and_digest(self):
        baseline = compile_profile(self.profile)
        self.ingress["trust_asserted_identity"] = False
        self.assertEqual(compile_profile(self.profile), baseline)
        self.ingress["trust_asserted_identity"] = True
        rendered = compile_profile(self.profile)
        self.assertLess(rendered.index('pv_proxy_authorize("provider")'), rendered.index("switch ($fU)"))
        self.assertLess(rendered.index("switch ($fU)"), rendered.index("$var(nap_pai_uri) = $ai"))
        self.assertIn('case "+55116100":', rendered)
        self.assertIn('remove_hf("P-Asserted-Identity");', rendered)

    def test_rejects_untrusted_or_non_ingress_configuration(self):
        self.ingress["trust_asserted_identity"] = True
        digest = self.ingress.pop("digest")
        with self.assertRaisesRegex(ValueError, "Caller ID allowlist and Digest or mutual TLS"):
            compile_profile(self.profile)
        self.ingress["digest"] = digest
        del self.ingress["caller_id"]
        with self.assertRaisesRegex(ValueError, "Caller ID allowlist and Digest or mutual TLS"):
            compile_profile(self.profile)
        self.ingress["trust_asserted_identity"] = False
        self.profile["trunks"][1]["trust_asserted_identity"] = True
        with self.assertRaisesRegex(ValueError, "requires an inbound trunk"):
            compile_profile(self.profile)


class TrunkFallbackTimeoutTests(unittest.TestCase):
    def profile(self):
        profile = deepcopy(routing.EXAMPLE)
        profile["route_groups"] = {"failover": {
            "strategy": "priority", "currency": "BRL",
            "members": [{"trunk": f"operator_{name}", "priority": rank, "cost_micros_per_minute": rank}
                        for rank, name in enumerate(("a", "b"), start=1)],
            "failover": {"retries": 1, "responses": [408]},
        }}
        profile["routes"].append({"inbound": "pbx", "route_group": "failover", "number": "9998"})
        return profile

    def test_timeout_applies_only_to_initial_invites_with_configured_alternatives(self):
        profile = self.profile()
        baseline = compile_profile(profile)
        profile["trunks"][0]["fallback_timeout_ms"] = 5000
        artifact = compile_profile(profile)
        self.assertNotIn("$T_fr_timeout", baseline)
        self.assertIn('$b2b_logic.ctx(failover_timeout_seconds) = "5";', artifact)
        self.assertIn('$T_fr_timeout = $(b2b_logic.ctx(failover_timeout_seconds){s.int});', artifact)
        self.assertIn('!has_totag() && $b2b_logic.ctx(failover_timeout_seconds) != NULL', artifact)
        self.assertNotIn("$T_fr_inv_timeout", artifact)

    def test_timeout_requires_whole_seconds_and_408_and_respects_global_lifetime(self):
        profile = self.profile()
        for invalid in (5001, 0, 121000, True, "5000"):
            with self.subTest(value=invalid), self.assertRaisesRegex(ValueError, "fallback_timeout_ms"):
                profile["trunks"][0]["fallback_timeout_ms"] = invalid
                compile_profile(profile)
        profile["trunks"][0]["fallback_timeout_ms"] = 5000
        profile["setup_timeout_seconds"] = 5
        with self.assertRaisesRegex(ValueError, "shorter than setup_timeout_seconds"):
            compile_profile(profile)
        del profile["setup_timeout_seconds"]
        profile["route_groups"]["failover"]["failover"]["responses"] = [503]
        with self.assertRaisesRegex(ValueError, "accepts SIP 408"):
            compile_profile(profile)


class TrunkSessionDurationTests(unittest.TestCase):
    def test_configures_one_scanner_and_scopes_duration_to_ingress(self):
        profile = TrunkFallbackTimeoutTests().profile()
        profile["setup_timeout_seconds"] = 15
        baseline = compile_profile(profile)
        self.assertNotIn("luminor_nap_duration_policy", baseline)
        profile["trunks"][0]["max_session_duration_seconds"] = 3600
        artifact = compile_profile(profile)
        self.assertEqual(artifact.count('modparam("b2b_logic", "cleanup_period", 1)'), 1)
        self.assertIn('modparam("b2b_logic", "luminor_nap_duration_policy", 1)', artifact)
        self.assertIn('b2b_init_request("luminor_failover", "setup-timeout=15",', artifact)
        setting = '$b2b_logic.ctx(nap_max_duration) = "3600";'
        self.assertIn('if ($var(ingress_trunk) == "pbx") {\n        ' + setting, artifact)
        self.assertLess(artifact.index(setting), artifact.index('b2b_init_request("luminor_failover"'))

    def test_rejects_invalid_values_and_egress_override(self):
        profile = deepcopy(routing.EXAMPLE)
        for invalid in (0, -1, 43201, 1.5, "300", True):
            with self.subTest(value=invalid), self.assertRaisesRegex(ValueError, "max_session_duration_seconds"):
                profile["trunks"][0]["max_session_duration_seconds"] = invalid
                compile_profile(profile)
        profile["trunks"][0]["max_session_duration_seconds"] = 43200
        self.assertIn('nap_max_duration) = "43200";', compile_profile(profile))
        profile["trunks"][1]["max_session_duration_seconds"] = 60
        with self.assertRaisesRegex(ValueError, "requires ingress"):
            compile_profile(profile)


class TrunkSIPIdleTimeoutTests(unittest.TestCase):
    def test_idle_policy_preserves_legacy_and_coexists_with_duration(self):
        profile = TrunkFallbackTimeoutTests().profile()
        profile["setup_timeout_seconds"] = 15
        profile["trunks"][0]["max_session_duration_seconds"] = 3600
        baseline = compile_profile(profile)
        self.assertNotIn("luminor_nap_idle_policy", baseline)
        self.assertNotIn("nap_idle_timeout", baseline)

        profile["trunks"][0]["sip_idle_timeout_seconds"] = 45
        artifact = compile_profile(profile)
        self.assertEqual(artifact.count('modparam("b2b_logic", "cleanup_period", 1)'), 1)
        self.assertIn('modparam("b2b_logic", "luminor_nap_idle_policy", 1)', artifact)
        self.assertIn('$b2b_logic.ctx(nap_max_duration) = "3600";', artifact)
        setting = '$b2b_logic.ctx(nap_idle_timeout) = "45";'
        self.assertIn('if ($var(ingress_trunk) == "pbx") {\n        ' + setting, artifact)
        self.assertLess(artifact.index(setting), artifact.index('b2b_init_request("luminor_failover"'))

        del profile["trunks"][0]["sip_idle_timeout_seconds"]
        self.assertEqual(compile_profile(profile), baseline)

    def test_idle_rejects_invalid_values_and_egress(self):
        profile = deepcopy(routing.EXAMPLE)
        for invalid in (0, -1, 43201, 1.5, "300", True, None):
            with self.subTest(value=invalid), self.assertRaisesRegex(ValueError, "sip_idle_timeout_seconds"):
                profile["trunks"][0]["sip_idle_timeout_seconds"] = invalid
                compile_profile(profile)
        for allowed in (1, 43200):
            profile["trunks"][0]["sip_idle_timeout_seconds"] = allowed
            self.assertIn(f'nap_idle_timeout) = "{allowed}";', compile_profile(profile))
        profile["trunks"][1]["sip_idle_timeout_seconds"] = 45
        with self.assertRaisesRegex(ValueError, "sip_idle_timeout_seconds requires ingress"):
            compile_profile(profile)


class TrunkCalledNumberTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)
        self.ingress = self.profile["trunks"][0]

    def test_default_is_unchanged_and_to_is_applied_after_digest(self):
        self.ingress["digest"] = {"username": "pbx", "realm": "preview", "secret_env": "LUMINOR_SIP_LAB"}
        baseline = compile_profile(self.profile)
        self.ingress["called_number_source"] = "request_uri"
        self.assertEqual(compile_profile(self.profile), baseline)
        self.ingress["called_number_source"] = "to"
        config = compile_profile(self.profile)
        self.assertLess(config.index('pv_proxy_authorize("preview")'), config.index('$hdrcnt(To) != 1'))
        self.assertLess(config.index('$rU = $var(nap_called_number)'), config.index('$rU == "7000"'))

    def test_rejects_invalid_source_and_egress_override(self):
        for source in (True, [], "", "from", 1):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "called_number_source"):
                self.ingress["called_number_source"] = source
                compile_profile(self.profile)
        self.ingress["called_number_source"] = "request_uri"
        self.profile["trunks"][1]["called_number_source"] = "to"
        with self.assertRaisesRegex(ValueError, "called_number_source"):
            compile_profile(self.profile)

    def test_invite_preview_selects_hmr_by_effective_number_from_to(self):
        self.profile["header_rules"] = [{
            "name": "called-number", "priority": 1, "direction": "outbound", "message": "request",
            "method": "INVITE", "inbound": "pbx", "prefix": "7001", "header": "X-Test-Number",
            "operation": "add", "value": "from-to", "enabled": True,
        }]
        simulate = routing.COMPILER["simulate_headers"]
        raw = b"INVITE sip:7000@192.168.56.20 SIP/2.0\r\nTo: <tel:7001>\r\nCSeq: 1 INVITE\r\n\r\n"
        self.assertEqual(simulate(self.profile, "pbx", raw)["added"], [])
        self.ingress["called_number_source"] = "to"
        for uri in (b"<tel:7001>", b'"PBX" <sip:7001@pbx.invalid>', b"<sips:7001@pbx.invalid>"):
            with self.subTest(uri=uri):
                invite = raw.replace(b"<tel:7001>", uri).replace(b"sip:7000@", b"sip:pbx-contact@")
                result = simulate(self.profile, "pbx", invite)
                self.assertIn("x-test-number: from-to", result["result"])
        with self.assertRaisesRegex(ValueError, "numeric To user"):
            simulate(self.profile, "pbx", raw.replace(b"tel:7001", b"sip:attendant@pbx.invalid"))
        with self.assertRaisesRegex(ValueError, "single To URI"):
            simulate(self.profile, "pbx", raw.replace(b"<tel:7001>", b"<tel:7000>, <tel:7001>"))


class TrunkAdditionalIngressListenerTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)
        self.profile["sip_listeners"] = {
            "udp_access": {"bind": self.profile["listener"], "port": 5062, "transport": "udp"},
            "tcp_access": {"bind": self.profile["listener"], "port": 5063, "transport": "tcp"},
        }
        for row in self.profile["trunks"]:
            row["listener"] = "udp_access"
        self.ingress = self.profile["trunks"][0]
        self.ingress["additional_ingress_listener"] = "tcp_access"

    def test_compiler_enables_both_sockets_and_keeps_udp_source_port(self):
        artifact = compile_profile(self.profile)
        self.assertIn('loadmodule "proto_tcp.so"', artifact)
        self.assertIn('socket=tcp:192.168.56.20:5063', artifact)
        self.assertIn('$socket_in(proto) == "UDP" && $sp == 5060', artifact)
        self.assertIn('$socket_in(proto) == "TCP" && $socket_in(ip) == "192.168.56.20"', artifact)
        self.assertNotIn('$socket_in(proto) == "TCP" && $sp', artifact)
        self.assertEqual(artifact.count('$var(ingress_trunk) = "pbx";'), 2)

    def test_udp_alternate_respects_explicit_choice_to_ignore_port(self):
        self.ingress.update(transport="tcp", listener="tcp_access", additional_ingress_listener="udp_access",
                            ignore_source_port=True)
        for row in self.profile["trunks"][1:]:
            row.update(transport="tcp", listener="tcp_access")
        artifact = compile_profile(self.profile)
        self.assertNotIn('$sp == 5060', artifact)
        self.assertEqual(artifact.count('$var(ingress_trunk) = "pbx";'), 2)

    def test_rejects_same_protocol_unknown_and_egress_binding(self):
        for listener in ("udp_access", "absent", [], True):
            with self.subTest(listener=listener), self.assertRaisesRegex(ValueError, "additional_ingress_listener"):
                self.ingress["additional_ingress_listener"] = listener
                compile_profile(self.profile)
        self.ingress["additional_ingress_listener"] = "tcp_access"
        self.profile["trunks"][1]["additional_ingress_listener"] = "tcp_access"
        with self.assertRaisesRegex(ValueError, "additional_ingress_listener"):
            compile_profile(self.profile)

    def test_global_setup_timer_keeps_static_udp_contract(self):
        fixture = TrunkFallbackTimeoutTests().profile()
        self.profile["route_groups"] = fixture["route_groups"]
        self.profile["routes"] = fixture["routes"]
        self.profile["setup_timeout_seconds"] = 12
        with self.assertRaisesRegex(ValueError, "requires static UDP"):
            compile_profile(self.profile)


class TrunkUDPSourceRoutingTests(unittest.TestCase):
    def test_explicit_off_keeps_legacy_config_and_enabled_uses_only_udp_after_auth(self):
        profile = deepcopy(routing.EXAMPLE)
        ingress = profile["trunks"][0]
        ingress["digest"] = {"username": "pbx", "realm": "pin-source", "secret_env": "LUMINOR_SIP_LAB"}
        baseline = compile_profile(profile)
        ingress["route_requests_to_source"] = False
        self.assertEqual(compile_profile(profile), baseline)
        ingress["route_requests_to_source"] = True
        artifact = compile_profile(profile)
        condition = '$socket_in(proto) == "UDP" && ($var(ingress_trunk) == "pbx") && !b2b_pin_udp_source()'
        self.assertIn(condition, artifact)
        self.assertLess(artifact.index('pv_proxy_authorize("pin-source")'), artifact.index(condition))

    def test_egress_and_non_boolean_are_refused(self):
        profile = deepcopy(routing.EXAMPLE)
        profile["trunks"][0]["route_requests_to_source"] = "true"
        with self.assertRaisesRegex(ValueError, "route_requests_to_source"):
            compile_profile(profile)
        profile["trunks"][0]["route_requests_to_source"] = True
        profile["trunks"][1]["route_requests_to_source"] = True
        with self.assertRaisesRegex(ValueError, "route_requests_to_source"):
            compile_profile(profile)

    def test_alternate_udp_allows_pinning_but_only_for_udp_packets(self):
        case = TrunkAdditionalIngressListenerTests()
        case.setUp()
        case.ingress.update(transport="tcp", listener="tcp_access", additional_ingress_listener="udp_access",
                            route_requests_to_source=True)
        for row in case.profile["trunks"][1:]:
            row.update(transport="tcp", listener="tcp_access")
        artifact = compile_profile(case.profile)
        self.assertIn('$socket_in(proto) == "UDP" && ($var(ingress_trunk) == "pbx") && !b2b_pin_udp_source()', artifact)
        del case.ingress["additional_ingress_listener"]
        with self.assertRaisesRegex(ValueError, "route_requests_to_source"):
            compile_profile(case.profile)


class TrunkMandatoryIngressProxyTests(unittest.TestCase):
    def setUp(self):
        self.profile = deepcopy(routing.EXAMPLE)
        self.profile["sip_listeners"] = {"front": {"bind": self.profile["listener"], "port": 5060, "transport": "udp"}}
        self.profile["network_groups"] = {"proxies": ["proxy.invalid"]}
        self.profile["resolved_endpoints"] = {"proxy.invalid": "192.168.56.12"}
        for row in self.profile["trunks"]:
            row["listener"] = "front"
        self.ingress = self.profile["trunks"][0]
        self.ingress["source_group"] = "proxies"
        self.profile["trunk_probes"] = {"interval": 10, "trunks": ["pbx", "operator_a"]}

    def test_proxy_replaces_direct_origin_and_probe_destination(self):
        baseline = compile_profile(self.profile)
        self.ingress["force_ingress_proxy"] = False
        self.assertEqual(compile_profile(self.profile), baseline)
        self.assertIn('$si == "192.168.56.10" || $si == 192.168.56.12/32', baseline)
        self.ingress["force_ingress_proxy"] = True
        artifact = compile_profile(self.profile)
        self.assertIn('if ($si == "192.168.56.12" && $socket_in(proto) == "UDP"', artifact)
        self.assertNotIn('192.168.56.10', artifact)
        self.assertIn('t_new_request("OPTIONS", "sip:192.168.56.12:5060",', artifact)
        self.assertIn('t_new_request("OPTIONS", "sip:192.168.56.30:5060",', artifact)

    def test_requires_one_distinct_approved_proxy(self):
        self.ingress["force_ingress_proxy"] = True
        del self.profile["resolved_endpoints"]
        for members in (["192.168.56.10"], ["192.168.56.12/30"], ["192.168.56.12", "192.168.56.13"]):
            self.profile["network_groups"]["proxies"] = members
            with self.subTest(members=members), self.assertRaisesRegex(ValueError, "requires one proxy IPv4"):
                compile_profile(self.profile)
        self.profile["network_groups"]["proxies"] = ["192.168.56.30"]
        with self.assertRaisesRegex(ValueError, "overlaps.*outbound SIP peer"):
            compile_profile(self.profile)
        del self.ingress["source_group"]
        with self.assertRaisesRegex(ValueError, "requires one proxy IPv4"):
            compile_profile(self.profile)

    def test_refuses_egress_and_non_boolean(self):
        self.ingress["force_ingress_proxy"] = "yes"
        with self.assertRaisesRegex(ValueError, "force_ingress_proxy"):
            compile_profile(self.profile)
        self.ingress["force_ingress_proxy"] = True
        self.profile["trunks"][1]["force_ingress_proxy"] = False
        with self.assertRaisesRegex(ValueError, "requires an inbound trunk"):
            compile_profile(self.profile)
