"""Read authenticated Call Intelligence data for the loopback-only browser fixture."""

import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from urllib.parse import urlencode


ROOT = Path("/run/luminor-timeline")
ROUTES = {
    source: f"/api/v1/call-intelligence/calls/{source}"
    for source in ("detail", "routing", "media")
}
ROUTES["search"] = "/api/v1/call-intelligence/calls"


def request(source, identity, token=None):
    connection = HTTPConnection("127.0.0.1", 8080, timeout=5)
    try:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        connection.request("GET", ROUTES[source] + "?" + urlencode(identity), headers=headers)
        response = connection.getresponse()
        return {"status": response.status, "body": json.load(response)}
    finally:
        connection.close()


def initialize(identity):
    tokens = {role: secrets.token_urlsafe(32) for role in ("operator", "viewer")}
    for role, token in tokens.items():
        (ROOT / f"{role}.token").write_text(token, encoding="ascii")
        digest = hashlib.sha256(token.encode()).hexdigest()
        sql = f"""
        INSERT INTO luminor.users(username,password_hash,role_name)
        VALUES ('fixture-timeline-{role}','$argon2id$fixture','{role}')
        ON CONFLICT (username) DO NOTHING;
        INSERT INTO luminor.sessions(token_hash,user_id,expires_at)
        SELECT decode('{digest}','hex'),id,now()+interval '20 minutes'
        FROM luminor.users WHERE username='fixture-timeline-{role}';
        """
        subprocess.run(
            ["runuser", "-u", "postgres", "--", "psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-d", "timeline"],
            input=sql, text=True, check=True, timeout=10,
        )
    for source in ("detail", "routing"):
        assert request(source, identity)["status"] == 401
        assert request(source, identity, tokens["viewer"])["status"] == 403
        assert request(source, {**identity, "node": "unknown-node"}, tokens["operator"])["status"] == 404
        result = request(source, identity, tokens["operator"])
        assert result["status"] == 200, source
        body = result["body"]
        if source == "detail":
            assert body["identity"] == identity
        else:
            first, second = body["attempts"]
            assert (first["attempt"], second["attempt"]) == (1, 2)
            assert [first["next_hop_host"], second["next_hop_host"]] == ["192.168.56.30", "192.168.56.31"]
            assert second["retry_sip_code"] == 503 and not body["truncated"]
        Path(f"/proof/api-{source}.json").write_text(json.dumps(result["body"], indent=2) + "\n")
    print("PASS: detail and routing returned 401, 403, 404 and 200 for the expected controls")


def search_scope(identity, operator):
    detail = request("detail", identity, operator)
    assert detail["status"] == 200 and detail["body"]["identity"] == identity
    started_us = detail["body"]["overview"]["started_us"]
    assert isinstance(started_us, int)
    start = datetime.fromtimestamp(started_us // 60_000_000 * 60, timezone.utc)
    end = start + timedelta(minutes=1)
    return {"from": start.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "to": end.isoformat(timespec="milliseconds").replace("+00:00", "Z"), "node": identity["node"]}


def search(identity, operator):
    scope = search_scope(identity, operator)
    viewer = (ROOT / "viewer.token").read_text(encoding="ascii")
    controls = {"anonymous": request("search", scope)["status"],
                "viewer": request("search", scope, viewer)["status"]}
    assert controls == {"anonymous": 401, "viewer": 403}
    result = request("search", scope, operator)
    assert result["status"] == 200
    result.update(scope=scope, controls=controls)
    Path("/proof/api-search.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def request_commercial_export(scope, token=None):
    connection = HTTPConnection("127.0.0.1", 8080, timeout=5)
    try:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        connection.request("GET", "/api/v1/call-intelligence/calls/export?" + urlencode(scope), headers=headers)
        response = connection.getresponse()
        return (response.status, response.getheader("Content-Type"), response.getheader("Content-Disposition"), response.read())
    finally:
        connection.close()


def commercial_export(identity, operator):
    scope = search_scope(identity, operator)
    viewer = (ROOT / "viewer.token").read_text(encoding="ascii")
    controls = {"anonymous": request_commercial_export(scope)[0], "viewer": request_commercial_export(scope, viewer)[0]}
    assert controls == {"anonymous": 401, "viewer": 403}
    status, content_type, disposition, body = request_commercial_export(scope, operator)
    assert status == 200 and content_type == "text/csv; charset=utf-8"
    assert disposition == 'attachment; filename="luminor-cdr-periodo.csv"'
    search_result = request("search", scope, operator)
    assert search_result["status"] == 200 and search_result["body"]["next"] == ""
    observations = []
    for call in search_result["body"]["calls"]:
        key = call["identity"]
        evidence = {source: request(source, key, operator) for source in ("detail", "routing", "media")}
        assert all(reply["status"] == 200 for reply in evidence.values())
        observations.append({"search": call, **{source: reply["body"] for source, reply in evidence.items()}})
    Path("/proof/api-commercial-cdr.csv").write_bytes(body)
    result = {"status": status, "content_type": content_type, "disposition": disposition, "scope": scope,
              "controls": controls, "observations": observations, "csv_base64": base64.b64encode(body).decode("ascii")}
    Path("/proof/api-commercial-cdr.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", choices=["init", *ROUTES, "commercial"])
    args = parser.parse_args()
    # Only this disposable, unnetworked fixture may mint test sessions.
    interfaces = {entry.name for entry in Path("/sys/class/net").iterdir()}
    assert Path("/.dockerenv").exists() and interfaces == {"lo"}
    identity = json.loads((ROOT / "identity.json").read_text())
    assert identity["node"] == "fixture-node"
    assert re.fullmatch("[0-9a-f]{32}", identity["boot"])
    assert re.fullmatch("[0-9a-f]{64}", identity["logical_call"])
    if args.source == "init":
        initialize(identity)
    else:
        token = (ROOT / "operator.token").read_text(encoding="ascii")
        if args.source == "commercial":
            result = commercial_export(identity, token)
        else:
            result = search(identity, token) if args.source == "search" else request(args.source, identity, token)
        print(json.dumps(result))


if __name__ == "__main__":
    os.umask(0o077)
    main()
