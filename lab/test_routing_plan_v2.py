"""Validate V2 route metadata with the compiler's actual trunk and media readers."""

from copy import deepcopy
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import runpy
import sys
import unittest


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
        }, cls.trunks)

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


if __name__ == "__main__":
    unittest.main()
