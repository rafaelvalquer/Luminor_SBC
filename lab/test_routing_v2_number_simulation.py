"""Regression tests for the administrative execution of the V2 number IR."""

import unittest

from test_routing_plan_v2 import COMPILER, EXAMPLE, number_filter, route  # noqa: E402
from routing_numbers_v2 import NumberPolicyError, read_filter, read_manipulation  # noqa: E402
from routing_plan_v2 import read_routing_plan  # noqa: E402
from simulate_routing_numbers_v2 import (  # noqa: E402
    NumberRepresentations, manipulate_number, match_filters, simulate_plan_numbers,
)


def number(value, normalized=None):
    return NumberRepresentations(value, value if normalized is None else normalized)


def read_plan(*rows):
    trunks = COMPILER["read_trunks"](EXAMPLE["trunks"], EXAMPLE["listener"])[0]
    media_profiles = COMPILER["read_media_profiles"]({"plain": {"caller": "rtp", "callee": "rtp"}})
    return read_routing_plan({"routes": list(rows)}, trunks, {}, media_profiles, COMPILER["RETRYABLE_SIP_RESPONSES"])


class RoutingNumberSimulationTest(unittest.TestCase):
    def test_easy_and_advanced_examples(self):
        samples = (
            ("22040303", "/^([0-9]{8})$/11$1/", "1122040303"),
            ("911223344", "/^([0-9]{9})$/11$1/", "11911223344"),
            ("+551122040303", r"/^\+55([0-9]{10})$/$1/", "1122040303"),
            ("+5511911223344", r"/^\+55([0-9]{11})$/$1/", "11911223344"),
            ("1122040303", "/^([0-9]{10})$/+55$1/", "+551122040303"),
            ("1038555522040303", "/^10385555([0-9]{8})$/$1/", "22040303"),
            ("1122040303", "/^11([0-9]{8})$/21$1/", "2122040303"),
            ("22040303", "/^([0-9]{8})$/$197/", "2204030397"),
            ("1234", "/^([0-9]+)([0-9]{1,3})$/$2$1/", "4123"),
            ("123", "/^9([0-9])$/$1/", "123"),
        )
        for value, expression, expected in samples:
            with self.subTest(value=value, expression=expression):
                rule = read_manipulation({"source": "normalized", "kind": "regex", "expression": expression}, "number")
                self.assertEqual(manipulate_number(rule, number(value), "number"), expected)
        for value, fields, expected in (
            ("22040303", {"kind": "affix", "strip": 0, "prepend": "11", "append": ""}, "1122040303"),
            ("1122040303", {"kind": "replace_prefix", "prefix": "11", "value": "21"}, "2122040303"),
            ("22040303", {"kind": "affix", "strip": 0, "prepend": "", "append": "97"}, "2204030397"),
        ):
            rule = read_manipulation({"source": "normalized", **fields}, "number")
            self.assertEqual(manipulate_number(rule, number(value), "number"), expected)

    def test_rejects_empty_long_and_nondialable_outputs(self):
        failures = (
            (number("4"), {"kind": "regex", "expression": "/^(70|71)?([0-9])$/$1/"}),
            (number("1" * 20), {"kind": "regex", "expression": "/^([0-9]{20})$/9$1/"}),
            (number("+55"), {"kind": "affix", "strip": 2, "prepend": "", "append": ""}),
            (number("55"), {"kind": "affix", "strip": 2, "prepend": "", "append": ""}),
        )
        for value, fields in failures:
            with self.subTest(value=value, fields=fields):
                rule = read_manipulation({"source": "normalized", **fields}, "number")
                with self.assertRaises(NumberPolicyError):
                    manipulate_number(rule, value, "number")

    def test_matches_original_and_normalized_independently(self):
        value = number("(11)2204-0303", "1122040303")
        rules = (
            read_filter({"source": "original", "kind": "prefix", "value": "(11"}, "filter"),
            read_filter({"source": "normalized", "kind": "length", "minimum": 10, "maximum": 10}, "filter"),
            read_filter({"source": "original", "kind": "regex", "pattern": r"^\(11\).+$"}, "filter"),
            read_filter({"source": "normalized", "kind": "regex", "pattern": r"^\(11\).+$"}, "filter"),
            read_filter({"source": "normalized", "kind": "regex", "pattern": "^11[0-9]{8}$"}, "filter"),
        )
        self.assertEqual(match_filters([(rule, value) for rule in rules]), (True, True, True, False, True))

    def test_formatted_original_can_be_transformed_without_normalized_number(self):
        value = NumberRepresentations("(11)2204-0303", None)
        rules = (
            read_filter({"source": "original", "kind": "prefix", "value": "(11"}, "filter"),
            read_filter({"source": "normalized", "kind": "any"}, "filter"),
        )
        self.assertEqual(match_filters([(rule, value) for rule in rules]), (True, False))
        rule = read_manipulation({
            "source": "original", "kind": "regex", "expression": r"/^\(([0-9]{2})\)([0-9]{4})-([0-9]{4})$/$1$2$3/",
        }, "number")
        self.assertEqual(manipulate_number(rule, value, "number"), "1122040303")

    def test_batches_two_hundred_fifty_six_advanced_routes_without_losing_checks(self):
        matches = read_filter({"source": "normalized", "kind": "regex", "pattern": "^11[0-9]{8}$"}, "filter")
        misses = read_filter({"source": "normalized", "kind": "regex", "pattern": "^21[0-9]{8}$"}, "filter")
        value = number("1122040303")
        checks = [(matches, value), (misses, value)] * 256
        self.assertEqual(match_filters(checks), (True, False) * 256)

    def test_reports_regex_checks_on_discarded_routes(self):
        caller_filter = number_filter("regex", pattern="^11[0-9]{8}$")
        called_filter = number_filter("regex", source="original", pattern="^9[0-9]{7}$")
        plan = read_plan(
            route("rejected", a=caller_filter, b=called_filter, priority=1),
            route("fallback", priority=20),
            route("disabled", a=caller_filter, b=called_filter, enabled=False),
            route("expired", a=caller_filter, period={"ends_at": "1970-01-01T00:00:01Z"}),
        )
        decision = simulate_plan_numbers(plan, "pbx", 2, number("1133334444"), number("22040303"))
        rows = {row["route_id"]: row for row in decision["evaluations"]}
        self.assertEqual(decision["selected"], "fallback")
        self.assertEqual(rows["rejected"], {
            "route_id": "rejected", "reason": "number_b_mismatch", "expressions": [
                {"side": "a", "stage": "filter", "expression": "^11[0-9]{8}$", "matched": True},
                {"side": "b", "stage": "filter", "expression": "^9[0-9]{7}$", "matched": False},
            ],
        })
        for route_id in ("fallback", "disabled", "expired"):
            self.assertNotIn("expressions", rows[route_id])

        decision = simulate_plan_numbers(plan, "pbx", 2, NumberRepresentations("(11)33334444", None), number("92040303"))
        rejected = next(row for row in decision["evaluations"] if row["route_id"] == "rejected")
        self.assertEqual(rejected, {"route_id": "rejected", "reason": "number_a_mismatch"})

        decision = simulate_plan_numbers(plan, "pbx", 2, number("2133334444"), number("92040303"))
        rejected = next(row for row in decision["evaluations"] if row["route_id"] == "rejected")
        self.assertEqual(rejected["reason"], "number_a_mismatch")
        self.assertEqual(rejected["expressions"], [
            {"side": "a", "stage": "filter", "expression": "^11[0-9]{8}$", "matched": False},
        ])

    def test_walks_the_canonical_route_order_and_reports_rejection(self):
        canonical = number("22040303")
        a_filter = number_filter("prefix", value="11")
        winner = route("winner", a=a_filter, priority=1)
        winner["b"]["manipulation"] = {
            "source": "normalized", "kind": "affix", "strip": 0, "prepend": "11", "append": "",
        }
        plan = read_plan(
            route("fallback", priority=20), winner,
            route("disabled", enabled=False),
            route("early", b=number_filter("exact", value="22040303"), period={"ends_at": "1970-01-01T00:00:01Z"}),
        )
        result = simulate_plan_numbers(plan, "pbx", 2, number("1133334444"), canonical)
        self.assertEqual(result["selected"], "winner")
        self.assertEqual(result["b"], {"original": "22040303", "normalized": "22040303", "egress": "1122040303"})
        self.assertEqual({row["route_id"]: row["reason"] for row in result["evaluations"]},
                         {"winner": "selected", "fallback": "lower_precedence", "disabled": "disabled",
                          "early": "outside_period"})
        result = simulate_plan_numbers(plan, "pbx", 2, number("2133334444"), canonical)
        self.assertEqual(result["selected"], "fallback")
        winner["b"]["manipulation"]["strip"] = 8
        winner["b"]["manipulation"]["prepend"] = ""
        result = simulate_plan_numbers(read_plan(winner, route("fallback", priority=20)),
                                       "pbx", 2, number("1133334444"), canonical)
        self.assertIsNone(result["selected"])
        self.assertEqual(result["b"], {"original": "22040303", "normalized": "22040303", "egress": None})
        self.assertEqual(result["rejection"]["field"], "b.manipulation")
        self.assertIn({"route_id": "fallback", "reason": "lower_precedence"}, result["evaluations"])
