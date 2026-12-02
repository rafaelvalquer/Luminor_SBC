"""Read Routing Manager V2 metadata against the existing compiler registries."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from itertools import combinations
import re
from typing import Literal

from routing_numbers_v2 import (
    MAX_DIGITS, MAX_ORIGINAL_LENGTH, NumberFilter, NumberManipulation, NumberPolicyError,
    read_filter, read_manipulation,
)


MAX_ROUTES = 256
MAX_SIP_TIMESTAMP = 2**31 - 1
ROUTE_ID = re.compile(r"[a-z][a-z0-9_-]{0,31}")
UTC_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


class RoutePlanError(NumberPolicyError):
    diagnostic_code = "invalid_route_plan"

    def __init__(self, field, message, *, conflicting_route=None):
        super().__init__(field, message)
        if conflicting_route is not None:
            self.args = (f"{field}: {message} ({conflicting_route})",)


def _fields(value, field, required=(), optional=()):
    if not isinstance(value, dict):
        raise RoutePlanError(field, "expected an object")
    for name in required:
        if name not in value:
            raise RoutePlanError(f"{field}.{name}", "required field")
    if value.keys() - {*required, *optional}:
        raise RoutePlanError(field, "contains an unknown field")


def _text(value, field, limit, *, allow_empty=False):
    if (not isinstance(value, str) or len(value) > limit or (not allow_empty and not value.strip())
        or any(not char.isprintable() for char in value)):
        raise RoutePlanError(field, f"expected printable text with up to {limit} characters")
    return value


def _timestamp(value, field):
    if not isinstance(value, str) or not UTC_TIMESTAMP.fullmatch(value):
        raise RoutePlanError(field, "expected YYYY-MM-DDTHH:MM:SSZ")
    try:
        result = int(datetime.fromisoformat(value).timestamp())
    except ValueError as error:
        raise RoutePlanError(field, "invalid calendar date or time") from error
    if not 0 <= result <= MAX_SIP_TIMESTAMP:
        raise RoutePlanError(field, "timestamp must fit the OpenSIPS signed 32-bit Unix time")
    return result


@dataclass(frozen=True)
class RoutePeriod:
    start: int | None
    end: int | None

    def contains(self, instant):
        return (self.start is None or self.start <= instant) and (self.end is None or instant < self.end)

    def overlaps(self, other):
        return ((self.start is None or other.end is None or self.start < other.end)
                and (other.start is None or self.end is None or other.start < self.end))


def _period(value, field):
    _fields(value, field, optional=("starts_at", "ends_at"))
    start = _timestamp(value["starts_at"], f"{field}.starts_at") if "starts_at" in value else None
    end = _timestamp(value["ends_at"], f"{field}.ends_at") if "ends_at" in value else None
    if start is not None and end is not None and start >= end:
        raise RoutePlanError(f"{field}.ends_at", "must be after starts_at")
    return RoutePeriod(start, end)


@dataclass(frozen=True)
class RouteTarget:
    kind: Literal["trunk", "group"]
    name: str


def _target(value, field, trunks, groups, transport):
    _fields(value, field, optional=("trunk", "group"))
    if len(value) != 1:
        raise RoutePlanError(field, "specify exactly one trunk or group")
    kind, name = next(iter(value.items()))
    member_field = f"{field}.{kind}"
    if kind == "trunk":
        if not isinstance(name, str) or name not in trunks or trunks[name][0] != "outbound":
            raise RoutePlanError(member_field, "expected a configured outbound trunk")
        members = (name,)
    else:
        if not isinstance(name, str) or name not in groups:
            raise RoutePlanError(member_field, "expected a configured route group")
        members = tuple(member.trunk for member in groups[name].members)
    if any(trunks[member][3] != transport for member in members):
        raise RoutePlanError(member_field, "destination must keep the ingress SIP transport")
    return RouteTarget(kind, name)


@dataclass(frozen=True)
class RouteFailover:
    mode: Literal["inherit", "disabled", "override"]
    retries: int = 0
    responses: tuple[int, ...] = ()


def _failover(value, field, group, retryable_responses):
    _fields(value, field, ("mode",), ("retries", "responses"))
    mode = value["mode"]
    if mode in ("inherit", "disabled"):
        _fields(value, field, ("mode",))
        if mode == "inherit" and group is not None:
            return RouteFailover(mode, group.failover_retries, group.failover_responses)
        return RouteFailover(mode)
    if mode != "override":
        raise RoutePlanError(f"{field}.mode", "expected inherit, disabled or override")
    _fields(value, field, ("mode", "retries", "responses"))
    if group is None or group.strategy == "weighted" or any(member.tariffs for member in group.members):
        raise RoutePlanError(f"{field}.mode", "override requires a route group with static priority or cost")
    retries = value["retries"]
    if type(retries) is not int or not 1 <= retries < len(group.members):
        raise RoutePlanError(f"{field}.retries", "retries must fit the number of enabled alternate trunks")
    responses = value["responses"]
    if not isinstance(responses, list) or not responses or len(responses) > len(retryable_responses):
        raise RoutePlanError(f"{field}.responses", "expected a nonempty list of retryable SIP responses")
    seen = set()
    for index, code in enumerate(responses):
        if type(code) is not int or code not in retryable_responses or code in seen:
            raise RoutePlanError(f"{field}.responses[{index}]", "invalid or repeated retryable SIP response")
        seen.add(code)
    return RouteFailover(mode, retries, tuple(sorted(seen)))


@dataclass(frozen=True)
class RouteNumber:
    filter: NumberFilter
    manipulation: NumberManipulation


def _number_rule(value, field):
    _fields(value, field, ("filter", "manipulation"))
    return RouteNumber(read_filter(value["filter"], f"{field}.filter"),
                       read_manipulation(value["manipulation"], f"{field}.manipulation"))


@dataclass(frozen=True)
class RoutingRoute:
    id: str
    name: str
    description: str
    enabled: bool
    priority: int
    period: RoutePeriod
    direction: Literal["inbound", "outbound"]
    inbound: str
    target: RouteTarget
    media_profile: str
    failover: RouteFailover
    a: RouteNumber
    b: RouteNumber

    def precedence(self):
        return (self.priority, _specificity(self.b.filter), _specificity(self.a.filter))


@dataclass(frozen=True)
class RoutingPlan:
    routes: tuple[RoutingRoute, ...]
    known_overlaps: tuple[tuple[str, str], ...]


def _read_route(value, field, trunks, groups, media_profiles, retryable_responses):
    _fields(value, field, ("id", "name", "description", "enabled", "priority", "period", "direction",
                          "inbound", "target", "media_profile", "a", "b"), ("failover",))
    route_id = value["id"]
    if not isinstance(route_id, str) or not ROUTE_ID.fullmatch(route_id):
        raise RoutePlanError(f"{field}.id", "expected a lowercase identifier with up to 32 ASCII characters")
    name = _text(value["name"], f"{field}.name", 80)
    description = _text(value["description"], f"{field}.description", 500, allow_empty=True)
    enabled, priority, direction = value["enabled"], value["priority"], value["direction"]
    if type(enabled) is not bool:
        raise RoutePlanError(f"{field}.enabled", "expected a boolean")
    if type(priority) is not int or not 0 <= priority <= 65535:
        raise RoutePlanError(f"{field}.priority", "expected an integer between 0 and 65535")
    period = _period(value["period"], f"{field}.period")
    if direction not in ("inbound", "outbound"):
        raise RoutePlanError(f"{field}.direction", "expected inbound or outbound")
    inbound = value["inbound"]
    if not isinstance(inbound, str) or inbound not in trunks or trunks[inbound][0] != "inbound":
        raise RoutePlanError(f"{field}.inbound", "expected a configured inbound trunk")
    transport = trunks[inbound][3]
    target = _target(value["target"], f"{field}.target", trunks, groups, transport)
    media = value["media_profile"]
    if not isinstance(media, str) or media not in media_profiles:
        raise RoutePlanError(f"{field}.media_profile", "expected a configured media profile")
    if media_profiles[media].uses_sdes and transport != "tls":
        raise RoutePlanError(f"{field}.media_profile", "SDES requires TLS")
    group = groups[target.name] if target.kind == "group" else None
    failover = _failover(value.get("failover", {"mode": "inherit"}), f"{field}.failover", group, retryable_responses)
    return RoutingRoute(route_id, name, description, enabled, priority, period, direction, inbound, target, media,
                        failover, _number_rule(value["a"], f"{field}.a"), _number_rule(value["b"], f"{field}.b"))


def _specificity(rule):
    if rule.kind == "exact":
        return (0, 0)
    if rule.kind == "prefix":
        return (1, -len(rule.value))
    if rule.kind == "length":
        return (2, rule.maximum - rule.minimum)
    return (3 if rule.kind == "regex" else 4, 0)


def _length_bounds(rule):
    maximum = MAX_ORIGINAL_LENGTH if rule.source == "original" else MAX_DIGITS + 1
    if rule.kind == "exact":
        return len(rule.value), len(rule.value)
    if rule.kind == "prefix":
        if rule.source == "normalized" and not rule.value.startswith("+"):
            maximum = MAX_DIGITS
        return len(rule.value), maximum
    if rule.kind == "length":
        return rule.minimum, rule.maximum
    return 1, maximum


def _same_predicate(first, second):
    return first.source == second.source and first.equivalent_pattern() == second.equivalent_pattern()


def _filter_overlap(first, second):
    """Return True for known intersections, False for disjoint, None when unknown."""
    if _same_predicate(first, second):
        return True
    if first.source != second.source or first.kind == "regex" or second.kind == "regex":
        return None
    first_min, first_max = _length_bounds(first)
    second_min, second_max = _length_bounds(second)
    if first_max < second_min or second_max < first_min:
        return False
    if first.kind == "exact" and second.kind in ("exact", "prefix"):
        return first.value == second.value if second.kind == "exact" else first.value.startswith(second.value)
    if second.kind == "exact" and first.kind == "prefix":
        return second.value.startswith(first.value)
    if first.kind == second.kind == "prefix":
        return first.value.startswith(second.value) or second.value.startswith(first.value)
    return True


def _overlaps(by_inbound):
    known = []
    for rows in by_inbound.values():
        for (first, _), (second, field) in combinations(rows, 2):
            if not first.period.overlaps(second.period):
                continue
            filters = ((first.a.filter, second.a.filter), (first.b.filter, second.b.filter))
            relations = tuple(_filter_overlap(*pair) for pair in filters)
            if False in relations:
                continue
            if all(_same_predicate(*pair) for pair in filters):
                raise RoutePlanError(field, "duplicates active selectors in overlapping periods", conflicting_route=first.id)
            if first.precedence() == second.precedence():
                if None in relations:
                    raise RoutePlanError(f"{field}.priority", "cannot establish disjoint selectors at equal precedence",
                                         conflicting_route=first.id)
                raise RoutePlanError(f"{field}.priority", "ambiguous overlapping selectors at equal precedence",
                                     conflicting_route=first.id)
            if None not in relations:
                known.append(tuple(sorted((first.id, second.id))))
    return tuple(sorted(known))


def read_routing_plan(value, trunks, groups, media_profiles, retryable_responses):
    field = "routing_v2"
    _fields(value, field, ("routes",))
    rows = value["routes"]
    if not isinstance(rows, list) or len(rows) > MAX_ROUTES:
        raise RoutePlanError(f"{field}.routes", f"expected a list with up to {MAX_ROUTES} routes")
    routes = []
    ids = set()
    by_inbound = defaultdict(list)
    for index, row in enumerate(rows):
        route_field = f"{field}.routes[{index}]"
        route = _read_route(row, route_field, trunks, groups, media_profiles, retryable_responses)
        if route.id in ids:
            raise RoutePlanError(f"{route_field}.id", "duplicate route identifier")
        ids.add(route.id)
        if route.enabled:
            by_inbound[route.inbound].append((route, route_field))
        routes.append(route)
    overlaps = _overlaps(by_inbound)
    routes.sort(key=lambda route: (route.inbound, route.precedence(), route.id))
    return RoutingPlan(tuple(routes), overlaps)
