"""Verify eligible SIP next hops and numbered V2 retries in an isolated network namespace."""

import argparse
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
from runpy import run_path
import select
import subprocess
import time

from test_routing_plan_v2 import COMPILER, EXAMPLE, route
from test_sip_trunks import compile_profile

LAB = Path(__file__).resolve().parent
ROUTE = run_path(str(LAB / "verify-trunk-proxy-route.py"))
SIP, SUPPORT = ROUTE["SIP"], ROUTE["SUPPORT"]
SBC = SIP["SBC"][0]
CALLER = SIP["ENDPOINTS"][0]
PEERS = {"operator_a": "192.168.56.30", "operator_b": "192.168.56.31"}
PROXY, OFFLINE = "192.168.56.40", "192.168.56.41"
EGRESS_PORT = {"operator_a": 5060, "operator_b": 5062}


def make_profile(pooled):
    profile = deepcopy(EXAMPLE)
    del profile["routes"]
    inbound = profile["trunks"][0]
    inbound.update(caller_id={"allowed": ["6000", "6001"]}, called_number_source="to", listener="access")
    profile["trunks"] = [inbound, *(
        {"id": name, "direction": "outbound", "address": ip, "port": 5060,
         "include_proxy_route": name == pooled, "listener": "access" if name == "operator_a" else "alternate"}
        for name, ip in PEERS.items()
    )]
    profile["sip_listeners"] = {
        "access": {"bind": SBC, "port": 5060, "transport": "udp"},
        "alternate": {"bind": SBC, "port": 5062, "transport": "udp"},
    }
    profile["egress_proxy_pools"] = {pooled: {
        "interval": 1, "endpoints": [{"address": ip, "port": 5060} for ip in (PROXY, OFFLINE)],
    }}
    profile["trunk_probes"] = {"interval": 5, "trunks": list(PEERS), "report_state": True}
    profile["route_groups"] = {"priority": {
        "strategy": "priority", "availability": "probe", "currency": "BRL",
        "members": [{"trunk": name, "priority": priority, "cost_micros_per_minute": priority}
                    for priority, name in enumerate(PEERS, 1)],
    }}
    entry = route("lab", inbound=inbound["id"], target={"group": "priority"},
                  failover={"mode": "override", "retries": 1, "responses": [503]})
    entry["a"]["manipulation"] = {"source": "original", "kind": "replace", "value": "6001"}
    profile["egress_number_policies"] = {"operator_b": {"b": {
        "mode": "compose", "manipulation": {"kind": "replace", "value": "87100"},
    }}}
    profile["routing_v2"] = {"routes": [entry]}
    profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
    return profile


def receive(peers, method, timeout=7):
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        readable, _, _ = select.select([peer.sip for peer in peers], [], [], remaining)
        for sock in readable:
            message = ROUTE["FROM"]["RawMessage"].receive(sock, max(0, deadline - time.monotonic()))
            peer = next(peer for peer in peers if peer.sip is sock)
            if message.method == "OPTIONS":
                peer.send_reply(message, "200 OK")
                if method == "OPTIONS":
                    return peer, message
                continue
            assert message.method == method, message.start
            return peer, message
    raise AssertionError(f"timed out waiting for {method}")


def check_attempt(peers, target, decision):
    peer, invite = receive(peers, "INVITE")
    assert peer.address == target, (peer.address, target, invite.start)
    assert invite.start == f"INVITE {decision['uri']} SIP/2.0", invite.start
    assert f"<sip:{decision['a']}@" in invite.fields["from"], invite.fields["from"]
    routes = [f"<sip:{target}:5060;lr>"] if target == PROXY else []
    ROUTE["assert_route"](invite, routes)
    return peer, invite, routes


def finish_successful_call(call, invite, cseq, peers):
    caller, callee = call.legs
    mux = ROUTE["MUX"]
    mux["set_callee_dialog"](callee, invite)
    callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"))
    answer = SIP["expect"](caller.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=200)
    caller.destination = answer.fields["to"]
    caller.uri = SIP["contact"](answer.fields)
    caller.send_request("ACK", cseq=cseq)
    peer, ack = receive(peers, "ACK")
    assert peer is callee and ack.fields["call-id"] == callee.call_id, ack.start
    mux["exchange_media"](call, invite, answer, offer_mux=False, negotiated_mux=False, sequence=1)
    bye_cseq, _ = caller.send_request("BYE")
    peer, bye = receive(peers, "BYE")
    assert peer is callee and bye.fields["call-id"] == callee.call_id, bye.start
    callee.send_reply(bye, "200 OK")
    SIP["expect"](caller.sip, "SIP/2.0", cseq=f"{bye_cseq} BYE", status=200)
    print(json.dumps({"rtp": "bilateral", "rtcp": "bilateral"}), flush=True)


