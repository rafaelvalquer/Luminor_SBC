"""Verify the admission feed with the real replay and API services."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import time

from intelligence_http_fixture import issue_tokens, read_api


out, cdr_state, cdr_journal, routing_state, routing_journal = map(Path, sys.argv[1:])
operator, viewer = issue_tokens()
endpoint = "/api/v1/call-intelligence/routing-admissions"
now = datetime.now(timezone.utc)
interval = {"from": (now - timedelta(minutes=5)).isoformat(), "to": (now + timedelta(seconds=1)).isoformat(),
            "node": "fixture-node"}
assert read_api(endpoint, params=interval)[0] == 401
assert read_api(endpoint, viewer, interval)[0] == 403
assert read_api(endpoint, operator, {**interval, "after": ""})[0] == 400
expected_decisions = Counter({
    ("session", "route_group", "quota_exhausted"): 2,
    ("session", "trunk", "reservation_denied"): 2,
    ("rate", "global", "check_denied"): 2,
})
expected_count = sum(expected_decisions.values())
for _ in range(40):
    status, result = read_api(endpoint, operator, interval)
    if status == 200 and len(result["decisions"]) == expected_count:
        break
    time.sleep(.25)
else:
    raise AssertionError((status, result))
assert not result["truncated"]
assert len({(item["boot"], item["transaction_digest"]) for item in result["decisions"]}) == expected_count
actual_decisions = Counter()
boots = {}
for item in result["decisions"]:
    assert re.fullmatch(r"[a-f0-9]{64}", item["transaction_digest"])
    assert {key: item[key] for key in ("node", "ingress", "route", "group", "sip_code")} == {
        "node": "fixture-node", "ingress": "pbx", "route": "legacy-1", "group": "operators", "sip_code": 503,
    }, item
    assert set(item) == {"node", "boot", "transaction_digest", "observed_us", "ingress", "route", "group",
                         "policy", "scope", "cause", "sip_code"}
    decision = item["policy"], item["scope"], item["cause"]
    actual_decisions[decision] += 1
    boots.setdefault(decision, set()).add(item["boot"])
assert actual_decisions == expected_decisions, actual_decisions
assert all(len(value) == 1 for value in boots.values()), boots


def drained(state, journal):
    cursor = json.loads((state / ".evi-journal-cursor").read_text())
    stat = journal.stat()
    return ((cursor["Device"], cursor["Inode"], cursor["Offset"]) ==
            (stat.st_dev, stat.st_ino, stat.st_size) and not any(state.glob("*.cdr")))


for _ in range(40):
    summary = subprocess.check_output(["/usr/lib/postgresql/17/bin/psql", "-XAtq", "-c", """
    SELECT (SELECT count(*) FROM luminor.commercial_session),
           (SELECT count(*) FROM luminor.call_routing_attempt),
           (SELECT count(*) FROM luminor.routing_admission)
    """], text=True, timeout=2).strip()
    # The reference call used two attempts. Each of the three scenarios adds
    # two admitted calls with one attempt each and two admission decisions.
    if summary == "7|8|6" and drained(cdr_state, cdr_journal) and drained(routing_state, routing_journal):
        break
    time.sleep(.25)
else:
    raise AssertionError(summary)
(out / "admissions.json").write_text(json.dumps(result, indent=2) + "\n")
print("PASS: quota and CAPS refusals, distinct TM identities, no extra commercial session or egress attempt, ACLs verified")
