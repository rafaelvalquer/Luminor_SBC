"""Read-only RTPengine NG commands for the local P0 laboratory."""

import argparse
import json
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


def request(command, call_id=None, *, port=NG_PORT):
    if command not in ("ping", "list", "query"):
        raise ValueError("only ping, list and query are available")
    message = {"command": command}
    if command == "list":
        message["limit"] = LIST_LIMIT
    if command == "query":
        if not call_id or len(call_id.encode("utf-8")) > 256 or not call_id.isprintable():
            raise ValueError("query requires a printable call-id of at most 256 bytes")
        message["call-id"] = call_id
    response = exchange(message, port=port)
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


def exchange(message, *, port=NG_PORT, timeout=1.0):
    cookie = secrets.token_hex(12).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.settimeout(timeout)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait", type=int, default=0, help="retry ping for at most this many seconds")
    parser.add_argument("--port", type=int, default=NG_PORT, help="local RTPengine NG UDP port")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ping")
    commands.add_parser("list")
    commands.add_parser("query").add_argument("call_id")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not 0 <= args.wait <= 60 or (args.wait and args.command != "ping"):
        parser.error("--wait must be between 0 and 60 seconds and can only be used with ping")
    deadline = time.monotonic() + args.wait
    while True:
        try:
            print(json.dumps(request(args.command, getattr(args, "call_id", None), port=args.port), indent=2))
            break
        except (OSError, ValueError) as exc:
            if time.monotonic() >= deadline:
                parser.exit(1, f"FAIL: {exc}\n")
            time.sleep(0.25)


if __name__ == "__main__":
    main()
