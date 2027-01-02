"""Validate compiled egress proxy pools with two real SIP proxies."""
import argparse
from contextlib import ExitStack
from hashlib import md5
import json
import os
import select
from pathlib import Path
from runpy import run_path
import socket
import subprocess
import sys
import time

LAB = Path(__file__).resolve().parent
HOLD = run_path(str(LAB / "verify-trunk-hold.py"))
FROM = run_path(str(LAB / "verify-trunk-egress-from.py"))
SIP, SUPPORT = HOLD["SIP"], HOLD["SUPPORT"]
SBC = SIP["SBC"][0]
CALLER, PROVIDER = SIP["ENDPOINTS"]
PROXIES = {"pool_a": "192.168.56.31", "pool_b": "192.168.56.32"}
PORT = 5060
WIRE = run_path(str(LAB / "sip_cancel.py"))["wire"]


def compile_config(args):
    from test_routing_plan_v2 import number_filter, route

    profile = {
        "listener": SBC,
        "trunks": [
            {"id": "incoming", "direction": "inbound", "address": CALLER, "port": PORT},
            {"id": "provider", "direction": "outbound", "address": PROVIDER, "port": PORT,
             "include_proxy_route": args.route_header},
            {"id": "monitor", "direction": "outbound", "address": "192.168.56.33", "port": PORT},
        ],
        "egress_proxy_pools": {"provider": {
            "interval": 1, "endpoints": [{"address": ip, "port": PORT} for ip in PROXIES.values()],
        }},
        "trunk_probes": {"interval": 5, "trunks": ["monitor"], "report_state": True},
    }
    for trunk in profile["trunks"]:
        trunk["transport"] = args.transport
    if args.v2:
        profile["trunks"][0]["caller_id"] = {"allowed": ["6000"]}
        profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
        profile["routing_v2"] = {"routes": [
            route("lab", inbound="incoming", target={"trunk": "provider"},
                  b=number_filter("exact", source="original", value="7000")),
        ]}
    else:
        profile["routes"] = [{"inbound": "incoming", "number": "7000", "outbound": "provider"}]
    profile_path = args.out / "profile.json"
    artifact = args.out / "compiled.cfg"
    profile_path.write_text(json.dumps(profile), encoding="utf-8")
    subprocess.run([sys.executable, "-B", HOLD["COMPILER"], profile_path, "--out", artifact], check=True)
    if args.v2:
        simulated = subprocess.check_output(
            [sys.executable, "-B", HOLD["COMPILER"], profile_path, "--simulate-v2",
             "incoming", "6000", "7000"], text=True,
        )
        decision = json.loads(simulated)
        attempted, = decision["attempts"]
        transport_param = ";transport=tcp" if args.transport == "tcp" else ""
        assert (attempted["outbound"], attempted["a"], attempted["b"], attempted["uri"]) == (
            "provider", "6000", "7000", f"sip:7000@{PROVIDER}:{PORT}{transport_param}"), attempted
        assert attempted["next_hop_policy"] == "active_egress_proxy_pool", attempted
        assert decision["runtime_health_applied"] is False, decision
        (args.out / "simulation.json").write_text(simulated, encoding="utf-8")
    return artifact.read_text(encoding="utf-8")


def proxy_config(ip, modules, transport, slow_probes=False):
    suffix = ";transport=tcp" if transport == "tcp" else ""
    probe_reply = 'send_reply(200, "OK");'
    if slow_probes:
        probe_reply = 'if (t_newtran()) { usleep(1200000); t_reply(200, "OK"); }'
    return f'''mpath="{modules.rstrip('/')}/"
socket={transport}:{ip}:{PORT}
udp_workers=2
tcp_workers=1
log_stderror=yes
loadmodule "proto_{transport}.so"
loadmodule "signaling.so"
loadmodule "sl.so"
loadmodule "tm.so"
loadmodule "rr.so"
loadmodule "sipmsgops.so"
loadmodule "maxfwd.so"
loadmodule "cfgutils.so"
route {{
    if ($si != "{SBC}" && $si != "{PROVIDER}") {{
        send_reply(403, "Lab ACL");
        exit;
    }}
    if (!mf_process_maxfwd_header(10)) {{
        send_reply(483, "Too Many Hops");
        exit;
    }}
    if (is_method("OPTIONS") && $rd == "{ip}") {{
        {probe_reply}
        exit;
    }}
    if (has_totag() && loose_route()) {{
        if ($rd != "{PROVIDER}" && $rd != "{SBC}") {{
            send_reply(403, "Lab Route");
            exit;
        }}
        t_relay();
        exit;
    }}
    if ($si == "{SBC}" && $rd == "{PROVIDER}" && is_method("INVITE") && !has_totag()) {{
        if ($hdrcnt(Route) == 0) {{
            xlog("L_NOTICE", "LAB proxy {ip} implicit next hop\\n");
        }} else if ($hdrcnt(Route) == 1 && $hdr(Route) == "<sip:{ip}:{PORT}{suffix};lr>") {{
            xlog("L_NOTICE", "LAB proxy {ip} explicit Route\\n");
            remove_hf("Route");
        }} else {{
            send_reply(403, "Lab Route");
            exit;
        }}
        record_route();
        t_relay();
        exit;
    }}
    send_reply(403, "Lab Route");
}}
'''


