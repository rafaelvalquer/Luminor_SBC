"""Query Call Intelligence for the failover dialog verified in the CDR suite."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

from intelligence_http_fixture import issue_tokens, read_api


def main(output):
    output = Path(output)
    cdr = json.loads((output / "cdr.json").read_text())
    first = cdr["milestones"][0]
    key = dict(node=first["node"], boot=first["boot"], logical_call=first["logical_call"])
    operator, viewer = issue_tokens()

    def fetch(identity, token=""):
        return read_api("/api/v1/call-intelligence/calls/detail", token, identity)

    assert fetch(key)[0] == 401
    assert fetch(key, viewer)[0] == 403
    assert fetch({**key, "node": "unknown-node"}, operator)[0] == 404
    status, detail = fetch(key, operator)
    assert status == 200 and detail["identity"] == key and detail["sip_trace"] is None, status
    assert [entry["phase"] for entry in detail["milestones"]] == ["cdr.started", "cdr.answered", "cdr.ended"]
    attempts = detail["attempts"]
    assert [entry["attempt"] for entry in attempts] == [1, 2]
    assert [[item["sip_response"] for item in entry["milestones"]] for entry in attempts] == [[None, 503], [None, 200]]
    overview = detail["overview"]
    assert overview["state"] == "ended" and overview["answer_sip_code"] == 200 and overview["final_sip_code"] == 200
    assert overview["setup_us"] == overview["answered_us"] - overview["started_us"]
    assert overview["total_us"] == overview["ended_us"] - overview["started_us"]
    assert overview["pdd_us"] is None
    (output / "call-intelligence.json").write_text(json.dumps(detail, indent=2) + "\n")
    start, microseconds = divmod(overview["started_us"], 1_000_000)
    stamp = datetime.fromtimestamp(start, timezone.utc) + timedelta(microseconds=microseconds)
    period = {"from": stamp.isoformat(), "to": (stamp + timedelta(seconds=1)).isoformat(), "node": key["node"]}
    search = "/api/v1/call-intelligence/calls"
    assert read_api(search, viewer, period)[0] == 403
    status, results = read_api(search, operator, {**period, "final_sip_code": "200"})
    assert status == 200 and results["next"] == "" and len(results["calls"]) == 1
    assert results["calls"][0]["identity"] == key and results["calls"][0]["overview"] == overview
    assert results["calls"][0]["search_started_us"] == overview["started_us"]
    status, filtered = read_api(search, operator, {**period, "final_sip_code": "503"})
    assert status == 200 and filtered["calls"] == [], "attempt response is not the final call response"
    earlier = {"from": (stamp - timedelta(seconds=1)).isoformat(), "to": stamp.isoformat()}
    status, filtered = read_api(search, operator, earlier)
    assert status == 200 and filtered["calls"] == [], "upper period boundary must be exclusive"
    (output / "call-search.json").write_text(json.dumps(results, indent=2) + "\n")
    print("PASS: Call Intelligence verified native failover, search boundaries, final SIP filter and RBAC")


if __name__ == "__main__":
    main(sys.argv[1])
