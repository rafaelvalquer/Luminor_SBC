"""Read-only RTPengine NG commands for the local P0 laboratory."""

import argparse
import json
import secrets
import socket


NG_HOST = "127.0.0.1"
NG_PORT = 2223
LIST_LIMIT = 64


def request(command):
    if command not in ("ping", "list"):
        raise ValueError("only ping and list are available")
    message = {"command": command}
    if command == "list":
        message["limit"] = LIST_LIMIT
    cookie = secrets.token_hex(12).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.settimeout(1)
        connection.connect((NG_HOST, NG_PORT))
        connection.send(cookie + b" " + json.dumps(message, separators=(",", ":")).encode("ascii"))
        packet = connection.recv(65535)

    received_cookie, separator, payload = packet.partition(b" ")
    if not separator or received_cookie != cookie:
        raise ValueError("RTPengine NG reply cookie did not match")
    response = json.loads(payload)
    expected = "pong" if command == "ping" else "ok"
    if not isinstance(response, dict) or response.get("result") != expected:
        raise ValueError(f"RTPengine NG returned an unexpected response to {command}")
    if command == "list":
        calls = response.get("calls")
        if not isinstance(calls, list) or any(not isinstance(call, str) for call in calls):
            raise ValueError("RTPengine NG did not return a valid call list")
        return {"result": "ok", "calls": calls, "limit": LIST_LIMIT, "limit_reached": len(calls) >= LIST_LIMIT}
    return {"result": "pong"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("ping", "list"))
    args = parser.parse_args()
    try:
        print(json.dumps(request(args.command), indent=2))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")


if __name__ == "__main__":
    main()
