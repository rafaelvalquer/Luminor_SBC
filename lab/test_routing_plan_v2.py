"""Validate V2 route metadata with the compiler's actual trunk and media readers."""

from contextlib import redirect_stderr
from copy import deepcopy
from dataclasses import FrozenInstanceError
from io import StringIO
import json
import os
from pathlib import Path
import re
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ENGINE = Path(__file__).resolve().parents[1] / "engines" / "opensips"
sys.path.insert(0, str(ENGINE))

from routing_numbers_v2 import NumberPolicyError  # noqa: E402
from routing_plan_v2 import read_routing_plan  # noqa: E402


COMPILER = runpy.run_path(str(ENGINE / "compile-trunks.py"))
EXAMPLE = json.loads((ENGINE / "templates" / "p1-trunks.example.json").read_text(encoding="utf-8"))


def number_filter(kind="any", source="normalized", **fields):
    return {"source": source, "kind": kind, **fields}


def route(route_id="default", *, a=None, b=None, **fields):
    return {
        "id": route_id,
        "name": "Completar chamada",
        "description": "Roteamento São Paulo",
        "enabled": True,
        "priority": 10,
        "period": {},
        "direction": "outbound",
        "inbound": "pbx",
        "target": {"trunk": "operator_a"},
        "media_profile": "plain",
        "a": {"filter": a or number_filter(), "manipulation": {"source": "original", "kind": "keep"}},
        "b": {"filter": b or number_filter(), "manipulation": {"source": "normalized", "kind": "keep"}},
        **fields,
    }


class RoutingPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        profile = deepcopy(EXAMPLE)
        profile["trunks"].extend([
            {"id": "pbx_other", "direction": "inbound", "address": "192.168.56.11", "port": 5060},
            {"id": "operator_tcp", "direction": "outbound", "address": "192.168.56.32", "port": 5060, "transport": "tcp"},
        ])
        cls.trunks = COMPILER["read_trunks"](profile["trunks"], COMPILER["address"](profile["listener"]))[0]
        cls.media = COMPILER["read_media_profiles"]({
            "plain": {"caller": "rtp", "callee": "rtp"}, "protected": {"caller": "rtp", "callee": "sdes"},
        })
        members = [
            {"trunk": "operator_a", "priority": 4, "cost_micros_per_minute": 350},
            {"trunk": "operator_b", "priority": 8, "cost_micros_per_minute": 400},
        ]
        cls.groups = COMPILER["read_route_groups"]({
            "static": {"strategy": "priority", "currency": "BRL", "members": members,
                       "failover": {"retries": 1, "responses": [503]}},
            "weighted": {"strategy": "weighted", "currency": "BRL", "members": members},
        }, cls.trunks, cls.media)

    def parse(self, *rows):
        return read_routing_plan({"routes": list(rows)}, self.trunks, self.groups, self.media,
                                 COMPILER["RETRYABLE_SIP_RESPONSES"])

    def fails_in(self, path, *rows):
        with self.assertRaises(NumberPolicyError) as error:
            self.parse(*rows)
        self.assertEqual(error.exception.field, f"routing_v2.routes{path}")
        return str(error.exception)

    def test_immutable_policy_preserves_references_and_error_path(self):
        entry = route(target={"group": "static"}, a=number_filter("exact", source="original", value="+551122040303"))
        entry["a"]["manipulation"] = {"kind": "regex", "source": "normalized", "expression": r"/^\+55([0-9]{10})$/$1/"}
        parsed, = self.parse(entry).routes
        self.assertEqual((parsed.a.filter.source, parsed.b.filter.source), ("original", "normalized"))
        self.assertEqual(parsed.a.manipulation.regex.expression, entry["a"]["manipulation"]["expression"])
        self.assertEqual((parsed.target.kind, parsed.target.name, parsed.media_profile), ("group", "static", "plain"))
        self.assertEqual((parsed.failover.mode, parsed.failover.retries, parsed.failover.responses), ("inherit", 1, (503,)))
        with self.assertRaises(FrozenInstanceError):
            parsed.a.filter.source = "normalized"
        entry["a"]["manipulation"]["expression"] = r"/^\+55([0-9]{10})$/$3/"
        self.fails_in("[0].a.manipulation.expression", entry)

    def test_requires_real_compatible_references_and_strict_fields(self):
        for path, fields in (
            ("inbound", {"inbound": "operator_a"}), ("target.trunk", {"target": {"trunk": "pbx"}}),
            ("target.trunk", {"target": {"trunk": "operator_tcp"}}), ("target.group", {"target": {"group": "missing"}}),
            ("target", {"target": {"group": "static", "trunk": "operator_a"}}),
            ("target", {"target": {"server": "127.0.0.1"}}), ("media_profile", {"media_profile": "missing"}),
            ("media_profile", {"media_profile": "protected"}), ("priority", {"priority": False}),
            ("enabled", {"enabled": 1}), ("direction", {"direction": "unknown"}), ("name", {"name": " "}),
            ("description", {"description": "bad\r\nvalue"}), ("", {"label": "Rota"}),
        ):
            with self.subTest(path=path, fields=fields):
                self.fails_in(f"[0].{path}" if path else "[0]", route(**fields))
        incomplete = route()
        del incomplete["enabled"]
        self.fails_in("[0].enabled", incomplete)

    def test_failover_uses_existing_group_contract(self):
        policy = {"mode": "override", "retries": 1, "responses": [503, 408]}
        parsed, = self.parse(route(target={"group": "static"}, failover=policy)).routes
        self.assertEqual((parsed.failover.mode, parsed.failover.responses), ("override", (408, 503)))
        disabled, = self.parse(route(target={"group": "static"}, failover={"mode": "disabled"})).routes
        self.assertEqual(disabled.failover.retries, 0)
        self.fails_in("[0].failover.mode", route(failover=policy))
        self.fails_in("[0].failover.mode", route(target={"group": "weighted"}, failover=policy))
        self.fails_in("[0].failover.retries", route(target={"group": "static"}, failover={**policy, "retries": 2}))
        for responses in ([503, 503], [503, 486], [503, False]):
            self.fails_in("[0].failover.responses[1]", route(target={"group": "static"},
                                                            failover={**policy, "responses": responses}))

    def test_windows_are_utc_and_allow_adjacent_identical_selectors(self):
        earlier = route("earlier", period={"ends_at": "2026-12-02T10:00:00Z"})
        later = route("later", period={"starts_at": "2026-12-02T10:00:00Z"})
        first, second = self.parse(later, earlier).routes
        instant = second.period.start
        self.assertTrue(first.period.contains(instant - 1))
        self.assertFalse(first.period.contains(instant))
        self.assertTrue(second.period.contains(instant))
        self.fails_in("[0].period.starts_at", route(period={"starts_at": "2026-12-02T10:00:00-03:00"}))
        self.fails_in("[0].period.starts_at", route(period={"starts_at": "2026-02-29T10:00:00Z"}))
        latest, = self.parse(route(period={"starts_at": "2038-01-19T03:14:07Z"})).routes
        self.assertEqual(latest.period.start, 2147483647)
        self.fails_in("[0].period.starts_at", route(period={"starts_at": "2038-01-19T03:14:08Z"}))
        self.fails_in("[0].period.starts_at", route(period={"starts_at": "1969-12-31T23:59:59Z"}))
        self.fails_in("[0].period.ends_at", route(period={"starts_at": "2026-12-02T10:00:00Z",
                                                        "ends_at": "2026-12-02T10:00:00Z"}))
        self.fails_in("[1]", route(), later)

    def test_order_is_independent_of_json_and_reports_known_overlaps(self):
        priority = route("priority", priority=2, b=number_filter("length", minimum=8, maximum=10))
        b_specific = route("b_specific", b=number_filter("exact", value="22040303"))
        a_specific = route("a_specific", a=number_filter("exact", value="5511"), b=number_filter("prefix", value="220"))
        broad = route("broad", b=number_filter("prefix", value="22"))
        other = route("other", inbound="pbx_other")
        rows = (priority, b_specific, a_specific, broad, other)
        plan = self.parse(*rows)
        self.assertEqual(plan, self.parse(*reversed(rows)))
        self.assertEqual(tuple(item.id for item in plan.routes), ("priority", "b_specific", "a_specific", "broad", "other"))
        self.assertIn(("b_specific", "broad"), plan.known_overlaps)
        self.assertIn(("a_specific", "priority"), plan.known_overlaps)

    def test_ambiguous_duplicates_advanced_and_disabled_controls(self):
        left = route("left", b=number_filter("length", minimum=7, maximum=9))
        right = route("right", b=number_filter("length", minimum=8, maximum=10))
        self.assertIn("ambiguous", self.fails_in("[1].priority", left, right))
        with self.assertRaises(NumberPolicyError) as conflict:
            self.parse(left, right)
        self.assertEqual(conflict.exception.diagnostic_code, "invalid_route_plan")
        self.assertEqual(conflict.exception.diagnostic_message, "ambiguous overlapping selectors at equal precedence")
        duplicate = route("duplicate", priority=11, b=left["b"]["filter"])
        self.assertIn("duplicates", self.fails_in("[1]", left, duplicate))
        self.assertEqual(self.parse(left, {**duplicate, "enabled": False}).known_overlaps, ())
        self.fails_in("[1].id", left, {**left, "enabled": False})
        advanced = route("advanced", b=number_filter("regex", pattern="^2[0-9]{7}$"))
        more_advanced = route("more_advanced", a=number_filter(source="original"),
                              b=number_filter("regex", pattern="^2[0-9]{8}$"))
        self.assertIn("cannot establish", self.fails_in("[1].priority", advanced, more_advanced))
        left["a"]["filter"] = number_filter("exact", value="100")
        right["a"]["filter"] = number_filter("exact", value="101")
        self.assertEqual(self.parse(left, right).known_overlaps, ())
        right["a"]["filter"]["source"] = "original"
        self.assertIn("cannot establish", self.fails_in("[1].priority", left, right))


