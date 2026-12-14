"""Query Call Intelligence for the failover dialog verified in the CDR suite."""

import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import secrets
import subprocess
import sys
from urllib.parse import urlencode


def main(output):
    output = Path(output)
    if Path("/proc/self/ns/net").stat().st_ino == Path("/proc/1/ns/net").stat().st_ino:
        raise RuntimeError("Call Intelligence verifier requires the private suite namespace")
    cdr = json.loads((output / "cdr.json").read_text())
    first = cdr["milestones"][0]
    key = dict(node=first["node"], boot=first["boot"], logical_call=first["logical_call"])
    operator, viewer = secrets.token_urlsafe(32), secrets.token_urlsafe(32)

    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    subprocess.run(["/usr/lib/postgresql/17/bin/psql", "-Xq", "-v", "ON_ERROR_STOP=1"], input=f"""
INSERT INTO luminor.users (username,password_hash,role_name) VALUES
    ('call-lab-operator','$argon2id$fixture','operator'), ('call-lab-viewer','$argon2id$fixture','viewer');
INSERT INTO luminor.sessions (token_hash,user_id,expires_at)
SELECT decode('{digest(operator)}','hex'),id,now()+interval '5 minutes'
FROM luminor.users WHERE username='call-lab-operator';
INSERT INTO luminor.sessions (token_hash,user_id,expires_at)
SELECT decode('{digest(viewer)}','hex'),id,now()+interval '5 minutes'
FROM luminor.users WHERE username='call-lab-viewer';
    """, text=True, check=True, timeout=10)

    def fetch(identity, token=""):
        url = "/api/v1/call-intelligence/calls/detail?" + urlencode(identity)
        connection = HTTPConnection("127.0.0.1", 8080, timeout=5)
        try:
            headers = {"Authorization": "Bearer " + token} if token else {}
            connection.request("GET", url, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read(65536))
        finally:
            connection.close()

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
    print("PASS: Call Intelligence verified native failover, authentic RBAC and unavailable SIP capture")


if __name__ == "__main__":
    main(sys.argv[1])
