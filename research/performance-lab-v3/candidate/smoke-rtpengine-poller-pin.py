"""Smoke de duas instâncias RTPengine no loopback com a afinidade da candidata."""
import ast
from contextlib import ExitStack
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import select
import socket
import struct
import subprocess
import sys
import time
from types import SimpleNamespace

import ng


def start_ticks(pid):
    return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])


def sdp(sock):
    ip, port = sock.getsockname()
    return (f"v=0\r\no=- 1 1 IN IP4 {ip}\r\ns=bridge\r\nc=IN IP4 {ip}\r\n"
            f"t=0 0\r\nm=audio {port} RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\na=sendrecv\r\n")


def negotiate(call, sock, command, port, media_range):
    request = {"command": command, "call-id": call, "from-tag": "from",
               "flags": ["trust address"], "sdp": sdp(sock)}
    if command == "answer":
        request["to-tag"] = "to"
    reply = ng.exchange(request, port=port)
    if reply.get("result") != "ok":
        raise ValueError(reply.get("error-reason", "negociação NG recusada"))
    media = re.search(r"^m=audio (\d+) RTP/AVP 8\r?$", reply["sdp"], re.M)
    if not media or int(media[1]) not in media_range:
        raise ValueError("Porta ou codec SDP divergente")
    return "127.0.0.1", int(media[1])


def stream(src, sink, relay, ssrc):
    for i in range(10):
        payload = bytes([ssrc, i]) * 80
        packet = struct.pack("!BBHII", 0x80, 8, i + 1, (i + 1) * 160, ssrc) + payload
        src.sendto(packet, relay)
        received, sender = sink.recvfrom(2048)
        if received != packet or sender[0] != relay[0]:
            raise ValueError("RTP não preservado integralmente")
    return i + 1


def main():
    fixture = Path(sys.argv[1])
    source = fixture / "benchmarks/capacity-cps10/generator/experiment.py"
    parsed = ast.parse(source.read_text(encoding="utf8"))
    names = {"poller_snapshot", "pin_bridge_media_pollers"}
    functions = [node for node in parsed.body if isinstance(node, ast.FunctionDef) and node.name in names]
    if len(functions) != len(names):
        raise ValueError("Funções do patch ausentes")
    module = ast.Module(body=functions, type_ignores=[])
    scope = dict(os=os, Path=Path, time=time, system_sampler=SimpleNamespace(process_start_ticks=start_ticks))
    exec(compile(module, str(source), "exec"), scope)
    snapshot, pin = scope["poller_snapshot"], scope["pin_bridge_media_pollers"]
    relay = Path("/runtime/bin/rtpengine")
    with relay.open("rb") as data:
        relay_sha256 = file_digest(data, "sha256").hexdigest()
    if relay_sha256 != sys.argv[2]:
        raise ValueError("SHA-256 do ELF divergente")
    pairs = ((16, 18), (20, 22))
    outcomes = []
    with ExitStack() as stack:
        for port, cpus, media_min in zip((22250, 22251), pairs, (12000, 12100), strict=True):
            args = [str(relay), "--config-file=none", "--interface=127.0.0.1", f"--listen-ng=127.0.0.1:{port}",
                    f"--port-min={media_min}", f"--port-max={media_min + 39}", "--num-threads=2",
                    "--table=-1", "--delete-delay=0", "--foreground", "--log-stderr"]
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=None,
                                    env={**os.environ, "LD_LIBRARY_PATH": "/runtime/lib:/runtime/modules"},
                                    preexec_fn=lambda: os.sched_setaffinity(0, cpus))
            stack.callback(proc.wait, 4)
            stack.callback(proc.terminate)
            for _ in range(25):
                if proc.poll() is not None:
                    raise RuntimeError(f"RTPengine NG {port} saiu: {proc.returncode}")
                if ng.ping(port=port, timeout=0.1):
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("RTPengine não respondeu")
            pre = snapshot(proc.pid)
            post = pin(proc.pid, start_ticks(proc.pid), cpus, pre)
            outcomes.append({"ng": port, "pid": proc.pid, "poller_masks_before": pre["pollers"],
                             "poller_masks_after": post["pollers"], "auxiliary_masks_preserved": True,
                             "media_min": media_min})
        endpoints = []
        for idx, row in enumerate(outcomes):
            a, b = (stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in range(2))
            for sock, ip in ((a, "127.0.0.2"), (b, "127.0.0.3")):
                sock.bind((ip, 0))
                sock.settimeout(0.5)
            call, port = f"bridge-loopback-{idx}", row["ng"]
            media_range = range(row["media_min"], row["media_min"] + 40)
            dest_b = negotiate(call, a, "offer", port, media_range)
            dest_a = negotiate(call, b, "answer", port, media_range)
            endpoints.append((a, b, dest_a, dest_b, call))
        for idx, (row, (a, b, dest_a, dest_b, call)) in enumerate(zip(outcomes, endpoints, strict=True)):
            row["packets_forward_exact"] = stream(a, b, dest_a, idx + 1)
            row["packets_reverse_exact"] = stream(b, a, dest_b, idx + 11)
            if snapshot(row["pid"])["pollers"] != row["poller_masks_after"]:
                raise RuntimeError("Afinidade divergiu durante o teste RTP")
            other_a, other_b, *_ = endpoints[1 - idx]
            if select.select((other_a, other_b), (), (), 0.05)[0]:
                raise RuntimeError('Mídia cruzou a fronteira entre instâncias')
            reply = ng.exchange({"command": "delete", "call-id": call, "from-tag": "from"}, port=row["ng"])
            if reply.get("result") != "ok":
                raise RuntimeError("DELETE NG falhou")
            row["remaining_sessions"] = ng.list_calls(port=row["ng"])["count"]
            if row["remaining_sessions"]:
                raise RuntimeError("Sessão residual")
        print(json.dumps({"rtpengine_sha256": relay_sha256, "instances": outcomes}, indent=2))


if __name__ == "__main__":
    main()
