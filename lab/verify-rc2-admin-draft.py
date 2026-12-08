"""Verify the RC.2 draft contract against isolated API, Agent and PostgreSQL."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys


request = runpy.run_path(str(Path(__file__).with_name("verify-alpha-draft-diagnostics.py")))["request"]
profile = json.loads(Path(sys.argv[1]).read_text())
login = request("POST", "auth/login", 200, {"username": "admin", "password": sys.stdin.readline().strip()})
token = login["access_token"]


def create(payload, status=201):
    return request("POST", "config/drafts", status, {"description": "RC.2 laboratory revision", "profile": payload}, token)


def fetch(revision):
    return request("GET", f"config/versions/{revision['id']}", 200, token=token)


legacy = create(profile)
before = fetch(legacy)
assert legacy["opensips_sha256"] == "6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870"
assert not before["opensips_config"].startswith("# luminor-requires: rc2-media-draft-v1")
assert "media_profiles" not in before["profile"]
profile["media_profiles"] = {
    "reference": {"caller": "rtp", "callee": "rtp", "transcoding_engine": "standard"},
    "optimized": {"caller": "rtp", "callee": "rtp", "transcoding_engine": "luminor_optimized"},
}
for route, name in zip(profile["routes"], profile["media_profiles"]):
    route["media_profile"] = name

rc2 = create(profile)
stored = fetch(rc2)
assert stored["profile"] == profile
artifact = stored["opensips_config"]
assert sha256(artifact.encode()).hexdigest() == rc2["opensips_sha256"]
assert artifact.startswith("# luminor-requires: rc2-media-draft-v1\n")
assert "43 == udp:127.0.0.1:22230" in artifact and "44 == udp:127.0.0.1:22231" in artifact
validation = request("POST", "config/validate", 200, {"revision_id": rc2["id"]}, token)
assert validation["result"] == "approved"
for number, engine in (("7000", "standard"), ("7001", "luminor_optimized")):
    decision = request("POST", "routing/simulate", 200, {
        "revision_id": rc2["id"], "inbound": "pbx", "number": number,
        "at": "2026-12-08T12:00:00Z", "call_id": f"rc2-{number}",
    }, token)["decision"]
    assert decision["profile_sha256"] == rc2["profile_sha256"]
    assert decision["artifact_sha256"] == rc2["opensips_sha256"]
    assert decision["requested_transcoding_engine"] == engine

v2_profile = deepcopy(profile)
del v2_profile["routes"]
v2_profile["trunks"][0]["caller_id"] = {"allowed": ["1133334444"]}
v2_profile["routing_v2"] = {"routes": [{
    "id": "optimized", "name": "RC.2 V2", "description": "",
    "enabled": True, "priority": 10, "period": {}, "direction": "outbound", "inbound": "pbx",
    "target": {"trunk": "operator_b"}, "media_profile": "optimized",
    "a": {"filter": {"source": "original", "kind": "prefix", "value": "11"},
          "manipulation": {"source": "original", "kind": "keep"}},
    "b": {"filter": {"source": "original", "kind": "length", "minimum": 4, "maximum": 4},
          "manipulation": {"source": "normalized", "kind": "keep"}},
}]}
v2 = create(v2_profile)
decision = request("POST", "routing/simulate-v2", 200, {
    "revision_id": v2["id"], "inbound": "pbx", "number_a": "1133334444", "number_b": "7001",
}, token)["decision"]
assert decision["profile_sha256"] == v2["profile_sha256"]
assert decision["artifact_sha256"] == v2["opensips_sha256"]
assert decision["requested_transcoding_engine"] == "luminor_optimized"
assert not decision["runtime_health_applied"]
preview = request("POST", "routing/simulate-headers", 200, {
    "revision_id": v2["id"], "inbound": "pbx",
    "message": ("INVITE sip:7001@192.168.56.20 SIP/2.0\r\nFrom: <sip:1133334444@192.168.56.10>;tag=t\r\n"
                "To: <sip:7001@192.168.56.20>\r\nCSeq: 1 INVITE\r\nContent-Length: 0\r\n\r\n"),
}, token)["decision"]
assert (preview["profile_sha256"], preview["artifact_sha256"]) == (v2["profile_sha256"], v2["opensips_sha256"])

for operation in ("publish", "rollback"):
    rejection = request("POST", f"config/{operation}", 409, {
        "revision_id": rc2["id"], "expected_active_deployment_id": 0, "restart_authorized": True,
    }, token)
    assert rejection["code"] == "rc2_media_draft"
assert request("GET", "config/deployments", 200, token=token) == {"active": None, "latest": None}

profile["media_profiles"]["optimized"]["transcoding_engine"] = "automatic"
create(profile, 422)
assert fetch(legacy) == before
assert fetch(rc2) == stored
request("POST", "config/validate", 200, {"revision_id": legacy["id"]}, token)
legacy_request = request("POST", "config/publish", 202, {
    "revision_id": legacy["id"], "expected_active_deployment_id": 0, "restart_authorized": True,
}, token)
assert legacy_request["revision_id"] == legacy["id"] and legacy_request["status"] == "pending"
print("PASS: draft, approval, both simulations, deployment refusals and historical bytes")
print(json.dumps({
    "legacy": {key: legacy[key] for key in ("profile_sha256", "opensips_sha256")},
    "rc2": {key: rc2[key] for key in ("profile_sha256", "opensips_sha256")},
}))
