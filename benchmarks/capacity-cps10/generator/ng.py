"""Cliente mínimo do protocolo NG do RTPengine para a campanha CAPS 10."""
from __future__ import annotations

import json
import secrets
import socket
from typing import Any


def exchange(message: dict[str, Any], port: int = 2223, timeout: float = 1.0,
             host: str = "127.0.0.1") -> dict[str, Any]:
    cookie = secrets.token_hex(12).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.connect((host, port))
        sock.send(cookie + b" " + json.dumps(message, separators=(",", ":")).encode("ascii"))
        packet = sock.recv(65535)
    received, sep, payload = packet.partition(b" ")
    if not sep or received != cookie:
        raise ValueError("resposta NG com cookie divergente")
    reply = json.loads(payload)
    if not isinstance(reply, dict):
        raise ValueError("resposta NG não é objeto JSON")
    return reply


def ping(port: int = 2223, timeout: float = 1.0) -> bool:
    try:
        reply = exchange({"command": "ping"}, port=port, timeout=timeout)
        return reply.get("result") == "pong"
    except (OSError, ValueError):
        return False


def list_calls(port: int = 2223, limit: int = 100000, timeout: float = 1.0) -> dict[str, Any]:
    reply = exchange({"command": "list", "limit": limit}, port=port, timeout=timeout)
    if reply.get("result") != "ok":
        raise ValueError(f"list NG falhou: {reply.get('result')!r}")
    calls = reply.get("calls")
    if not isinstance(calls, list):
        raise ValueError("list NG sem lista de chamadas")
    return {"calls": calls, "count": len(calls),
            "limit_reached": bool(reply.get("limit_reached", False))}


def statistics(port: int = 2223, timeout: float = 1.0) -> dict[str, Any]:
    reply = exchange({"command": "statistics"}, port=port, timeout=timeout)
    if reply.get("result") != "ok":
        raise ValueError(f"statistics NG falhou: {reply.get('result')!r}")
    return reply.get("statistics", {})


def query(call_id: str, port: int = 2223, timeout: float = 1.0) -> dict[str, Any]:
    reply = exchange({"command": "query", "call-id": call_id}, port=port, timeout=timeout)
    if reply.get("result") != "ok":
        raise ValueError(f"query NG falhou para {call_id}")
    return reply