def start_proxy(stack, args, name, case):
    path = args.out / f"{name}.cfg"
    if not path.exists():
        path.write_text(proxy_config(PROXIES[name], args.modules, args.transport, args.slow_probes), encoding="utf-8")
    return SUPPORT["start"](stack, [args.opensips, "-F", "-f", path],
                            args.out / f"{name}-{case}.log")


def wait_health(expected):
    deadline = time.monotonic() + 14
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(0.4)
        while time.monotonic() < deadline:
            SUPPORT["request"](sock, ("127.0.0.1", 15060), "OPTIONS", "127.0.0.1:15060",
                               str(time.monotonic_ns()), number="luminor-nap-proxy-probes")
            try:
                response = sock.recv(8192).decode("ascii")
            except TimeoutError:
                continue
            if all(f"X-Luminor-Nap-Proxy: provider {PROXIES[name]}:{PORT} {state}\r\n" in response
                   for name, state in expected.items()):
                return
            time.sleep(0.2)
    raise AssertionError(f"unexpected probe state: {expected}")


def relay_reply(callee, request, status, body=""):
    via = [line for line in request.header.splitlines() if line.lower().startswith("via:")]
    route = [line for line in request.header.splitlines() if line.lower().startswith("record-route:")]
    assert len(via) == 2, request.header
    to = request.fields["to"]
    if ";tag=" not in to:
        to += f";tag={callee.local_tag}"
    response = [f"SIP/2.0 {status}", *via, f"From: {request.fields['from']}", f"To: {to}",
                f"Call-ID: {request.fields['call-id']}", f"CSeq: {request.fields['cseq']}",
                f"Contact: {callee.contact}", *route]
    if body:
        response.append("Content-Type: application/sdp")
    callee.sip.send(WIRE(response, body))


def call_id_for(slot, serial):
    for number in range(100):
        value = f"nap-proxy-lab-{serial}-{slot}-{number}@{CALLER}"
        if int(md5(value.encode(), usedforsecurity=False).hexdigest()[:7], 16) % 2 == slot:
            return value
    raise AssertionError("unable to find a call ID for the proxy slot")


def call_with_media(proxy, hash_slot, transport, transition=None, serial=0):
    with ExitStack() as stack:
        ip = PROXIES[proxy]
        call = SIP["Call"](stack, callee_signaling=(ip, PORT), transport=transport)
        caller, callee = call.legs
        caller.call_id = call_id_for(hash_slot, serial)
        caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
        callee.send_reply = lambda msg, status, *, body="", headers=(): relay_reply(callee, msg, status, body)
        request = call.setup()
        suffix = ";transport=tcp" if transport == "tcp" else ""
        assert request.start == f"INVITE sip:7000@{PROVIDER}:{PORT}{suffix} SIP/2.0", request.start
        assert "<sip:6000@" in request.fields["from"], request.fields["from"]
        record_route = request.fields["record-route"]
        assert record_route.startswith(f"<sip:{ip};") and ";lr" in record_route, record_route
        call.sample("bilateral")
        if transition:
            transition()
            call.sample("after-health-change")
        call.finish()
        assert all(counts == [SIP["WIDTH"]] * 2 for counts in call.received.values()), call.received
        print(json.dumps({"next_hop": ip, "request_uri": request.start.split()[1],
                          "rtp": call.received, "rtcp": "bilateral", "sessions_after": 0}), flush=True)


def no_proxy(transport):
    with ExitStack() as stack:
        caller = SIP["Leg"](stack, 0, transport=transport)
        caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
        direct = SIP["Leg"](stack, 1, transport=transport)
        cseq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
        response = SIP["expect"](caller.sip, "SIP/2.0", status=503, cseq=f"{cseq} INVITE")
        assert response.start == "SIP/2.0 503 No Active Proxy", response.start
        caller.destination = response.fields["to"]
        caller.send_request("ACK", cseq=cseq, branch=branch)
        assert not select.select([direct.sip], [], [], .3)[0], "direct provider received traffic while proxies were unavailable"
    SIP["wait_empty_media"]()


