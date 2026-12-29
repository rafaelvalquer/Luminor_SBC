"""Read-only commands and startup checks for a local RTPengine NG endpoint."""

import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import time


NG_HOST = "127.0.0.1"
NG_PORT = 2223
LIST_LIMIT = 64


def summarize_session(response, call_id):
    tags = response.get("tags")
    if not isinstance(tags, dict):
        raise ValueError("RTPengine NG did not return session tags")
    streams = []
    for tag in tags.values():
        for media in tag.get("medias", []):
            for stream in media.get("streams", []):
                flags = stream.get("flags")
                stats = stream.get("stats", {})
                rtp = None if flags is None else "RTP" in flags
                kernelized = None if flags is None else "kernelized" in flags and "no kernel support" not in flags
                packets = stats.get("packets")
                last_kernel = stream.get("last kernel packet")
                last_user = stream.get("last user packet")
                forwarding = None
                if rtp and isinstance(packets, int) and packets > 0:
                    if not kernelized:
                        forwarding = "USERSPACE"
                    elif isinstance(last_kernel, int) and isinstance(last_user, int):
                        if last_kernel > last_user:
                            forwarding = "KERNEL"
                        elif last_user > last_kernel:
                            forwarding = "USERSPACE"
                        elif last_kernel > 0:
                            forwarding = "MIXED"
                streams.append({
                    "protocol": media.get("protocol"),
                    "local_port": stream.get("local port"),
                    "rtp": rtp,
                    "kernelized": kernelized,
                    "forwarding": forwarding,
                    "last_kernel_packet": last_kernel,
                    "last_user_packet": last_user,
                    "packets": packets,
                    "bytes": stats.get("bytes"),
                    "errors": stats.get("errors"),
                })
    return {"result": "ok", "call_id": call_id, "streams": streams}


def request(command, call_id=None):
    if command not in ("ping", "list", "query"):
        raise ValueError("only ping, list and query are available")
    message = {"command": command}
    if command == "list":
        message["limit"] = LIST_LIMIT
    if command == "query":
        if not call_id or len(call_id.encode("utf-8")) > 256 or not call_id.isprintable():
            raise ValueError("query requires a printable call-id of at most 256 bytes")
        message["call-id"] = call_id
    response = exchange(message)
    expected = "pong" if command == "ping" else "ok"
    if response.get("result") != expected:
        raise ValueError(f"RTPengine NG returned an unexpected response to {command}")
    if command == "list":
        calls = response.get("calls")
        if not isinstance(calls, list) or any(not isinstance(call, str) for call in calls):
            raise ValueError("RTPengine NG did not return a valid call list")
        return {"result": "ok", "calls": calls, "limit": LIST_LIMIT, "limit_reached": len(calls) >= LIST_LIMIT}
    if command == "query":
        return summarize_session(response, call_id)
    return {"result": "pong"}


def exchange(message, *, port=NG_PORT):
    cookie = secrets.token_hex(12).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.settimeout(1)
        connection.connect((NG_HOST, port))
        connection.send(cookie + b" " + json.dumps(message, separators=(",", ":")).encode("ascii"))
        packet = connection.recv(65535)

    received_cookie, separator, payload = packet.partition(b" ")
    if not separator or received_cookie != cookie:
        raise ValueError("RTPengine NG reply cookie did not match")
    response = json.loads(payload)
    if not isinstance(response, dict):
        raise ValueError("RTPengine NG reply did not contain a JSON object")
    return response


def ng_socket_inode(proc, port):
    address = f"0100007F:{port:04X}"
    wildcard = f"00000000:{port:04X}"
    ipv6_wildcard = f"{'0' * 32}:{port:04X}"
    ipv6_mapped = f"0000000000000000FFFF00000100007F:{port:04X}"
    rows = [line.split() for line in (proc / "net/udp").read_text().splitlines()[1:]]
    ipv6_table = proc / "net/udp6"
    if ipv6_table.exists():
        rows.extend(line.split() for line in ipv6_table.read_text().splitlines()[1:])
    matches = [row for row in rows if len(row) > 9 and row[1] in (address, wildcard, ipv6_wildcard, ipv6_mapped)]
    if len(matches) != 1 or matches[0][1:4] != [address, "00000000:0000", "07"] or matches[0][9] == "0":
        raise ValueError("expected one exclusive IPv4 loopback NG socket")
    inode = matches[0][9]
    for fd in (proc / "fd").iterdir():
        try:
            target = os.readlink(fd)
        except FileNotFoundError:
            continue
        if target == f"socket:[{inode}]":
            return inode
    raise ValueError("the selected process does not own its NG socket")


def ping_owned(proc, port):
    if not os.path.samestat((proc / "ns/net").stat(), Path("/proc/self/ns/net").stat()):
        raise ValueError("the selected process is outside the NG caller's network namespace")
    inode = ng_socket_inode(proc, port)
    if exchange({"command": "ping"}, port=port).get("result") != "pong":
        raise ValueError("NG endpoint did not respond with pong")
    if ng_socket_inode(proc, port) != inode:
        raise ValueError("the selected process replaced its NG socket during ping")
    return {"result": "pong"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait", type=int, default=0, help="retry ping for at most this many seconds")
    parser.add_argument("--owner-pid", type=int, help="verify the local NG socket of this process during ping")
    parser.add_argument("--port", type=int, default=NG_PORT, help="NG port for the process ownership check")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ping")
    commands.add_parser("list")
    commands.add_parser("query").add_argument("call_id")
    args = parser.parse_args()
    if not 0 <= args.wait <= 60 or (args.wait and args.command != "ping"):
        parser.error("--wait must be between 0 and 60 seconds and can only be used with ping")
    if args.owner_pid is not None and (args.command != "ping" or args.owner_pid < 2):
        parser.error("--owner-pid requires ping and a PID of at least 2")
    if not 1 <= args.port <= 65535 or (args.port != NG_PORT and args.owner_pid is None):
        parser.error("--port requires a valid UDP port and --owner-pid")
    deadline = time.monotonic() + args.wait
    while True:
        try:
            if args.owner_pid is None:
                result = request(args.command, getattr(args, "call_id", None))
            else:
                result = ping_owned(Path(f"/proc/{args.owner_pid}"), args.port)
            print(json.dumps(result, indent=2))
            break
        except (OSError, ValueError) as exc:
            if time.monotonic() >= deadline:
                parser.exit(1, f"FAIL: {exc}\n")
            time.sleep(0.25)


if __name__ == "__main__":
    main()
