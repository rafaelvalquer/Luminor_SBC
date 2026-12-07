"""Check the authenticated draft diagnostics against a new disposable database."""

from http.client import HTTPConnection
import json
from pathlib import Path
import sys


def request(method, path, expected, payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    connection = HTTPConnection("127.0.0.1", 8080, timeout=6)
    try:
        connection.request(method, f"/api/v1/{path}",
                           json.dumps(payload).encode() if payload is not None else None, headers)
        response = connection.getresponse()
        body = response.read()
        if response.status != expected:
            raise RuntimeError(f"{method} {path}: HTTP {response.status}, expected {expected}")
        return json.loads(body) if body else None
    finally:
        connection.close()


def check_v2_revision(profile, token):
    request("GET", "config/deployments", 401)
    assert request("GET", "config/deployments", 200, token=token) == {"active": None, "latest": None}
    profile.pop("routes")
    profile["trunks"][0]["caller_id"] = {"allowed": ["1133334444", "2133334444"]}
    profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
    profile["route_groups"] = {"primary": {
        "strategy": "priority", "currency": "BRL", "members": [
            {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 0},
            {"trunk": "operator_b", "priority": 2, "cost_micros_per_minute": 0},
        ],
        "failover": {"retries": 1, "responses": [503]},
    }}
    profile["routing_v2"] = {"routes": [{
        "id": "number-translation", "name": "A/B validation", "description": "",
        "enabled": True, "priority": 10, "period": {}, "direction": "outbound",
        "inbound": "pbx", "target": {"group": "primary"}, "media_profile": "plain",
        "a": {
            "filter": {"source": "original", "kind": "prefix", "value": "11"},
            "manipulation": {"source": "original", "kind": "replace_prefix", "prefix": "11", "value": "21"},
        },
        "b": {
            "filter": {"source": "original", "kind": "length", "minimum": 8, "maximum": 8},
            "manipulation": {"source": "original", "kind": "regex", "expression": "/^([0-9]{8})$/11$1/"},
        },
    }]}
    profile["header_rules"] = [{
        "name": "preview_reply", "priority": 10, "method": "INVITE", "inbound": "pbx", "prefix": "22",
        "operation": "add", "enabled": True, "direction": "inbound", "message": "response",
        "header": "X-Lab-Preview", "value": "applied",
    }]
    draft = request("POST", "config/drafts", 201, {"description": "Routing V2 acceptance", "profile": profile}, token)
    revision_id = draft["id"]
    request("POST", "config/publish", 400, {"revision_id": revision_id, "expected_active_deployment_id": None}, token)
    data = {"revision_id": revision_id, "inbound": "pbx", "number_a": "1133334444",
            "number_b": "22040303", "at": "2026-01-02T03:04:05Z"}
    response = request("POST", "routing/simulate-v2", 200, data, token)
    decision = response["decision"]
    assert response["revision_id"] == revision_id
    assert decision["profile_sha256"] == draft["profile_sha256"]
    assert decision["artifact_sha256"] == draft["opensips_sha256"]
    assert decision["selected"] == "number-translation"
    assert decision["runtime_admission_applied"] is False and decision["runtime_health_applied"] is False
    assert decision["a"] == {"original": "1133334444", "normalized": "1133334444", "egress": "2133334444"}
    assert decision["b"] == {"original": "22040303", "normalized": "22040303", "egress": "1122040303"}
    assert [(attempt["outbound"], attempt["uri"], attempt["from"]) for attempt in decision["attempts"]] == [
        ("operator_a", "sip:1122040303@192.168.56.30:5060", "<sip:2133334444@192.168.56.20>"),
        ("operator_b", "sip:1122040303@192.168.56.31:5060", "<sip:2133334444@192.168.56.20>"),
    ]
    preview_input = {
        "revision_id": revision_id, "inbound": "pbx", "number": "22040303",
        "message": ("SIP/2.0 486 Busy Here\r\nFrom: <sip:2133334444@192.168.56.20>;tag=p\r\n"
                    "To: <sip:1122040303@192.168.56.30>;tag=t\r\nCSeq: 1 INVITE\r\nContent-Length: 0\r\n\r\n"),
    }
    request("POST", "routing/simulate-headers", 422, preview_input, token)
    preview = request("POST", "routing/simulate-headers", 200, {
        **preview_input, "number_a": data["number_a"], "at": data["at"], "call_id": "preview@lab",
    }, token)["decision"]
    assert (preview["profile_sha256"], preview["artifact_sha256"]) == (draft["profile_sha256"], draft["opensips_sha256"])
    assert preview["added"][0]["after"] == ["applied"]
    rejected = request("POST", "routing/simulate-v2", 200, {**data, "number_a": "99999"}, token)["decision"]
    assert rejected["rejection"]["reason"] == "ingress_caller_id_not_allowed"
    assert rejected["rejection"]["code"] == 403 and not rejected["attempts"]
    profile["routing_v2"]["routes"][0]["a"]["manipulation"]["value"] = "31"
    other = request("POST", "config/drafts", 201, {"description": "Routing V2 denied egress", "profile": profile}, token)
    rejected = request("POST", "routing/simulate-v2", 200, {**data, "revision_id": other["id"]}, token)["decision"]
    assert rejected["rejection"]["reason"] == "egress_caller_id_not_allowed"
    assert rejected["rejection"]["code"] == 403 and not rejected["attempts"]
    print("PASS: persisted V2 revision, matching hashes, separate A/B, failover order and Caller ID rejection")

    profile["trunks"].append({"id": "operator-direct", "direction": "outbound", "address": "192.168.56.32", "port": 5060})
    profile["routing_v2"]["routes"][0]["target"] = {"trunk": "operator-direct"}
    profile["egress_number_policies"] = {"operator-direct": {
        "a": {"mode": "compose", "manipulation": {"kind": "replace_prefix", "prefix": "31", "value": "21"}},
        "b": {"mode": "replace", "manipulation": {"source": "original", "kind": "affix",
                                                "strip": 0, "prepend": "66", "append": ""}},
    }}
    direct = request("POST", "config/drafts", 201, {"description": "Routing V2 direct egress", "profile": profile}, token)
    result = request("POST", "routing/simulate-v2", 200, {**data, "revision_id": direct["id"]}, token)["decision"]
    attempt, = result["attempts"]
    assert (attempt["a"], attempt["b"], attempt["outbound"]) == ("2133334444", "6622040303", "operator-direct")
    assert (result["profile_sha256"], result["artifact_sha256"]) == (direct["profile_sha256"], direct["opensips_sha256"])
    profile["egress_number_policies"]["operator-direct"]["a"]["manipulation"]["source"] = "original"
    invalid = request("POST", "config/drafts", 422, {"description": "Invalid NAP policy", "profile": profile}, token)
    diagnostic, = invalid["diagnostics"]
    assert diagnostic["field"] == "egress_number_policies.operator-direct.a.manipulation"
    print("PASS: persisted direct NAP composition, replacement and structured diagnostics")

    route = profile["routing_v2"]["routes"][0]
    route["target"] = {"group": "primary"}
    route["a"]["manipulation"]["value"] = "21"
    profile["egress_number_policies"] = {
        "operator_a": {"b": {"mode": "replace", "manipulation": {
            "source": "original", "kind": "affix", "strip": 0, "prepend": "44", "append": "",
        }}},
        "operator_b": {"b": {"mode": "compose", "manipulation": {
            "kind": "affix", "strip": 20, "prepend": "", "append": "",
        }}},
    }
    grouped = request("POST", "config/drafts", 201, {"description": "Routing V2 group egress", "profile": profile}, token)
    result = request("POST", "routing/simulate-v2", 200, {**data, "revision_id": grouped["id"]}, token)["decision"]
    attempt, = result["attempts"]
    assert (attempt["outbound"], attempt["a"], attempt["b"]) == ("operator_a", "2133334444", "4422040303")
    assert (result["profile_sha256"], result["artifact_sha256"]) == (grouped["profile_sha256"], grouped["opensips_sha256"])
    blocked = result["blocked_attempt"]
    assert (blocked["attempt"], blocked["outbound"], blocked["outcome"]) == (2, "operator_b", "forward_previous_final")
    print("PASS: persisted group B policy and blocked-attempt outcome")

    route["failover"] = {"mode": "disabled"}
    route["a"]["manipulation"]["value"] = "31"
    policy = profile["egress_number_policies"]["operator_a"]
    policy["a"] = {"mode": "compose", "manipulation": {"kind": "replace_prefix", "prefix": "31", "value": "11"}}
    resulting_a = request("POST", "config/drafts", 201, {"description": "Routing V2 group Caller ID", "profile": profile}, token)
    result = request("POST", "routing/simulate-v2", 200, {**data, "revision_id": resulting_a["id"]}, token)["decision"]
    attempt, = result["attempts"]
    assert (attempt["outbound"], attempt["a"], result["failover"]["retries"]) == ("operator_a", "1133334444", 0)
    assert (result["profile_sha256"], result["artifact_sha256"]) == (resulting_a["profile_sha256"], resulting_a["opensips_sha256"])
    policy["a"]["manipulation"]["value"] = "51"
    denied = request("POST", "config/drafts", 201, {"description": "Routing V2 group Caller ID denied", "profile": profile}, token)
    rejected = request("POST", "routing/simulate-v2", 200, {**data, "revision_id": denied["id"]}, token)["decision"]
    assert rejected["rejection"]["reason"] == "egress_caller_id_not_allowed"
    assert rejected["rejection"]["code"] == 403 and not rejected["attempts"]
    print("PASS: persisted group A policy with retry disabled and final Caller ID denial")
    check_dynamic_group_media(profile, data, token)


def check_dynamic_group_media(profile, data, token):
    route = profile["routing_v2"]["routes"][0]
    route["a"]["manipulation"]["value"] = "21"
    base = profile["media_profiles"]["plain"]
    base["allowed_codecs"] = ["PCMA", "PCMU"]
    profile["media_profiles"]["pcma"] = {**base, "allowed_codecs": ["PCMA"]}
    group = profile["route_groups"]["primary"]
    group.pop("failover")
    group["strategy"] = "least_cost"
    first, second = group["members"]
    first["cost_micros_per_minute"] = 20
    second.update(cost_micros_per_minute=30, media_profile="pcma", tariffs=[{
        "prefix": "22", "cost_micros_per_minute": 10,
        "valid_from": "2026-01-01T00:00:00Z", "valid_until": "2026-02-01T00:00:00Z",
    }])
    profile["egress_number_policies"] = {"operator_b": {"b": {"mode": "replace", "manipulation": {
        "kind": "affix", "source": "normalized", "strip": 0, "prepend": "8", "append": "",
    }}}}
    description = "Routing V2 dynamic group media"
    saved = request("POST", "config/drafts", 201, {"description": description, "profile": profile}, token)
    revision_id = saved["id"]
    stored = request("GET", f"config/versions/{revision_id}", 200, token=token)
    assert stored["profile"]["route_groups"]["primary"]["members"][1]["media_profile"] == "pcma"
    for at, expected in (
        (data["at"], ("operator_b", "822040303", "pcma")),
        ("2026-02-01T00:00:00Z", ("operator_a", "1122040303", "plain")),
    ):
        result = request("POST", "routing/simulate-v2", 200, {**data, "revision_id": revision_id, "at": at}, token)
        decision = result["decision"]
        attempt, = decision["attempts"]
        assert result["revision_id"] == revision_id
        assert (attempt["outbound"], attempt["b"], decision["media_profile"]) == expected, decision
        assert (decision["profile_sha256"], decision["artifact_sha256"]) == (
            stored["profile_sha256"], stored["opensips_sha256"],
        )
    versions = request("GET", "config/versions", 200, token=token)
    profile["media_profiles"]["pcma"]["strict_rtp_payloads"] = True
    rejected = request("POST", "config/drafts", 422, {"description": description, "profile": profile}, token)
    diagnostic, = rejected["diagnostics"]
    assert diagnostic["field"] == "routing_v2.routes[0].media_profile"
    assert request("GET", "config/versions", 200, token=token) == versions
    assert request("GET", "config/deployments", 200, token=token) == {"active": None, "latest": None}
    print("PASS: persisted member media and number policy across tariff expiry, with hashes and structured rejection")


def main():
    profile = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    token = sys.stdin.readline().rstrip("\r\n")
    if not token:
        raise SystemExit("Provide the laboratory session token on stdin.")
    draft = {"description": "Regressão de diagnósticos de rascunhos", "profile": profile}
    request("POST", "config/drafts", 401, draft)
    result = request("POST", "config/drafts", 422, {**draft, "profile": {**profile, "routes": []}}, token)
    error, = result["diagnostics"]
    assert error["field"] == "routes" and error["code"] == "invalid_routes"
    result = request("POST", "config/drafts", 422, {**draft, "profile": {}}, token)
    assert result == {"error": "profile rejected by compiler"}
    assert request("GET", "config/versions", 200, token=token) == []
    revision = request("POST", "config/drafts", 201, draft, token)
    stored = request("GET", f"config/versions/{revision['id']}", 200, token=token)
    golden = "6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870"
    assert revision["opensips_sha256"] == stored["opensips_sha256"] == golden
    assert len(request("GET", "config/versions", 200, token=token)) == 1
    print("PASS: draft field diagnostic, legacy fallback, isolated persistence and historical artifact")
    if len(sys.argv) > 2 and sys.argv[2] == "2":
        check_v2_revision(profile, token)


if __name__ == "__main__":
    main()