def verify_capture(path, include_route, transport):
    suffix = ";transport=tcp" if transport == "tcp" else ""
    fields = subprocess.check_output(
        ["tshark", "-r", path, "-Y", f"ip.src=={SBC} && (sip.Method==INVITE || sip.Method==ACK || sip.Method==BYE)",
         "-T", "fields", "-e", "ip.dst", "-e", "sip.Method", "-e", "sip.Call-ID",
         "-e", "sip.r-uri", "-e", "sip.Route.uri"], text=True,
    )
    transactions = {}
    for row in fields.splitlines():
        target, method, call_id, uri, route = row.split("\t")
        if method == "ACK" and call_id not in transactions and target == CALLER:
            continue
        assert target in PROXIES.values(), (target, method)
        requests = transactions.setdefault(call_id, {})
        requests[method] = target
        if method == "INVITE":
            assert uri == f"sip:7000@{PROVIDER}:{PORT}{suffix}", uri
            assert route == (f"sip:{target}:{PORT}{suffix};lr" if include_route else ""), route
        else:
            assert route.startswith(f"sip:{target};") and ";lr" in route, route
    assert len(transactions) == 4, transactions
    for requests in transactions.values():
        assert set(requests) == {"INVITE", "ACK", "BYE"} and len(set(requests.values())) == 1, requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    for component in ("opensips", "modules", "rtpengine"):
        parser.add_argument("--" + component, required=True)
    parser.add_argument("--route-header", action="store_true")
    parser.add_argument("--pcap", action="store_true")
    parser.add_argument("--nftables", action="store_true")
    parser.add_argument("--slow-probes", action="store_true")
    parser.add_argument("--v2", action="store_true")
    parser.add_argument("--transport", choices=("udp", "tcp"), default="udp")
    args = parser.parse_args()
    if args.nftables and args.transport != "udp":
        parser.error("the firewall negative control targets the UDP listener")
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("a disposable network namespace is required")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    for ip in (CALLER, SBC, PROVIDER, *PROXIES.values()):
        subprocess.run(["ip", "address", "add", f"{ip}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    SIP["expect"].__globals__["Message"] = FROM["RawMessage"]
    with ExitStack() as stack, ExitStack() as first, ExitStack() as second:
        if args.pcap:
            SUPPORT["start"](stack, ["tcpdump", "-i", "lo", "-s", "0", "--immediate-mode", "-U", "-w",
                                    args.out / "sip.pcap", "port 5060 or udp port 15060"],
                             args.out / "tcpdump.log")
        media = SUPPORT["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SBC}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"],
            args.out / "rtpengine.log")
        SUPPORT["wait_for_ng"](media)
        config = compile_config(args)
        path = args.out / "sbc.cfg"
        path.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + config, encoding="utf-8")
        subprocess.run([args.opensips, "-C", "-f", path], check=True, capture_output=False)
        if args.nftables:
            firewall = args.out / "firewall.nft"
            subnet_args = [option for ip in (CALLER, PROVIDER)
                           for option in ("--sip-peer", f"{ip}/32", "--media-peer", f"{ip}/32")]
            subprocess.run([sys.executable, "-B", LAB.parent / "infrastructure/nftables/render-firewall.py",
                            "--bind", SBC, "--media-ports", "20000-20199",
                            "--sip-listener", f"udp:{SBC}:{PORT}", "--out", firewall, *subnet_args], check=True)
            subprocess.run(["nft", "-f", firewall], check=True)
        start_proxy(first, args, "pool_a", "initial")
        start_proxy(second, args, "pool_b", "initial")
        process = SUPPORT["start"](stack, [args.opensips, "-F", "-f", path], args.out / "sbc.log")
        assert process.poll() is None, "OpenSIPS exited during startup"
        if args.nftables:
            wait_health(dict.fromkeys(PROXIES, "down"))
            no_proxy(args.transport)
            elements = "{ " + ", ".join(PROXIES.values()) + " }"
            subprocess.run(["nft", "add", "element", "inet", "luminor_sbc", "sip_peers", elements], check=True)
            print(json.dumps({"proxy_acl_negative": 503, "authorized_proxy_addresses": list(PROXIES.values())}), flush=True)
        wait_health(dict.fromkeys(PROXIES, "up"))
        call_with_media("pool_a", 0, args.transport)
        def drop_first():
            first.close()
            wait_health({"pool_a": "down", "pool_b": "up"})
        call_with_media("pool_b", 1, args.transport, drop_first, serial=1)
        call_with_media("pool_b", 0, args.transport, serial=2)
        second.close()
        wait_health(dict.fromkeys(PROXIES, "down"))
        no_proxy(args.transport)
        print(json.dumps({"all_proxies_down": True, "sip": 503, "direct_egress": False}), flush=True)
        start_proxy(first, args, "pool_a", "recovered")
        wait_health({"pool_a": "up", "pool_b": "down"})
        call_with_media("pool_a", 1, args.transport, serial=3)
    expected = "explicit Route" if args.route_header else "implicit next hop"
    assert all(expected in path.read_text() for path in args.out.glob("pool_*.log")), expected
    if args.pcap:
        verify_capture(args.out / "sip.pcap", args.route_header, args.transport)
    print("NAP_PROXY_B2B_NATIVE=PASS", flush=True)


if __name__ == "__main__":
    main()
