#!/usr/bin/env python3
"""Vincula bind, close e reciclagem dos sockets RTP ao strace do canário NG."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re

from audit_bridge_udp_stage import digest


TRACE_NAMES = {
    "bind", "close", "close_range", "dup", "dup2", "dup3", "fcntl", "fcntl64",
    "io_uring_setup", "io_uring_enter", "io_uring_register",
}
LINE = re.compile(r"^(\d+\.\d{1,9})\s+(.+)$")
CALL = re.compile(r"^(\w+)\(")
RESUMED = re.compile(r"^<\.\.\. (\w+) resumed>\s*(.*)$")
RET = re.compile(r"^\w+\((.*)\)\s*=\s*(-?\d+)(?:\D.*)?$")
UDP_FD = re.compile(r"^(\d+)<UDP:\[(\d+)\]>")
UDP_INODE = re.compile(r"<UDP:\[(\d+)\]>")
ADDRESS = re.compile(
    r'^\d+<UDP:\[\d+\]>,\s*\{sa_family=AF_INET, sin_port=htons\((\d+)\), '
    r'sin_addr=inet_addr\("127\.0\.0\.1"\)\}, 16$'
)
DAEMON = re.compile(r"[/\\]rtpengine(?:\(|\s)")


@dataclass(frozen=True)
class Event:
    tid: int
    line: int
    start: int
    end: int
    name: str
    call: str
    stack: tuple[str, ...]

    @property
    def daemon(self):
        return any(DAEMON.search(line) for line in self.stack)

    def location(self):
        return f"syscall.{self.tid}:{self.line}"


def time_ns(stamp):
    seconds, fraction = stamp.split(".")
    return int(seconds) * 10**9 + int(fraction.ljust(9, "0"))


def trace_events(path):
    tid = int(path.name.split(".")[-1])
    pending = None
    record = None
    stack = []
    with path.open(encoding="utf-8", errors="replace") as stream:
        for number, line in enumerate(stream, 1):
            if line.lstrip().startswith(">"):
                if record:
                    stack.append(line.strip())
                continue
            if record:
                yield Event(tid, *record, tuple(stack))
                record = None
                stack = []
            if not (match := LINE.match(line)):
                continue
            now, body = time_ns(match[1]), match[2]
            if resumed := RESUMED.match(body):
                if pending and resumed[1] == pending[2]:
                    original, start, name, prefix = pending
                    rest = resumed[2]
                    separator = "" if rest.startswith((")", ",")) else " "
                    record = original, start, now, name, prefix + separator + rest
                    pending = None
                elif resumed[1] in TRACE_NAMES:
                    record = number, now, now, resumed[1], body
                continue
            if not (call := CALL.match(body)) or call[1] not in TRACE_NAMES:
                continue
            if body.endswith("<unfinished ...>"):
                if pending:
                    original, start, name, prefix = pending
                    yield Event(tid, original, start, start, name, prefix, ())
                pending = number, now, call[1], body.removesuffix("<unfinished ...>").rstrip()
            else:
                record = number, now, now, call[1], body
    if record:
        yield Event(tid, *record, tuple(stack))
    if pending:
        original, start, name, prefix = pending
        yield Event(tid, original, start, start, name, prefix, ())


def socket_key(row):
    port, fd, inode = (row[key] for key in ("port", "fd", "inode"))
    if (any(type(value) is not int for value in (port, fd, inode))
            or not 1 <= port <= 65535 or fd < 0 or inode <= 0):
        raise ValueError("Porta, FD ou inode inválido no manifesto de mídia.")
    return port, fd, inode


def relevant_events(directory, sockets):
    traces = sorted(directory.glob("syscall.*"))
    if not traces or any(not re.fullmatch(r"syscall\.\d+", path.name) for path in traces):
        raise ValueError("Arquivos syscall.<tid> ausentes ou inválidos.")
    inodes = {key[2] for key in sockets}
    all_events = [event for trace in traces for event in trace_events(trace)]
    daemon_tids = {event.tid for event in all_events if event.daemon}
    events = [event for event in all_events if event.tid in daemon_tids
              or any(int(inode) in inodes for inode in UDP_INODE.findall(event.call))]
    if not daemon_tids:
        raise ValueError("Nenhum TID de RTPengine comprovado por pilha.")
    return events, traces


def binding_intervals(events, sockets, require_hooks):
    by_inode = {key[2]: key for key in sockets}
    if len(by_inode) != len(sockets):
        raise ValueError("Um inode foi associado a mais de uma porta ou FD.")
    endpoints = defaultdict(dict)
    for event in events:
        if event.name not in {"bind", "close"}:
            continue
        descriptor = UDP_FD.match(event.call.partition("(")[2])
        if not descriptor or int(descriptor[2]) not in by_inode:
            continue
        result = RET.match(event.call)
        if not result:
            raise ValueError(f"{event.location()}: {event.name} incompleto para inode de mídia.")
        if int(result[2]) < 0:
            continue
        key = by_inode[int(descriptor[2])]
        address = ADDRESS.fullmatch(result[1]) if event.name == "bind" else None
        if (int(result[2]) != 0 or int(descriptor[1]) != key[1] or not event.daemon
                or (event.name == "bind" and (not address or int(address[1]) != key[0]))
                or (event.name == "close" and descriptor.end() != len(result[1]))):
            raise ValueError(f"{event.location()}: {event.name} incompatível com o socket {key}.")
        if require_hooks and not any(f"bridge_udp_stage.so({event.name}+" in line for line in event.stack):
            raise ValueError(f"{event.location()}: {event.name} sem o wrapper da sonda.")
        if event.name in endpoints[key]:
            raise ValueError(f"{event.location()}: {event.name} duplicado para o socket {key}.")
        endpoints[key][event.name] = event
    for key in sorted(sockets):
        edges = endpoints.get(key, {})
        if edges.keys() != {"bind", "close"} or edges["bind"].end >= edges["close"].start:
            raise ValueError(f"Vida de bind/close incompleta ou invertida no socket {key}.")
    by_fd = defaultdict(list)
    for key, edges in endpoints.items():
        by_fd[key[1]].append((edges["bind"].start, edges["close"].end))
    for fd, spans in by_fd.items():
        spans.sort()
        if any(previous[1] >= current[0] for previous, current in zip(spans, spans[1:])):
            raise ValueError(f"Gerações de mídia sobrepostas no FD {fd}.")
    return endpoints


def reject_descriptor_changes(events, intervals):
    inodes = {key[2] for key in intervals}
    for event in events:
        active_fds = {key[1] for key, edges in intervals.items()
                      if edges["bind"].start <= event.end and event.start <= edges["close"].end}
        if event.name in {"bind", "close"}:
            if not active_fds:
                continue
            args = event.call.partition("(")[2]
            descriptor = UDP_FD.match(args)
            if descriptor and int(descriptor[2]) in inodes:
                continue
            number = re.match(r"^\d+", args)
            result = RET.match(event.call)
            if result and int(result[2]) < 0:
                continue
            if not number or int(number[0]) in active_fds:
                raise ValueError(f"{event.location()}: {event.name} sem identidade de mídia suficiente.")
            continue
        if event.name.startswith("io_uring_"):
            result = RET.match(event.call)
            if not result or int(result[2]) >= 0:
                raise ValueError(f"{event.location()}: io_uring incompatível com a prova por syscall.")
            continue
        if event.name in {"fcntl", "fcntl64"} and not re.search(r"\bF_DUPFD(?:_CLOEXEC)?\b", event.call):
            if RET.match(event.call) or not active_fds:
                continue
            raise ValueError(f"{event.location()}: fcntl incompleto durante vida de socket de mídia.")
        if not active_fds:
            continue
        result = RET.match(event.call)
        if not result:
            raise ValueError(f"{event.location()}: {event.name} incompleto durante vida de socket de mídia.")
        returned = int(result[2])
        if returned < 0:
            continue
        args = result[1]
        if event.name == "close_range":
            match = re.fullmatch(r"(\d+)(?:<[^>]*>)?,\s*(\d+|~0U|UINT_MAX),\s*(.+)", args)
            if not match:
                raise ValueError(f"{event.location()}: faixa de close_range indeterminada.")
            first = int(match[1])
            last = int(match[2]) if match[2].isdigit() else 2**32 - 1
            if "CLOSE_RANGE_UNSHARE" not in match[3] and (
                    match[3] == "CLOSE_RANGE_CLOEXEC" or all(not first <= fd <= last for fd in active_fds)):
                continue
        else:
            operands = re.match(r"(\d+)(?:<[^>]*>)?(?:,\s*(\d+)(?:<[^>]*>)?)?", args)
            if not operands:
                raise ValueError(f"{event.location()}: operandos de duplicação indeterminados.")
            used = {int(operands[1]), returned}
            if event.name in {"dup2", "dup3"} and operands[2] is not None:
                used.add(int(operands[2]))
            if active_fds.isdisjoint(used):
                continue
        raise ValueError(f"{event.location()}: {event.name} altera o universo de FDs de mídia observado.")


def audit(directory, result):
    batches = result["lifecycle_batches"]
    sockets = {socket_key(row) for batch in batches for row in batch["sockets"]}
    if not sockets or type(result["tracks_bound_ports"]) is not bool:
        raise ValueError("Manifesto sem sockets de mídia ou sem modo de registro válido.")
    require_hooks = result["tracks_bound_ports"] or bool(result.get("instrument_sha256"))
    events, traces = relevant_events(directory, sockets)
    intervals = binding_intervals(events, sockets, require_hooks)
    reject_descriptor_changes(events, intervals)
    recycles = []
    for row in result["fd_recycles"]:
        before, after = socket_key(row["before"]), socket_key(row["after"])
        if (before not in intervals or after not in intervals or before[1] != after[1]
                or before[0] == after[0] or before[2] == after[2]
                or intervals[before]["close"].end >= intervals[after]["bind"].start):
            raise ValueError(f"Reciclagem de FD sem intervalo válido em {row['call_id']}.")
        recycles.append({"call_id": row["call_id"], "before": row["before"], "after": row["after"]})
    if not recycles:
        raise ValueError("Nenhuma reciclagem de descritor comprovada.")
    return {
        "status": "PASS",
        "scope": "syscalls observadas nos TIDs com pilha RTPengine e inodes do manifesto",
        "requires_hooks": require_hooks,
        "sockets": [{"port": key[0], "fd": key[1], "inode": key[2],
                     **{name: {"tid": edge.tid, "line": edge.line, "start_ns": edge.start, "end_ns": edge.end}
                        for name, edge in sorted(intervals[key].items())}} for key in sorted(sockets)],
        "fd_recycles": recycles,
        "trace_sha256": {path.name: digest(path) for path in traces},
    }


def bind_media(report, result, media):
    intervals = {socket_key(row): row for row in report["sockets"]}
    bindings = []
    for phase, captured in zip(result["lifecycle_batches"], media["batches"], strict=True):
        start = captured["first_ingress_realtime_ns"]
        end = captured["last_egress_realtime_ns"]
        if phase["label"] != captured["label"] or not 0 < start <= end:
            raise ValueError("Fase de mídia incompatível com o manifesto.")
        for socket in phase["sockets"]:
            life = intervals[socket_key(socket)]
            if not life["bind"]["end_ns"] <= start <= end <= life["close"]["start_ns"]:
                raise ValueError(f"PCAP fora do intervalo de bind/close para {phase['label']} na porta {socket['port']}.")
        bindings.append({"label": phase["label"], "first_ingress_realtime_ns": start, "last_egress_realtime_ns": end})
    return bindings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("result_json", type=Path)
    parser.add_argument("--bind-media", action="store_true",
                        help="reprocessa wire.pcap, events.bin e tcpdump.log ao lado de result.json")
    args = parser.parse_args()
    try:
        result = json.loads(args.result_json.read_text(encoding="utf-8"))
        report = audit(args.directory, result)
        report["result_sha256"] = digest(args.result_json)
        if args.bind_media:
            from audit_bridge_udp_stage import audit_lifecycle
            media_dir = args.result_json.parent
            media = audit_lifecycle(media_dir / "wire.pcap", media_dir / "events.bin",
                                    result["lifecycle_batches"], capture_log=media_dir / "tcpdump.log")
            report["media_bindings"] = bind_media(report, result, media)
            report["media_inputs_sha256"] = media["inputs_sha256"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
