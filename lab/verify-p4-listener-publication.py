#!/usr/bin/env python3
"""Exercise listener publication and rollback on a single installed offline guest."""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
import signal
import socket
import ssl
import struct
import subprocess
import time
from runpy import run_path


LAB = Path(__file__).resolve().parent
INSTALLED = Path("/etc/luminor/sbc/opensips.cfg")
RUNTIME = Path("/run/luminor-sbc-signaling/opensips.cfg")
MEDIA = Path("/etc/luminor/sbc/rtpengine.conf")
EXECUTOR = "luminor-sbc-deploy.service"
SIGNALING_UNIT = "luminor-sbc-signaling.service"
COLLECTOR_UNIT = "luminor-sbc-sip-trace.service"
BASE = "192.168.56.20"
NEXT = "192.168.56.21"
EXPECTED_LADDER = Counter({
    ("ingress", "in", "INVITE", None): 1, ("egress", "out", "INVITE", None): 1,
    ("egress", "in", "INVITE", 200): 1, ("ingress", "out", "INVITE", 200): 1,
    ("ingress", "in", "ACK", None): 1, ("egress", "out", "ACK", None): 1,
    ("ingress", "in", "BYE", None): 1, ("egress", "out", "BYE", None): 1,
    ("egress", "in", "BYE", 200): 1, ("ingress", "out", "BYE", 200): 1,
})


def ensure_listener(ip, out, transport, *, advertised_ip=None):
    deadline = time.monotonic() + 10
    sockets = "-Hlun" if transport == "udp" else "-Hltn"
    port = 5061 if transport == "tls" else 5060
    while True:
        actual = subprocess.check_output(["ss", sockets, f"sport = :{port}"], text=True)
        if RUNTIME.is_file() and {line.split()[3] for line in actual.splitlines()} == {f"{ip}:{port}"}:
            break
        assert time.monotonic() < deadline, f"OpenSIPS runtime or {transport} socket did not appear: {actual}"
        time.sleep(.1)
    declared = [line for line in RUNTIME.read_text().splitlines() if line.startswith(f"socket={transport}:")]
    expected = f"socket={transport}:{ip}:{port}"
    if advertised_ip:
        expected += f" as {advertised_ip}:{port}"
    assert expected in declared, declared
    (out / "listeners.txt").write_text(actual)


def ensure_bind_context(ip, transport):
    runtime = RUNTIME.read_text()
    mask = {"udp": 1, "tcp": 2, "tls": 4}[transport]
    assert f':b1:{ip}:{mask}"' in runtime, "active artifact omitted listener context"
    assert "\n# luminor-ladder-bind-context: b1\n" in runtime
    assert ":b1:" not in INSTALLED.read_text(), "launcher changed the saved revision"


def hep_endpoints(capture, protocol):
    payloads = subprocess.check_output(["tshark", "-n", "-r", str(capture), "-Y", "udp.dstport == 9060",
                                        "-T", "fields", "-e", "udp.payload"], text=True)
    for payload in payloads.splitlines():
        frame = bytes.fromhex(payload.replace(":", ""))
        assert frame[:4] == b"HEP3" and int.from_bytes(frame[4:6], "big") == len(frame)
        chunks = {}
        offset = 6
        while offset < len(frame):
            vendor, kind, length = struct.unpack_from("!HHH", frame, offset)
            assert 6 <= length <= len(frame) - offset
            if vendor == 0 and kind in (2, 3, 4, 7, 8):
                chunks[kind] = frame[offset + 6:offset + length]
            offset += length
        if chunks[2] == bytes([protocol]):
            yield (socket.inet_ntoa(chunks[3]), str(int.from_bytes(chunks[7], "big")),
                   socket.inet_ntoa(chunks[4]), str(int.from_bytes(chunks[8], "big")))


def tls_contexts(pki):
    client = ssl.create_default_context(cafile=str(pki / "ca.pem"))
    client.load_cert_chain(pki / "uac.pem", pki / "uac-key.pem")
    server = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH, cafile=str(pki / "ca.pem"))
    server.verify_mode = ssl.CERT_REQUIRED
    server.load_cert_chain(pki / "uas.pem", pki / "uas-key.pem")
    return client, server


