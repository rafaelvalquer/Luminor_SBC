"""Valida o inventário SIP pela interface Unix e por dois endpoints de loopback.

Execute com Python 3, uma árvore compilada do OpenSIPS 3.6.10 e um diretório de
saída novo. Os módulos de sinalização devem ter sido compilados nessa árvore.
O ensaio registra o resultado em result.json e os logs de execução em engine.log.
"""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess

import time
import uuid

LAB = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("listeners", LAB / "verify-named-sip-listeners.py")
sip = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sip)
METHOD = "luminor_sip_sessions_page"


def rpc(endpoint, method, params):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.settimeout(2)
        client.bind("\0luminor-inventory-test-" + uuid.uuid4().hex)
        client.connect(str(endpoint))
        client.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode())
        packet = client.recv(65536)
    assert len(packet) < 65457
    message = json.loads(packet)
    assert message["id"] == 1 and message["jsonrpc"] == "2.0"
    return message


def collect(endpoint, limit=2):
    rows, pages, cursor = [], [], ""
    while True:
        params = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        message = rpc(endpoint, METHOD, params)
        page = message["result"]
        assert page["version"] == 1 and len(page["legs"]) <= limit, message
        rows.extend(page["legs"])
        cursor = page["next_cursor"]
        pages.append(page)
        if not cursor:
            return rows, pages
        assert len(pages) < 100 and re.fullmatch(r"[a-zA-Z0-9._~-]{1,192}", cursor)


def until(endpoint, condition, limit=2):
    deadline = time.monotonic() + 3
    while True:
        rows, pages = collect(endpoint, limit)
        if condition(rows):
            return rows, pages
        if time.monotonic() >= deadline:
            raise AssertionError(rows)
        time.sleep(.025)


def udp():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(3)
    return sock


def receive(sock, prefix):
    for _ in range(32):
        start, headers, body, source = sip.receive(sock)
        if start.startswith(prefix):
            return headers, source
    raise AssertionError(prefix)


def tag(value):
    return value.split(";tag=")[1].split(";")[0]


def in_dialog(sock, sbc, headers, method, cseq, body="", branch=None):
    uri = re.search(r"<([^>]+)>", headers["contact"]).group(1)
    host, port = sock.getsockname()
    branch = branch or uuid.uuid4().hex
    sip.send(sock, sbc, [f"{method} {uri} SIP/2.0",
             f"Via: SIP/2.0/UDP {host}:{port};branch=z9hG4bK-{branch};rport",
             "Max-Forwards: 70", "From: " + headers["from"], "To: " + headers["to"],
             "Call-ID: " + headers["call-id"], f"CSeq: {cseq} {method}",
             f"Contact: <sip:6000@{host}:{port}>"], body)


