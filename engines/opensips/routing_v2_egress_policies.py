"""Parse and evaluate V2 egress policies on one selected outbound NAP."""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from routing_numbers_v2 import (
    CALLER_ID_MAX_DIGITS, MAX_DIGITS, NumberManipulation, NumberPolicyError, read_manipulation,
)
from routing_plan_v2 import RoutingRoute
from simulate_routing_numbers_v2 import NumberRepresentations, manipulate_number, manipulate_number_value, trace_regex


EgressMode = Literal["inherit", "replace", "compose"]


@dataclass(frozen=True)
class EgressLegPolicy:
    mode: EgressMode
    manipulation: NumberManipulation | None = None


INHERIT = EgressLegPolicy("inherit")


@dataclass(frozen=True)
class EgressNumberPolicy:
    trunk: str
    a: EgressLegPolicy = INHERIT
    b: EgressLegPolicy = INHERIT

    @property
    def uses_regex(self):
        return any(leg.manipulation is not None and leg.manipulation.regex is not None for leg in (self.a, self.b))


@dataclass(frozen=True)
class EgressNumbers:
    a: str
    b: str


class EgressCallerIDError(NumberPolicyError):
    """The projected A is dialable but is absent from the ingress allowlist."""


def _read_leg(row, field):
    mode = row.get("mode") if isinstance(row, dict) else None
    if mode == "inherit":
        if row.keys() != {"mode"}:
            raise NumberPolicyError(field, "inherit accepts only mode")
        return INHERIT
    if mode not in ("replace", "compose"):
        raise NumberPolicyError(f"{field}.mode", "expected inherit, replace or compose")
    if row.keys() != {"mode", "manipulation"}:
        raise NumberPolicyError(field, "expected mode and manipulation")
    operation = row["manipulation"]
    operation_field = f"{field}.manipulation"
    if mode == "compose":
        if not isinstance(operation, dict) or "source" in operation:
            raise NumberPolicyError(operation_field, "compose takes an operation without a source")
        # The route result uses the same dialable grammar as a normalized input.
        operation = {**operation, "source": "normalized"}
    return EgressLegPolicy(mode, read_manipulation(operation, operation_field))


def read_egress_number_policies(rows, trunks):
    """Read policies keyed by configured outbound trunk IDs."""
    field = "egress_number_policies"
    if not isinstance(rows, dict):
        raise NumberPolicyError(field, "expected an object keyed by outbound trunk")
    policies = {}
    for trunk, row in rows.items():
        if trunk not in trunks or trunks[trunk][0] != "outbound":
            raise NumberPolicyError(field, "expected a configured outbound trunk")
        trunk_field = f"{field}.{trunk}"
        if not isinstance(row, dict) or not row or row.keys() - {"a", "b"}:
            raise NumberPolicyError(trunk_field, "expected at least one of a or b")
        policies[trunk] = EgressNumberPolicy(
            trunk,
            _read_leg(row["a"], f"{trunk_field}.a") if "a" in row else INHERIT,
            _read_leg(row["b"], f"{trunk_field}.b") if "b" in row else INHERIT,
        )
    return policies


def _evaluate_leg(route_op, nap, numbers, leg, max_digits, expressions):
    route_field = f"{leg}.manipulation"
    policy = getattr(nap, leg) if nap is not None else INHERIT
    operation = policy.manipulation
    route_trace = trace_regex(expressions, leg, "route")
    if operation is None:
        return manipulate_number(route_op, numbers, route_field, max_digits, on_regex=route_trace), route_field
    nap_field = f"egress_number_policies.{nap.trunk}.{leg}.manipulation"
    nap_trace = trace_regex(expressions, leg, "egress")
    if policy.mode == "replace":
        return manipulate_number(operation, numbers, nap_field, max_digits, on_regex=nap_trace), nap_field
    base = manipulate_number(route_op, numbers, route_field, max_digits, on_regex=route_trace)
    return manipulate_number_value(operation, base, nap_field, max_digits, on_regex=nap_trace), nap_field


def evaluate_egress_b(route: RoutingRoute, policy: EgressNumberPolicy | None, b: NumberRepresentations,
                      *, expressions=None) -> str:
    """Compute B for an alternative without changing the authorized caller ID."""
    return _evaluate_leg(route.b.manipulation, policy, b, "b", MAX_DIGITS, expressions)[0]


def evaluate_egress_numbers(
    route: RoutingRoute,
    policy: EgressNumberPolicy | None,
    a: NumberRepresentations,
    b: NumberRepresentations,
    allowed_a: Collection[str],
    *,
    expressions=None,
) -> EgressNumbers:
    """Compute one attempt from ingress inputs, then authorize its final A."""
    outgoing_a, a_field = _evaluate_leg(route.a.manipulation, policy, a, "a", CALLER_ID_MAX_DIGITS, expressions)
    outgoing_b = evaluate_egress_b(route, policy, b, expressions=expressions)
    if outgoing_a not in allowed_a:
        raise EgressCallerIDError(a_field, "egress caller ID is not allowed")
    return EgressNumbers(outgoing_a, outgoing_b)
