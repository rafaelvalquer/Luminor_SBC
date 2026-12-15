"""Verify projection and replay of probe refusals emitted by the isolated SIP fixture."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import runpy
import sys

from intelligence_http_fixture import issue_tokens, read_api


root, phase, cdr_state, cdr_journal, routing_state, routing_journal = sys.argv[1:]
out, cdr_state, cdr_journal, routing_state, routing_journal = map(
    Path, (root, cdr_state, cdr_journal, routing_state, routing_journal))
helpers = runpy.run_path(str(Path(__file__).with_name("check-routing-trace-rollback.py")))
helpers["wait_for_projection"]((37, 7, 8, 8), (cdr_state, routing_state), (cdr_journal, routing_journal))
fixture = json.loads((out / "availability/availability.json").read_text())
previous = json.loads((out / "admission/admissions.json").read_text())
operator, viewer = issue_tokens()
now = datetime.now(timezone.utc)
params = {"from": (now - timedelta(minutes=10)).isoformat(), "to": (now + timedelta(minutes=1)).isoformat(),
          "node": "fixture-node"}
endpoint = "/api/v1/call-intelligence/routing-admissions"
assert read_api(endpoint, params=params)[0] == 401
assert read_api(endpoint, viewer, params)[0] == 403
status, body = read_api(endpoint, operator, params)
assert status == 200 and not body["truncated"] and len(body["decisions"]) == 8
availability = [item for item in body["decisions"] if item["cause"] == "no_healthy_trunk"]
assert sorted(item["transaction_digest"] for item in availability) == fixture["transaction_digests"]
assert all(item["route"] == "legacy-1" and item["group"] == "probe" and item["sip_code"] == 503 and
           item["policy"] == "routing" and item["scope"] == "route_group" for item in availability)
assert [item for item in body["decisions"] if item not in availability] == previous["decisions"]
(out / "availability" / f"{phase}.json").write_text(json.dumps(body, indent=2) + "\n")
print(f"PASS: {phase} returned both observed 503 decisions and preserved the six prior admissions and commercial counts")
