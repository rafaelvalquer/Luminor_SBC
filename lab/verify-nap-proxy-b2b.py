"""Prove native OpenSIPS next-hop selection with two live lab proxies."""
import argparse
from contextlib import ExitStack
from hashlib import md5
import json
import os
from pathlib import Path
from runpy import run_path
import socket
import subprocess
import time

LAB = Path(__file__).resolve().parent
HOLD = run_path(str(LAB / "verify-trunk-hold.py"))
FROM = run_path(str(LAB / "verify-trunk-egress-from.py"))
SIP, SUPPORT = HOLD["SIP"], HOLD["SUPPORT"]
COMPILER = run_path(str(HOLD["COMPILER"]))
SBC = SIP["SBC"][0]
CALLER, PROVIDER = SIP["ENDPOINTS"]
PROXIES = {"pool_a": "192.168.56.31", "pool_b": "192.168.56.32"}
PORT = 5060
WIRE = run_path(str(LAB / "sip_cancel.py"))["wire"]


def install_probe_selection(config, include_route):
    # This fixture isolates the B2BUA and probe contract before exposing a
    # product setting. The configured NAP remains provider in all cases.
    probes = {name: ("outbound", ip, PORT, "udp") for name, ip in PROXIES.items()}
    config = COMPILER["render_trunk_probes"](
        config, {"interval": 5, "intervals": dict.fromkeys(probes, 1),
                 "trunks": list(probes), "report_state": True},
        SBC, probes, {}, {}, {},
    )
    selection = [
        "    $var(proxy_count) = 0;",
        *[f"    $var(eligible_{name}) = $shv(probe_state_{name});" for name in probes],
        *[f"    if ($var(eligible_{name}) == 1) {{ $var(proxy_count) = $var(proxy_count) + 1; }}"
          for name in probes],
        '    if ($var(proxy_count) == 0) { send_reply(503, "No Active Proxy"); exit; }',
        "    $var(proxy_slot) = $(ci{s.md5}{s.substr,0,7}{s.hex2dec}) % $var(proxy_count);",
        *[f'    if ($var(eligible_{name}) == 1) {{ '
          f'if ($var(proxy_slot) == 0) {{ $du = "sip:{ip}:{PORT}"; }} '
          '$var(proxy_slot) = $var(proxy_slot) - 1; }'
          for name, ip in PROXIES.items()],
    ]
    # Choose before allocating RTP or creating an egress entity.
    anchor = "    # END destination policy"
    assert config.count(anchor) == 1
    if include_route:
        selection.append('    $b2b_logic.ctx(pool_next_hop) = $du;')
    config = config.replace(anchor, anchor + "\n" + "\n".join(selection), 1)
    if include_route:
        hook = "local_route {\n"
        config = config.replace(hook, hook + '''    if (is_method("INVITE") && !has_totag() && $b2b_logic.ctx(pool_next_hop) != NULL) {
        append_hf("Route: <$b2b_logic.ctx(pool_next_hop);lr>\\r\\n");
    }
''', 1)
    return config


