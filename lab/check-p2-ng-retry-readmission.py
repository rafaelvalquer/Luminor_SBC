"""Drop selected NG replies in the isolated loopback lab."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
from selectors import DefaultSelector, EVENT_READ
import select
import signal
import socket
import subprocess


def stop(_signal, _frame):
    raise SystemExit


def require_loopback_namespace():
    interfaces = subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(interfaces) != 1 or interfaces[0].split(": ", 2)[1] != "lo"
            or any(subprocess.check_output(["ip", family, "route", "show", "default"], text=True).strip()
                   for family in ("-4", "-6"))):
        raise SystemExit("W2 loss fixture requires an isolated loopback-only network namespace")


def w2_phase(request):
    operation = request.get("command")
    if operation == "offer" and request.get("codec-defer") == 1:
        return "prepared"
    if operation == "answer" and request.get("codec-final") == 1:
        return "committed"
    if operation == "codec abort":
        return "aborted"
    return None


def proxy(command, blackout, w2_receipts=False):
    decode = run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-wire.py")))["decode"]
    backend_address = ("127.0.0.1", 2233)
    command = ["--listen-ng=127.0.0.1:2233" if value == "--listen-ng=127.0.0.1:2223" else value
               for value in command]
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as frontend, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as backend, DefaultSelector() as selector, \
            Path("ng-readmission.jsonl").open("w", buffering=1) as log:
        frontend.bind(("127.0.0.1", 2223))
        backend.connect(backend_address)
        selector.register(frontend, EVENT_READ)
        selector.register(backend, EVENT_READ)
        daemon = subprocess.Popen(command)
        pending = {}
        transactions = {}
        prepared = set()
        instance = 0
        deleted = set()
        try:
            while daemon.poll() is None:
                for key, _ in selector.select(.1):
                    if key.fileobj is frontend:
                        packet, peer = frontend.recvfrom(65535)
                        cookie, payload = packet.split(b" ", 1)
                        request = decode(payload)
                        pending[cookie] = peer, payload, request
                        backend.send(packet)
                        continue

                    try:
                        packet = backend.recv(65535)
                    except ConnectionRefusedError:
                        continue
                    cookie, body = packet.split(b" ", 1)
                    if cookie not in pending:
                        continue
                    peer, payload, request = pending.pop(cookie)
                    generation = request.get("codec-transaction")
                    operation = request.get("command")
                    answer = None
                    if w2_receipts:
                        expected = w2_phase(request)
                        transaction = (instance, request.get("call-id"), generation)
                        if expected == "committed" and transaction not in prepared:
                            # The initial answer also carries codec-final, without a deferred offer.
                            expected = None
                        if expected is not None or operation == "delete":
                            answer = decode(body)
                        selected = expected is not None and answer.get("result") == "ok"
                    else:
                        selected = (operation, generation) in (
                            (("offer", 2),) if blackout else (("answer", 3), ("answer", 5)))
                        expected = "prepared" if blackout else "committed"
                    if selected:
                        if answer is None:
                            answer = decode(body)
                        assert answer["codec-phase"] == expected and answer["codec-transaction"] == generation, answer
                        if w2_receipts and expected == "prepared":
                            prepared.add(transaction)
                        phase = (instance, request["call-id"], operation, generation) if w2_receipts else (instance, generation)
                        baseline = transactions.setdefault(phase, (cookie, payload, body, 0))
                        first_cookie, first_payload, first_reply, attempts = baseline
                        assert (payload, body) == (first_payload, first_reply)
                        transactions[phase] = first_cookie, first_payload, first_reply, attempts + 1
                        dropped = blackout or cookie == first_cookie
                        entry = {"call": instance, "generation": generation,
                                 "cookie": cookie.decode(), "dropped": dropped}
                        if w2_receipts:
                            receipt_key = "luminor_rtcp_offer" if expected == "prepared" else "luminor_rtcp_answer"
                            assert isinstance(answer.get(receipt_key), dict), answer
                            entry.update(operation=operation, call_id=request["call-id"], phase=expected, attempt=attempts + 1)
                        print(json.dumps(entry), file=log)
                        if dropped:
                            continue
                    if operation == "delete" and (not w2_receipts or (answer.get("result") == "ok" and cookie not in deleted)):
                        instance += 1
                        if w2_receipts:
                            deleted.add(cookie)
                    frontend.sendto(packet, peer)
            raise SystemExit(daemon.returncode)
        finally:
            if daemon.poll() is None:
                daemon.terminate()
                daemon.wait()


def blackout_call():
    from rtpengine_ng import request

    policy = run_path(str(Path(__file__).with_name("check-p2-deferred-codec-policy.py")))
    sip = policy["SIP"]
    with ExitStack() as stack:
        call = sip["Call"](stack)
        call.setup()
        origin, peer = call.legs
        cseq, branch = origin.send_request("INVITE", body=origin.sdp("sendrecv"),
                                           headers=(f'{policy["HEADER"]}: pcma-to-g729',))
        while (response := sip["Message"].receive(origin.sip, 7)).status < 200:
            pass
        assert response.status == 503 and response.fields["cseq"] == f"{cseq} INVITE", response.start
        origin.send_request("ACK", cseq=cseq, branch=branch)
        assert not select.select([peer.sip], [], [], .1)[0]
        # Both attempts expired. The old bridge still carries RTP and RTCP.
        call.sample("bridge")
        assert call.received["bridge"] == [8, 8]
        call.finish()
        assert not request("list")["calls"]
    with ExitStack() as stack:
        fresh = sip["Call"](stack)
        origin, peer = fresh.legs
        cseq, branch = origin.send_request("INVITE", body=origin.sdp("sendrecv"))
        sip["expect"](origin.sip, "SIP/2.0", status=503, call_id=origin.call_id, cseq=f"{cseq} INVITE")
        origin.send_request("ACK", cseq=cseq, branch=branch)
        assert not select.select([peer.sip], [], [], .1)[0]


def audit(path, blackout):
    phases = {}
    for line in path.read_text().splitlines():
        item = json.loads(line)
        phases.setdefault((item["call"], item["generation"]), []).append(item)
    if blackout:
        assert list(phases) == [(0, 2)], phases
        events = phases[0, 2]
        cookies = [item["cookie"] for item in events]
        assert len(cookies) == 4 and cookies[0] == cookies[1] != cookies[2] == cookies[3], events
        assert all(item["dropped"] for item in events)
        return
    assert list(phases) == [(0, 3), (0, 5), (1, 3), (1, 5)], phases
    for events in phases.values():
        discarded, recovered = events[:-1], events[-1]
        assert len(discarded) == 2 and all(item["dropped"] for item in discarded), events
        assert len({item["cookie"] for item in discarded}) == 1, events
        assert not recovered["dropped"] and recovered["cookie"] != discarded[0]["cookie"], events


def audit_w2(path):
    operations = [
        ("offer", "prepared"), ("codec abort", "aborted"),
        ("offer", "prepared"), ("answer", "committed"),
        ("offer", "prepared"), ("answer", "committed"),
    ]
    calls = {}
    for line in path.read_text().splitlines():
        item = json.loads(line)
        entries = calls.setdefault(item["call"], {})
        entries.setdefault((item["operation"], item["generation"]), []).append(item)
    assert list(calls) == [0, 1, 2], calls
    for phases in calls.values():
        assert len({item["call_id"] for events in phases.values() for item in events}) == 1, phases
        assert [(op, events[0]["phase"]) for (op, _), events in phases.items()] == operations, phases
        generations = [generation for _, generation in phases]
        assert generations[0] == generations[1] < generations[2] == generations[3] < generations[4] == generations[5]
        for events in phases.values():
            discarded, recovered = events[:-1], events[-1]
            first_cookie = events[0]["cookie"]
            assert discarded and all(item["dropped"] and item["cookie"] == first_cookie for item in discarded), events
            assert not recovered["dropped"] and recovered["cookie"] != first_cookie, events
            assert [item["attempt"] for item in events] == list(range(1, len(events) + 1)), events
    print(json.dumps({"calls": len(calls), "transitions": sum(map(len, calls.values())),
                      "dropped_replies": sum(item["dropped"] for phases in calls.values()
                                             for events in phases.values() for item in events)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--blackout", action="store_true")
    parser.add_argument("--blackout-call", action="store_true")
    parser.add_argument("--w2-receipts", action="store_true")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.w2_receipts and (args.blackout or args.blackout_call):
        parser.error("--w2-receipts cannot be combined with blackout modes")
    if args.audit is not None:
        if args.w2_receipts:
            audit_w2(args.audit)
        else:
            audit(args.audit, args.blackout)
    elif args.blackout_call:
        blackout_call()
    else:
        if args.w2_receipts:
            if (len(args.command) < 2 or args.command[0] != "--"
                    or args.command.count("--listen-ng=127.0.0.1:2223") != 1):
                parser.error("--w2-receipts requires -- ENGINE ... --listen-ng=127.0.0.1:2223")
            require_loopback_namespace()
        proxy(args.command[1:], args.blackout, args.w2_receipts)
