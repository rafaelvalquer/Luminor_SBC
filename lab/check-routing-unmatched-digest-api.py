"""Check that only successfully authenticated no-route INVITEs add A2 decisions."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import runpy
import sys

from intelligence_http_fixture import issue_tokens


out, cdr_state, cdr_journal, routing_state, routing_journal = map(Path, sys.argv[1:])
helpers = runpy.run_path(str(Path(__file__).with_name("check-routing-trace-rollback.py")))
helpers["wait_for_projection"]((37, 7, 8, 10), (cdr_state, routing_state), (cdr_journal, routing_journal))
before = json.loads((out / "unmatched/unmatched.json").read_text())
previous = {(row["boot"], row["transaction_digest"]): row for row in before}
token, _ = issue_tokens()
now = datetime.now(timezone.utc)
interval = {"from": (now - timedelta(minutes=5)).isoformat(), "to": (now + timedelta(seconds=1)).isoformat(),
            "node": "fixture-node"}
observed = helpers["admissions"](token, interval)
assert len(observed) == 10 and all(observed[key] == row for key, row in previous.items())
added = [row for key, row in observed.items() if key not in previous and row["policy"] == "routing"]
assert len(added) == 2
expected = json.loads((out / "unmatched-digest/sip-outcome.json").read_text())["authenticated_digests"]
assert {row["transaction_digest"] for row in added} == set(expected)
for row in added:
    assert set(row) == {"node", "boot", "transaction_digest", "observed_us", "ingress", "policy", "scope", "cause", "sip_code"}
    assert row["ingress"] == "pbx" and row["scope"] == "destination" and row["cause"] == "no_matching_route"
    assert row["sip_code"] == 404 and row["boot"] not in {item["boot"] for item in before}
rows = (line.split("|") for line in routing_journal.read_text().splitlines() if line.startswith("a2|"))
counts = Counter((row[2], row[3]) for row in rows)
assert counts == Counter({**{key: 2 for key in previous},
                          **{(row["boot"], row["transaction_digest"]): 1 for row in added}})
for scenario, expected in (("unmatched-digest", {"407": 4, "404": 2}),
                           ("unmatched-digest-missing", {"503": 1})):
    fields = [line.split("\t") for line in (out / scenario / "sip-headers.tsv").read_text().splitlines()]
    assert all(len(row) == 4 and row[0] in {"192.168.56.10", "192.168.56.20"} and
               row[1] in {"192.168.56.10", "192.168.56.20"} for row in fields)
    assert Counter(row[3] for row in fields if row[3]) == expected
(out / "unmatched-digest/digest-decisions.json").write_text(json.dumps(added, indent=2) + "\n")
print("PASS: only authenticated SHA-256 transactions contributed A2, and SIP metadata confirms the challenge controls")