def handle_calls(endpoint, sbc, caller, callee, with_routes):
    domain = "%s:%s" % sbc
    body = sip.wire_sdp("127.0.0.1")
    waiting = []
    for i in range(6):
        call = f"native-inventory-{i}"
        if i:
            sip.request(caller, sbc, "INVITE", domain, call, body)
        else:
            host, port = caller.getsockname()
            private_uri = f"sip:private-user:lab-secret@{host};transport=udp?Subject=lab-query"
            sip.send(caller, sbc, [f"INVITE sip:7000@{domain} SIP/2.0",
                     f"Via: SIP/2.0/UDP {host}:{port};branch=z9hG4bK-{call};rport",
                     "Max-Forwards: 70", f"From: <{private_uri}>;tag=caller-{call}",
                     f"To: <sip:7000@{domain}>", f"Call-ID: {call}@lab.invalid", "CSeq: 1 INVITE",
                     f"Contact: <sip:6000@{host}:{port}>"], body)
        outgoing, address = receive(callee, "INVITE ")
        pub = f"remote-{i}"
        outgoing["to"] += ";tag=" + pub
        sip.answer(callee, address, outgoing, "180 Ringing")
        ingress, _ = receive(caller, "SIP/2.0 180")
        assert ingress["call-id"] == call + "@lab.invalid"
        waiting.append((outgoing, ingress, address))
    rows, pages = until(endpoint, lambda r: len(r) == 12, 1)
    assert len(pages) >= len(rows)
    projected = next(row for row in rows if row["call_id"] == "native-inventory-0@lab.invalid")
    assert projected["from_uri"] == "sip:private-user@127.0.0.1"
    assert all(secret not in json.dumps(pages) for secret in ["lab-secret", "lab-query"])
    keys = set()
    for index, (out, inc, _) in enumerate(waiting):
        assert out["call-id"] != inc["call-id"]
        pair = [next(row for row in rows if row["call_id"] == hdr["call-id"]) for hdr in (inc, out)]
        assert [row["direction"] for row in pair] == ["ingress", "egress"]
        assert pair[0]["call_key"] == pair[1]["call_key"]
        keys.add(pair[0]["call_key"])
        for row, hdr in zip(pair, (inc, out)):
            assert row["state"] == "early" and row["from_tag"] == tag(hdr["from"]), (row, hdr)
            assert row["to_tag"] == tag(hdr["to"]), (row, hdr)
            assert type(row["age_seconds"]) is int and row["age_seconds"] >= 0
            if with_routes:
                assert row["route"] == ("first-policy" if index == 0 else "second-policy")
            else:
                assert "route" not in row
        if with_routes:
            assert pair[1]["target_uri"] == "sip:7000@%s:%s" % callee.getsockname()
    assert len(keys) == len(waiting)
    # Two early To-tags on the same client entity form distinct SIP early dialogs.
    first, _, address = waiting[0]
    branch = dict(first, to=first["to"].replace(";tag=remote-0", ";tag=fork-0"))
    sip.answer(callee, address, branch, "183 Session Progress", body)
    until(endpoint, lambda r: {row["to_tag"] for row in r if row["call_id"] == first["call-id"]}
          == {"remote-0", "fork-0"}, 1)
    time.sleep(1.1)
    for outgoing, ingress, address in waiting:
        sip.answer(callee, address, outgoing, "200 OK", body)
        final, _ = receive(caller, "SIP/2.0 200")
        assert final["call-id"] == ingress["call-id"]
        in_dialog(caller, sbc, final, "ACK", 1)
        ack, _ = receive(callee, "ACK ")
        assert ack["call-id"] == outgoing["call-id"]
        ingress.update(final)
    confirmed, _ = until(endpoint, lambda r: len(r) == 12 and
                         all(row["state"] == "confirmed" and row["age_seconds"] >= 1 for row in r))
    if with_routes:
        assert {(r["call_id"], r["route"], r.get("target_uri")) for r in confirmed} == {
            (r["call_id"], r["route"], r.get("target_uri")) for r in rows}
    outgoing, ingress, _ = waiting[0]
    branch = uuid.uuid4().hex
    in_dialog(caller, sbc, ingress, "INVITE", 2, body, branch=branch)
    reinvite, address = receive(callee, "INVITE ")
    assert reinvite["call-id"] == outgoing["call-id"] and tag(reinvite["to"]) == tag(outgoing["to"])
    sip.answer(callee, address, reinvite, "488 Not Acceptable Here")
    rejected, _ = receive(caller, "SIP/2.0 488")
    assert rejected["call-id"] == ingress["call-id"]
    in_dialog(caller, sbc, ingress, "ACK", 2, branch=branch)
    ack, _ = receive(callee, "ACK ")
    assert ack["call-id"] == outgoing["call-id"]
    until(endpoint, lambda r: len(r) == 12 and all(row["state"] == "confirmed" and row["age_seconds"] >= 1 for row in r))
    _, active_pages = collect(endpoint, 1)
    for i, (outgoing, ingress, _) in enumerate(waiting):
        source, target, outgoing_call = caller, callee, outgoing["call-id"]
        source_headers = ingress
        if i % 2:
            source, target, outgoing_call = callee, caller, ingress["call-id"]
            source_headers = dict(outgoing)
            source_headers["from"], source_headers["to"] = outgoing["to"], outgoing["from"]
        in_dialog(source, sbc, source_headers, "BYE", 3)
        bye, address = receive(target, "BYE ")
        assert bye["call-id"] == outgoing_call
        sip.answer(target, address, bye, "200 OK")
        final, _ = receive(source, "SIP/2.0 200")
        assert final["call-id"] == source_headers["call-id"] and final["cseq"] == "3 BYE"
    until(endpoint, lambda r: not r)
    assert any(rpc(endpoint, METHOD, {"limit": 1, "cursor": p["next_cursor"]})
               .get("error", {}).get("code") == 409 for p in active_pages if p["next_cursor"])
    return len(waiting)


