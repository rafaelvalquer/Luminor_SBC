"""Análise de PCAP SIP (UDP/5060) para a campanha CAPS 10, sem dependências externas."""
from __future__ import annotations

import math
import re
import struct
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class SipMessage:
    at: float
    src: str
    dst: str
    sport: int
    dport: int
    kind: str  # request | response
    method: str | None
    status: int | None
    call_id: str
    cseq: int | None
    cseq_method: str | None
    from_tag: str | None
    to_tag: str | None
    branch: str | None
    raw_len: int


def _parse_pcap(path: Path):
    with path.open("rb") as stream:
        header = stream.read(24)
        if len(header) != 24:
            raise ValueError("PCAP SIP truncado no cabeçalho")
        magic = header[:4]
        if magic == b"\xd4\xc3\xb2\xa1":
            endian, frac_mult = "<", 1000
        elif magic == b"\xa1\xb2\xc3\xd4":
            endian, frac_mult = ">", 1000
        elif magic == b"\x4d\x3c\xb2\xa1":
            endian, frac_mult = "<", 1
        elif magic == b"\xa1\xb2\x3c\x4d":
            endian, frac_mult = ">", 1
        else:
            raise ValueError("PCAP SIP com magic desconhecido")
        linktype = struct.unpack_from(endian + "I", header, 20)[0]
        record = struct.Struct(endian + "IIII")
        while True:
            fields = stream.read(record.size)
            if not fields:
                break
            if len(fields) != record.size:
                raise ValueError("PCAP SIP com cabeçalho de registro truncado")
            sec, fraction, incl, orig = record.unpack(fields)
            if incl != orig:
                raise ValueError("PCAP SIP com pacote truncado")
            data = stream.read(incl)
            if len(data) != incl:
                raise ValueError("PCAP SIP com dados truncados")
            yield sec + fraction * frac_mult / 1_000_000_000, data, linktype


def _ipv4_udp(data: bytes, linktype: int):
    if linktype == 1:
        if len(data) < 14 or data[12:14] != b"\x08\x00":
            return None
        off = 14
        while data[off - 2:off] in (b"\x81\x00", b"\x88\xa8"):
            off += 4
    elif linktype == 113:
        if len(data) < 16 or data[14:16] != b"\x08\x00":
            return None
        off = 16
    elif linktype == 276:
        if len(data) < 20 or data[0:2] != b"\x08\x00":
            return None
        off = 20
    elif linktype == 101:
        off = 0
    else:
        raise ValueError(f"linktype {linktype} não suportado")
    ip = data[off:]
    if len(ip) < 20 or ip[0] >> 4 != 4 or ip[9] != 17:
        return None
    ihl = (ip[0] & 15) * 4
    total = struct.unpack_from("!H", ip, 2)[0]
    if total > len(ip) or total < ihl + 8:
        return None
    sport, dport = struct.unpack_from("!HH", ip, ihl)
    if sport != 5060 or dport != 5060:
        return None
    src = ".".join(str(b) for b in ip[12:16])
    dst = ".".join(str(b) for b in ip[16:20])
    return src, dst, sport, dport, ip[ihl + 8:total]


def _headers(block: str) -> dict[str, str]:
    lines = block.split("\r\n") if "\r\n" in block else block.split("\n")
    out: dict[str, str] = {}
    last = None
    for line in lines[1:]:
        if not line:
            break
        if line[:1] in (" ", "\t") and last:
            out[last] += " " + line.strip()
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            last = key.strip().lower()
            out[last] = value.strip()
    return out


def _parse_sip(at: float, src: str, dst: str, sport: int, dport: int, payload: bytes) -> SipMessage | None:
    try:
        text = payload.decode("utf-8", "replace")
    except Exception:
        return None
    first = text.split("\n", 1)[0].strip("\r ")
    if not first.startswith("SIP/2.0") and " SIP/2.0" not in first:
        return None
    headers = _headers(text)
    call_id = headers.get("call-id")
    cseq_raw = headers.get("cseq", "")
    match = re.match(r"(\d+)\s+(\S+)", cseq_raw)
    if not call_id or not match:
        return None
    cseq, cseq_method = int(match.group(1)), match.group(2).upper()
    def tag(value: str | None) -> str | None:
        if not value:
            return None
        found = re.search(r"(?:^|;)\s*tag=([^;,\s]+)", value, re.I)
        return found.group(1) if found else None
    via = headers.get("via", "")
    branch_match = re.search(r"branch=([^;,\s]+)", via, re.I)
    if first.startswith("SIP/2.0"):
        parts = first.split()
        try:
            status = int(parts[1])
        except (ValueError, IndexError):
            return None
        method = None
        kind = "response"
    else:
        method = first.split()[0].upper()
        status = None
        kind = "request"
    return SipMessage(at=at, src=src, dst=dst, sport=sport, dport=dport, kind=kind,
                      method=method, status=status, call_id=call_id, cseq=cseq,
                      cseq_method=cseq_method, from_tag=tag(headers.get("from")),
                      to_tag=tag(headers.get("to")), branch=branch_match.group(1) if branch_match else None,
                      raw_len=len(payload))


