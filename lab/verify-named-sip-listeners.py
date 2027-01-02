"""Verify named SIP sockets and failover on an isolated Linux network namespace."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import time

import rtpengine_ng


CALLER = ("192.168.56.10", 5060)
SECOND_CALLER = ("192.168.56.11", 5060)
FRONT = ("192.168.56.20", 5062)
REAR = ("192.168.56.21", 5072)
FRONT_ALIAS = "198.51.100.20:6062"
REAR_ALIAS = "198.51.100.21:6072"
PRIMARY = ("192.168.56.30", 5060)
ALTERNATE = ("192.168.56.31", 5060)


def profile():
    return {
        "listener": FRONT[0],
        "sip_listeners": {
            "front": {"bind": FRONT[0], "transport": "udp", "port": FRONT[1],
                      "advertised_ip": FRONT_ALIAS.split(":")[0], "advertised_port": 6062},
            "rear": {"bind": REAR[0], "transport": "udp", "port": REAR[1],
                     "advertised_ip": REAR_ALIAS.split(":")[0], "advertised_port": 6072},
        },
        "trunks": [
            {"id": name, "direction": direction, "address": ip, "port": port, "listener": listener}
            for name, direction, (ip, port), listener in (
                ("pbx", "inbound", CALLER, "front"),
                ("branch", "inbound", SECOND_CALLER, "rear"),
                ("primary", "outbound", PRIMARY, "rear"),
                ("alternate", "outbound", ALTERNATE, "front"),
            )
        ],
        "routes": [
            {"inbound": "pbx", "number": "7000", "route_group": "carrier"},
            {"inbound": "pbx", "number": "7001", "outbound": "primary"},
        ],
        "route_groups": {"carrier": {
            "strategy": "least_cost", "currency": "BRL",
            "members": [
                {"trunk": "primary", "priority": 1, "cost_micros_per_minute": 1},
                {"trunk": "alternate", "priority": 2, "cost_micros_per_minute": 2},
            ],
            "failover": {"retries": 1, "responses": [503]},
        }},
    }


def wire_sdp(peer):
    return "\r\n".join([
        "v=0", f"o=test 1 1 IN IP4 {peer}", "s=test", f"c=IN IP4 {peer}", "t=0 0",
        "m=audio 30000 RTP/AVP 8", "a=rtpmap:8 PCMA/8000", "",
    ])


def request(sock, target, method, domain, call, body="", *, number="7000"):
    host, port = sock.getsockname()
    lines = [
        f"{method} sip:{number}@{domain} SIP/2.0",
        f"Via: SIP/2.0/UDP {host}:{port};branch=z9hG4bK-{call};rport",
        "Max-Forwards: 70", f"From: <sip:6000@{host}>;tag=caller-{call}",
        f"To: <sip:7000@{domain}>", f"Call-ID: {call}@lab.invalid", f"CSeq: 1 {method}",
        f"Contact: <sip:6000@{host}:{port}>",
    ]
    send(sock, target, lines, body)


def send(sock, target, lines, body):
    if body:
        lines.append("Content-Type: application/sdp")
    data = "\r\n".join([*lines, f"Content-Length: {len(body)}", "", body])
    sock.sendto(data.encode("ascii"), target)


def receive(sock):
    data, source = sock.recvfrom(16384)
    msg, body = data.decode("ascii").split("\r\n\r\n", 1)
    start, *lines = msg.split("\r\n")
    headers = dict((name.lower(), value.strip()) for name, value in (line.split(":", 1) for line in lines))
    print(f"{source} -> {sock.getsockname()} {start}", flush=True)
    return start, headers, body, source


def options(sock, target, domain, call, status):
    request(sock, target, "OPTIONS", domain, call)
    start, _, _, source = receive(sock)
    assert source == target and start.startswith(f"SIP/2.0 {status} "), (source, start)


def answer(sock, target, headers, status, body=""):
    host, port = sock.getsockname()
    to = headers["to"] if ";tag=" in headers["to"] else f"{headers['to']};tag=peer-{host}"
    response = [f"SIP/2.0 {status}", f"Via: {headers['via']}", f"From: {headers['from']}",
                f"To: {to}", f"Call-ID: {headers['call-id']}", f"CSeq: {headers['cseq']}",
                f"Contact: <sip:7000@{host}:{port}>"]
    send(sock, target, response, body)


def assert_offer(sock, expected_source, alias):
    start, headers, body, source = receive(sock)
    assert source == expected_source and start.startswith("INVITE "), (source, start)
    assert alias in headers["via"] and alias in headers["contact"], headers
    print(f"Via {headers['via']} | Contact {headers['contact']}", flush=True)
    return headers, media_destination(body)


def media_destination(body):
    port = re.search(r"m=audio (20\d{3}) RTP/AVP", body)
    assert f"c=IN IP4 {FRONT[0]}" in body and port, body
    return FRONT[0], int(port[1])


def caller_final(caller, target, status):
    while True:
        start, headers, body, source = receive(caller)
        if not start.startswith("SIP/2.0 100 "):
            break
    assert source == target and start.startswith(f"SIP/2.0 {status} "), (source, start)
    return headers, body


def dialog_request(caller, target, method, seq, headers):
    ip, port = CALLER
    send(caller, target, [
        f"{method} {headers['contact'].strip('<>')} SIP/2.0",
        f"Via: SIP/2.0/UDP {ip}:{port};branch=z9hG4bK-dialog-{seq};rport", "Max-Forwards: 70",
        f"From: {headers['from']}", f"To: {headers['to']}", f"Call-ID: {headers['call-id']}",
        f"CSeq: {seq} {method}", f"Contact: <sip:6000@{ip}:{port}>",
    ], "")


def verify_media(caller, alternate, caller_relay, alternate_relay):
    # Send a handful of PCMA silence packets to allow the relay to learn both peers.
    payloads = (bytes([0xd5]) * 160, bytes([0x55]) * 160)
    for seq in range(1, 6):
        for n, (peer, target, payload) in enumerate(zip(
                (caller, alternate), (caller_relay, alternate_relay), payloads, strict=True), start=1):
            peer.sendto(struct.pack("!BBHII", 0x80, 8, seq, seq * 160, n) + payload, target)
        time.sleep(0.025)
    for peer, relay, payload in zip((caller, alternate), (caller_relay, alternate_relay), reversed(payloads), strict=True):
        packet, origin = peer.recvfrom(2048)
        assert origin == relay and packet[12:] == payload, (origin, packet)
        print(f"RTP {origin} -> {peer.getsockname()}", flush=True)


def wait_for_ng(process, port=2223):
    end = time.monotonic() + 5
    while process.poll() is None and time.monotonic() < end:
        try:
            if rtpengine_ng.exchange({"command": "ping"}, port=port).get("result") == "pong":
                return
            time.sleep(0.1)
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("RTPengine did not start")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start(stack, command, log):
    output = stack.enter_context(log.open("xb"))
    process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT)
    stack.callback(stop, process)
    return process


def endpoint(stack, address):
    sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    sock.bind(address)
    sock.settimeout(5)
    return sock


def address_port(value):
    ip, port = value.split(":")
    return ip, int(port)


def install_nat(nft, bindings):
    statements = ["table ip luminor_sip_lab {"]
    for name, hook, priority, selector, action, pairs in (
        ("inbound", "output", "dstnat", "d", "dnat", bindings),
        ("outbound", "postrouting", "srcnat", "s", "snat", [(local, public) for public, local in bindings]),
    ):
        statements.extend([f"chain {name} {{", f"type nat hook {hook} priority {priority}; policy accept;"])
        for (ip, port), (target, target_port) in pairs:
            statements.append(f"ip {selector}addr {ip} udp {selector}port {port} counter {action} to {target}:{target_port}")
        statements.append("}")
    statements.append("}")
    subprocess.run([nft, "-f", "-"], input="\n".join(statements) + "\n", text=True, check=True)


def verify_probe_observations(stack, primary, alternate, caller):
    target = ("127.0.0.1", 15060)
    client = endpoint(stack, ("127.0.0.1", 0))
    sequence = 0

    def observe(sock=client, destination=target, domain="127.0.0.1:15060", number="luminor-trunk-probes"):
        nonlocal sequence
        sequence += 1
        call = f"observe-{sequence}"
        request(sock, destination, "OPTIONS", domain, call, number=number)
        packet, sender = sock.recvfrom(4096)
        header = packet.decode("ascii").split("\r\n\r\n", 1)[0]
        assert sender == destination and header.startswith("SIP/2.0 200 "), (sender, header)
        assert f"Call-ID: {call}@lab.invalid" in header
        pairs = re.findall(r"(?im)^X-Luminor-Trunk-Probe: ([a-z0-9_-]+) (up|down|pending)\r?$", header)
        assert len(dict(pairs)) == len(pairs)
        return dict(pairs)

    assert observe() == {"primary": "pending", "alternate": "pending"}
    assert observe(number="health") == {}
    assert observe(caller, FRONT, FRONT_ALIAS) == {}
    print("PASS: estado inicial e nenhuma exposição no listener SIP externo", flush=True)

    def peer_reply(peer, status):
        first, headers, _, origin = receive(peer)
        assert first.startswith("OPTIONS ")
        answer(peer, origin, headers, status)

    def wait_for(expected):
        until = time.monotonic() + 12
        while time.monotonic() < until:
            state = observe()
            if state == expected:
                return state
            time.sleep(0.15)
        raise AssertionError((expected, state))

    peer_reply(primary, "200 OK")
    peer_reply(alternate, "503 Service Unavailable")
    assert wait_for({"primary": "up", "alternate": "down"})
    print("PASS: 200 e 503 separados por trunk", flush=True)
    assert wait_for({"primary": "down", "alternate": "down"})
    print("PASS: trunk passou a falha pelo prazo sem resposta", flush=True)

    # Reply to the next probe, rather than a queued retransmission of an old one.
    alternate.setblocking(False)
    try:
        while True:
            alternate.recvfrom(4096)
    except BlockingIOError:
        pass
    finally:
        alternate.settimeout(8)
    peer_reply(alternate, "200 OK")
    assert wait_for({"primary": "down", "alternate": "up"})
    print("PASS: recuperação isolada após novo SIP 200", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--opensips", required=True)
    parser.add_argument("--modules", required=True)
    parser.add_argument("--rtpengine", required=True)
    parser.add_argument("--unassigned-listener", action="store_true",
                        help="verify bound UDP 5050 and 5060 with no permitted trunks")
    parser.add_argument("--probes", action="store_true")
    parser.add_argument("--probe-observations", action="store_true")
    parser.add_argument("--pinned-fqdn", action="store_true", help="use approved DNS names under .invalid")
    parser.add_argument("--nft", help="enable DNAT/SNAT with this nft binary in the isolated namespace")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run with unshare --net in the dedicated lab")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    front_wire, rear_wire = (address_port(FRONT_ALIAS), address_port(REAR_ALIAS)) if args.nft else (FRONT, REAR)
    for ip in {ip for ip, _ in (FRONT, REAR, CALLER, SECOND_CALLER, PRIMARY, ALTERNATE, front_wire, rear_wire)}:
        subprocess.run(["ip", "address", "add", f"{ip}/32", "dev", "lo"], check=True)
    if args.nft:
        install_nat(args.nft, [(front_wire, FRONT), (rear_wire, REAR)])
    args.out.mkdir()
    compiler = Path(__file__).resolve().parents[1] / "engines/opensips/compile-trunks.py"
    source, config = args.out / "profile.json", args.out / "opensips.cfg"
    routing = profile()
    unassigned_sockets = ((REAR[0], 5050), (REAR[0], 5060)) if args.unassigned_listener else ()
    for ip, port in unassigned_sockets:
        routing["sip_listeners"][f"unassigned_{port}"] = {"bind": ip, "port": port, "transport": "udp"}
    if args.pinned_fqdn:
        routing["resolved_endpoints"] = {}
        for trunk in routing["trunks"]:
            hostname = trunk["id"] + ".invalid"
            routing["resolved_endpoints"][hostname] = trunk["address"]
            trunk["address"] = hostname
    if args.probe_observations:
        del routing["route_groups"]
        routing["routes"] = routing["routes"][1:]
        routing["trunk_probes"] = {
            "interval": 30, "trunks": ["primary", "alternate"],
            "intervals": {"primary": 3, "alternate": 3}, "report_state": True,
        }
    elif args.probes:
        routing["trunk_probes"] = {"interval": 30, "trunks": ["primary", "alternate"]}
        routing["route_groups"]["carrier"]["availability"] = "probe"
    source.write_text(json.dumps(routing), encoding="utf-8")
    subprocess.run([sys.executable, "-B", compiler, source, "--out", config], check=True)
    if args.pinned_fqdn:
        assert not any(host in config.read_text() for host in routing["resolved_endpoints"])
    config.write_text(f'mpath="{args.modules}"\n' + config.read_text(), encoding="utf-8")
    with (args.out / "opensips-check.log").open("xb") as output:
        subprocess.run([args.opensips, "-C", "-f", config], stdout=output, stderr=output, check=True)
    with ExitStack() as stack:
        caller = endpoint(stack, CALLER)
        other = endpoint(stack, SECOND_CALLER)
        primary = endpoint(stack, PRIMARY)
        alternate = endpoint(stack, ALTERNATE)
        caller_media = endpoint(stack, (CALLER[0], 30000))
        alternate_media = endpoint(stack, (ALTERNATE[0], 30000))
        media = start(stack, [args.rtpengine, "--foreground", "--table=-1", f"--interface={FRONT[0]}",
                              "--listen-ng=127.0.0.1:2223", "--port-min=20000", "--port-max=20999",
                              "--delete-delay=0", "--log-stderr"], args.out / "rtpengine.log")
        wait_for_ng(media)
        sip = start(stack, [args.opensips, "-F", "-f", config], args.out / "opensips.log")
        expected_sockets = (FRONT, REAR, ("127.0.0.1", 15060), *unassigned_sockets)
        until = time.monotonic() + 5
        while time.monotonic() < until:
            if sip.poll() is not None:
                raise RuntimeError("OpenSIPS exited during startup")
            listeners = subprocess.check_output(["ss", "-H", "-lun"], text=True)
            if all(f"{ip}:{port}" in listeners for ip, port in expected_sockets):
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("named sockets did not open")
        (args.out / "ss.txt").write_text(listeners, encoding="utf-8")
        for ip, port in unassigned_sockets:
            options(other, (ip, port), f"{ip}:{port}", f"unassigned-{port}-denied", 403)
            request(other, (ip, port), "INVITE", f"{ip}:{port}", f"unassigned-invite-{port}",
                    wire_sdp(SECOND_CALLER[0]))
            caller_final(other, (ip, port), 403)
            print(f"PASS: unassigned UDP {ip}:{port} rejected OPTIONS and INVITE", flush=True)
        if args.probe_observations:
            verify_probe_observations(stack, primary, alternate, caller)
            return
        options(caller, front_wire, FRONT_ALIAS, "front-ok", 200)
        options(other, rear_wire, REAR_ALIAS, "rear-ok", 200)
        options(caller, rear_wire, REAR_ALIAS, "wrong-socket", 403)
        options(caller, front_wire, REAR_ALIAS, "wrong-alias", 404)
        options(caller, front_wire, f"{FRONT[0]}:{FRONT[1]}", "front-bind", 200)
        options(caller, front_wire, f"{FRONT[0]}:{REAR[1]}", "wrong-ruri-port", 404)
        if args.probes:
            for peer, target, alias in ((primary, rear_wire, REAR_ALIAS), (alternate, front_wire, FRONT_ALIAS)):
                peer.settimeout(35)
                line, headers, _, origin = receive(peer)
                peer.settimeout(5)
                assert origin == target and line.startswith("OPTIONS ") and alias in headers["via"], headers
                answer(peer, origin, headers, "200 OK")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                logs = (args.out / "opensips.log").read_text(encoding="utf-8")
                if all(f"Luminor trunk probe {peer} up (200)" in logs for peer in ("primary", "alternate")):
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("trunk probes did not acknowledge both listener paths")
        request(caller, front_wire, "INVITE", FRONT_ALIAS, "direct", wire_sdp(CALLER[0]), number="7001")
        direct, _ = assert_offer(primary, rear_wire, REAR_ALIAS)
        answer(primary, rear_wire, direct, "486 Busy Here")
        caller_final(caller, front_wire, 486)
        line, headers, _, origin = receive(primary)
        assert origin == rear_wire and line.startswith("ACK ") and headers["call-id"] == direct["call-id"]
        request(caller, front_wire, "INVITE", FRONT_ALIAS, "failover", wire_sdp(CALLER[0]))
        first, _ = assert_offer(primary, rear_wire, REAR_ALIAS)
        answer(primary, rear_wire, first, "503 Service Unavailable")
        second, alternate_relay = assert_offer(alternate, front_wire, FRONT_ALIAS)
        start_line, headers, _, origin = receive(primary)
        assert origin == rear_wire and start_line.startswith("ACK ") and headers["call-id"] == first["call-id"]
        answer(alternate, front_wire, second, "200 OK", wire_sdp(ALTERNATE[0]))
        headers, body = caller_final(caller, front_wire, 200)
        assert FRONT_ALIAS in headers["contact"], headers
        dialog_request(caller, front_wire, "ACK", 1, headers)
        line, acknowledged, _, origin = receive(alternate)
        assert origin == front_wire and line.startswith("ACK ") and acknowledged["call-id"] == second["call-id"]
        verify_media(caller_media, alternate_media, media_destination(body), alternate_relay)
        dialog_request(caller, front_wire, "BYE", 2, headers)
        line, hangup, _, origin = receive(alternate)
        assert origin == front_wire and line.startswith("BYE ") and hangup["call-id"] == second["call-id"]
        answer(alternate, front_wire, hangup, "200 OK")
        caller_final(caller, front_wire, 200)
        deadline = time.monotonic() + 5
        while rtpengine_ng.request("list")["calls"]:
            assert time.monotonic() < deadline, "RTPengine retained calls after BYE"
            time.sleep(0.05)
        if args.nft:
            rules = subprocess.check_output([args.nft, "list", "table", "ip", "luminor_sip_lab"], text=True)
            assert len(re.findall(r"counter packets [1-9]\d* bytes", rules)) == 4, rules
            (args.out / "nft.txt").write_text(rules, encoding="utf-8")
            print("PASS: DNAT and SNAT counters advanced for both scoped SIP listeners")
    print("PASS: both listeners, isolation, native B2B retry, symmetric RTP and cleanup")


if __name__ == "__main__":
    main()