def run(args, pooled, *, proxy_up=True):
    out = args.out / (pooled if proxy_up else f"{pooled}-down")
    out.mkdir()
    profile = make_profile(pooled)
    decision = COMPILER["simulate_v2"](profile, profile["trunks"][0]["id"], "6000", "7100", 1_700_000_000)
    assert [attempt["b"] for attempt in decision["attempts"]] == ["7100", "87100"], decision
    (out / "profile.json").write_text(json.dumps(profile), encoding="utf-8")
    (out / "simulation.json").write_text(json.dumps(decision), encoding="utf-8")
    config = out / "opensips.cfg"
    config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + compile_profile(profile),
                      encoding="utf-8")
    subprocess.run([args.opensips, "-C", "-f", config], check=True)
    with ExitStack() as stack:
        accepted = pooled == "operator_b" and proxy_up
        call = SIP["Call"](stack, endpoints=(CALLER, PROXY),
                           callee_signaling=(SBC, EGRESS_PORT[pooled])) if accepted else None
        caller = call.legs[0] if call else SIP["Leg"](stack, 0)
        caller.origin = f"<sip:6000@{CALLER}>;tag={caller.local_tag}"
        caller.destination = f"<sip:7100@{SBC}>"
        addresses = (*PEERS.values(), PROXY) if proxy_up else tuple(PEERS.values())
        local_ports = {ip: EGRESS_PORT[name] for name, ip in PEERS.items()}
        local_ports[PROXY] = EGRESS_PORT[pooled]
        peers = [call.legs[1] if call and address == PROXY else
                 SIP["Leg"](stack, 1, (CALLER, address), signaling=(SBC, local_ports[address]))
                 for address in addresses]
        SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], out / "opensips.log")
        pending = list(peers)
        deadline = time.monotonic() + 10
        while pending:
            peer, _ = receive(pending, "OPTIONS", max(0, deadline - time.monotonic()))
            pending.remove(peer)
        time.sleep(0.15)
        if proxy_up:
            attempts = decision["attempts"]
            responses = ("503 Service Unavailable", "200 OK" if accepted else "486 Busy Here")
        else:
            # The simulator describes the candidate list without live health.
            attempts = [attempt for attempt in decision["attempts"] if attempt["outbound"] != pooled]
            responses = ("486 Busy Here",)
        cseq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
        for attempt, status in zip(attempts, responses, strict=True):
            name = attempt["outbound"]
            target = PROXY if name == pooled else PEERS[name]
            peer, invite, routes = check_attempt(peers, target, attempt)
            if status == "200 OK":
                assert peer is call.legs[1]
                finish_successful_call(call, invite, cseq, peers)
            else:
                peer.send_reply(invite, status)
                ack_peer, ack = receive(peers, "ACK")
                assert ack_peer is peer and ack.fields["call-id"] == invite.fields["call-id"], ack.start
                ROUTE["assert_route"](ack, routes)
            print(json.dumps({"next_hop": target, "trunk": name, "a": attempt["a"],
                              "b": attempt["b"], "response": status, "route": routes,
                              "sbc_socket_port": local_ports[target]}), flush=True)
        if not accepted:
            final = SIP["expect"](caller.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=486)
            caller.destination = final.fields["to"]
            caller.send_request("ACK", cseq=cseq, branch=branch)
        SIP["wait_empty_media"]()
        if not proxy_up:
            print(json.dumps({"skipped_pool": pooled, "final_response": 486}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    for name in ("opensips", "modules", "rtpengine"):
        parser.add_argument(f"--{name}", required=True)
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("an isolated network namespace is required")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    for ip in (CALLER, SBC, *PEERS.values(), PROXY, OFFLINE):
        subprocess.run(["ip", "address", "add", f"{ip}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    with ExitStack() as stack:
        media = SUPPORT["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
                                         "--table=-1", f"--interface={SBC}", "--listen-ng=127.0.0.1:2223",
                                         "--port-min=20000", "--port-max=20199", "--delete-delay=0"],
                                 args.out / "rtpengine.log")
        SUPPORT["wait_for_ng"](media)
        for pooled in PEERS:
            run(args, pooled)
        run(args, "operator_a", proxy_up=False)
    print("NAP_PROXY_GROUP_RETRY=PASS", flush=True)


if __name__ == "__main__":
    main()