def check_tls_hep(ip, flows, endpoints):
    assert len(flows) == 2, flows
    ingress = ("192.168.56.10", "5061", ip, "5061")
    assert ingress in flows, flows
    egress, = flows - {ingress}
    assert egress[0] == ip and egress[2:] == ("192.168.56.30", "5061") and int(egress[1]) > 5061, egress
    expected = Counter({ingress: 3, ingress[2:] + ingress[:2]: 2,
                        egress: 3, egress[2:] + egress[:2]: 2})
    assert Counter(endpoints) == expected, (endpoints, expected)


def capture_call(ip, out, call_type, sample_width, transport, *, caller_netns=None, advertised_ip=None,
                 relay_address=BASE, callee_netns=None, pki=None):
    signaling_ip = advertised_ip or ip
    capture = out / "call.pcap"
    port = 5061 if transport == "tls" else 5060
    with (out / "tcpdump.log").open("w") as log:
        capture_interface = "lo"
        capture_limits = ["-s0"]
        capture_filter = f"port {port} or udp dst port 9060" if transport != "udp" else "udp port 5060"
        if transport == "tls":
            capture_filter = "tcp port 5061 or udp"
        if caller_netns:
            capture_interface = "any"
            capture_limits = ["-B", "4096", "-s", "8192"]
            capture_filter = "udp and (port 5060 or port 41000 or port 41001 or dst port 9060)"
            if callee_netns:
                capture_filter = "udp and (port 5060 or portrange 20000-20199 or dst port 9060)"
        monitor = subprocess.Popen(["tcpdump", "--immediate-mode", "-ni", capture_interface, "-U", *capture_limits,
                                    "-w", str(capture), capture_filter], stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 4
            while "listening on" not in (out / "tcpdump.log").read_text():
                assert monitor.poll() is None and time.monotonic() < deadline, "tcpdump did not start"
                time.sleep(.05)
            with ExitStack() as stack:
                options = {"tls_contexts": tls_contexts(pki)} if transport == "tls" else {}
                call = call_type(stack, signaling=(signaling_ip, port), relay_address=relay_address, transport=transport,
                                 caller_netns=caller_netns, callee_signaling=(ip, port), callee_netns=callee_netns,
                                 **options)
                call.setup()
                if transport == "tls":
                    versions = [leg.sip.connection.version() for leg in call.legs]
                    assert all(version in ("TLSv1.2", "TLSv1.3") for version in versions), versions
                    (out / "tls-versions.json").write_text(json.dumps(versions) + "\n")
                if caller_netns:
                    attempts = 3 if callee_netns else 1
                    for attempt in range(1, attempts + 1):
                        try:
                            call.sample("nat-learning")
                        except TimeoutError:
                            if attempt == attempts:
                                raise
                        else:
                            break
                    if callee_netns:
                        (out / "nat-learning.json").write_text(json.dumps({"attempts": attempt}) + "\n")
                call.sample("listener-publication")
                received = call.received["listener-publication"]
                assert received == [sample_width, sample_width], received
                (out / "rtp-samples.json").write_text(json.dumps(received) + "\n")
                call.finish()
        finally:
            if monitor.poll() is None:
                monitor.send_signal(signal.SIGINT)
            monitor.wait(timeout=5)
    assert "0 packets dropped by kernel" in (out / "tcpdump.log").read_text().splitlines()
    if transport == "tls":
        hellos = subprocess.check_output([
            "tshark", "-n", "-r", str(capture), "-d", "tcp.port==5061,tls", "-Y", "tls.handshake.type == 1",
            "-T", "fields", "-e", "ip.src", "-e", "tcp.srcport", "-e", "ip.dst", "-e", "tcp.dstport",
        ], text=True)
        flows = {tuple(line.split("\t")) for line in hellos.splitlines()}
        hep = list(hep_endpoints(capture, 22))
        check_tls_hep(ip, flows, hep)
        (out / "tls-client-hellos.tsv").write_text(hellos)
        (out / "hep-tls-endpoints.tsv").write_text("".join("\t".join(row) + "\n" for row in hep))
        return
    fields = subprocess.check_output(["tshark", "-n", "-r", str(capture), "-Y",
                                      'sip.Method == "INVITE" && ip.src == 192.168.56.10',
                                      "-T", "fields", "-e", "ip.dst", "-e", "sip.r-uri.host"], text=True)
    assert set(fields.splitlines()) == {f"{ip}\t{signaling_ip}"}, fields
    (out / "invite-target.tsv").write_text(fields)
    if transport == "tcp":
        tcp = subprocess.check_output(["tshark", "-n", "-r", str(capture), "-Y",
                                       'tcp && sip && ip.addr == 192.168.56.30', "-T", "fields",
                                       "-e", "ip.src", "-e", "tcp.srcport", "-e", "ip.dst", "-e", "tcp.dstport",
                                       "-e", "sip.CSeq.method", "-e", "sip.Status-Code"], text=True)
        rows = [line.split("\t") for line in tcp.splitlines()]
        assert {(src, dst, method, status) for src, _, dst, _, method, status in rows} == {
            (ip, "192.168.56.30", "INVITE", ""), ("192.168.56.30", ip, "INVITE", "200"),
            (ip, "192.168.56.30", "ACK", ""), (ip, "192.168.56.30", "BYE", ""),
            ("192.168.56.30", ip, "BYE", "200"),
        }, rows
        (out / "tcp-dialog.tsv").write_text(tcp)
        hep = Counter(row for row in hep_endpoints(capture, 6) if "192.168.56.30" in (row[0], row[2]))
        assert hep == Counter(tuple(row[:4]) for row in rows), hep
        assert any(src == ip and int(port) > 5061 for src, port, _, _ in hep), hep
        (out / "hep-tcp-endpoints.tsv").write_text("".join("\t".join(row) + f"\t{count}\n"
                                                           for row, count in sorted(hep.items())))


def trace_ids(api, token):
    return {trace["id"] for trace in api("GET", "sip-traces", 200, token=token)["traces"]}


def collect_ladder(api, token, seen, out, diagnostic_transport=None):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        added = trace_ids(api, token) - seen
        assert len(added) <= 1, "expected a single Ladder trace for the call"
        if added:
            detail = api("GET", f"sip-traces/{next(iter(added))}/export", 200, token=token)
            messages = detail["messages"]
            completed = sum(row["method"] == "BYE" and row["status"] == 200 for row in messages)
            if completed == 2:
                if diagnostic_transport:
                    assert all(row.get("diagnostic", {}).get("transport") == diagnostic_transport and
                               row["diagnostic"]["sip_bytes"] > 0 for row in messages), messages
                summary = {"partial": detail["trace"]["partial"], "directions": Counter(row["direction"] for row in messages),
                           "messages": [{key: row[key] for key in ("leg", "direction", "method", "status")} for row in messages]}
                if diagnostic_transport:
                    summary["diagnostic_transports"] = [row["diagnostic"]["transport"] for row in messages]
                (out / "ladder.json").write_text(json.dumps(summary, indent=2) + "\n")
                return summary
        time.sleep(.2)
    raise RuntimeError("Ladder did not record both BYE completions")


def ensure_ladder_directions(result):
    assert result["partial"] is False, result
    assert Counter(tuple(row[key] for key in ("leg", "direction", "method", "status"))
                   for row in result["messages"]) == EXPECTED_LADDER, result


def run(profile_path, out, expect_switch, transport, pki=None, diagnostic_transport=None):
    assert {item.name for item in Path("/sys/class/net").iterdir()} == {"lo"}, "isolated guest required"
    sip = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
    deploy = run_path(str(LAB / "check-routing-v2-deploy.py"))
    api, draft, publish = (deploy[key] for key in ("call", "draft", "publish"))
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    assert profile["listener"] == BASE
    assert "pbx" in profile["observability"]["sip_ladder_trunks"]
    if transport != "udp":
        for trunk in profile["trunks"]:
            trunk["transport"] = transport
            if transport == "tls":
                trunk["port"] = 5061
    if transport == "tls":
        profile["tls"] = {
            "certificate": str(pki / "sbc.pem"), "private_key": str(pki / "sbc-key.pem"),
            "ingress_ca": str(pki / "ca.pem"), "egress_ca": str(pki / "ca.pem"),
        }
    media = MEDIA.read_bytes()
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = api("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    try:
        collector = ["systemctl", "show", "--property=MainPID", "--value", COLLECTOR_UNIT]
        initial_pid = int(subprocess.check_output(collector, text=True))
        assert initial_pid > 0, "Ladder collector inactive before publishing"
        active = api("GET", "config/deployments", 200, token=token)["active"]
        baseline = draft(profile, "Listener de referência em bancada", token)
        switched = draft({**profile, "listener": NEXT}, "Segundo listener em bancada", token)
        observed = {}
        for name, ip, operation, revision in (
            ("baseline", BASE, "publish", baseline),
            ("switched", NEXT, "publish", switched),
            ("restored", BASE, "rollback", baseline),
        ):
            stage = out / name
            stage.mkdir()
            active = publish(operation, revision, active, EXECUTOR, INSTALLED, token)
            ensure_listener(ip, stage, transport)
            assert MEDIA.read_bytes() == media, "published listener changed the RTPengine configuration"
            assert int(subprocess.check_output(collector, text=True)) == initial_pid, "publishing restarted the Ladder collector"
            seen = trace_ids(api, token)
            capture_call(ip, stage, sip["Call"], sip["WIDTH"], transport, pki=pki)
            observed[name] = collect_ladder(api, token, seen, stage, diagnostic_transport)
            if expect_switch == "classified":
                ensure_bind_context(ip, transport)
        for name, result in observed.items():
            unknown = name == "switched" and expect_switch == "unknown"
            if unknown:
                assert result["partial"] and set(result["directions"]) == {"unknown"}, (name, result)
            else:
                ensure_ladder_directions(result)
        if expect_switch == "classified":
            stage = out / "restarted"
            stage.mkdir()
            publish("publish", switched, active, EXECUTOR, INSTALLED, token)
            subprocess.run(["systemctl", "stop", SIGNALING_UNIT, COLLECTOR_UNIT], check=True)
            assert int(subprocess.check_output(collector, text=True)) == 0
            subprocess.run(["systemctl", "start", SIGNALING_UNIT], check=True)
            new_pid = int(subprocess.check_output(collector, text=True))
            assert new_pid > 0 and new_pid != initial_pid
            assert Path("/run/luminor-sbc-sip-trace/listener-context").read_text() == f"b1 {new_pid}\n"
            ensure_listener(NEXT, stage, transport)
            ensure_bind_context(NEXT, transport)
            assert MEDIA.read_bytes() == media
            seen = trace_ids(api, token)
            capture_call(NEXT, stage, sip["Call"], sip["WIDTH"], transport, pki=pki)
            result = collect_ladder(api, token, seen, stage, diagnostic_transport)
            ensure_ladder_directions(result)
            (stage / "collector-pid.txt").write_text(f"{new_pid}\n")
        print("P4_LISTENER_PUBLICATION=PASS", flush=True)
        (out / "collector-pid.txt").write_text(f"{initial_pid}\n")
    finally:
        api("POST", "auth/logout", 204, token=token)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--expect-switch", choices=("unknown", "classified"), required=True)
    parser.add_argument("--transport", choices=("udp", "tcp", "tls"), default="udp")
    parser.add_argument("--pki", type=Path, help="absolute path to the temporary TLS fixture PKI")
    parser.add_argument("--diagnostic-tls", action="store_true", help="expect TLS diagnostics in the Ladder API")
    args = parser.parse_args()
    if args.transport == "tls" and (args.pki is None or not args.pki.is_absolute()):
        parser.error("--transport tls requires an absolute --pki path")
    if args.transport == "tls" and args.expect_switch != "classified":
        parser.error("--transport tls requires --expect-switch classified")
    if args.transport != "tls" and args.pki is not None:
        parser.error("--pki requires --transport tls")
    if args.diagnostic_tls and args.transport != "tls":
        parser.error("--diagnostic-tls requires --transport tls")
    run(args.profile, args.output, args.expect_switch, args.transport, args.pki,
        "tls" if args.diagnostic_tls else None)
