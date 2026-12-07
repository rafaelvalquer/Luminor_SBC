"""Evaluate the V2 number policy IR in the administrative simulator."""

from collections import defaultdict
from dataclasses import dataclass
import subprocess

from routing_numbers_v2 import (
    CALLER_ID_MAX_DIGITS, DIGITS, MAX_DIGITS, NumberFilter, NumberPolicyError, read_egress_number, read_original_number,
)


class NumberSimulationUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class NumberRepresentations:
    original: str
    normalized: str | None

    def __post_init__(self):
        read_original_number(self.original, "original")
        if self.normalized is not None:
            read_egress_number(self.normalized, "normalized")

    def select(self, source):
        return self.original if source == "original" else self.normalized


def _sed(script, value):
    # Scripts only contain tokens accepted by the bounded number policy parser.
    try:
        return subprocess.run(
            ["/usr/bin/sed", "--sandbox", "-En", "-e", script],
            input=(value + "\n").encode("ascii"), capture_output=True, check=True,
            env={"LC_ALL": "C"}, timeout=2,
        ).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        raise NumberSimulationUnavailable("POSIX number simulation unavailable") from None


def match_filters(checks: list[tuple[NumberFilter, NumberRepresentations]]) -> tuple[bool, ...]:
    """Batch advanced predicates by input value. Easy selectors use direct operations."""
    matched = [False] * len(checks)
    advanced = defaultdict(list)
    for index, (rule, representations) in enumerate(checks):
        value = representations.select(rule.source)
        if value is None:
            continue
        if rule.kind == "regex":
            advanced[value].append((index, rule.value))
        elif rule.kind == "exact":
            matched[index] = value == rule.value
        elif rule.kind == "prefix":
            matched[index] = value.startswith(rule.value)
        elif rule.kind == "length":
            matched[index] = rule.minimum <= len(value) <= rule.maximum
        else:
            matched[index] = True
    for value, rules in advanced.items():
        program = ["h"]
        for index, pattern in rules:
            program.extend((f"/{pattern}/ {{", f"s/.*/{index}/p", "}", "g"))
        for index in _sed("\n".join(program), value):
            matched[int(index)] = True
    return tuple(matched)


def trace_regex(expressions, side, stage):
    if expressions is None:
        return None

    def record(expression, matched):
        expressions.append({"side": side, "stage": stage, "expression": expression, "matched": matched})

    return record


def manipulate_number(rule, representations, field, max_digits=MAX_DIGITS, *, on_regex=None):
    """Return a checked egress value. A rejected transform cannot create an egress URI."""
    value = representations.select(rule.source)
    if value is None:
        raise NumberPolicyError(field, "normalized representation is unavailable")
    return manipulate_number_value(rule, value, field, max_digits, on_regex=on_regex)


def manipulate_number_value(rule, value, field, max_digits=MAX_DIGITS, *, on_regex=None):
    """Apply the same number operation to an already selected input value."""
    if rule.kind == "affix":
        prefix = value[:rule.strip]
        if len(prefix) != rule.strip or any(character not in DIGITS for character in prefix):
            raise NumberPolicyError(field, "strip requires the configured number of leading digits")
        value = rule.prepend + value[rule.strip:] + rule.append
    elif rule.kind == "replace_prefix" and value.startswith(rule.prefix):
        value = rule.value + value[len(rule.prefix):]
    elif rule.kind == "replace":
        value = rule.value
    elif rule.kind == "regex":
        substitution = rule.regex
        native = substitution.native_literal()[1:-1]
        replacement = _sed(f"s{native}p", value)
        if on_regex is not None:
            on_regex(substitution.expression, bool(replacement))
        if replacement:
            value = replacement[0].decode("ascii")
    read_egress_number(value, field)
    if len(value.removeprefix("+")) > max_digits:
        raise NumberPolicyError(field, f"expected at most {max_digits} digits")
    return value


def select_plan_numbers(plan, inbound, instant, a, b):
    """Select the route from ingress representations before computing egress."""
    evaluations = []
    candidates = []
    for route in plan.routes:
        result = {"route_id": route.id}
        evaluations.append(result)
        if route.inbound != inbound:
            result["reason"] = "inbound_mismatch"
        elif not route.enabled:
            result["reason"] = "disabled"
        elif not route.period.contains(instant):
            result["reason"] = "outside_period"
        else:
            candidates.append((route, result))

    checks = [(rule, value) for route, _ in candidates for rule, value in ((route.a.filter, a), (route.b.filter, b))]
    matches = iter(match_filters(checks))
    selected = None
    for route, result in candidates:
        match_a, match_b = next(matches), next(matches)
        # The batch computes both sides, but routing only considers B after A matches.
        expressions = [
            {"side": side, "stage": "filter", "expression": rule.value, "matched": matched}
            for side, rule, number, matched in (("a", route.a.filter, a, match_a), ("b", route.b.filter, b, match_b))
            if (side == "a" or match_a) and rule.kind == "regex" and number.select(rule.source) is not None
        ]
        if expressions:
            result["expressions"] = expressions
        if not match_a:
            result["reason"] = "number_a_mismatch"
        elif not match_b:
            result["reason"] = "number_b_mismatch"
        elif selected is not None:
            result["reason"] = "lower_precedence"
        else:
            selected = (route, result)
            result["reason"] = "selected"

    decision = {
        "a": {"original": a.original, "normalized": a.normalized, "egress": None},
        "b": {"original": b.original, "normalized": b.normalized, "egress": None},
        "evaluations": evaluations,
        "selected": None,
    }
    return decision, selected


def project_plan_numbers(decision, selected, a, b, *, expressions=None):
    if selected is None:
        return decision
    route, result = selected
    try:
        egress_a = manipulate_number(
            route.a.manipulation, a, "a.manipulation", max_digits=CALLER_ID_MAX_DIGITS,
            on_regex=trace_regex(expressions, "a", "route"),
        )
        egress_b = manipulate_number(
            route.b.manipulation, b, "b.manipulation", on_regex=trace_regex(expressions, "b", "route"),
        )
    except NumberPolicyError as error:
        result["reason"] = "invalid_egress_number"
        decision["rejection"] = {"route_id": route.id, "field": error.field, "message": error.diagnostic_message}
    else:
        decision["selected"] = route.id
        decision["a"]["egress"] = egress_a
        decision["b"]["egress"] = egress_b
    return decision


def simulate_plan_numbers(plan, inbound, instant, a, b):
    decision, selected = select_plan_numbers(plan, inbound, instant, a, b)
    return project_plan_numbers(decision, selected, a, b)