def _as_set(value: str | list[str] | tuple[str, ...] | set[str]) -> set[str]:
    return {value} if isinstance(value, str) else set(value)


def read_messages(path: Path, a_ip: str | list[str] | set[str],
                  b_ip: str | list[str] | set[str]) -> list[SipMessage]:
    a_set = _as_set(a_ip)
    b_set = _as_set(b_ip)
    messages: list[SipMessage] = []
    for at, data, linktype in _parse_pcap(path):
        parsed = _ipv4_udp(data, linktype)
        if not parsed:
            continue
        src, dst, sport, dport, payload = parsed
        if not ((src in a_set and dst in b_set) or (src in b_set and dst in a_set)):
            continue
        msg = _parse_sip(at, src, dst, sport, dport, payload)
        if msg:
            messages.append(msg)
    messages.sort(key=lambda m: m.at)
    return messages


def _percentiles(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"min": None, "avg": None, "p50": None, "p95": None, "p99": None, "max": None}
    vals = sorted(values)
    def pick(p: float) -> float:
        index = max(0, min(len(vals) - 1, math.ceil(len(vals) * p) - 1))
        return vals[index]
    return {"min": round(vals[0], 3), "avg": round(sum(vals) / len(vals), 3),
            "p50": round(pick(0.50), 3), "p95": round(pick(0.95), 3),
            "p99": round(pick(0.99), 3), "max": round(vals[-1], 3)}


