"""Query Call Intelligence for the failover dialog verified in the CDR suite."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from intelligence_http_fixture import issue_tokens, read_api


def main(output, work):
    output, work = Path(output), Path(work)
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
    check_incidents(work, output, key, overview, operator, viewer)
    if os.getenv("LUMINOR_LAB_ROUTING_TRACE") == "1":
        check_routing(output, key, operator, viewer)
    print("PASS: native SIP failover, search, correlation with observed intervals and both permission checks")


def check_routing(output, key, operator, viewer):
    endpoint = "/api/v1/call-intelligence/calls/routing"
    assert read_api(endpoint, params=key)[0] == 401
    assert read_api(endpoint, viewer, key)[0] == 403
    assert read_api(endpoint, operator, {**key, "logical_call": "unknown"})[0] == 404
    for _ in range(60):
        status, trace = read_api(endpoint, operator, key)
        if status == 200 and len(trace["attempts"]) == 2:
            break
        time.sleep(.25)
    else:
        raise AssertionError((status, trace))
    assert not trace["truncated"]
    first, second = trace["attempts"]
    assert [row["attempt"] for row in trace["attempts"]] == [1, 2]
    assert [row["next_hop_host"] for row in trace["attempts"]] == ["192.168.56.30", "192.168.56.31"]
    assert [row["next_hop_port"] for row in trace["attempts"]] == [5060, 5060]
    assert all(row["group"] == "operators" and row["strategy"] == "least_cost" and row["ingress"] == "pbx"
               for row in trace["attempts"]), trace
    assert first["observed_us"] <= second["observed_us"] and "retry_sip_code" not in first
    assert second["retry_sip_code"] == 503
    (output / "call-routing.json").write_text(json.dumps(trace, indent=2) + "\n")
    print("PASS: live routing journal records two distinct next hops and the retry response")


def check_incidents(work, output, key, overview, operator, viewer):
    tag = work.name.removeprefix("luminor-cdr-lab.")
    if work.parent != Path("/var/lib") or len(tag) != 8 or not tag.isalnum() or key["node"] != "fixture-node":
        raise RuntimeError("invalid disposable incident fixture")
    unit = f"cdr-lab-{tag}-agent.service"
    namespace = Path("/proc/self/ns/net").stat().st_ino
    if namespace == Path("/proc/1/ns/net").stat().st_ino:
        raise RuntimeError("incident fixture requires the private suite namespace")
    path = "/api/v1/call-intelligence/calls/incidents"
    assert read_api(path, params=key)[0] == 401
    assert read_api(path, viewer, key)[0] == 403
    assert read_api(path, operator, {**key, "logical_call": "missing"})[0] == 404
    assert read_api(path, operator, {**key, "after": ""})[0] == 400
    assert read_api(path, operator, key)[0] == 503
    assert read_api("/api/v1/call-intelligence/calls/detail", operator, key)[0] == 200

    def stamp(us):
        seconds, microseconds = divmod(us, 1_000_000)
        return datetime.fromtimestamp(seconds, timezone.utc) + timedelta(microseconds=microseconds)

    started, answered, ended = (stamp(overview[field]) for field in ("started_us", "answered_us", "ended_us"))
    assert started < answered < ended
    before, after = started - timedelta(seconds=1), ended + timedelta(seconds=1)
    checked_at = after + timedelta(seconds=1)
    signaling, media = "luminor-sbc-signaling.service", "luminor-sbc-media.service"

    def incident(identifier, component, start, latest, intervals):
        reason = "ng_probe_failed" if component == media else "unit_not_running"
        return {
            "id": identifier, "unit": component, "severity": "critical", "status": "resolved",
            "initial_state": "unavailable", "final_state": "healthy", "started_at": start.isoformat(),
            "last_occurrence_at": latest.isoformat(), "recovered_at": checked_at.isoformat(), "observed_ms": 10,
            "reason": reason, "latest_evidence": "ng_pong", "observed_intervals": intervals,
        }

    # The actual call is independent. Seed controlled retained evidence around its
    # measured milestones to prove matching, including an envelope with no overlap of evidence.
    matching = incident("a" * 32, media, before, after, [
        {"from": before.isoformat(), "through": answered.isoformat()},
        {"from": ended.isoformat(), "through": after.isoformat()},
    ])
    gap = incident("b" * 32, signaling, before, after, [])
    checkpoint = work / "health-state" / "health-operations.json"
    owner = checkpoint.parent.stat()
    with checkpoint.open("x") as file:
        os.fchmod(file.fileno(), 0o600)
        os.fchown(file.fileno(), owner.st_uid, owner.st_gid)
        position = checked_at.isoformat()
        json.dump({
            "version": 1, "sequence": 2, "node": key["node"], "observed_at": position,
            "incidents": [matching, gap], "series": [
                {"unit": component, "from": before.isoformat(), "through": position, "unknown_ms": 100,
                 "last": {"unit": component, "observed_at": position, "process": "unknown", "functional": "unknown"}}
                for component in (signaling, media)
            ],
        }, file)
    subprocess.run(["systemctl", "start", unit], check=True, timeout=15)
    pid = int(subprocess.check_output(["systemctl", "show", "-p", "MainPID", "--value", unit], timeout=5))
    assert pid > 1 and Path(f"/proc/{pid}/ns/net").stat().st_ino == namespace

    for _ in range(60):
        status, result = read_api(path, operator, key)
        if status == 200 and result["status"] == "available":
            break
        time.sleep(.25)
    else:
        raise AssertionError((status, result))
    assert result["partial"] and len(result["matches"]) == 1, result
    assert result["matches"][0]["incident"]["id"] == matching["id"]
    assert result["matches"][0]["phases"] == ["setup", "media", "termination"]
    assert result["matches"][0]["component_basis"] == "node_media_window"
    assert result["matches"][0]["observed_points_us"] == [overview["answered_us"], overview["ended_us"]]
    (output / "call-incidents.json").write_text(json.dumps(result, indent=2) + "\n")

    def edit_permission(sql):
        subprocess.run(["/usr/lib/postgresql/17/bin/psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-c", sql], check=True, timeout=10)

    edit_permission("DELETE FROM luminor.role_permissions WHERE role_name='operator' AND permission='system:read'")
    try:
        assert read_api(path, operator, key)[0] == 403
        assert read_api("/api/v1/call-intelligence/calls/detail", operator, key)[0] == 200
    finally:
        edit_permission("INSERT INTO luminor.role_permissions VALUES ('operator','system:read')")


if __name__ == "__main__":
    main(*sys.argv[1:])