def handle_retry(endpoint, sbc, caller, callee, alternate):
    body = sip.wire_sdp("127.0.0.1")
    sip.request(caller, sbc, "INVITE", "%s:%s" % sbc, "inventory-retry", body)
    primary, address = receive(callee, "INVITE ")
    rows, _ = until(endpoint, lambda r: len(r) == 2)
    primary_leg = next(r for r in rows if r["call_id"] == primary["call-id"])
    assert primary_leg["target_uri"] == "sip:7000@%s:%s" % callee.getsockname()
    assert all(r["route"] == "retry-policy" for r in rows)

    primary["to"] += ";tag=retry-primary"
    sip.answer(callee, address, primary, "503 Service Unavailable")
    ack, _ = receive(callee, "ACK ")
    assert ack["call-id"] == primary["call-id"]
    start, replacement, _, address = sip.receive(alternate)
    assert start == "INVITE sip:7000@logical.invalid SIP/2.0"
    assert replacement["call-id"] != primary["call-id"]
    alternate_uri = "sip:%s:%s" % alternate.getsockname()
    rows, _ = until(endpoint, lambda r: len(r) == 2 and
                    {row["call_id"] for row in r} ==
                    {"inventory-retry@lab.invalid", replacement["call-id"]})
    alternate_leg = next(r for r in rows if r["direction"] == "egress")
    assert all(r["route"] == "retry-policy" and r["call_key"] == primary_leg["call_key"] for r in rows)
    assert alternate_leg["target_uri"] == alternate_uri

    replacement["to"] += ";tag=retry-alternate"
    sip.answer(alternate, address, replacement, "200 OK", body)
    final, _ = receive(caller, "SIP/2.0 200")
    in_dialog(caller, sbc, final, "ACK", 1)
    ack, _ = receive(alternate, "ACK ")
    assert ack["call-id"] == replacement["call-id"]
    rows, _ = until(endpoint, lambda r: len(r) == 2 and all(row["state"] == "confirmed" for row in r))
    assert all(r["route"] == "retry-policy" and r["call_key"] == primary_leg["call_key"] for r in rows)
    assert next(r for r in rows if r["direction"] == "egress")["target_uri"] == alternate_uri

    in_dialog(caller, sbc, final, "BYE", 2)
    bye, address = receive(alternate, "BYE ")
    assert bye["call-id"] == replacement["call-id"]
    sip.answer(alternate, address, bye, "200 OK")
    response, _ = receive(caller, "SIP/2.0 200")
    assert response["call-id"] == final["call-id"] and response["cseq"] == "2 BYE"
    until(endpoint, lambda r: not r)


def configuration(source, endpoint, sbc, callee, hash_size, alternate=None):
    modules = ["signaling", "sl", "tm", "sipmsgops", "b2b_entities", "b2b_logic", "mi_datagram"]
    loads = "\n".join(f'loadmodule "{source}/modules/{m}/{m}.so"' for m in modules)
    route_metadata = ""
    retry_routes = ""
    if alternate:
        route_metadata = """
    if ($ci == "inventory-retry@lab.invalid") {
        $b2b_logic.ctx(trace_route) = "retry-policy";
        if (!b2b_server_new("inbound") || !b2b_client_new("primary", $ru) ||
                !b2b_init_request("inventory_retry", , "inventory_request", "inventory_reply")) {
            send_reply(503, "Unavailable");
        }
        exit;
    }
    if ($ci == "native-inventory-0@lab.invalid") {
        $b2b_logic.ctx(trace_route) = "first-policy";
    } else {
        $b2b_logic.ctx(trace_route) = "second-policy";
    }
"""
        retry_routes = f"""
route[inventory_request] {{
    b2b_pass_request();
}}
route[inventory_reply] {{
    if ($rm == "INVITE" && $rs == 503 &&
            $b2b_logic.entity(key) == $(b2b_logic.entity(key)[1]) &&
            b2b_client_new("alternate", "sip:7000@logical.invalid", "sip:{alternate[0]}:{alternate[1]}") &&
            b2b_bridge_retry("alternate")) {{
        exit;
    }}
    b2b_handle_reply();
}}
"""
    return f"""
socket=udp:{sbc[0]}:{sbc[1]}
udp_workers=2
stderror_enabled=yes
loadmodule "proto_udp.so"
{loads}
modparam("b2b_entities","db_mode",0)
modparam("b2b_entities","server_hsize",{hash_size})
modparam("b2b_entities","client_hsize",{hash_size})
modparam("b2b_entities","inventory_page_enabled",1)
modparam("b2b_logic","db_mode",0)
modparam("mi_datagram","inventory_only",1)
modparam("mi_datagram","unix_socket_mode",384)
modparam("mi_datagram","socket_name","{endpoint}")
route {{
    if ($si != "127.0.0.1") {{ send_reply(403,"Forbidden"); exit; }}
    if (is_method("ACK")) {{ t_newtran(); exit; }}
    if (!is_method("INVITE") || has_totag() || $rU != "7000") {{ send_reply(405,"Denied"); exit; }}
    t_check_trans();
    $ru = "sip:7000@{callee[0]}:{callee[1]}";
{route_metadata}
    if (!b2b_init_request("top hiding")) {{ send_reply(503,"Unavailable"); }}
    exit;
}}
{retry_routes}
"""


