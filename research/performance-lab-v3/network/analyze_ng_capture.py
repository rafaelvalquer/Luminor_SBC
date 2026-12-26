#!/usr/bin/env python3
"""Correlaciona cookies NG e estatísticas UDP na captura diagnóstica local."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

from snapshot_network import parse_udp

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "multi-instance"))
from rtp_analysis import _iter_pcap, _ipv4_udp, _percentiles
from bridge_capture import read_ng


NG_PORT = 2223
SOCKET = re.compile(
    r'^\w+\s+(?P<queue>\d+)\s+\d+\s+(?P<local>\S+)\s+(?P<peer>\S+)'
    r'.*?users:\(\((?P<owner>.*?)\)\).*?ino:(?P<inode>\d+) sk:(?P<socket>\w+)'
    r'.*?skmem:\(r(?P<mem>\d+),rb(?P<limit>\d+),.*?,d(?P<drops>\d+)\)'
)


def verified_files(root):
    required = {"ng.pcap", "tcpdump.log", "socket-samples.log", "namespaces", "ss.version"}
    entries = dict((name, digest) for digest, name in (
        line.split("  ", 1) for line in (root / "manifest.sha256").read_text().splitlines()
    ))
    ports_path = root / "ng-ports.txt"
    if ports_path.exists() or "ng-ports.txt" in entries:
        required.add("ng-ports.txt")
    if entries.keys() != required:
        raise ValueError("manifesto de observação incompleto")
    for name, expected in entries.items():
        with (root / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"SHA-256 divergente em {name}")
    if "ng-ports.txt" not in entries:
        return (NG_PORT,)
    lines = ports_path.read_text(encoding="ascii").splitlines()
    if not lines or any(not re.fullmatch(r"[1-9][0-9]{0,4}", line) for line in lines):
        raise ValueError("Lista de portas NG inválida")
    ports = tuple(map(int, lines))
    if len(set(ports)) != len(ports) or max(ports) > 65535:
        raise ValueError("Porta NG duplicada ou fora da faixa")
    return ports


def ng_commands(capture, capture_log, ports=(NG_PORT,), *, window=None, overlap=None):
    requests, replies = defaultdict(list), defaultdict(list)
    per_port = Counter()
    sockets = set(ports)
    for at, data, linktype in _iter_pcap(capture, strict_records=True):
        source, dest, sport, dport, payload, _ = _ipv4_udp(data, linktype)
        if (sport in sockets) == (dport in sockets):
            raise ValueError("datagrama sem porta NG inequívoca")
        cookie, fields = read_ng(payload)
        if dport in sockets:
            requests[(source, sport, dest, dport, cookie)].append((at, fields[b"command"]))
            per_port[dport] += 1
        else:
            replies[(dest, dport, source, sport, cookie)].append((at, fields[b"result"]))
            per_port[sport] += 1
    packets = sum(per_port.values())
    reported = re.search(r"^(\d+) packets captured$", capture_log, re.M)
    if not reported or packets != int(reported[1]) or "0 packets dropped by kernel" not in capture_log.splitlines():
        raise ValueError("PCAP NG sem cobertura comprovada")

    scoped = sockets != {NG_PORT}
    report = summarize_commands(requests, replies, packets, scoped, window=window, overlap=overlap)
    if scoped:
        report["per_port"] = {
            str(port): summarize_commands(
                {key: value for key, value in requests.items() if key[3] == port},
                {key: value for key, value in replies.items() if key[3] == port},
                per_port[port], True,
            ) for port in ports
        }
    return report


def summarize_commands(requests, replies, packets, scoped, *, window=None, overlap=None):
    counts = defaultdict(Counter)
    delays = defaultdict(list)
    unanswered = []
    overlapping = []
    for endpoint, sent in requests.items():
        at, command = sent[0]
        command = command.decode()
        if any(other != sent[0][1] for _, other in sent):
            raise ValueError("cookie reutilizado para comandos distintos")
        counts[command].update(requests=1, retries=len(sent) - 1)
        received = replies.get(endpoint, [])
        if not received:
            counts[command].update(no_reply=1)
            entry = {"epoch": at, "client_port": endpoint[1], "command": command}
            if scoped:
                entry["ng_port"] = endpoint[3]
            unanswered.append(entry)
            continue
        when, result = received[0]
        if when < at:
            raise ValueError("resposta capturada antes da requisição")
        counts[command].update({result.decode(): 1})
        delays[command].append((when - at) * 1000)
        if overlap is not None and at < overlap[1] and when > overlap[0]:
            overlapping.append({
                "command": command, "request_epoch": at, "reply_epoch": when,
                "reply_delay_ms": round((when - at) * 1000, 3),
            })

    report = {
        "packets": packets, "orphan_reply_cookies": len(replies.keys() - requests.keys()),
        "commands": {command: {**row, "reply_delay_ms": _percentiles(delays[command])}
                     for command, row in counts.items()},
        "first_unanswered": sorted(unanswered, key=lambda row: row["epoch"])[:10],
    }
    if window is not None:
        report["unanswered_in_window"] = sum(window[0] <= item["epoch"] < window[1] for item in unanswered)
    if overlap is not None:
        report["completed_overlapping"] = sorted(overlapping, key=lambda row: row["request_epoch"])
    return report


def socket_statistics(path):
    recorded_at = ""
    sockets = {}
    first_udp = last_udp = None
    header = None
    for line in path.read_text().splitlines():
        if line.startswith("monotonic_uptime="):
            recorded_at = line.split("utc=", 1)[1]
        if line.startswith("Udp: InDatagrams "):
            header = line
        elif re.fullmatch(r"Udp: \d[\d ]*", line) and header:
            last_udp = parse_udp(f"{header}\n{line}")
            first_udp = last_udp if first_udp is None else first_udp
        if not (match := SOCKET.search(line)):
            continue
        fields = match.groupdict()
        key = fields["inode"], fields["socket"]
        entry = sockets.setdefault(key, {
            "inode": key[0], "socket": key[1], "local": fields["local"], "peer": fields["peer"],
            "owner": fields["owner"], "samples": 0, "recv_limit": int(fields["limit"]),
            "first_drops": int(fields["drops"]), "max_recv_q": 0, "max_recv_mem": 0, "max_drops": 0,
        })
        entry["samples"] += 1
        for field, value in (("max_recv_q", "queue"), ("max_recv_mem", "mem"), ("max_drops", "drops")):
            number = int(fields[value])
            if number > entry[field]:
                entry[field] = number
                entry[f"{field}_at"] = recorded_at
    return {
        "namespace_udp_first": first_udp, "namespace_udp_last": last_udp,
        "sockets": sorted(sockets.values(), key=lambda row: (row["max_drops"], row["max_recv_q"]), reverse=True),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observation", type=Path)
    args = parser.parse_args()
    root = args.observation
    try:
        ports = verified_files(root)
        summary = ng_commands(root / "ng.pcap", (root / "tcpdump.log").read_text(), ports)
        summary.update(socket_statistics(root / "socket-samples.log"))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Evidência NG inválida: {error}\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
