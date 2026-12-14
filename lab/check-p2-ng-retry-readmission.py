"""Drop the receipts for the original COMMIT cookie in the loopback lab."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from runpy import run_path
from selectors import DefaultSelector, EVENT_READ
import select
import signal
import socket
import subprocess


def stop(_signal, _frame):
    raise SystemExit


def proxy(command, blackout):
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
        instance = 0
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
                    selected = (request.get("command"), generation) in (
                        (("offer", 2),) if blackout else (("answer", 3), ("answer", 5)))
                    if selected:
                        answer = decode(body)
                        expected = "prepared" if blackout else "committed"
                        assert answer["codec-phase"] == expected and answer["codec-transaction"] == generation, answer
                        phase = instance, generation
                        baseline = transactions.setdefault(phase, (cookie, payload, body))
                        first_cookie, first_payload, first_reply = baseline
                        assert (payload, body) == (first_payload, first_reply)
                        dropped = blackout or cookie == first_cookie
                        print(json.dumps({"call": instance, "generation": generation,
                                          "cookie": cookie.decode(), "dropped": dropped}), file=log)
                        if dropped:
                            continue
                    if request.get("command") == "delete":
                        instance += 1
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--blackout", action="store_true")
    parser.add_argument("--blackout-call", action="store_true")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.audit is not None:
        audit(args.audit, args.blackout)
    elif args.blackout_call:
        blackout_call()
    else:
        proxy(args.command[1:], args.blackout)