class RoutingPlanCompilerTests(unittest.TestCase):
    def profile(self, *rows):
        profile = deepcopy(EXAMPLE)
        profile["routes"] = []
        profile["trunks"][0]["caller_id"] = {"allowed": ["6000", "6010"]}
        profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
        profile["routing_v2"] = {"routes": list(rows)}
        return profile

    def compile(self, profile, **options):
        return COMPILER["compile_profile"](profile, (ENGINE / "templates" / "p0.cfg").read_text(), **options)

    def test_sip_inventory_uses_the_v2_route_id_without_duplicating_trace(self):
        profile = self.profile(route("office_v2"))
        assignment = '$b2b_logic.ctx(trace_route) = "office_v2";'
        self.assertNotIn(assignment, self.compile(profile))
        inventory = self.compile(profile, sip_inventory=True)
        self.assertEqual(inventory.count(assignment), 1)
        self.assertNotIn('$b2b_logic.ctx(trace_ingress)', inventory)
        self.assertEqual(self.compile(profile, routing_trace=True, sip_inventory=True),
                         self.compile(profile, routing_trace=True))
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "7000", 100)
        self.assertEqual(decision["selected"], "office_v2")

    def test_setup_timeout_uses_effective_v2_failover_policy(self):
        rule = route(target={"group": "pair"})
        profile = self.profile(rule)
        profile["route_groups"] = {"pair": {
            "strategy": "priority", "currency": "BRL",
            "members": [
                {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 10},
                {"trunk": "operator_b", "priority": 2, "cost_micros_per_minute": 20},
            ],
            "failover": {"retries": 1, "responses": [503]},
        }}
        profile["setup_timeout_seconds"] = 3
        compiled = self.compile(profile)
        self.assertEqual(compiled.count('"setup-timeout=3"'), 1)
        self.assertEqual(compiled.count('$var(b2b_setup_limited) = 1;'), 1)
        rule["failover"] = {"mode": "disabled"}
        with self.assertRaises(NumberPolicyError) as caught:
            self.compile(profile)
        self.assertEqual(caught.exception.field, "setup_timeout_seconds")

    def member_media_profile(self):
        profile = self.profile(route(target={"group": "pair"}))
        base = {"caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMA", "PCMU"]}
        profile["media_profiles"] = {"plain": base, "pcma": {**base, "allowed_codecs": ["PCMA"]}}
        profile["route_groups"] = {"pair": {
            "strategy": "priority", "currency": "BRL",
            "members": [
                {"trunk": "operator_a", "priority": 10, "cost_micros_per_minute": 20},
                {"trunk": "operator_b", "priority": 1, "cost_micros_per_minute": 10, "media_profile": "pcma"},
            ],
        }}
        return profile

    def test_static_member_codec_policy_matches_simulation(self):
        for strategy in ("priority", "least_cost"):
            with self.subTest(strategy=strategy):
                profile = self.member_media_profile()
                group = profile["route_groups"]["pair"]
                group["strategy"] = strategy
                compiled = self.compile(profile)
                expected = deepcopy(profile)
                expected["route_groups"]["pair"]["members"][1].pop("media_profile")
                expected["routing_v2"]["routes"][0]["media_profile"] = "pcma"
                self.assertEqual(compiled, self.compile(expected))
                decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "7000", 1)
                self.assertEqual(decision["media_profile"], "pcma")
                self.assertEqual([attempt["outbound"] for attempt in decision["attempts"]], ["operator_b"])
                group["members"][1]["enabled"] = False
                decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "7000", 1)
                self.assertEqual(decision["media_profile"], "plain")
                self.assertEqual([attempt["outbound"] for attempt in decision["attempts"]], ["operator_a"])

    def test_member_media_cannot_expand_route_policy_or_change_on_retry(self):
        for changes in (
            {"allowed_codecs": ["G729"]}, {"allowed_codecs": ["PCMA", "G729"]},
            {"callee": "sdes"}, {"telephone_event": False, "strict_rtp_payloads": False},
            {"strict_rtp_payloads": True}, {"dtmf_info_leg": "callee"},
        ):
            with self.subTest(changes=changes):
                profile = self.member_media_profile()
                profile["media_profiles"]["pcma"].update(changes)
                with self.assertRaisesRegex(NumberPolicyError, "preserve transport and media policy"):
                    self.compile(profile)
        profile = self.member_media_profile()
        profile["media_profiles"]["pcma"].pop("allowed_codecs")
        with self.assertRaisesRegex(NumberPolicyError, "route codec list"):
            self.compile(profile)
        profile = self.member_media_profile()
        group = profile["route_groups"]["pair"]
        group["failover"] = {"retries": 1, "responses": [503]}
        with self.assertRaisesRegex(NumberPolicyError, "require a route without retries") as failure:
            self.compile(profile)
        self.assertEqual(failure.exception.field, "routing_v2.routes[0].media_profile")
        profile["routing_v2"]["routes"][0]["failover"] = {"mode": "disabled"}
        self.compile(profile)

    def test_member_media_follows_dynamic_selector(self):
        profile = self.member_media_profile()
        group = profile["route_groups"]["pair"]
        group["strategy"] = "weighted"
        simulate = COMPILER["simulate_v2"]
        winners = {}
        for index in range(12):
            result = simulate(profile, "pbx", "6000", "7000", 1, f"call-{index}")
            winners[result["attempts"][0]["outbound"]] = result["media_profile"]
        self.assertEqual(winners, {"operator_a": "plain", "operator_b": "pcma"})
        self.assertIn('$var(routing_v2_selected_nap) = "operator_b";', self.compile(profile))
        group["strategy"] = "least_cost"
        group["members"][0]["tariffs"] = [{"prefix": "7", "cost_micros_per_minute": 1,
                                           "valid_from": "2020-01-01T00:00:00Z",
                                           "valid_until": "2021-01-01T00:00:00Z"}]
        for instant, trunk, media in ((1577836800, "operator_a", "plain"), (1609459200, "operator_b", "pcma")):
            result = simulate(profile, "pbx", "6000", "7000", instant)
            self.assertEqual((result["attempts"][0]["outbound"], result["media_profile"]), (trunk, media))
        group["members"][0].pop("tariffs")
        group.update(strategy="priority", availability="probe")
        profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a", "operator_b"]}
        result = simulate(profile, "pbx", "6000", "7000", 1)
        self.assertFalse(result["runtime_health_applied"])
        self.assertEqual((result["attempts"][0]["outbound"], result["media_profile"]), ("operator_b", "pcma"))
        self.assertIn('$var(routing_v2_selected_nap) = "operator_b";', self.compile(profile))

    def test_disabled_member_media_profile_must_exist(self):
        profile = self.member_media_profile()
        group = profile["route_groups"]["pair"]
        group["members"][1].update(enabled=False, media_profile="missing")
        with self.assertRaisesRegex(ValueError, "unknown media profile"):
            self.compile(profile)

    def test_static_member_codec_policy_legacy_route_requires_explicit_base(self):
        profile = self.member_media_profile()
        profile.pop("routing_v2")
        profile["routes"] = [{"inbound": "pbx", "number": "7000", "route_group": "pair"}]
        with self.assertRaisesRegex(ValueError, "explicit route media profile"):
            self.compile(profile)
        profile["routes"][0]["media_profile"] = "plain"
        decision = COMPILER["simulate"](profile, "pbx", "7000", 1)
        self.assertEqual((decision["selected"]["outbound"], decision["selected"]["media_profile"]),
                         ("operator_b", "pcma"))
        expected = deepcopy(profile)
        expected["route_groups"]["pair"]["members"][1].pop("media_profile")
        expected["routes"][0]["media_profile"] = "pcma"
        self.assertEqual(self.compile(profile), self.compile(expected))
        profile["route_groups"]["pair"]["strategy"] = "weighted"
        winners = {}
        for index in range(12):
            selected = COMPILER["simulate"](profile, "pbx", "7000", 1, f"call-{index}")["selected"]
            winners[selected["outbound"]] = selected["media_profile"]
        self.assertEqual(winners, {"operator_a": "plain", "operator_b": "pcma"})

    def test_nap_regex_alone_loads_native_module(self):
        profile = self.profile(route())
        profile["egress_number_policies"] = {"operator_a": {
            "b": {"mode": "replace", "manipulation": {
                "source": "original", "kind": "regex", "expression": "/^(22[0-9]+)$/9$1/",
            }},
        }}
        compiled = self.compile(profile)
        self.assertIn('loadmodule "textops.so"', compiled)
        self.assertIn("subst_user('/^(22[0-9]+)$/9\\1/')", compiled)
        profile["routing_v2"]["routes"][0]["target"] = {"group": "pair"}
        profile["route_groups"] = {"pair": {
            "strategy": "weighted", "currency": "BRL",
            "members": [{"trunk": f"operator_{name}", "priority": priority, "cost_micros_per_minute": 0, "weight": 1}
                        for priority, name in enumerate(("a", "b"))],
        }}
        compiled = self.compile(profile)
        self.assertIn('loadmodule "textops.so"', compiled)
        self.assertIn("subst_user('/^(22[0-9]+)$/9\\1/')", compiled)

    def test_v2_artifact_limit_reports_a_profile_diagnostic(self):
        rows = [route(f"batch_{index}", b=number_filter("prefix", value=f"{index:03d}"), target={"group": "pair"})
                for index in range(192)]
        profile = self.profile(*rows)
        profile["route_groups"] = {"pair": {
            "strategy": "priority", "currency": "BRL", "failover": {"retries": 1, "responses": [503]},
            "members": [{"trunk": f"operator_{name}", "priority": priority, "cost_micros_per_minute": 0}
                        for priority, name in enumerate(("a", "b"))],
        }}
        profile["egress_number_policies"] = {"operator_b": {
            "b": {"mode": "compose", "manipulation": {"kind": "affix", "strip": 0, "prepend": "99", "append": ""}},
        }}
        self.assertLess(len(json.dumps(profile).encode()), 128 << 10)
        with self.assertRaisesRegex(NumberPolicyError, "compiled configuration exceeds 512 KiB") as failure:
            self.compile(profile)
        self.assertEqual(failure.exception.field, "routing_v2")

    def test_register_checks_the_size_after_adding_the_registrant(self):
        profile = self.profile(route("registrant"))
        limit = len(self.compile(profile).encode("utf-8"))
        compiler_main = COMPILER["main"]
        with TemporaryDirectory() as temporary:
            source = Path(temporary) / "profile.json"
            output = Path(temporary) / "opensips.cfg"
            source.write_text(json.dumps(profile), encoding="utf-8")
            args = ["compile-trunks.py", str(source), "--register", "--out", str(output)]
            errors = StringIO()
            with patch.dict(compiler_main.__globals__, MAX_V2_ARTIFACT_BYTES=limit), \
                    patch.object(sys, "argv", args), redirect_stderr(errors), self.assertRaises(SystemExit) as failure:
                compiler_main()
            self.assertEqual(failure.exception.code, 1)
            self.assertIn("compiled configuration exceeds 512 KiB", errors.getvalue())
            self.assertFalse(output.exists())

    def test_empty_and_fully_disabled_v2_route_sets_compile_fail_closed(self):
        profile = self.profile(route("disabled", enabled=False))
        del profile["routes"]
        config = self.compile(profile)
        self.assertIn('    send_reply(404, "Unknown Trunk Destination");\n    exit;\n    # END destination policy', config)
        self.assertNotIn("$var(routing_v2_", config)
        disabled, = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)["evaluations"]
        self.assertEqual(disabled, {"route_id": "disabled", "reason": "disabled"})
        profile["routing_v2"]["routes"].clear()
        self.assertEqual(self.compile(profile), config)
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)
        self.assertEqual(decision["rejection"], {"code": 404, "reason": "no_matching_route"})
        self.assertEqual(decision["attempts"], [])
        del profile["routing_v2"]
        profile["routes"] = []
        with self.assertRaisesRegex(ValueError, "routes must be a non-empty list"):
            self.compile(profile)

    def test_migration_gate_and_caller_id_requirements(self):
        profile = self.profile(route())
        profile["routes"] = deepcopy(EXAMPLE["routes"])
        with self.assertRaisesRegex(NumberPolicyError, "remove legacy routes") as overlap:
            self.compile(profile)
        self.assertEqual(overlap.exception.field, "routing_v2.routes[0].inbound")
        profile["routing_v2"]["routes"][0]["enabled"] = False
        self.assertEqual(self.compile(profile), self.compile({key: value for key, value in profile.items()
                                                              if key != "routing_v2"}))
        profile["routing_v2"]["routes"][0]["enabled"] = True
        del profile["routes"]
        for policy in (None, {"allowed": ["6000"], "replacement": "6000"}):
            profile["trunks"][0].pop("caller_id", None)
            if policy:
                profile["trunks"][0]["caller_id"] = policy
            with self.subTest(policy=policy), self.assertRaisesRegex(NumberPolicyError, "requires caller_id.allowed"):
                self.compile(profile)

    def test_canonical_lowering_with_static_normalization_and_no_policy_retry(self):
        broad = route("broad", priority=20, b=number_filter("prefix", value="22"))
        exact = route("exact", priority=10, b=number_filter("exact", value="22040303"))
        exact["a"]["manipulation"] = {"source": "normalized", "kind": "replace", "value": "6010"}
        exact["b"]["manipulation"] = {"source": "normalized", "kind": "affix",
                                      "strip": 0, "prepend": "11", "append": ""}
        profile = self.profile(broad, exact)
        profile["ingress_number_normalization"] = {"pbx": {"remove_characters": "().-"}}
        config = self.compile(profile)
        profile["routing_v2"]["routes"].reverse()
        self.assertEqual(config, self.compile(profile))
        self.assertIn("subst_user('/[-.()]//g')", config)
        self.assertIn('loadmodule "textops.so"', config)
        self.assertNotIn("{re.subst,", config)
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22(04)-03.03", 100, "lab")
        self.assertEqual(decision["selected"], "exact")
        self.assertEqual(decision["attempts"][0]["uri"], "sip:1122040303@192.168.56.30:5060")
        self.assertEqual(decision["attempts"][0]["from"], "<sip:6010@192.168.56.20>")
        profile["trunks"][0]["caller_id"]["allowed"].remove("6010")
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22(04)-03.03", 100, "lab")
        self.assertEqual(decision["rejection"], {
            "code": 403, "reason": "egress_caller_id_not_allowed", "route_id": "exact",
        })
        self.assertEqual(decision["attempts"], [])
        self.assertEqual(decision["evaluations"][1]["reason"], "lower_precedence")

    def test_group_failover_override_and_disable_use_same_runtime_path(self):
        profile = self.profile(route(target={"group": "pairs"}))
        profile["route_groups"] = {
            "pairs": {"strategy": "priority", "currency": "BRL",
                      "members": [{"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 20},
                                  {"trunk": "operator_b", "priority": 2, "cost_micros_per_minute": 10}],
                      "failover": {"retries": 1, "responses": [503]},
                      "max_sessions": 1},
        }
        row = profile["routing_v2"]["routes"][0]
        row["failover"] = {"mode": "override", "retries": 1, "responses": [502]}
        config = self.compile(profile)
        self.assertIn('$b2b_logic.ctx(failover_502) = "1";', config)
        self.assertNotIn('$b2b_logic.ctx(failover_503) = "1";', config)
        self.assertIn("b2b_reserve_session(0, 1)", config)
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100, "lab")
        self.assertEqual([item["outbound"] for item in decision["attempts"]], ["operator_a", "operator_b"])
        row["failover"] = {"mode": "disabled"}
        config = self.compile(profile)
        self.assertNotIn("b2b_bridge_retry", config)
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100, "lab")
        self.assertEqual([item["outbound"] for item in decision["attempts"]], ["operator_a"])
        profile["egress_number_policies"] = {"operator_b": {
            "b": {"mode": "replace", "manipulation": {"source": "original", "kind": "replace", "value": "6001"}},
        }}
        self.assertEqual(self.compile(profile), config)

    def group_egress_profile(self):
        profile = self.profile(route(target={"group": "egress"}))
        profile["trunks"].append(
            {"id": "operator_c", "direction": "outbound", "address": "192.168.56.32", "port": 5060})
        profile["route_groups"] = {
            "egress": {"strategy": "priority", "currency": "BRL",
                       "members": [{"trunk": trunk, "priority": index, "cost_micros_per_minute": 30 - index}
                                   for index, trunk in enumerate(("operator_a", "operator_b", "operator_c"))],
                       "failover": {"retries": 2, "responses": [503]}},
        }
        profile["routing_v2"]["routes"][0]["b"]["manipulation"] = {
            "kind": "affix", "source": "normalized", "strip": 0, "prepend": "9", "append": "",
        }
        profile["egress_number_policies"] = {
            "operator_a": {"b": {"mode": "compose", "manipulation": {
                "kind": "affix", "strip": 0, "prepend": "", "append": "1",
            }}},
            "operator_b": {"b": {"mode": "replace", "manipulation": {
                "kind": "affix", "source": "original", "strip": 4, "prepend": "8", "append": "",
            }}},
        }
        return profile

    def test_group_egress_restarts_from_the_same_inputs_and_stops_at_invalid_alternate(self):
        profile = self.group_egress_profile()
        config = self.compile(profile)
        self.assertIn('$b2b_logic.ctx(failover_uris) = $var(routing_v2_retry_queue);', config)

        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)
        self.assertEqual(decision["b"]["egress"], "9220403031")
        self.assertEqual([(item["outbound"], item["a"], item["b"]) for item in decision["attempts"]], [
            ("operator_a", "6000", "9220403031"), ("operator_b", "6000", "80303"),
            ("operator_c", "6000", "922040303"),
        ])
        self.assertNotIn("blocked_attempt", decision)

        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "220", 100)
        self.assertEqual([item["outbound"] for item in decision["attempts"]], ["operator_a"])
        self.assertEqual(decision["blocked_attempt"], {
            "attempt": 2, "outbound": "operator_b", "reason": "invalid_egress_number",
            "field": "egress_number_policies.operator_b.b.manipulation",
            "message": "strip requires the configured number of leading digits",
            "outcome": "forward_previous_final",
        })
        self.assertNotIn("rejection", decision)
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "2" * 20, 100)
        self.assertEqual(decision["rejection"]["code"], 484)
        self.assertEqual(decision["attempts"], [])

    def test_group_egress_rejects_a_with_effective_retry_for_all_availability_modes(self):
        profile = self.group_egress_profile()
        profile["egress_number_policies"]["operator_a"]["a"] = {
            "mode": "compose", "manipulation": {"kind": "replace", "value": "6000"},
        }
        group = profile["route_groups"]["egress"]
        profile["trunk_probes"] = {"interval": 10, "trunks": [member["trunk"] for member in group["members"]]}
        for availability in ("static", "probe"):
            with (self.subTest(availability=availability),
                  patch.dict(os.environ, {"LUMINOR_LAB_RETRY_CALLER_ID": "0"}),
                  self.assertRaisesRegex(NumberPolicyError, "require a route without retries") as caught):
                group["availability"] = availability
                self.compile(profile)
            self.assertEqual(caught.exception.field, "egress_number_policies.operator_a.a")

    def test_lab_retry_caller_id_keeps_original_inputs_and_stops_before_denied_alternate(self):
        profile = self.group_egress_profile()
        profile["egress_number_policies"]["operator_b"]["a"] = {
            "mode": "compose", "manipulation": {"kind": "replace_prefix", "prefix": "60", "value": "61"},
        }
        allowed = profile["trunks"][0]["caller_id"]["allowed"]
        allowed.append("6100")
        with patch.dict(os.environ, {"LUMINOR_LAB_RETRY_CALLER_ID": "1"}):
            baseline = self.group_egress_profile()
            self.assertFalse(self.compile(baseline).startswith("# luminor-requires:"))
            config = self.compile(profile)
            self.assertEqual(config.splitlines()[0], "# luminor-requires: retry-caller-id-v1")
            self.assertIn('b2b_bridge_retry("alternate", $var(retry_from))', config)
            self.assertIn('b2b_bridge_retry("alternate")', config)
            decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)
            self.assertEqual([(item["outbound"], item["a"], item["b"]) for item in decision["attempts"]],
                             [("operator_a", "6000", "9220403031"), ("operator_b", "6100", "80303"),
                              ("operator_c", "6000", "922040303")])
            allowed.remove("6100")
            decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)
        self.assertEqual([item["outbound"] for item in decision["attempts"]], ["operator_a"])
        self.assertEqual(decision["blocked_attempt"]["outbound"], "operator_b")
        self.assertEqual(decision["blocked_attempt"]["reason"], "egress_caller_id_not_allowed")
        self.assertEqual(decision["blocked_attempt"]["outcome"], "forward_previous_final")

    def test_group_caller_id_allows_final_a_when_the_route_disables_retry(self):
        profile = self.group_egress_profile()
        row = profile["routing_v2"]["routes"][0]
        row["failover"] = {"mode": "disabled"}
        row["a"]["manipulation"] = {"kind": "replace", "source": "original", "value": "6211"}
        profile["egress_number_policies"]["operator_a"]["a"] = {
            "mode": "compose", "manipulation": {"kind": "regex", "expression": "/^62([0-9]{2})?$/$1/"},
        }
        profile["trunks"][0]["caller_id"]["allowed"].append("11")
        config = self.compile(profile)
        self.assertIn('loadmodule "textops.so"', config)
        self.assertNotIn("b2b_bridge_retry", config)
        self.assertNotIn("{re.subst,", config)
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)
        attempt, = decision["attempts"]
        self.assertEqual((attempt["outbound"], attempt["a"]), ("operator_a", "11"))
        self.assertEqual(decision["a"]["original"], "6000")
        self.assertEqual(decision["failover"]["retries"], 0)

        row["a"]["manipulation"]["value"] = "6299"
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)
        self.assertEqual(decision["rejection"]["code"], 403)
        self.assertEqual(decision["rejection"]["field"], "egress_number_policies.operator_a.a.manipulation")
        self.assertEqual(decision["attempts"], [])

        row["a"]["manipulation"]["value"] = "62"
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)
        self.assertEqual(decision["rejection"]["code"], 484)
        self.assertEqual(decision["attempts"], [])

    def test_probed_egress_captures_member_and_keeps_preview_static(self):
        profile = self.group_egress_profile()
        group = profile["route_groups"]["egress"]
        group["availability"] = "probe"
        profile["trunk_probes"] = {"interval": 5, "trunks": [member["trunk"] for member in group["members"]]}
        profile["egress_number_policies"]["operator_b"]["b"] = {
            "mode": "compose", "manipulation": {"kind": "regex", "expression": "/^([0-9]+)$/1$1/"},
        }
        config = self.compile(profile)
        self.assertIn('$var(routing_v2_selected_nap) = "operator_b";', config)
        self.assertIn('if ($var(routing_v2_retry_open) == 1 && $var(routing_v2_probe_retry_1) == 1)', config)
        self.assertIn('loadmodule "textops.so"', config)
        self.assertNotIn("{re.subst,", config)
        traced = self.compile(profile, routing_availability=True)
        observer = 'route(luminor_routing_unavailable, "default", "egress");'
        self.assertEqual(traced.count(observer), 1)
        self.assertRegex(traced, re.escape('send_reply(503, "No Healthy Trunk");') + r"\s+" + re.escape(observer))
        self.assertLess(traced.index(observer), traced.index('$var(routing_v2_b_route_base) ='))
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)
        self.assertEqual(decision["group"]["availability"], "probe")
        self.assertIs(decision["runtime_health_applied"], False)
        self.assertEqual([(item["outbound"], item["b"]) for item in decision["attempts"]],
                         [("operator_a", "9220403031"), ("operator_b", "1922040303"), ("operator_c", "922040303")])

    def test_group_egress_static_cost_uses_cost_priority_and_id_for_retry(self):
        profile = self.group_egress_profile()
        group = profile["route_groups"]["egress"]
        group["strategy"] = "least_cost"
        a, b, c = group["members"]
        a.update(cost_micros_per_minute=20, priority=1)
        b.update(cost_micros_per_minute=20, priority=1)
        c.update(cost_micros_per_minute=20, priority=2)
        group["members"] = [c, b, a]
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100)
        self.assertEqual([(item["outbound"], item["b"]) for item in decision["attempts"]],
                         [("operator_a", "9220403031"), ("operator_b", "80303"), ("operator_c", "922040303")])
        self.assertIn('$b2b_logic.ctx(failover_uris) = $var(routing_v2_retry_queue);', self.compile(profile))

    def test_group_egress_weighted_selects_before_applying_b_and_refuses_invalid_winner(self):
        profile = self.group_egress_profile()
        group = profile["route_groups"]["egress"]
        group["strategy"] = "weighted"
        del group["failover"]
        for index, member in enumerate(group["members"], start=1):
            member["weight"] = index
        config = self.compile(profile)
        self.assertIn('$var(weighted_target) = "@192.168.56.30:5060"; $var(routing_v2_selected_nap) = "operator_a";', config)
        self.assertEqual(config.count('$var(routing_v2_b_route_base) = $var(routing_v2_b_normalized);'), 1)
        expected = [
            ("dynamic-09@192.168.56.10", "operator_a", "9220403031"),
            ("dynamic-03@192.168.56.10", "operator_b", "80303"),
            ("dynamic-01@192.168.56.10", "operator_c", "922040303"),
        ]
        for call_id, trunk, number in expected:
            with self.subTest(call_id=call_id):
                result = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", 100, call_id)
                attempt, = result["attempts"]
                self.assertEqual((attempt["outbound"], attempt["b"]), (trunk, number))
        result = COMPILER["simulate_v2"](profile, "pbx", "6000", "220", 100, expected[1][0])
        self.assertEqual(result["rejection"]["code"], 484)
        self.assertEqual(result["rejection"]["outbound"], "operator_b")
        self.assertEqual(result["attempts"], [])

    def test_group_egress_tariff_uses_ingress_prefix_and_instant_before_rewrite(self):
        profile = self.group_egress_profile()
        group = profile["route_groups"]["egress"]
        group["strategy"] = "least_cost"
        del group["failover"]
        group["members"][1]["tariffs"] = [{
            "prefix": "22", "cost_micros_per_minute": 1,
            "valid_from": "2026-01-01T00:00:00Z", "valid_until": "2026-02-01T00:00:00Z",
        }]
        self.assertIn('$var(routing_v2_selected_nap) = "operator_b";', self.compile(profile))
        start = COMPILER["tariff_time"]("2026-01-01T00:00:00Z")
        end = COMPILER["tariff_time"]("2026-02-01T00:00:00Z")
        for instant, trunk, number in ((start, "operator_b", "80303"), (end, "operator_c", "922040303")):
            with self.subTest(instant=instant):
                decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "22040303", instant)
                attempt, = decision["attempts"]
                self.assertEqual((attempt["outbound"], attempt["b"]), (trunk, number))
        decision = COMPILER["simulate_v2"](profile, "pbx", "6000", "220", start)
        self.assertEqual(decision["rejection"]["code"], 484)
        self.assertEqual(decision["rejection"]["outbound"], "operator_b")
        self.assertEqual(decision["attempts"], [])


if __name__ == "__main__":
    unittest.main()
