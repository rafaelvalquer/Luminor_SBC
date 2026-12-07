"""Check the V2 number policy declared for a selected outbound NAP."""

import unittest

from test_routing_plan_v2 import route
from test_routing_v2_number_simulation import read_plan

from routing_numbers_v2 import NumberPolicyError
from routing_v2_egress_policies import EgressCallerIDError, evaluate_egress_numbers, read_egress_number_policies
from simulate_routing_numbers_v2 import NumberRepresentations


TRUNKS = {
    "pbx": ("inbound", "192.0.2.10", 5060, "udp"),
    "main-nap": ("outbound", "192.0.2.20", 5060, "udp"),
    "backup": ("outbound", "192.0.2.30", 5060, "udp"),
    "last": ("outbound", "192.0.2.40", 5060, "udp"),
}


def affix(*, strip=0, prepend="", append=""):
    return {"kind": "affix", "strip": strip, "prepend": prepend, "append": append}


def field_with(mode, **manipulation):
    return {"mode": mode, "manipulation": manipulation}


def parsed_route(a=None, b=None):
    row = route()
    if a is not None:
        row["a"]["manipulation"] = a
    if b is not None:
        row["b"]["manipulation"] = b
    return read_plan(row).routes[0]


class RoutingV2EgressPoliciesTest(unittest.TestCase):
    a = NumberRepresentations("6000", "6000")
    b = NumberRepresentations("7-000", "7000")

    def test_empty_or_explicit_inherit_preserves_route_operations(self):
        policies = read_egress_number_policies({"main-nap": {"a": {"mode": "inherit"}}}, TRUNKS)
        plan_route = parsed_route(b={"source": "normalized", **affix(prepend="9")})
        for policy in (None, policies["main-nap"]):
            result = evaluate_egress_numbers(plan_route, policy, self.a, self.b, {"6000"})
            self.assertEqual((result.a, result.b), ("6000", "97000"))

    def test_policy_parser_validates_references_and_retains_safe_field_paths(self):
        for rows, field in (
            (None, "egress_number_policies"),
            ({"not-configured": {"a": {"mode": "inherit"}}}, "egress_number_policies"),
            ({"pbx": {"a": {"mode": "inherit"}}}, "egress_number_policies"),
            ({"main-nap": {}}, "egress_number_policies.main-nap"),
            ({"main-nap": {"c": {"mode": "inherit"}}}, "egress_number_policies.main-nap"),
            ({"main-nap": {"a": {"mode": "wrong"}}}, "egress_number_policies.main-nap.a.mode"),
            ({"main-nap": {"a": field_with("inherit", kind="keep")}}, "egress_number_policies.main-nap.a"),
            (
                {"main-nap": {"a": field_with("replace", kind="keep", source="route_base")}},
                "egress_number_policies.main-nap.a.manipulation.source",
            ),
            (
                {"main-nap": {"a": field_with("compose", source="original", kind="keep")}},
                "egress_number_policies.main-nap.a.manipulation",
            ),
            (
                {"main-nap": {"a": field_with("compose", kind="regex", expression="/^([0-9]+)$/$2/")}},
                "egress_number_policies.main-nap.a.manipulation.expression",
            ),
        ):
            with self.subTest(rows=rows), self.assertRaises(NumberPolicyError) as caught:
                read_egress_number_policies(rows, TRUNKS)
            self.assertEqual(caught.exception.field, field)

    def test_replace_skips_unusable_route_operation_and_reads_requested_source(self):
        plan_route = parsed_route(b={"source": "normalized", **affix(strip=20)})
        raw = {
            "main-nap": {"b": field_with("replace", source="original", kind="replace_prefix", prefix="7-", value="8")},
            "backup": {"b": field_with("replace", source="normalized", kind="replace_prefix", prefix="7", value="9")},
        }
        policies = read_egress_number_policies(raw, TRUNKS)
        for trunk, expected in (("main-nap", "8000"), ("backup", "9000")):
            result = evaluate_egress_numbers(plan_route, policies[trunk], self.a, self.b, {"6000"})
            self.assertEqual(result.b, expected)
        with self.assertRaises(NumberPolicyError) as caught:
            evaluate_egress_numbers(plan_route, None, self.a, self.b, {"6000"})
        self.assertEqual(caught.exception.field, "b.manipulation")

    def test_authorization_uses_final_caller_id_for_each_attempt(self):
        plan_route = parsed_route(a={"source": "original", "kind": "replace", "value": "6100"})
        policies = read_egress_number_policies({
            "main-nap": {"a": field_with("compose", kind="replace_prefix", prefix="61", value="62")},
            "backup": {"a": field_with("replace", source="original", kind="replace", value="6300")},
        }, TRUNKS)
        primary = evaluate_egress_numbers(plan_route, policies["main-nap"], self.a, self.b, {"6000", "6200"})
        self.assertEqual(primary.a, "6200")
        with self.assertRaises(EgressCallerIDError) as caught:
            evaluate_egress_numbers(plan_route, policies["backup"], self.a, self.b, {"6000", "6200"})
        self.assertEqual(caught.exception.field, "egress_number_policies.backup.a.manipulation")

    def test_each_attempt_starts_at_ingress_or_the_shared_route_result(self):
        plan_route = parsed_route(b={"source": "normalized", **affix(prepend="9")})
        policies = read_egress_number_policies({
            "main-nap": {"b": field_with("compose", **affix(append="1"))},
            "backup": {"b": field_with("replace", source="normalized", **affix(prepend="2"))},
            "last": {"b": field_with("compose", kind="regex", expression="/^([0-9]+)$/$12/")},
        }, TRUNKS)
        results = [
            evaluate_egress_numbers(plan_route, policies[trunk], self.a, self.b, {"6000"}).b
            for trunk in ("main-nap", "backup", "last", "main-nap")
        ]
        self.assertEqual(results, ["970001", "27000", "970002", "970001"])

    def test_missing_source_and_invalid_digits_are_refused_before_authorization(self):
        plan_route = parsed_route()
        for rows, a, b, field in (
            (
                {"main-nap": {"a": field_with("replace", source="normalized", kind="replace", value="6000")}},
                NumberRepresentations("6000", None), self.b, "a",
            ),
            (
                {"main-nap": {"a": field_with("compose", kind="replace", value="1" * 16)}},
                self.a, self.b, "a",
            ),
            (
                {"main-nap": {"b": field_with("compose", **affix(strip=4))}},
                self.a, self.b, "b",
            ),
            (
                {"main-nap": {"b": field_with("compose", **affix(append="1"))}},
                self.a, NumberRepresentations("2" * 20, "2" * 20), "b",
            ),
        ):
            with self.subTest(rows=rows), self.assertRaises(NumberPolicyError) as caught:
                policy = read_egress_number_policies(rows, TRUNKS)["main-nap"]
                evaluate_egress_numbers(plan_route, policy, a, b, {"6000", "1" * 16})
            self.assertNotIsInstance(caught.exception, EgressCallerIDError)
            self.assertEqual(caught.exception.field, f"egress_number_policies.main-nap.{field}.manipulation")