def proxy_config(ip, modules):
    return f'''mpath="{modules.rstrip('/')}/"
socket=udp:{ip}:{PORT}
udp_workers=1
log_stderror=yes
loadmodule "proto_udp.so"
loadmodule "signaling.so"
loadmodule "sl.so"
loadmodule "tm.so"
loadmodule "rr.so"
loadmodule "sipmsgops.so"
loadmodule "maxfwd.so"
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
        send_reply(200, "OK");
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
        }} else if ($hdrcnt(Route) == 1 && $hdr(Route) == "<sip:{ip}:{PORT};lr>") {{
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
        path.write_text(proxy_config(PROXIES[name], args.modules), encoding="utf-8")
    return SUPPORT["start"](stack, [args.opensips, "-F", "-f", path],
                            args.out / f"{name}-{case}.log")


def wait_health(expected):
    deadline = time.monotonic() + 14
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(0.4)
        while time.monotonic() < deadline:
            SUPPORT["request"](sock, ("127.0.0.1", 15060), "OPTIONS", "127.0.0.1:15060",
                               str(time.monotonic_ns()), number="luminor-trunk-probes")
            try:
                response = sock.recv(8192).decode("ascii")
            except TimeoutError:
                continue
            if all(f"X-Luminor-Trunk-Probe: {name} {state}\r\n" in response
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


def call_with_media(proxy, hash_slot, transition=None, serial=0):
    with ExitStack() as stack:
        ip = PROXIES[proxy]
        call = SIP["Call"](stack, callee_signaling=(ip, PORT))
        caller, callee = call.legs
        caller.call_id = call_id_for(hash_slot, serial)
        callee.send_reply = lambda msg, status, *, body="", headers=(): relay_reply(callee, msg, status, body)
        request = call.setup()
        assert request.start == f"INVITE sip:7000@{PROVIDER}:{PORT} SIP/2.0", request.start
        assert f"<sip:{ip};lr" in request.fields["record-route"], request.fields["record-route"]
        call.sample("bilateral")
        if transition:
            transition()
            call.sample("after-health-change")
        call.finish()
        assert all(counts == [SIP["WIDTH"]] * 2 for counts in call.received.values()), call.received
        print(json.dumps({"next_hop": ip, "request_uri": request.start.split()[1],
                          "rtp": call.received, "rtcp": "bilateral", "sessions_after": 0}), flush=True)


def no_proxy():
    with ExitStack() as stack:
        caller = SIP["Leg"](stack, 0)
        direct = SIP["Leg"](stack, 1)
        cseq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
        response = SIP["expect"](caller.sip, "SIP/2.0", status=503, cseq=f"{cseq} INVITE")
        assert response.start == "SIP/2.0 503 No Active Proxy", response.start
        caller.destination = response.fields["to"]
        caller.send_request("ACK", cseq=cseq, branch=branch)
        direct.sip.settimeout(.3)
        try:
            packet = direct.sip.recv(8192)
        except TimeoutError:
            packet = None
        assert packet is None, "direct provider received traffic while proxies were unavailable"
    SIP["wait_empty_media"]()


def verify_capture(path, include_route):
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
            assert uri == f"sip:7000@{PROVIDER}:{PORT}", uri
            assert route == (f"sip:{target}:{PORT};lr" if include_route else ""), route
        else:
            assert route.startswith(f"sip:{target};lr"), route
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
    args = parser.parse_args()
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
                                    args.out / "sip.pcap", "udp port 5060 or udp port 15060"],
                             args.out / "tcpdump.log")
        media = SUPPORT["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SBC}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"],
            args.out / "rtpengine.log")
        SUPPORT["wait_for_ng"](media)
        config = HOLD["compile_config"](args.out / "sbc", None).decode()
        config = install_probe_selection(config, args.route_header)
        path = args.out / "sbc.cfg"
        path.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + config, encoding="utf-8")
        subprocess.run([args.opensips, "-C", "-f", path], check=True, capture_output=False)
        start_proxy(first, args, "pool_a", "initial")
        start_proxy(second, args, "pool_b", "initial")
        process = SUPPORT["start"](stack, [args.opensips, "-F", "-f", path], args.out / "sbc.log")
        HOLD["wait_for_sip"](process)
        wait_health(dict.fromkeys(PROXIES, "up"))
        call_with_media("pool_a", 0)
        def drop_first():
            first.close()
            wait_health({"pool_a": "down", "pool_b": "up"})
        call_with_media("pool_b", 1, drop_first, serial=1)
        call_with_media("pool_b", 0, serial=2)
        second.close()
        wait_health(dict.fromkeys(PROXIES, "down"))
        no_proxy()
        print(json.dumps({"all_proxies_down": True, "sip": 503, "direct_egress": False}), flush=True)
        start_proxy(first, args, "pool_a", "recovered")
        wait_health({"pool_a": "up", "pool_b": "down"})
        call_with_media("pool_a", 1, serial=3)
    expected = "explicit Route" if args.route_header else "implicit next hop"
    assert all(expected in path.read_text() for path in args.out.glob("pool_*.log")), expected
    if args.pcap:
        verify_capture(args.out / "sip.pcap", args.route_header)
    print("NAP_PROXY_B2B_NATIVE=PASS", flush=True)


if __name__ == "__main__":
    main()
