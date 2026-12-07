#!/usr/bin/env python3
"""Publish two persisted revisions through systemd and verify SIP/RTP before and after rollback."""
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys


def call(method, path, expected, payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    connection = HTTPConnection("127.0.0.1", 8080, timeout=8)
    try:
        connection.request(method, "/api/v1/" + path, json.dumps(payload) if payload is not None else None, headers)
        response = connection.getresponse()
        body = response.read()
        if response.status != expected:
            raise RuntimeError(f"{method} {path}: HTTP {response.status}, expected {expected}")
        return json.loads(body) if body else None
    finally:
        connection.close()


def draft(profile, description, token):
    revision = call("POST", "config/drafts", 201, {"profile": profile, "description": description}, token)
    verdict = call("POST", "config/validate", 200, {"revision_id": revision["id"]}, token)
    assert verdict["result"] == "approved", verdict
    return revision


def publish(operation, revision, active, executor, configuration, token):
    expected = active["id"] if active else 0
    requested = call("POST", "config/" + operation, 202, {
        "revision_id": revision["id"], "restart_authorized": True, "expected_active_deployment_id": expected,
    }, token)
    assert requested["status"] == "pending", requested
    queued = call("GET", "config/deployments", 200, token=token)
    assert queued["latest"]["id"] == requested["id"] and queued["latest"]["status"] == "pending", queued
    assert queued["active"] == active, queued
    subprocess.run(["systemctl", "start", executor], check=True, timeout=180)
    state = call("GET", "config/deployments", 200, token=token)
    applied = call("GET", f"config/deployments/{requested['id']}", 200, token=token)
    assert state == {"active": applied, "latest": applied}, state
    assert applied["status"] == "applied" and applied["revision_id"] == revision["id"], applied
    assert applied.get("previous_revision_id") == (active["revision_id"] if active else None), applied
    assert hashlib.sha256(configuration.read_bytes()).hexdigest() == revision["opensips_sha256"], applied
    print(f"PASS {operation}: deployment {applied['id']}, revision {revision['id']}, {revision['opensips_sha256']}", flush=True)
    return applied


def wire_call(directory, address, uri, from_user):
    lab = Path(__file__).resolve().parent
    env = {key: value for key, value in os.environ.items() if not key.startswith("LUMINOR_LAB_")}
    with directory.with_suffix(".log").open("w") as log:
        subprocess.run(["bash", str(lab / "sipp" / "verify-published-call.sh"), str(directory),
                        "192.168.56.20", "7000", address], stdout=log, stderr=subprocess.STDOUT,
                       check=True, env=env, timeout=80)
    pcap = directory / "call.pcap"
    rows = subprocess.check_output([
        "tshark", "-r", str(pcap), "-Y", 'ip.src == 192.168.56.20 && sip.Method == "INVITE"',
        "-T", "fields", "-e", "ip.dst", "-e", "sip.r-uri", "-e", "sip.from.user",
    ], text=True, timeout=15).splitlines()
    assert set(rows) == {f"{address}\t{uri}\t{from_user}"}, rows
    counts = directory.with_suffix(".log").read_text()
    for direction in ("uac", "uas"):
        assert f"received-{direction}.wav: 200 packets, 0 duplicates, 0 missing samples" in counts, direction
    sessions = subprocess.check_output([sys.executable, str(lab / "rtpengine_ng.py"), "list"],
                                       text=True, timeout=10)
    assert json.loads(sessions)["calls"] == [], sessions
    (directory / "sessions-after.json").write_text(sessions)
    (directory / "sip-numbers.tsv").write_text("\n".join(rows) + "\n")
    print(f"PASS SIP {directory.name}: {uri} / A={from_user} / 200 PCMA por ponta / zero sessões", flush=True)


def v2_profile(legacy):
    return {
        **{key: value for key, value in legacy.items() if key not in {"routes", "trunks"}},
        "trunks": [
            {**trunk, "caller_id": {"allowed": ["6000", "6100"]}} if trunk["id"] == "pbx" else trunk
            for trunk in legacy["trunks"]
        ],
        "media_profiles": {"plain": {"caller": "rtp", "callee": "rtp"}},
        "egress_number_policies": {"operator_b": {
            "a": {"mode": "compose", "manipulation": {"kind": "replace_prefix", "prefix": "62", "value": "61"}},
            "b": {"mode": "replace", "manipulation": {"source": "original", "kind": "affix",
                                                    "strip": 0, "prepend": "9", "append": ""}},
        }},
        "routing_v2": {"routes": [{
            "id": "publish-ab", "name": "SIP systemd validation", "description": "", "enabled": True,
            "priority": 10, "period": {}, "direction": "outbound", "inbound": "pbx",
            "target": {"trunk": "operator_b"}, "media_profile": "plain",
            "a": {"filter": {"source": "original", "kind": "exact", "value": "6000"},
                  "manipulation": {"source": "original", "kind": "replace", "value": "6200"}},
            "b": {"filter": {"source": "original", "kind": "exact", "value": "7000"},
                  "manipulation": {"source": "original", "kind": "affix", "strip": 0, "prepend": "8", "append": ""}},
        }]},
    }


def main():
    fixture, configuration, executor, out = sys.argv[1:]
    out = Path(out)
    configuration = Path(configuration)
    legacy = json.loads(Path(fixture).read_text(encoding="utf-8"))
    assert legacy["listener"] == "192.168.56.20"
    password = sys.stdin.readline().rstrip("\r\n")
    if not password:
        raise SystemExit("Provide the disposable administrator password on stdin.")
    token = call("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    try:
        baseline = draft(legacy, "Routing V2 systemd baseline", token)
        baseline_decision = call("POST", "routing/simulate", 200, {
            "revision_id": baseline["id"], "inbound": "pbx", "number": "7000",
        }, token)["decision"]
        assert baseline_decision["artifact_sha256"] == baseline["opensips_sha256"]
        assert baseline_decision["selected"]["uri"] == "sip:7000@192.168.56.30:5060"
        applied_base = publish("publish", baseline, None, executor, configuration, token)
        wire_call(out / "baseline", "192.168.56.30", baseline_decision["selected"]["uri"], "6000")

        candidate = draft(v2_profile(legacy), "Routing V2 systemd candidate", token)
        compare = call("GET", f"config/versions/{candidate['id']}/compare?base={baseline['id']}", 200, token=token)
        assert compare["restart_required"], compare
        decision = call("POST", "routing/simulate-v2", 200, {
            "revision_id": candidate["id"], "inbound": "pbx", "number_a": "6000", "number_b": "7000",
        }, token)["decision"]
        assert decision["selected"] == "publish-ab", decision
        assert decision["a"]["egress"] == "6100" and decision["b"]["egress"] == "97000", decision
        assert decision["artifact_sha256"] == candidate["opensips_sha256"], decision
        assert decision["profile_sha256"] == candidate["profile_sha256"], decision
        attempt, = decision["attempts"]
        assert attempt["uri"] == "sip:97000@192.168.56.31:5060" and attempt["outbound"] == "operator_b", attempt
        assert attempt["from"] == "<sip:6100@192.168.56.20>", attempt
        (out / "routing-v2-decision.json").write_text(json.dumps(decision, indent=2) + "\n")
        applied_v2 = publish("publish", candidate, applied_base, executor, configuration, token)
        wire_call(out / "candidate", "192.168.56.31", attempt["uri"], attempt["a"])

        stale = call("POST", "config/rollback", 409, {
            "revision_id": baseline["id"], "restart_authorized": True,
            "expected_active_deployment_id": applied_base["id"],
        }, token)
        assert stale["code"] == "active_deployment_changed", stale
        restored = publish("rollback", baseline, applied_v2, executor, configuration, token)
        wire_call(out / "rollback", "192.168.56.30", baseline_decision["selected"]["uri"], "6000")
        (out / "deployment-state.json").write_text(
            json.dumps({"baseline": applied_base, "candidate": applied_v2, "rollback": restored}, indent=2) + "\n")
    finally:
        call("POST", "auth/logout", 204, token=token)
    print("PASS: Draft, Validate, Compare, Publish, Verify and Rollback via real systemd", flush=True)


if __name__ == "__main__":
    main()