def analyze_leg(messages: list[SipMessage], a_ip: str | list[str] | set[str],
                b_ip: str | list[str] | set[str], window: tuple[float, float] | None) -> dict[str, Any]:
    """Analisa uma perna SIP A->B (A=chamador, B=atendente/SBC)."""
    a_set = _as_set(a_ip)
    b_set = _as_set(b_ip)
    dialogs: dict[str, dict[str, Any]] = {}
    response_codes: Counter[str] = Counter()
    retransmissions = 0
    total_messages = len(messages)
    for msg in messages:
        if msg.src in a_set and msg.dst in b_set:
            direction = "a_to_b"
        elif msg.src in b_set and msg.dst in a_set:
            direction = "b_to_a"
        else:
            continue
        d = dialogs.setdefault(msg.call_id, {"invite": None, "responses": [], "answer": None,
                                              "final_error": None, "ack": None, "bye": None,
                                              "bye_ok": None, "retrans": 0, "events": []})
        if msg.kind == "request" and direction == "a_to_b":
            if msg.method == "INVITE" and msg.cseq_method == "INVITE" and not msg.to_tag:
                if d["invite"] is None:
                    d["invite"] = msg
                else:
                    d["retrans"] += 1
            elif msg.method == "ACK" and msg.cseq_method == "ACK":
                if d["ack"] is None:
                    d["ack"] = msg
                else:
                    d["retrans"] += 1
            elif msg.method == "BYE" and msg.cseq_method == "BYE":
                if d["bye"] is None:
                    d["bye"] = msg
                else:
                    d["retrans"] += 1
        elif msg.kind == "response" and direction == "b_to_a":
            if msg.status is not None:
                response_codes[str(msg.status)] += 1
            if msg.cseq_method == "INVITE":
                if msg.status is not None and msg.status < 200:
                    continue
                if msg.status == 200 and msg.to_tag:
                    if d["answer"] is None:
                        d["answer"] = msg
                    else:
                        d["retrans"] += 1
                elif msg.status is not None and msg.status >= 300:
                    if d["final_error"] is None:
                        d["final_error"] = msg
                    else:
                        d["retrans"] += 1
            elif msg.cseq_method == "BYE" and msg.status == 200:
                if d["bye_ok"] is None:
                    d["bye_ok"] = msg
                else:
                    d["retrans"] += 1
    attempts = sum(1 for d in dialogs.values() if d["invite"] is not None)
    established = sum(1 for d in dialogs.values() if d["answer"] is not None)
    completed = sum(1 for d in dialogs.values() if d["answer"] and d["bye"] and d["bye_ok"])
    failed = attempts - established
    failed_reasons = Counter()
    for d in dialogs.values():
        if d["invite"] and not d["answer"]:
            if d["final_error"]:
                failed_reasons[str(d["final_error"].status)] += 1
            else:
                failed_reasons["sem_resposta_final"] += 1
    latencies = []
    for d in dialogs.values():
        if d["invite"] and d["answer"]:
            latencies.append((d["answer"].at - d["invite"].at) * 1000.0)
    # Concorrência ativa ao longo do tempo (início no ACK; fim no BYE; fallback 200/200 BYE)
    intervals = []
    for d in dialogs.values():
        if d["answer"] is None:
            continue
        start = d["ack"].at if d["ack"] else d["answer"].at
        end = d["bye"].at if d["bye"] else (d["bye_ok"].at if d["bye_ok"] else None)
        intervals.append((start, end))
    capture_start = messages[0].at if messages else 0.0
    capture_end = messages[-1].at if messages else 0.0
    if window is None:
        window = (capture_start, capture_end)
    ws, we = window
    width = max(1e-9, we - ws)
    # amostras de concorrência a cada 0,5 s na janela
    active_values = []
    steps = max(1, int(width / 0.5))
    events: list[tuple[float, int]] = []
    for start, end in intervals:
        events.append((start, 1))
        if end is not None:
            events.append((end, -1))
    # Em empate temporal, encerra antes de abrir para manter [start, end).
    events.sort(key=lambda item: (item[0], item[1]))
    cursor = 0
    active = 0
    for i in range(steps + 1):
        t = ws + width * i / steps
        while cursor < len(events) and events[cursor][0] <= t:
            active += events[cursor][1]
            cursor += 1
        active_values.append(active)
    # CAPS/CPS na janela
    inv_window = [d["invite"].at for d in dialogs.values() if d["invite"] and ws <= d["invite"].at < we]
    ans_window = [d["answer"].at for d in dialogs.values() if d["answer"] and ws <= d["answer"].at < we]
    # eventos por segundo (para timeline)
    per_second: dict[int, dict[str, int]] = defaultdict(lambda: {"invites": 0, "answers": 0, "byes": 0})
    for d in dialogs.values():
        if d["invite"]:
            per_second[int(d["invite"].at - capture_start)]["invites"] += 1
        if d["answer"]:
            per_second[int(d["answer"].at - capture_start)]["answers"] += 1
        if d["bye"]:
            per_second[int(d["bye"].at - capture_start)]["byes"] += 1
    total_in_window = len(inv_window)
    answers_in_window = len(ans_window)
    a_ips = sorted(a_set)
    b_ips = sorted(b_set)
    return {
        "a_ip": a_ip if isinstance(a_ip, str) else a_ips, "b_ip": b_ip if isinstance(b_ip, str) else b_ips,
        "a_ips": a_ips, "b_ips": b_ips,
        "messages": total_messages,
        "attempts_total": attempts,
        "established_total": established,
        "completed_total": completed,
        "failed_total": failed,
        "failed_reasons": dict(failed_reasons),
        "response_codes": dict(sorted(response_codes.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 999)),
        "retransmissions_total": sum(d["retrans"] for d in dialogs.values()),
        "setup_latency_ms": _percentiles(latencies),
        "window_start_epoch": ws, "window_end_epoch": we, "window_s": round(width, 3),
        "invites_in_window": total_in_window,
        "answers_in_window": answers_in_window,
        "caps_observed": round(total_in_window / width, 4),
        "cps_established_observed": round(answers_in_window / width, 4),
        "active_calls": {"avg": round(sum(active_values) / len(active_values), 3),
                         "min": min(active_values), "max": max(active_values),
                         "samples": len(active_values)},
        "first_invite_epoch": min((d["invite"].at for d in dialogs.values() if d["invite"]), default=None),
        "last_invite_epoch": max((d["invite"].at for d in dialogs.values() if d["invite"]), default=None),
        "capture_start_epoch": capture_start, "capture_end_epoch": capture_end,
        "timeline": {str(k): v for k, v in sorted(per_second.items())},
    }


def analyze_pcap(path: Path, pairs: dict[str, tuple[str | list[str] | set[str], str | list[str] | set[str]]],
                 window: tuple[float, float] | None) -> dict[str, Any]:
    result = {"pairs": {}, "path": str(path)}
    all_messages: dict[tuple[str, str], list[SipMessage]] = {}
    for name, (a, b) in pairs.items():
        messages = read_messages(path, a, b)
        all_messages[name] = messages
        result["pairs"][name] = analyze_leg(messages, a, b, window)
    # first invite global para alinhar janela se necessário
    firsts = [r.get("first_invite_epoch") for r in result["pairs"].values() if r.get("first_invite_epoch")]
    result["first_invite_epoch"] = min(firsts) if firsts else None
    return result