@contextlib.contextmanager
def running(source, tmp, cfg):
    path = tmp / "opensips.cfg"
    endpoint = tmp / "inventory.sock"
    path.write_text(cfg)
    cmd = [str(source / "opensips"), "-f", str(path), "-m", "32", "-M", "8"]
    with (tmp / "engine.log").open("ab") as log:
        subprocess.run([*cmd, "-C"], check=True, stdout=log, stderr=log, timeout=10)
        proc = subprocess.Popen([*cmd, "-F"], stdout=log, stderr=log, start_new_session=True)
        try:
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"engine exited {proc.returncode}")
                try:
                    if "result" in rpc(endpoint, METHOD, {"limit": 1}):
                        break
                except (FileNotFoundError, ConnectionRefusedError, TimeoutError):
                    pass
                time.sleep(.05)
            else:
                raise TimeoutError("inventory socket")
            yield endpoint
        finally:
            stop_group(proc)


def stop_group(process):
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)


def incompatible(source, tmp, cfg, parameter, replacement, expected):
    path = tmp / "unsupported.cfg"
    assert parameter in cfg
    path.write_text(cfg.replace(parameter, replacement, 1))
    process = subprocess.Popen([str(source / "opensips"), "-F", "-f", str(path)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               start_new_session=True)
    try:
        _, diagnostics = process.communicate(timeout=10)
    finally:
        stop_group(process)
    assert process.returncode != 0 and expected.encode() in diagnostics, diagnostics


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path, help="compiled OpenSIPS source tree")
    ap.add_argument("output", type=Path, help="new private output directory")
    ap.add_argument("--expect-routes", action="store_true", help="verify route metadata and a 503 retry")
    args = ap.parse_args()
    args.output.mkdir(mode=0o700)
    source, tmp = args.source.resolve(), args.output.resolve()
    with udp() as caller, udp() as callee, udp() as alternate:
        with udp() as temporary:
            sbc = temporary.getsockname()
        cfg = configuration(source, tmp / "inventory.sock", sbc, callee.getsockname(), 1,
                            alternate.getsockname() if args.expect_routes else None)
        incompatible(source, tmp, cfg, '"db_mode",0', '"db_mode",2', "requires local in-memory")
        incompatible(source, tmp, cfg, '"inventory_only",1', '"inventory_only",2', "init")
        incompatible(source, tmp, cfg, '"unix_socket_mode",384', '"unix_socket_mode",438',
                     "inventory_only requires a private Unix socket")
        protected = tmp / "inventory.sock"
        protected.write_text("keep this file")
        incompatible(source, tmp, cfg, '"inventory_only",1', '"inventory_only",1',
                     "inventory socket path is already in use")
        assert protected.read_text() == "keep this file"
        protected.unlink()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as previous:
            previous.bind(str(protected))
            inode = protected.stat().st_ino
            incompatible(source, tmp, cfg, '"inventory_only",1', '"inventory_only",1',
                         "inventory socket path is already in use")
            assert protected.stat().st_ino == inode
        # The datagram listener just closed. Its stale pathname is recoverable.
        with running(source, tmp, cfg) as endpoint:
            assert rpc(endpoint, "which", {})["error"]["code"] == -32601
            assert rpc(endpoint, METHOD, {"limit": 33})["error"]["code"] == 400
            assert rpc(endpoint, METHOD, {"limit": 1, "cursor": "stale"})["error"]["code"] == 409
            assert collect(endpoint)[0] == []
            assert (endpoint.stat().st_mode & 0o777) == 0o600
            calls = handle_calls(endpoint, sbc, caller, callee, args.expect_routes)
            if args.expect_routes:
                handle_retry(endpoint, sbc, caller, callee, alternate)
        sparse = configuration(source, tmp / "inventory.sock", sbc, callee.getsockname(), 8)
        with running(source, tmp, sparse) as endpoint:
            empty, pages = collect(endpoint, 1)
            assert not empty and len(pages) == 8
            cursor = pages[0]["next_cursor"]
        with running(source, tmp, sparse) as endpoint:
            assert rpc(endpoint, METHOD, {"limit": 1, "cursor": cursor})["error"]["code"] == 409
            endpoint.unlink()
            endpoint.write_text("keep the replacement on exit")
        assert protected.read_text() == "keep the replacement on exit"
    result = {"calls": calls, "early_legs": 2*calls, "fork_tags": 2, "sparse_pages": len(pages),
                      "stale_cursor": 409, "other_method": -32601, "uri_redacted": True,
                      "refused_configurations": 3, "socket_lifecycle": True, "bye_origins": ["ingress", "egress"], "monotonic_age": True, "drained": True}
    result["binary_sha256"] = hashlib.sha256((source / "opensips").read_bytes()).hexdigest()
    if args.expect_routes:
        result["route_metadata"] = {"different_rules_same_target": True, "retry_503": True, "next_hop": True}
    (tmp / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
