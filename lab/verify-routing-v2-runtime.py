#!/usr/bin/env python3
"""Compare compiled V2 routing and Digest with UDP SIP in a loopback-only namespace."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
from secrets import token_hex
from select import select
from shutil import copytree
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from opensips_statistics import sample_statistics
from rtpengine_ng import request
from sip_cancel import CALLER, SBC, answer, reply_fields, wire


ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engines" / "opensips"
PEERS = {"operator_a": ("192.168.56.30", 5060), "operator_b": ("192.168.56.31", 5060),
         "operator_c": ("192.168.56.32", 5060), "operator_d": ("192.168.56.33", 5060)}


def fixture(group_egress=False, *, dynamic_egress=False, static_cost_egress=False, probed_egress=False,
            group_caller=False, group_media=False, dynamic_group_media=False, retry_identity=False, retry_proxy=False):
    profile = json.loads((ENGINE / "templates" / "p1-trunks.example.json").read_text())
    profile.pop("routes")
    profile["trunks"][0].update(
        caller_id={"allowed": ["6000", "+551122040303"]},
        digest={"username": "pbx", "realm": "luminor-v2-lab", "secret_env": "LUMINOR_SIP_PBX_PASSWORD"},
    )
    for name in ("operator_c", "operator_d"):
        profile["trunks"].append(
            {"id": name, "direction": "outbound", "address": PEERS[name][0], "port": 5060})
    profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
    profile["ingress_number_normalization"] = {"pbx": {"remove_characters": "-.()"}}
    members = [{"trunk": name, "priority": index, "cost_micros_per_minute": 20 + index}
               for index, name in enumerate(("operator_a", "operator_b", "operator_c"))]
    profile["route_groups"] = {
        "retry": {"strategy": "priority", "currency": "BRL", "members": members,
                  "failover": {"retries": 2, "responses": [503]}},
        "balanced": {"strategy": "weighted", "currency": "BRL",
                     "members": [dict(member, weight=member["priority"] + 1) for member in members]},
        "dated": {"strategy": "least_cost", "currency": "BRL", "members": [
            members[0], dict(members[1], tariffs=[{"prefix": prefix, "cost_micros_per_minute": 10,
                                                  "valid_from": "2020-01-01T00:00:00Z",
                                                  "valid_until": "2037-01-01T00:00:00Z"} for prefix in ("88", "5511")]),
        ]},
    }

    def route(identifier, priority, prefix, target, *, caller="+551122040303", manipulation=None, period=None,
              enabled=True, disable_retry=False):
        return {
            "id": identifier, "name": identifier, "description": "", "enabled": enabled, "priority": priority,
            "period": period or {}, "direction": "outbound", "inbound": "pbx",
            "target": {"trunk": target} if isinstance(target, str) else target, "media_profile": "plain",
            "a": {"filter": {"source": "normalized", "kind": "exact", "value": "6000"},
                  "manipulation": {"source": "normalized", "kind": "replace", "value": caller}},
            "b": {"filter": {"source": "normalized", "kind": "prefix", "value": prefix},
                  "manipulation": manipulation or {"source": "normalized", "kind": "keep"}},
            **({"failover": {"mode": "disabled"}} if disable_retry else {}),
        }

    less_preferred_exact = route("exact", 30, "22040303", "operator_b")
    less_preferred_exact["b"]["filter"]["kind"] = "exact"
    rewrite_b = {"source": "normalized", "kind": "affix", "strip": 2, "prepend": "99", "append": ""}
    profile["routing_v2"] = {"routes": [
        route("fallback", 20, "22", "operator_b"),
        less_preferred_exact,
        route("disabled", 0, "2204", "operator_b", enabled=False),
        route("expired", 1, "220", "operator_b", period={"ends_at": "2025-01-01T00:00:00Z"}),
        route("preferred", 10, "2204", "operator_a",
              manipulation={"source": "normalized", "kind": "regex", "expression": r"/^([0-9]{8})$/11$1/"}),
        route("unauthorized", 1, "330", "operator_a", caller="7777"),
        route("invalid", 1, "440", "operator_a",
              manipulation={"source": "original", "kind": "keep"}),
        route("nap_direct", 10, "66", "operator_d", caller="7000",
              manipulation={"source": "original", "kind": "keep"}),
        route("nap_denied", 10, "67", "operator_d", caller="7999"),
        route("group_retry", 10, "77", {"group": "retry"}, manipulation=rewrite_b),
        route("group_lcr", 10, "88", {"group": "dated"}, manipulation=rewrite_b),
        route("group_lcr_e164", 10, "+55", {"group": "dated"}),
        route("group_weighted", 10, "99", {"group": "balanced"}),
    ]}
    profile["egress_number_policies"] = {"operator_d": {
        "a": {"mode": "compose", "manipulation": {"kind": "regex", "expression": "/^7([0-9]{3})$/6$1/"}},
        "b": {"mode": "replace", "manipulation": {"source": "normalized", "kind": "affix",
                                                "strip": 0, "prepend": "9", "append": ""}},
    }}
    if group_media or dynamic_group_media:
        profile["media_profiles"]["plain"]["allowed_codecs"] = ["PCMA", "PCMU"]
        profile["media_profiles"]["pcma"] = {**profile["media_profiles"]["plain"], "allowed_codecs": ["PCMA"]}
    if group_media:
        profile["route_groups"]["media"] = {
            "strategy": "priority", "currency": "BRL", "members": [
                dict(members[0], priority=1), dict(members[1], priority=0, media_profile="pcma"),
            ],
        }
        primary, restricted = profile["route_groups"]["media"]["members"]
        profile["route_groups"]["media_inherit"] = {
            **profile["route_groups"]["media"], "members": [primary, dict(restricted, enabled=False)],
        }
        profile["routing_v2"]["routes"] = [
            route("group_media", 10, "75", {"group": "media"}),
            route("group_media_inherit", 10, "76", {"group": "media_inherit"}),
        ]
    if dynamic_group_media:
        profile["media_profiles"]["pcmu"] = {**profile["media_profiles"]["plain"], "allowed_codecs": ["PCMU"]}
        groups = profile["route_groups"]
        weighted_a, weighted_b, _ = groups["balanced"]["members"]
        weighted_a["media_profile"] = "pcmu"
        weighted_b["media_profile"] = "pcma"
        tariffed_a, tariffed_b = groups["dated"]["members"]
        groups["dated"]["members"] = [
            dict(tariffed_a, media_profile="pcmu"),
            dict(tariffed_b, media_profile="pcma", tariffs=[dict(tariffed_b["tariffs"][0], prefix="880")]),
        ]
        groups["media_probed"] = {
            "strategy": "priority", "currency": "BRL", "availability": "probe", "members": [
                dict(members[0], media_profile="pcmu"), dict(members[2], media_profile="pcma"),
            ],
        }
        profile["trunk_probes"] = {"interval": 5, "trunks": list(PEERS)}
        profile["egress_number_policies"] = {"operator_b": {"b": {"mode": "replace", "manipulation": {
            "source": "normalized", "kind": "affix", "strip": 0, "prepend": "8", "append": "",
        }}}}
        profile["routing_v2"]["routes"] = [
            route("media_weighted", 10, "99", {"group": "balanced"}),
            route("media_tariffed", 10, "88", {"group": "dated"}, manipulation=rewrite_b),
            route("media_probed", 10, "76", {"group": "media_probed"}),
        ]
    if group_egress:
        profile["routing_v2"]["routes"] = [
            route("group_retry", 10, "77", {"group": "retry"}, manipulation=rewrite_b),
            route("group_invalid_primary", 10, "78", {"group": "retry"},
                  manipulation={"source": "original", "kind": "keep"}),
        ]
        profile["egress_number_policies"] = {
            "operator_a": {"b": {"mode": "compose", "manipulation": {
                "kind": "affix", "strip": 0, "prepend": "", "append": "1",
            }}},
            "operator_b": {"b": {"mode": "replace", "manipulation": {
                "source": "normalized", "kind": "affix", "strip": 4, "prepend": "8", "append": "",
            }}},
        }
    if static_cost_egress:
        group = profile["route_groups"]["retry"]
        group["strategy"] = "least_cost"
        group["members"][0].update(priority=0, cost_micros_per_minute=20)
        group["members"][1].update(priority=0, cost_micros_per_minute=20)
        group["members"].reverse()
    if dynamic_egress:
        primary = next(trunk for trunk in profile["trunks"] if trunk["id"] == "operator_a")
        profile["trunks"].append(dict(primary, id="operator_alias"))
        balanced = profile["route_groups"]["balanced"]
        profile["route_groups"]["balanced_alias"] = dict(balanced, members=[
            dict(member, trunk="operator_alias") if member["trunk"] == "operator_a" else member
            for member in balanced["members"]
        ])
        profile["routing_v2"]["routes"] = [
            route("group_weighted", 10, "99", {"group": "balanced"}),
            route("group_weighted_alias", 10, "98", {"group": "balanced_alias"}),
            route("group_lcr", 10, "88", {"group": "dated"}, manipulation=rewrite_b),
            route("group_lcr_e164", 10, "+55", {"group": "dated"}),
        ]
        profile["egress_number_policies"] = {
            "operator_a": {"b": {"mode": "compose", "manipulation": {
                "kind": "regex", "expression": "/^([0-9]+)$/1$1/",
            }}},
            "operator_alias": {"b": {"mode": "compose", "manipulation": {
                "kind": "regex", "expression": "/^([0-9]+)$/2$1/",
            }}},
            "operator_b": {"b": {"mode": "replace", "manipulation": {
                "source": "original", "kind": "affix", "strip": 4, "prepend": "8", "append": "",
            }}},
        }
    if probed_egress:
        del profile["ingress_number_normalization"]
        profile["trunk_probes"] = {"interval": 5, "trunks": list(PEERS)}
        retry = profile["route_groups"]["retry"]
        retry["members"].append({"trunk": "operator_d", "priority": 3, "cost_micros_per_minute": 23})
        retry["availability"] = "probe"
        profile["route_groups"]["fixed"] = {
            "strategy": "least_cost", "availability": "probe", "currency": "BRL", "members": retry["members"],
        }
        profile["route_groups"]["balanced"]["availability"] = "probe"
        dated = profile["route_groups"]["dated"]
        dated["availability"] = "probe"
        dated["members"] = [
            dict(members[0], cost_micros_per_minute=30, tariffs=[{
                "prefix": "88", "cost_micros_per_minute": 1,
                "valid_from": "2020-01-01T00:00:00Z", "valid_until": "2037-01-01T00:00:00Z",
            }]),
            members[1],
            members[2],
        ]
        profile["routing_v2"]["routes"] = [
            route("probed_priority", 10, "77", {"group": "retry"}),
            route("probed_fixed", 10, "76", {"group": "fixed"}),
            route("probed_weighted", 10, "99", {"group": "balanced"}),
            route("probed_tariff", 10, "88", {"group": "dated"}),
        ]
        profile["egress_number_policies"] = {
            "operator_a": {"b": {"mode": "replace", "manipulation": {
                "source": "normalized", "kind": "replace", "value": "1111",
            }}},
            "operator_b": {"b": {"mode": "compose", "manipulation": {
                "kind": "regex", "expression": "/^[0-9]{2}([0-9]{2})?$/$1/",
            }}},
            "operator_c": {"b": {"mode": "compose", "manipulation": {
                "kind": "affix", "strip": 4, "prepend": "6", "append": "",
            }}},
            "operator_d": {"b": {"mode": "replace", "manipulation": {
                "source": "original", "kind": "replace", "value": "4040",
            }}},
        }
    if group_caller:
        del profile["ingress_number_normalization"]
        profile["trunk_probes"] = {"interval": 5, "trunks": list(PEERS)}
        profile["trunks"][0]["caller_id"]["allowed"] = ["6000", "6100", "11", "6300"]
        groups = profile["route_groups"]
        groups["caller_probe"] = dict(groups["retry"], availability="probe")
        groups["caller_cost"] = {
            "strategy": "least_cost", "currency": "BRL",
            "members": [members[0], dict(members[1], cost_micros_per_minute=1), members[2]],
        }
        profile["routing_v2"]["routes"] = [
            route("caller_priority", 10, "77", {"group": "retry"}, caller="6211", disable_retry=True),
            route("caller_fixed", 10, "76", {"group": "caller_cost"}, caller="6211"),
            route("caller_weighted", 10, "99", {"group": "balanced"}, caller="6211"),
            route("caller_weighted_denied", 10, "9910", {"group": "balanced"}, caller="6299"),
            route("caller_weighted_empty", 10, "9920", {"group": "balanced"}, caller="62"),
            route("caller_tariff", 10, "88", {"group": "dated"}, caller="6211"),
            route("caller_tariff_denied", 10, "8810", {"group": "dated"}, caller="6299"),
            route("caller_probed", 10, "66", {"group": "caller_probe"}, caller="6211", disable_retry=True),
            route("caller_probed_denied", 10, "6610", {"group": "caller_probe"}, caller="6299",
                  disable_retry=True),
        ]
        profile["egress_number_policies"] = {
            "operator_a": {
                "a": {"mode": "replace", "manipulation": {"source": "normalized", "kind": "replace", "value": "6100"}},
                "b": {"mode": "replace", "manipulation": {"source": "normalized", "kind": "replace", "value": "1111"}},
            },
            "operator_b": {
                "a": {"mode": "compose", "manipulation": {"kind": "regex", "expression": "/^62([0-9]{2})?$/$1/"}},
            },
            "operator_c": {
                "a": {"mode": "replace", "manipulation": {"source": "normalized", "kind": "replace", "value": "6300"}},
            },
        }
    if retry_identity:
        del profile["ingress_number_normalization"]
        profile["trunks"][0]["caller_id"]["allowed"] = ["6000", "6100", "00", "42", "6300"]
        profile["trunk_probes"] = {"interval": 5, "trunks": list(PEERS)}
        profile["route_groups"]["retry_probed"] = dict(profile["route_groups"]["retry"], availability="probe")
        profile["route_groups"]["retry_probed"]["members"] = [
            *members, {"trunk": "operator_d", "priority": 3, "cost_micros_per_minute": 23},
        ]
        profile["routing_v2"]["routes"] = [
            route("retry_from", 10, "77", {"group": "retry"}, caller="6100", manipulation=rewrite_b),
            route("retry_from_denied", 10, "7710", {"group": "retry"}, caller="6199", manipulation=rewrite_b),
            route("retry_from_empty", 10, "7720", {"group": "retry"}, caller="61", manipulation=rewrite_b),
            route("retry_from_probed", 10, "76", {"group": "retry_probed"}, caller="6100", manipulation=rewrite_b),
            route("retry_from_probed_denied", 10, "7611", {"group": "retry_probed"}, caller="6142",
                  manipulation=rewrite_b),
        ]
        profile["egress_number_policies"] = {
            "operator_a": {
                "a": {"mode": "replace", "manipulation": {"source": "normalized", "kind": "replace", "value": "6100"}},
                "b": {"mode": "replace", "manipulation": {"source": "normalized", "kind": "replace", "value": "1111"}},
            },
            "operator_b": {
                "a": {"mode": "compose", "manipulation": {"kind": "regex", "expression": "/^61([0-9]{2})?$/$1/"}},
                "b": {"mode": "replace", "manipulation": {"source": "normalized", "kind": "affix", "strip": 4,
                                                           "prepend": "8", "append": ""}},
            },
            "operator_d": {
                "a": {"mode": "replace", "manipulation": {"source": "original", "kind": "replace", "value": "6300"}},
                "b": {"mode": "compose", "manipulation": {"kind": "affix", "strip": 0, "prepend": "", "append": "4"}},
            },
        }
        if retry_proxy:
            profile["trunks"].append({"id": "legacy", "direction": "inbound", "address": "192.168.56.40", "port": 5060})
            profile["routes"] = [{"inbound": "legacy", "outbound": "operator_a", "number": "7000",
                                  "request_domain": "legacy.invalid"}]
    tariff_header = {
        "name": "hmr_e164", "priority": 10, "method": "INVITE", "inbound": "pbx", "prefix": "5511",
        "operation": "add", "enabled": True, "direction": "outbound", "message": "request",
        "header": "X-Lab-Tariff", "value": "applied",
    }
    profile["header_rules"] = [
        tariff_header,
        dict(tariff_header, name="hmr_e164_reply", header="X-Lab-Tariff-Reply", message="response", direction="inbound"),
    ]
    return profile


def find_reply(caller, call_id, sequence):
    while True:
        packet = caller.recv(8192)
        fields = reply_fields(packet)
        if (fields.get("call-id") == f"Call-ID: {call_id}" and fields.get("cseq") == f"CSeq: {sequence} INVITE"
                and int(packet.split(b" ", 2)[1]) >= 200):
            return packet, fields


def receive_peer(peers, timeout, healthy):
    deadline = time.monotonic() + timeout
    by_socket = {endpoint: trunk for trunk, endpoint in peers.items()}
    while time.monotonic() < deadline:
        ready, _, _ = select(list(by_socket), [], [], max(0, deadline - time.monotonic()))
        if not ready:
            return None
        peer = ready[0]
        packet, sender = peer.recvfrom(8192)
        if healthy is None or not packet.startswith(b"OPTIONS "):
            return peer, packet, sender
        assert sender == SBC, sender
        status = "200 OK" if by_socket[peer] in healthy else "503 Service Unavailable"
        answer(peer, packet, sender, status, tag=True)
    return None


def wait_for_options(peers, healthy, log_path):
    expected = {f"Luminor trunk probe {trunk} {'up (200)' if trunk in healthy else 'down (503)'}" for trunk in peers}
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        assert receive_peer(peers, 0.1, healthy) is None, "unexpected SIP request during health setup"
        log = log_path.read_text()
        if all(line in log for line in expected):
            return
    raise RuntimeError("health did not converge from the loopback OPTIONS responses")


def probe(caller, peers, profile, evidence, original_a, original_b, route_id, code, digest, password, *,
          group_egress=False, expected_dynamic=None, identifier=None, healthy=None, expected_wire=None,
          expected_a="+551122040303", expected_rejection=None, expected_attempts=None, expected_blocked=None,
          offered_audio=(), expected_audio=None, expected_media=None):
    identifier = identifier or token_hex(12)
    call_id = f"{identifier}@{CALLER[0]}"
    uri = f"sip:{original_b}@{SBC[0]}:{SBC[1]};user=phone"
    origin = f"From: <sip:{original_a}@{CALLER[0]}>;tag={identifier}"
    headers = [origin, f"Call-ID: {call_id}", "Max-Forwards: 70"]
    contact = f"Contact: <sip:{original_a}@{CALLER[0]}:{CALLER[1]}>"
    target = f"To: <{uri}>"

    def via(sequence):
        return f"Via: SIP/2.0/UDP {CALLER[0]}:{CALLER[1]};branch=z9hG4bK{identifier}{sequence};rport"

    body = ""
    content_type = []
    if offered_audio:
        codec_names = {0: "PCMU", 8: "PCMA"}
        payloads = " ".join(map(str, offered_audio))
        body = "\r\n".join([
            "v=0", f"o=lab 1 1 IN IP4 {CALLER[0]}", "s=Group media", f"c=IN IP4 {CALLER[0]}",
            "t=0 0", f"m=audio 21000 RTP/AVP {payloads}",
            *(f"a=rtpmap:{pt} {codec_names[pt]}/8000" for pt in offered_audio), "",
        ])
        content_type = ["Content-Type: application/sdp"]
    caller.send(wire([f"INVITE {uri} SIP/2.0", via(1), *headers, target, contact,
                      "CSeq: 1 INVITE", *content_type], body))
    challenge, response = find_reply(caller, call_id, 1)
    assert challenge.startswith(b"SIP/2.0 407 "), challenge
    assert receive_peer(peers, 0.1, healthy) is None, "Digest challenge sent an egress INVITE"
    caller.send(wire([f"ACK {uri} SIP/2.0", via(1), *headers, response["to"], "CSeq: 1 ACK"]))
    authorization = digest(challenge.decode("ascii"), password, uri).strip()
    now = datetime.now(timezone.utc)
    authenticated = wire([f"INVITE {uri} SIP/2.0", via(2), *headers, target, contact,
                          "CSeq: 2 INVITE", authorization, *content_type], body)
    caller.send(authenticated)
    simulation = subprocess.check_output(
        [sys.executable, "-I", str(ENGINE / "compile-trunks.py"), str(profile),
         "--simulate-v2", "pbx", original_a, original_b, "--at", now.strftime("%Y-%m-%dT%H:%M:%SZ"),
         "--call-id=" + call_id], text=True, timeout=5,
    )
    decision = json.loads(simulation)
    assert decision["selected"] == route_id, decision
    if expected_rejection is not None:
        assert decision["rejection"]["reason"] == expected_rejection, decision
    if expected_attempts is not None:
        assert [(item["outbound"], item["a"], item["b"]) for item in decision["attempts"]] == expected_attempts, decision
    if expected_blocked is not None:
        blocked = decision["blocked_attempt"]
        assert (blocked["outbound"], blocked["reason"], blocked["outcome"]) == (
            *expected_blocked, "forward_previous_final"), decision
    if group_egress and route_id == "group_retry":
        a_and_b = [(item["outbound"], item["a"], item["b"]) for item in decision["attempts"]]
        expected = [("operator_a", "+551122040303", "99001"), ("operator_b", "+551122040303", "8"),
                    ("operator_c", "+551122040303", "9900")]
        if original_b == "77-0":
            expected = [("operator_a", "+551122040303", "9901")]
            blocked = decision["blocked_attempt"]
            assert (blocked["attempt"], blocked["outbound"], blocked["outcome"]) == (
                2, "operator_b", "forward_previous_final"), decision
        assert a_and_b == expected, decision
    if expected_dynamic is not None:
        trunk, number = expected_dynamic
        if number is None:
            assert decision["rejection"]["outbound"] == trunk and not decision["attempts"], decision
        else:
            attempt, = decision["attempts"]
            assert (attempt["outbound"], attempt["a"], attempt["b"]) == (trunk, expected_a, number), decision
    if route_id == "group_lcr_e164":
        assert decision["attempts"][0]["outbound"] == "operator_b", decision
        assert decision["b"]["egress"] == original_b
    if route_id == "nap_direct":
        attempt, = decision["attempts"]
        assert (attempt["outbound"], attempt["a"], attempt["b"]) == ("operator_d", "6000", "96600"), decision
        assert attempt["expressions"] == [
            {"side": "a", "stage": "egress", "expression": "/^7([0-9]{3})$/6$1/", "matched": True},
        ], decision
    if route_id == "preferred":
        evaluations = {item["route_id"]: item["reason"] for item in decision["evaluations"]}
        assert {route: evaluations[route] for route in ("disabled", "expired", "fallback", "exact")} == {
            "disabled": "disabled", "expired": "outside_period",
            "fallback": "lower_precedence", "exact": "lower_precedence",
        }, decision
        attempt, = decision["attempts"]
        assert (attempt["outbound"], attempt["a"], attempt["b"]) == (
            "operator_a", "+551122040303", "1122040303",
        ), decision
        assert attempt["expressions"] == [
            {"side": "b", "stage": "route", "expression": "/^([0-9]{8})$/11$1/", "matched": True},
        ], decision
    assert decision["profile_sha256"] == sha256(profile.read_bytes()).hexdigest()
    assert decision["artifact_sha256"] == sha256((evidence.parent / "config" / "opensips.cfg").read_bytes()).hexdigest()
    attempts = decision["attempts"]
    if expected_media is not None:
        assert decision["media_profile"] == expected_media, decision
    if expected_audio == ():
        # The simulator selects the same destination without inspecting SDP.
        attempts = []
    if expected_wire is not None:
        assert decision["runtime_health_applied"] is False and decision["group"]["availability"] == "probe", decision
        if expected_attempts is None:
            assert attempts[0]["outbound"] == "operator_a" and attempts[0]["b"] == "1111", decision
        attempts = [{"outbound": trunk, "uri": f"sip:{number}@{PEERS[trunk][0]}:{PEERS[trunk][1]}",
                     "from": f"<sip:{caller_id}@{SBC[0]}>"} for trunk, caller_id, number in expected_wire]
    observed = []
    for attempt in attempts:
        received = receive_peer(peers, 3, healthy)
        assert received is not None, attempt
        peer, outbound, sender = received
        # The alias has a different NAP ID but shares the first group's UDP endpoint.
        socket_trunk = "operator_a" if attempt["outbound"] == "operator_alias" else attempt["outbound"]
        assert peer is peers[socket_trunk]
        fields = reply_fields(outbound)
        invite = outbound.split(b"\r\n", 1)[0].decode("ascii")
        assert invite == f"INVITE {attempt['uri']} SIP/2.0", invite
        assert fields["from"].startswith(f"From: {attempt['from']};tag="), fields["from"]
        assert fields["call-id"] != f"Call-ID: {call_id}" and f"tag={identifier}" not in fields["from"]
        assert "proxy-authorization" not in fields
        if route_id == "group_lcr_e164":
            request_preview = preview_headers(profile, evidence, authenticated, "--simulate-headers", "pbx")
            assert request_preview["added"][0]["after"] == ["applied"], request_preview
            assert reply_fields(request_preview["result"].encode("ascii"))["x-lab-tariff"] == fields["x-lab-tariff"]
        observation = {"request": invite, "from": fields["from"], "call_id": fields["call-id"]}
        if expected_audio is not None:
            sdp = outbound.split(b"\r\n\r\n", 1)[1]
            audio, = [line.split() for line in sdp.splitlines() if line.startswith(b"m=audio ")]
            observation["audio_payloads"] = [int(payload) for payload in audio[3:]]
            assert observation["audio_payloads"] == list(expected_audio), audio
        observed.append(observation)
        reason = "486 Busy Here" if code == 486 else "503 Service Unavailable"
        answer(peer, outbound, sender, reason, tag=True)
        received = receive_peer({socket_trunk: peer}, 3, healthy)
        assert received is not None, attempt
        _, ack, _ = received
        assert ack.startswith(f"ACK {attempt['uri']} SIP/2.0\r\n".encode("ascii")), ack
        assert reply_fields(ack)["call-id"] == fields["call-id"]
    if not route_id:
        assert decision["rejection"]["code"] == code, decision
    response, fields = find_reply(caller, call_id, 2)
    assert response.startswith(f"SIP/2.0 {code} ".encode("ascii")), response
    if expected_audio == ():
        assert response.startswith(b"SIP/2.0 488 No Supported Audio Codec\r\n"), response
    assert fields["from"] == origin, fields["from"]
    if route_id == "group_lcr_e164":
        raw_reply = wire(["SIP/2.0 486 Busy Here", fields["from"], fields["to"], fields["cseq"]])
        response_preview = preview_headers(profile, evidence, raw_reply, "--simulate-response-headers", "pbx",
                                           original_b, caller_number=original_a, call_id=call_id)
        assert response_preview["added"][0]["after"] == ["applied"], response_preview
        assert reply_fields(response_preview["result"].encode("ascii"))["x-lab-tariff-reply"] == fields["x-lab-tariff-reply"]
    caller.send(wire([f"ACK {uri} SIP/2.0", via(2), *headers, fields["to"], "CSeq: 2 ACK"]))
    assert receive_peer(peers, 0.15, healthy) is None, "unexpected extra wire destination"
    assert request("list")["calls"] == [], "RTPengine retained media after final reply"
    evidence.write_text(json.dumps({"decision": decision, "observed": observed, "response": code}, indent=2))


def preview_headers(profile, evidence, message, *mode, caller_number=None, call_id=None):
    source = evidence.with_suffix(f".{mode[0].removeprefix('--')}.sip")
    source.write_bytes(message)
    args = [sys.executable, "-I", str(ENGINE / "compile-trunks.py"), str(profile), *mode, str(source)]
    if caller_number is not None:
        args.append("--caller-number=" + caller_number)
    if call_id is not None:
        args.append("--call-id=" + call_id)
    return json.loads(subprocess.check_output(args, text=True, timeout=5))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("modules", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--empty", action="store_true", help="verify a V2 revision after all routes are deleted")
    modes.add_argument("--group-egress", action="store_true", help="verify B policies in a static priority group")
    modes.add_argument("--static-cost-egress", action="store_true", help="verify B policies in a group with fixed costs")
    modes.add_argument("--dynamic-egress", action="store_true", help="verify B policies for the weighted or tariff winner")
    modes.add_argument("--probe-egress", action="store_true", help="verify B policies with SIP OPTIONS availability")
    modes.add_argument("--group-caller", action="store_true", help="verify A policies for group routes without retries")
    modes.add_argument("--retry-identity", action="store_true", help="verify the lab-only retry From ABI")
    modes.add_argument("--retry-identity-proxy", action="store_true", help="verify retry From coexisting with legacy proxy")
    modes.add_argument("--group-media", action="store_true", help="verify codecs restricted by the selected group member")
    modes.add_argument("--dynamic-group-media", action="store_true", help="verify media selected with weights, rates and probes")
    modes.add_argument("--sip-metrics", action="store_true", help="compare native TM counters with the routing regressions")
    args = parser.parse_args()
    if (Path("/proc/self/ns/net").stat().st_ino == Path("/proc/1/ns/net").stat().st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"]).splitlines()) != 1
            or subprocess.check_output(["ip", "route", "show", "default"])):
        parser.error("run with unshare --net in a loopback-only namespace")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for address, _ in (CALLER, SBC, *PEERS.values()):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    profile = out / "profile.json"
    retry_identity = args.retry_identity or args.retry_identity_proxy
    if retry_identity:
        os.environ["LUMINOR_LAB_RETRY_CALLER_ID"] = "1"
    settings = fixture(args.group_egress or args.static_cost_egress, dynamic_egress=args.dynamic_egress,
                       static_cost_egress=args.static_cost_egress, probed_egress=args.probe_egress,
                       group_caller=args.group_caller, group_media=args.group_media,
                       dynamic_group_media=args.dynamic_group_media, retry_identity=retry_identity,
                       retry_proxy=args.retry_identity_proxy)
    if args.empty:
        settings["routing_v2"]["routes"].clear()
        settings["ingress_number_normalization"]["pbx"]["e164"] = {"country": "BR"}
    profile.write_text(json.dumps(settings))
    config = out / "config"
    subprocess.run([sys.executable, str(ROOT / "lab" / "render-p0.py"), "--out", str(config),
                    "--uac", CALLER[0], "--sbc", SBC[0], "--uas", PEERS["operator_a"][0]], check=True)
    (config / "opensips.cfg").unlink()
    subprocess.run([sys.executable, "-I", str(ENGINE / "compile-trunks.py"), str(profile), "--out",
                    str(config / "opensips.cfg")], check=True)
    if args.probe_egress or args.group_caller or retry_identity:
        compiled = (config / "opensips.cfg").read_text()
        assert 'loadmodule "textops.so"' in compiled and 'subst_user(' in compiled and "{re.subst," not in compiled
        if args.group_caller:
            assert "b2b_bridge_retry" not in compiled
    password = token_hex(24)
    os.environ["LUMINOR_SIP_PBX_PASSWORD"] = password
    digest = runpy.run_path(str(ROOT / "lab" / "sipp" / "check-p1-digest.py"))["digest"]
    with ExitStack() as stack:
        mi = None
        runtime_config = config
        if args.sip_metrics:
            mi = Path(stack.enter_context(TemporaryDirectory(prefix="luminor-mi-", dir="/tmp")))
            runtime_config = copytree(config, out / "mi-config")
            path = runtime_config / "opensips.cfg"
            compiled = path.read_text()
            loader = 'loadmodule "tm.so"'
            assert compiled.count(loader) == 1
            path.write_text(compiled.replace(loader, loader + '\nloadmodule "mi_datagram.so"\n'
                            f'modparam("mi_datagram", "socket_name", "{mi}/server.sock")\n'
                            'modparam("mi_datagram", "unix_socket_mode", 0600)'))
        capture_log = stack.enter_context((out / "capture.log").open("w"))
        capture = subprocess.Popen(
            ["tcpdump", "--immediate-mode", "-ni", "lo", "-U", "-s0", "-w", str(out / "sip.pcap"), "udp port 5060"],
            stdout=capture_log, stderr=capture_log,
        )
        stack.callback(capture.wait, 5)
        stack.callback(capture.terminate)
        log = stack.enter_context((out / "launcher.log").open("w"))
        engine = subprocess.Popen(
            [sys.executable, str(ROOT / "lab" / "run-p0-sbc.py"), "--config-dir", str(runtime_config),
             "--module-dir", str(args.modules), "--logs", str(out / "engines")],
            stdout=log, stderr=log,
        )
        stack.callback(engine.wait, 10)
        stack.callback(engine.terminate)
        caller = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        caller.bind(CALLER)
        caller.connect(SBC)
        caller.settimeout(3)
        peers = {}
        for trunk, address in PEERS.items():
            peers[trunk] = peer = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            peer.bind(address)
            peer.settimeout(3)
        for _ in range(50):
            if ("Listeners available:" in (out / "launcher.log").read_text()
                    and "listening on lo" in (out / "capture.log").read_text()):
                break
            if engine.poll() is not None or capture.poll() is not None:
                raise RuntimeError("OpenSIPS or capture exited, inspect the logs")
            time.sleep(0.1)
        else:
            raise RuntimeError("OpenSIPS did not start")
        cases = [
            ("6000", "22(04)-03.03", "preferred", 486),
            ("6000", "2200-0303", "fallback", 486),
            ("6000", "3300", None, 403),
            ("6000", "44-00", None, 484),
            ("6000", "5500", None, 404),
            ("6000", "66(00)", "nap_direct", 486),
            ("6000", "6700", None, 403),
            ("9999", "2204-0303", None, 403),
            ("6000", "77-00", "group_retry", 503),
            ("6000", "88-00", "group_lcr", 486),
            ("6000", "+551122040303", "group_lcr_e164", 486),
            ("6000", "99-00", "group_weighted", 486),
        ]
        if args.empty:
            cases = [("6000", "22040303", None, 404), ("6000", "7654321", None, 404)]
        elif args.group_egress or args.static_cost_egress:
            cases = [("6000", "77-00", "group_retry", 503), ("6000", "77-0", "group_retry", 503),
                     ("6000", "78-00", None, 484)]
        if args.group_media:
            for number, selected, target, media, offered, expected, code in (
                ("7500", "group_media", "operator_b", "pcma", (8, 0), (8,), 486),
                ("7501", "group_media", "operator_b", "pcma", (0,), (), 488),
                ("7600", "group_media_inherit", "operator_a", "plain", (0,), (0,), 486),
            ):
                probe(caller, peers, profile, out / f"sip-{number}.json", "6000", number, selected, code,
                      digest, password, offered_audio=offered, expected_audio=expected, expected_media=media,
                      expected_attempts=[(target, "+551122040303", number)])
        elif args.dynamic_group_media:
            healthy = set(peers)
            engines_log = out / "engines" / "opensips.log"
            wait_for_options(peers, healthy, engines_log)
            for label, number, selected, trunk, egress_b, media, payload, identifier in (
                ("weighted-a", "9900", "media_weighted", "operator_a", "9900", "pcmu", 0, "dynamic-09"),
                ("weighted-b", "9900", "media_weighted", "operator_b", "89900", "pcma", 8, "dynamic-03"),
                ("tariff-match", "8800", "media_tariffed", "operator_b", "88800", "pcma", 8, None),
                ("tariff-miss", "8899", "media_tariffed", "operator_a", "9999", "pcmu", 0, None),
                ("probe-primary", "7600", "media_probed", "operator_a", "7600", "pcmu", 0, None),
            ):
                probe(caller, peers, profile, out / f"sip-{label}.json", "6000", number, selected, 486,
                      digest, password, healthy=healthy, identifier=identifier, offered_audio=(8, 0),
                      expected_audio=(payload,), expected_media=media,
                      expected_attempts=[(trunk, "+551122040303", egress_b)])
            healthy.remove("operator_a")
            wait_for_options(peers, healthy, engines_log)
            probe(caller, peers, profile, out / "sip-probe-alternate.json", "6000", "7600", "media_probed", 486,
                  digest, password, healthy=healthy, offered_audio=(8, 0), expected_audio=(8,),
                  expected_media="pcmu", expected_attempts=[("operator_a", "+551122040303", "7600")],
                  expected_wire=[("operator_c", "+551122040303", "7600")])
            transitions = [line for line in engines_log.read_text().splitlines() if "Luminor trunk probe" in line]
            (out / "probe-transitions.log").write_text("\n".join(transitions) + "\n")
        elif args.dynamic_egress:
            for b, route_id, code, trunk, expected_b, identifier in [
                ("99-00", "group_weighted", 486, "operator_a", "19900", "dynamic-09"),
                ("98-00", "group_weighted_alias", 486, "operator_alias", "29800", "dynamic-28"),
                ("9900", "group_weighted", 486, "operator_b", "8", "dynamic-03"),
                ("9902", "group_weighted", 486, "operator_c", "9902", "dynamic-01"),
                ("99", None, 484, "operator_b", None, "dynamic-02"),
                ("8800", "group_lcr", 486, "operator_b", "8", "tariff-active"),
                ("+551122040303", None, 484, "operator_b", None, "tariff-e164"),
            ]:
                probe(caller, peers, profile, out / f"sip-6000-{b}.json", "6000", b, route_id, code, digest, password,
                      expected_dynamic=(trunk, expected_b), identifier=identifier)
        elif retry_identity:
            engines_log = out / "engines" / "opensips.log"
            healthy = set(peers)
            wait_for_options(peers, healthy, engines_log)
            for b, selected, attempts, blocked in [
                ("7700", "retry_from", [("operator_a", "6100", "1111"), ("operator_b", "00", "8"),
                                        ("operator_c", "6100", "9900")], None),
                ("7710", "retry_from_denied", [("operator_a", "6100", "1111")],
                 ("operator_b", "egress_caller_id_not_allowed")),
                ("7720", "retry_from_empty", [("operator_a", "6100", "1111")], ("operator_b", "invalid_egress_number")),
            ]:
                probe(caller, peers, profile, out / f"sip-6000-{b}.json", "6000", b, selected, 503, digest, password,
                      expected_attempts=attempts, expected_blocked=blocked, healthy=healthy)
            healthy.remove("operator_a")
            wait_for_options(peers, healthy, engines_log)
            for b, selected, attempts in [
                ("7600", "retry_from_probed", [("operator_b", "00", "8"), ("operator_c", "6100", "9900"),
                                                ("operator_d", "6300", "99004")]),
                ("7611", "retry_from_probed_denied", [("operator_b", "42", "8")]),
            ]:
                probe(caller, peers, profile, out / f"sip-6000-{b}.json", "6000", b, selected, 503, digest, password,
                      expected_wire=attempts, healthy=healthy)
        elif args.group_caller:
            healthy = set(peers) - {"operator_a"}
            engines_log = out / "engines" / "opensips.log"
            wait_for_options(peers, healthy, engines_log)
            for b, route_id, code, trunk, egress_a, egress_b, identifier in [
                ("7700", "caller_priority", 503, "operator_a", "6100", "1111", None),
                ("7600", "caller_fixed", 486, "operator_b", "11", "7600", None),
                ("9900", "caller_weighted", 486, "operator_a", "6100", "1111", "dynamic-09"),
                ("9901", "caller_weighted", 486, "operator_b", "11", "9901", "dynamic-03"),
                ("9902", "caller_weighted", 486, "operator_c", "6300", "9902", "dynamic-01"),
                ("9910", None, 403, "operator_b", None, None, "dynamic-02"),
                ("9920", None, 484, "operator_b", None, None, "dynamic-08"),
                ("8800", "caller_tariff", 486, "operator_b", "11", "8800", None),
                ("8810", None, 403, "operator_b", None, None, None),
            ]:
                rejection = {403: "egress_caller_id_not_allowed", 484: "invalid_egress_number"}.get(code)
                probe(caller, peers, profile, out / f"sip-6000-{b}.json", "6000", b, route_id, code, digest, password,
                      expected_dynamic=(trunk, egress_b), identifier=identifier, healthy=healthy,
                      expected_a=egress_a, expected_rejection=rejection)
            probe(caller, peers, profile, out / "sip-7999-9900.json", "7999", "9900", None, 403, digest, password,
                  healthy=healthy, expected_rejection="ingress_caller_id_not_allowed")
            for b, route_id, code, expected in [
                ("6600", "caller_probed", 486, [("operator_b", "6600")]),
                ("6610", "caller_probed_denied", 403, []),
            ]:
                probe(caller, peers, profile, out / f"sip-6000-{b}.json", "6000", b, route_id, code, digest, password,
                      healthy=healthy, expected_wire=[(trunk, "11", number) for trunk, number in expected])
            transitions = [line for line in engines_log.read_text().splitlines() if "Luminor trunk probe" in line]
            (out / "probe-transitions.log").write_text("\n".join(transitions) + "\n")
        elif args.probe_egress:
            healthy = set(peers) - {"operator_a"}
            engines_log = out / "engines" / "opensips.log"
            wait_for_options(peers, healthy, engines_log)
            for b, route_id, code, expected, identifier in [
                ("7700", "probed_priority", 503, [("operator_b", "00"), ("operator_c", "6"), ("operator_d", "4040")], None),
                ("770", "probed_priority", 503, [("operator_b", "770")], None),
                ("77", "probed_priority", 484, [], None),
                ("7600", "probed_fixed", 486, [("operator_b", "00")], None),
                ("9900", "probed_weighted", 486, [("operator_b", "00")], "probe-weight-29"),
                ("99", "probed_weighted", 484, [], "probe-weight-36"),
                ("8800", "probed_tariff", 486, [("operator_b", "00")], None),
                ("88", "probed_tariff", 484, [], None),
            ]:
                probe(caller, peers, profile, out / f"sip-6000-{b}.json", "6000", b, route_id, code, digest, password,
                      identifier=identifier, healthy=healthy,
                      expected_wire=[(trunk, "+551122040303", number) for trunk, number in expected])
            healthy.clear()
            wait_for_options(peers, healthy, engines_log)
            probe(caller, peers, profile, out / "sip-6000-no-healthy.json", "6000", "7700", "probed_priority", 503,
                  digest, password, healthy=healthy, expected_wire=[])
            transitions = [line for line in engines_log.read_text().splitlines() if "Luminor trunk probe" in line]
            (out / "probe-transitions.log").write_text("\n".join(transitions) + "\n")
        else:
            samples = []
            if mi is not None:
                for _ in range(30):
                    try:
                        initial = sample_statistics(mi)
                        break
                    except (FileNotFoundError, ConnectionRefusedError, TimeoutError):
                        time.sleep(.1)
                else:
                    raise RuntimeError("OpenSIPS MI did not become available")
            for case in cases:
                probe(caller, peers, profile, out / f"sip-{case[0]}-{case[1]}.json", *case, digest, password,
                      group_egress=args.group_egress or args.static_cost_egress)
                if mi is not None:
                    samples.append({"b": case[1], "sip_status": case[3], "statistics": sample_statistics(mi)})
            if mi is not None:
                final = samples[-1]["statistics"]
                assert final["core:rcv_requests"] > initial["core:rcv_requests"], final
                for key in ("tm:UAS_transactions", "tm:UAC_transactions", "tm:4xx_transactions", "tm:5xx_transactions"):
                    assert final[key] > initial[key], (key, initial, final)
                (out / "sip-statistics.json").write_text(json.dumps({"before": initial, "cases": samples}, indent=2) + "\n")
                print("PASS: protected Unix MI reported real requests and TM transactions with 4xx and 5xx outcomes")
    (out / "SHA256SUMS").write_text(
        f'{sha256((out / "sip.pcap").read_bytes()).hexdigest()}  sip.pcap\n')
    print("PASS: Digest validated the original URI, V2 decisions matched direct and group SIP, NG cleanup verified")


if __name__ == "__main__":
    main()
