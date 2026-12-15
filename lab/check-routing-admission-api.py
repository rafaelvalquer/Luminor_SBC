"""Verify the admission feed with the real replay and API services."""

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
for _ in range(40):
    status, result = read_api(endpoint, operator, interval)
    if status == 200 and len(result["decisions"]) == 2:
        break
    time.sleep(.25)
else:
    raise AssertionError((status, result))
assert not result["truncated"]
assert len({item["transaction_digest"] for item in result["decisions"]}) == 2
for item in result["decisions"]:
    assert re.fullmatch(r"[a-f0-9]{64}", item["transaction_digest"])
    assert {key: item[key] for key in ("ingress", "route", "group", "policy", "scope", "cause", "sip_code")} == {
        "ingress": "pbx", "route": "legacy-1", "group": "operators", "policy": "session",
        "scope": "route_group", "cause": "quota_exhausted", "sip_code": 503,
    }, item
    assert set(item) == {"node", "boot", "transaction_digest", "observed_us", "ingress", "route", "group",
                         "policy", "scope", "cause", "sip_code"}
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
    if summary == "3|4|2" and drained(cdr_state, cdr_journal) and drained(routing_state, routing_journal):
        break
    time.sleep(.25)
else:
    raise AssertionError(summary)
(out / "admissions.json").write_text(json.dumps(result, indent=2) + "\n")
print("PASS: two quota refusals, distinct TM identities, no extra commercial session or egress attempt, ACLs verified")
