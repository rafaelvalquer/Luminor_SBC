"""Verify named TCP and TLS SIP listeners on an isolated Linux network namespace."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from runpy import run_path
import select
import socket
import ssl
import subprocess
import sys
import time

from rtpengine_ng import request as ng
from sip_cancel import wire


LAB = Path(__file__).resolve().parent
COMMON = run_path(str(LAB / "verify-named-sip-listeners.py"))
FRONT = COMMON["FRONT"]
REAR = COMMON["REAR"]
CALLER = COMMON["CALLER"][0]
BRANCH = COMMON["SECOND_CALLER"][0]
PRIMARY = COMMON["PRIMARY"][0]
ALTERNATE = COMMON["ALTERNATE"][0]
FRONT_ALIAS = COMMON["FRONT_ALIAS"]
REAR_ALIAS = COMMON["REAR_ALIAS"]


class Channel:
    def __init__(self, sock):
        self.sock = sock
        self.pending = bytearray()

    def read(self, method=None, *, status=None):
        while True:
            end = self.pending.find(b"\r\n\r\n")
            if end >= 0:
                start, *lines = self.pending[:end].decode("ascii").split("\r\n")
                fields = {key.lower(): value.strip()
                          for key, value in (line.split(":", 1) for line in lines)}
                count = int(fields["content-length"])
                boundary = end + 4 + count
                if len(self.pending) >= boundary:
                    body = self.pending[end + 4:boundary].decode("ascii")
                    del self.pending[:boundary]
                    print(f"{self.sock.getpeername()} -> {self.sock.getsockname()} {start}", flush=True)
                    if status is not None and start.startswith("SIP/2.0 100 "):
                        continue
                    if status is not None:
                        assert start.startswith(f"SIP/2.0 {status} "), start
                    else:
                        assert method is None or start.startswith(f"{method} "), start
                    return fields, body
            data = self.sock.recv(16384)
            assert data and len(self.pending) < 65536, "incomplete SIP frame"
            self.pending.extend(data)

    def send(self, fields, body=""):
        if body:
            fields = [*fields, "Content-Type: application/sdp"]
        self.sock.sendall(wire(fields, body))


def open_client(stack, source, target, context=None):
    conn = stack.enter_context(socket.create_connection(target, timeout=5, source_address=(source, 0)))
    if context:
        conn = stack.enter_context(context.wrap_socket(conn, server_hostname="sbc"))
        prove_identity(conn, "sbc")
    return Channel(conn)


def listener(stack, ip, port):
    server = stack.enter_context(socket.socket())
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((ip, port))
    server.listen(4)
    server.settimeout(5)
    return server


def accept(stack, server, source, context):
    conn, remote = server.accept()
    stack.enter_context(conn)
    assert remote[0] == source[0], (remote, source)
    conn.settimeout(5)
    if context:
        conn = stack.enter_context(context.wrap_socket(conn, server_side=True))
        prove_identity(conn, "sbc")
    print(f"connection {remote} -> {conn.getsockname()} (configured socket {source})", flush=True)
    return Channel(conn)


def prove_identity(socket, name):
    cert = socket.getpeercert()
    common_name = [value for entry in cert["subject"] for key, value in entry if key == "commonName"]
    assert common_name == [name], common_name
    print(f"{socket.version()} {socket.cipher()[0]} peer={name} sha256="
          f"{sha256(socket.getpeercert(binary_form=True)).hexdigest()}", flush=True)


def generate_pki(out):
    out.mkdir(mode=0o700)
    for side, peers in (("sbc", ["sbc"]), ("ingress", ["pbx", "branch"]), ("egress", ["primary", "alternate"])):
        directory = out / side
        directory.mkdir(mode=0o700)
        subprocess.run(["bash", LAB / "generate-tls-lab-pki.sh", directory, f"NamedLab-{side}", *peers],
                       check=True)


def context(out, side, name, purpose, *, export_certificate=True):
    ssl_context = ssl.create_default_context(purpose, cafile=str(out / "sbc/ca.pem"))
    if export_certificate:
        directory = out / side
        ssl_context.load_cert_chain(directory / f"{name}.pem", directory / f"{name}-key.pem")
    ssl_context.verify_mode = ssl.CERT_REQUIRED
    return ssl_context


def reject_unknown_ingress(stack, target, tls_context):
    try:
        channel = open_client(stack, CALLER, target, tls_context)
        channel.sock.recv(4096)
    except ssl.SSLError as error:
        assert error.reason in {"TLSV13_ALERT_CERTIFICATE_REQUIRED", "SSLV3_ALERT_HANDSHAKE_FAILURE",
                                "TLSV1_ALERT_UNKNOWN_CA", "SSLV3_ALERT_BAD_CERTIFICATE"}, error
        print(f"TLS client certificate rejected by {target}: {error.reason}", flush=True)
    else:
        raise AssertionError("listener did not reject an untrusted client")


def send_request(channel, method, uri, transport, fields, call, *, seq=1, body="", branch=None, contact_port=None):
    ip, port = channel.sock.getsockname()
    branch = branch or f"z9hG4bK-{call}-{seq}-{method}"
    from_uri, to_uri = fields
    contact_params = ";transport=tcp" if transport == "tcp" else ""
    channel.send([f"{method} {uri} SIP/2.0",
                  f"Via: SIP/2.0/{transport.upper()} {ip}:{port};branch={branch};rport",
                  "Max-Forwards: 70", f"From: {from_uri}", f"To: {to_uri}",
                  f"Call-ID: {call}", f"CSeq: {seq} {method}",
                  f"Contact: <{uri.split(':', 1)[0]}:peer@{ip}:{contact_port or port}{contact_params}>"], body)


def reply(channel, fields, status, uri, *, body=""):
    response = [f"SIP/2.0 {status}", *(f"{key}: {fields[key]}" for key in ("via", "from", "call-id", "cseq"))]
    to_uri = fields["to"]
    response.extend([f"To: {to_uri if ';tag=' in to_uri else to_uri + ';tag=peer'}", f"Contact: <{uri}>"])
    channel.send(response, body)


def destination(fields):
    return re.search(r"<(sips?:[^>]+)>", fields["contact"])[1]


def wait_cleanup(out, event):
    deadline = time.monotonic() + 14
    while time.monotonic() < deadline:
        calls = ng("list")["calls"]
        if not calls:
            (out / f"sessions-after-{event}.json").write_text(json.dumps({"calls": calls}), encoding="utf-8")
            print(f"RTPengine active sessions after {event}: {len(calls)}", flush=True)
            return
        time.sleep(0.2)
    raise AssertionError(f"media sessions remained active: {calls}")


def options(channel, domain, scheme, transport, status, label):
    uri = f"{scheme}:7000@{domain}"
    send_request(channel, "OPTIONS", uri, transport, (f"<{scheme}:pbx@{CALLER}>;tag=options", f"<{uri}>"), label)
    channel.read(status=status)


def call(stack, caller, primary, alternate, contexts, transport, scheme, label, *, drop_caller=False, proxy_route=False):
    primary_ctx, alternate_ctx = contexts
    uri = f"{scheme}:7000@{FRONT_ALIAS}"
    origin = f"<{scheme}:pbx@{CALLER}>;tag={label}"
    send_request(caller, "INVITE", uri, transport, (origin, f"<{uri}>"), label,
                 body=COMMON["wire_sdp"](CALLER), contact_port=5061 if drop_caller else None)
    first = accept(stack, primary, REAR, primary_ctx)
    first_invite, first_body = first.read("INVITE")
    if proxy_route:
        assert first_invite.get("route") == f"<sip:{PRIMARY}:{primary.getsockname()[1]};transport=tcp;lr>"
    assert REAR_ALIAS in first_invite["via"] and REAR_ALIAS in first_invite["contact"], first_invite
    print(f"Via {first_invite['via']} | Contact {first_invite['contact']}", flush=True)
    COMMON["media_destination"](first_body)
    reply(first, first_invite, "503 Service Unavailable", f"{scheme}:primary@{primary.getsockname()[0]}:{primary.getsockname()[1]}")
    second = accept(stack, alternate, FRONT, alternate_ctx)
    second_invite, second_body = second.read("INVITE")
    if proxy_route:
        assert second_invite.get("route") == f"<sip:{ALTERNATE}:{alternate.getsockname()[1]};transport=tcp;lr>"
    assert FRONT_ALIAS in second_invite["via"] and FRONT_ALIAS in second_invite["contact"], second_invite
    print(f"Via {second_invite['via']} | Contact {second_invite['contact']}", flush=True)
    assert len({first_invite["call-id"], second_invite["call-id"], label}) == 3
    alt_relay = COMMON["media_destination"](second_body)
    ack, _ = first.read("ACK")
    assert first_invite["call-id"] == ack["call-id"]
    if proxy_route:
        assert ack.get("route") == first_invite["route"]
    alt_uri = f"{scheme}:alternate@{alternate.getsockname()[0]}:{alternate.getsockname()[1]}"
    if transport == "tcp":
        alt_uri += ";transport=tcp"
    reply(second, second_invite, "200 OK", alt_uri, body=COMMON["wire_sdp"](ALTERNATE))
    final, final_body = caller.read(status=200)
    assert final["call-id"] == label and FRONT_ALIAS in final["contact"], final
    caller_relay = COMMON["media_destination"](final_body)
    caller_identity = (final["from"], final["to"])
    send_request(caller, "ACK", destination(final), transport, caller_identity, label)
    ack, _ = second.read("ACK")
    assert second_invite["call-id"] == ack["call-id"]
    if proxy_route:
        assert "route" not in ack
    with ExitStack() as media:
        caller_rtp = COMMON["endpoint"](media, (CALLER, 30000))
        alternate_rtp = COMMON["endpoint"](media, (ALTERNATE, 30000))
        COMMON["verify_media"](caller_rtp, alternate_rtp, caller_relay, alt_relay)
    if drop_caller:
        caller.sock.shutdown(socket.SHUT_RDWR)
        caller.sock.close()
        return second, second_invite, final
    send_request(caller, "BYE", destination(final), transport, caller_identity, label, seq=2)
    bye, _ = second.read("BYE")
    assert second_invite["call-id"] == bye["call-id"]
    if proxy_route:
        assert "route" not in bye
    reply(second, bye, "200 OK", alt_uri)
    caller.read(status=200)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--transport", required=True, choices=("tcp", "tls"))
    parser.add_argument("--opensips", required=True)
    parser.add_argument("--modules", required=True)
    parser.add_argument("--rtpengine", required=True)
    parser.add_argument("--proxy-route", action="store_true")
    args = parser.parse_args()
    if args.proxy_route and args.transport != "tcp":
        parser.error("--proxy-route requires TCP")
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run via unshare --net")
    interfaces = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(interfaces) != 1 or interfaces[0]["ifname"] != "lo" or "UP" in interfaces[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out = args.out.resolve()
    args.out.mkdir()
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for ip in (FRONT[0], REAR[0], CALLER, BRANCH, PRIMARY, ALTERNATE):
        subprocess.run(["ip", "address", "add", f"{ip}/32", "dev", "lo"], check=True)
    profile = COMMON["profile"]()
    transport = args.transport
    tls = transport == "tls"
    scheme = "sips" if tls else "sip"
    port = 5061 if tls else 5060
    for row in profile["sip_listeners"].values():
        row["transport"] = transport
    for row in profile["trunks"]:
        row.update(transport=transport, port=port)
        if args.proxy_route and row["direction"] == "outbound":
            row["include_proxy_route"] = True
    client_ctx = branch_ctx = primary_ctx = alternate_ctx = None
    pki = args.out / "pki"
    if tls:
        generate_pki(pki)
        profile["trunks"][0]["reuse_tls_flow"] = True
        profile["tls"] = {"certificate": str(pki / "sbc/sbc.pem"), "private_key": str(pki / "sbc/sbc-key.pem"),
                          "ingress_ca": str(pki / "ingress/ca.pem"), "egress_ca": str(pki / "egress/ca.pem")}
        client_ctx = context(pki, "ingress", "pbx", ssl.Purpose.SERVER_AUTH)
        branch_ctx = context(pki, "ingress", "branch", ssl.Purpose.SERVER_AUTH)
        primary_ctx = context(pki, "egress", "primary", ssl.Purpose.CLIENT_AUTH)
        alternate_ctx = context(pki, "egress", "alternate", ssl.Purpose.CLIENT_AUTH)
    source, config = args.out / "profile.json", args.out / "opensips.cfg"
    source.write_text(json.dumps(profile), encoding="utf-8")
    compiler = LAB.parent / "engines/opensips/compile-trunks.py"
    subprocess.run([sys.executable, compiler, source, "--out", config], check=True)
    config.write_text(f'mpath="{args.modules}"\n' + config.read_text(), encoding="utf-8")
    with (args.out / "opensips-check.log").open("xb") as log:
        subprocess.run([args.opensips, "-C", "-f", config], stdout=log, stderr=log, check=True)
    start = COMMON["start"]
    with ExitStack() as stack:
        rtp = start(stack, [args.rtpengine, "--foreground", "--table=-1", f"--interface={FRONT[0]}",
                            "--listen-ng=127.0.0.1:2223", "--port-min=20000", "--port-max=20999",
                            "--delete-delay=0", "--timeout=5", "--silent-timeout=5", "--log-stderr"],
                    args.out / "rtpengine.log")
        COMMON["wait_for_ng"](rtp)
        sip = start(stack, [args.opensips, "-F", "-f", config], args.out / "opensips.log")
        capture = start(stack, ["tcpdump", "--immediate-mode", "-ni", "lo", "-U",
                                "-w", str(args.out / "stream.pcap"), "tcp"],
                        args.out / "tcpdump.log")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            listeners = subprocess.check_output(["ss", "-Hltn"], text=True)
            if (all(f"{ip}:{number}" in listeners for ip, number in (FRONT, REAR))
                    and "listening on lo" in (args.out / "tcpdump.log").read_text()):
                break
            assert sip.poll() is None and capture.poll() is None
            time.sleep(0.05)
        else:
            raise AssertionError("named sockets did not start")
        (args.out / "listeners.txt").write_text(listeners, encoding="utf-8")
        if tls:
            no_cert = context(pki, "ingress", "pbx", ssl.Purpose.SERVER_AUTH, export_certificate=False)
            reject_unknown_ingress(stack, FRONT, no_cert)
            reject_unknown_ingress(stack, REAR, no_cert)
            reject_unknown_ingress(stack, FRONT, context(pki, "egress", "primary", ssl.Purpose.SERVER_AUTH))
        caller = open_client(stack, CALLER, FRONT, client_ctx)
        wrong = open_client(stack, CALLER, REAR, client_ctx)
        other = open_client(stack, BRANCH, REAR, branch_ctx)
        options(caller, FRONT_ALIAS, scheme, transport, 200, "front-ok")
        options(other, REAR_ALIAS, scheme, transport, 200, "rear-ok")
        options(wrong, REAR_ALIAS, scheme, transport, 403, "wrong-socket")
        options(caller, REAR_ALIAS, scheme, transport, 404, "wrong-alias")
        with ExitStack() as calls:
            call(calls, caller, listener(calls, PRIMARY, port), listener(calls, ALTERNATE, port),
                 (primary_ctx, alternate_ctx), transport, scheme, f"{transport}-bye", proxy_route=args.proxy_route)
        wait_cleanup(args.out, "bye")
        if tls:
            with ExitStack() as calls:
                primary, alternate = listener(calls, PRIMARY, port), listener(calls, ALTERNATE, port)
                guard = listener(calls, CALLER, port)
                last, invite, old_dialog = call(calls, caller, primary, alternate, (primary_ctx, alternate_ctx),
                                                transport, scheme, "tls-loss", drop_caller=True)
                replacement = open_client(calls, CALLER, FRONT, client_ctx)
                options(replacement, FRONT_ALIAS, scheme, transport, 200, "replacement-ok")
                send_request(replacement, "BYE", destination(old_dialog), transport,
                             (old_dialog["from"], old_dialog["to"]), old_dialog["call-id"], seq=2)
                replacement.read(status=481)
                reversed_legs = (invite["to"] + ";tag=peer", invite["from"])
                branch_id = "z9hG4bK-named-tls-lost"
                send_request(last, "INVITE", destination(invite), transport, reversed_legs, invite["call-id"],
                             seq=50, body=COMMON["wire_sdp"](ALTERNATE), branch=branch_id)
                rejected, body = last.read(status=503)
                assert not body and rejected["cseq"] == "50 INVITE"
                send_request(last, "ACK", destination(invite), transport, reversed_legs, invite["call-id"],
                             seq=50, branch=branch_id)
                available, _, _ = select.select([guard, replacement.sock], [], [], 0.25)
                assert not available, "pinned dialog used another TLS connection"
                wait_cleanup(args.out, "loss")
                print("PASS: pinned loss rejects reverse re-INVITE, never sends on replacement and drains RTP", flush=True)
    assert (args.out / "stream.pcap").stat().st_size > 24, "packet capture is empty"
    assert re.search(r"(?m)^0 packets dropped by kernel$", (args.out / "tcpdump.log").read_text()), "packet loss in capture"
    print(f"PASS: named {transport.upper()} listeners, ACL, failover, RTP and cleanup")


if __name__ == "__main__":
    main()
