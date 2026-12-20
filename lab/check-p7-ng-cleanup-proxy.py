"""Inject a missing or inconclusive NG response in a disposable loopback fixture."""
import argparse
import json
from pathlib import Path
import runpy
import socket


parser = argparse.ArgumentParser()
parser.add_argument("mode", choices=("drop-ack", "ok-warning"))
args = parser.parse_args()
assert Path("/.dockerenv").is_file() and set(Path("/sys/class/net").iterdir()) == {Path("/sys/class/net/lo")}
decode = runpy.run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))["decode"]

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as backend:
    client.bind(("127.0.0.1", 2223))
    backend.connect(("127.0.0.1", 2224))
    backend.settimeout(2)
    print("ready", flush=True)
    dropped = set()
    while True:
        packet, origin = client.recvfrom(65535)
        cookie, body = packet.split(b" ", 1)
        request = decode(body)
        if cookie in dropped:
            continue
        backend.send(packet)
        reply = backend.recv(65535)
        reply_cookie, answer = reply.split(b" ", 1)
        assert cookie == reply_cookie, "unexpected backend cookie"
        response = decode(answer)
        if request.get("command") == "delete" and request.get("delete-delay") == 0:
            assert response.get("result") == "ok" and "warning" not in response
            print(json.dumps({"injected": args.mode, "command": "delete", "delay": 0}), flush=True)
            if args.mode == "drop-ack":
                dropped.add(cookie)
                continue
            warning = b"lab response warning"
            if answer.startswith(b"d"):
                answer = b"d7:warning" + str(len(warning)).encode() + b":" + warning + answer[1:]
            else:
                response["warning"] = warning.decode()
                answer = json.dumps(response).encode()
            reply = cookie + b" " + answer
        client.sendto(reply, origin)
