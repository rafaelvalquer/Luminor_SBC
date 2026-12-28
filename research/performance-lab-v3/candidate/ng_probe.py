"""Sonda NG de somente leitura para o Bridge P4 isolado."""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import select
import signal
import socket
import sys
import time

FIRST_PORT = 22250
PERIOD_NS = 10_000_000
DEADLINE_NS = 8_000_000
LIFETIME_NS = 360_000_000_000
MAX_READ_BYTES = 1024
PING = b' {"command":"ping"}'


def parse_pong(packet, cookie):
    token, separator, body = packet.partition(b" ")
    if not separator or token != cookie:
        return False
    try:
        reply = json.loads(body)
    except (UnicodeError, ValueError, RecursionError):
        return False
    return isinstance(reply, dict) and reply.get("result") == "pong"


def probe_round(peers, start_ns, scheduled_ns):
    pending = {}
    rows = []
    expiry = start_ns + DEADLINE_NS
    for peer, port in peers.items():
        cookie = secrets.token_hex(12).encode("ascii")
        wall_ns = time.time_ns()
        send_ns = time.monotonic_ns()
        row = {"kind": "ping", "port": port, "cookie": cookie.decode("ascii"),
               "wall_send_ns": wall_ns, "mono_send_ns": send_ns,
               "scheduled_mono_ns": scheduled_ns, "batch_start_mono_ns": start_ns, "ignored": 0}
        rows.append(row)
        if send_ns >= expiry:
            row["status"] = "not_sent"
            continue
        try:
            peer.send(cookie + PING)
        except OSError as error:
            row.update(status="socket_error", errno=error.errno)
        else:
            row["status"] = "timeout"
            pending[peer] = cookie, row

    while pending and (remaining_ns := expiry - time.monotonic_ns()) > 0:
        ready, _, _ = select.select(tuple(pending), (), (), remaining_ns / 1e9)
        for peer in ready:
            if time.monotonic_ns() >= expiry:
                break
            cookie, row = pending[peer]
            try:
                packet = peer.recv(MAX_READ_BYTES + 1)
                observed = time.monotonic_ns()
            except BlockingIOError:
                continue
            except OSError as error:
                row.update(status="socket_error", errno=error.errno)
                del pending[peer]
                continue
            if observed >= expiry:
                break
            if len(packet) <= MAX_READ_BYTES and parse_pong(packet, cookie):
                row.update(status="pong", mono_reply_ns=observed, rtt_ns=observed-row["mono_send_ns"])
                del pending[peer]
            else:
                row["ignored"] += 1

    return rows


def verify_local_namespace():
    if {iface for _, iface in socket.if_nameindex()} != {"lo"}:
        raise SystemExit("A sonda NG exige namespace com apenas loopback.")
    for row in Path("/proc/net/route").read_text(encoding="ascii").splitlines()[1:]:
        if row.split()[1] == "00000000":
            raise SystemExit("A sonda NG exige namespace sem rota IPv4 padrão.")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--instances", type=int, choices=(1, 2, 4), required=True)
    args = parser.parse_args()
    verify_local_namespace()
    stopped = False

    def stop(_number, _frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, stop)
    start_ns = time.monotonic_ns()
    with ExitStack() as stack:
        peers = {}
        for port in range(FIRST_PORT, FIRST_PORT + args.instances):
            peer = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            peer.setblocking(False)
            peer.connect(("127.0.0.1", port))
            peers[peer] = port
        print(json.dumps({"kind": "start", "ports": list(peers.values()), "period_ns": PERIOD_NS,
                          "started_mono_ns": start_ns, "started_wall_ns": time.time_ns(),
                          "deadline_ns": DEADLINE_NS, "cpu_affinity": sorted(os.sched_getaffinity(0))}),
              flush=True)
        batches = 0
        scheduled_ns = start_ns
        while not stopped and (batch_start := time.monotonic_ns()) - start_ns < LIFETIME_NS:
            for row in probe_round(peers, batch_start, scheduled_ns):
                print(json.dumps(row, separators=(",", ":")))
            batches += 1
            if batches % 20 == 0:
                sys.stdout.flush()
            scheduled_ns = batch_start + PERIOD_NS
            until_next_ns = scheduled_ns - time.monotonic_ns()
            if not stopped and until_next_ns > 0:
                time.sleep(until_next_ns / 1e9)
        print(json.dumps({"kind": "end", "batches": batches, "coverage_incomplete": not stopped,
                          "ended_mono_ns": time.monotonic_ns(), "ended_wall_ns": time.time_ns()}), flush=True)
    return 0 if stopped else 1


if __name__ == "__main__":
    raise SystemExit(main())
