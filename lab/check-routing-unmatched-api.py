"""Check occurrence replay and authorization of the stateless no-route feed."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import runpy
import sys

from intelligence_http_fixture import issue_tokens, read_api


out, cdr_state, cdr_journal, routing_state, routing_journal = map(Path, sys.argv[1:])
helpers = runpy.run_path(str(Path(__file__).with_name("check-routing-trace-rollback.py")))
helpers["wait_for_projection"]((37, 7, 8, 8), (cdr_state, routing_state), (cdr_journal, routing_journal))
rows = [line.split("|") for line in routing_journal.read_text().splitlines() if line.startswith("a2|")]
assert len(rows) == 4 and set(Counter(row[3] for row in rows).values()) == {2}
assert all(len(row) == 13 and row[6:] == ["pbx", "-", "-", "routing", "destination", "no_matching_route", "404"]
           for row in rows)
operator, viewer = issue_tokens()
now = datetime.now(timezone.utc)
params = {"from": (now - timedelta(minutes=5)).isoformat(), "to": (now + timedelta(seconds=1)).isoformat(),
          "node": "fixture-node"}
endpoint = "/api/v1/call-intelligence/routing-admissions"
assert read_api(endpoint, params=params)[0] == 401
assert read_api(endpoint, viewer, params)[0] == 403
status, report = read_api(endpoint, operator, params)
assert status == 200 and not report["truncated"] and len(report["decisions"]) == 8
unmatched = [item for item in report["decisions"] if item["policy"] == "routing"]
assert len(unmatched) == 2
for item in unmatched:
    digest = item["transaction_digest"]
    assert re.fullmatch(r"[a-f0-9]{64}", digest)
    observed = {int(row[4]) * 1_000_000 + int(row[5]) for row in rows if row[3] == digest}
    assert len(observed) == 2 and item["observed_us"] in observed
    assert item["ingress"] == "pbx" and item["scope"] == "destination" and item["cause"] == "no_matching_route"
    assert item["sip_code"] == 404
    assert set(item) == {"node", "boot", "transaction_digest", "observed_us", "ingress", "policy", "scope", "cause", "sip_code"}
assert {item["transaction_digest"] for item in unmatched} == {row[3] for row in rows}
(out / "unmatched.json").write_text(json.dumps(unmatched, indent=2) + "\n")
print("PASS: four stateless observations, two deduplicated decisions, commercial CDR and egress unchanged")
