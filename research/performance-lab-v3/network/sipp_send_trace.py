"""Trace successful and failed UDP sends on selected SIPp source ports."""

import argparse
from contextlib import contextmanager
from decimal import Decimal
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import time
from uuid import uuid4

from virtio_sched_trace import anchor, binding, calibrate, overruns, setting


SEND = re.compile(r"-(\d+)\s+\[(\d+)\]\s+\S+\s+([0-9]+\.[0-9]+):\s+"
                  r"(?:sys_sendto\((?P<pretty_entry>.*)\)|sys_enter_sendto:\s+(?P<raw_entry>.+)"
                  r"|(?:sys_sendto\s+->|sys_exit_sendto:)\s*(?P<exit>(?:0x)?[0-9a-f]+))$")
ARGUMENTS = re.compile(r"fd:\s*((?:0x)?[0-9a-f]+).*?\blen:\s*((?:0x)?[0-9a-f]+)")


def endpoint(value):
    address, port = value.split(":")
    return str(IPv4Address(bytes.fromhex(address)[::-1])), int(port, 16)


def sockets(pid, ports):
    proc = Path(f"/proc/{pid}")
    by_inode = {}
    for line in (proc / "net/udp").read_text().splitlines()[1:]:
        fields = line.split()
        local = endpoint(fields[1])
        if local[1] in ports:
            by_inode[int(fields[9])] = (local, endpoint(fields[2]))
    selected = {}
    for path in (proc / "fd").iterdir():
        try:
            link = path.readlink()
        except FileNotFoundError:
            continue
        match = re.fullmatch(r"socket:\[(\d+)\]", str(link))
        if match and int(match[1]) in by_inode:
            inode = int(match[1])
            local, remote = by_inode[inode]
            if remote[1] == 0:
                raise ValueError("socket RTP sem destino conectado")
            selected[int(path.name)] = {"inode": inode, "source": local, "destination": remote}
    if len(selected) != len(ports) or {row["source"][1] for row in selected.values()} != set(ports):
        raise ValueError("portas de origem sem vínculo unívoco com descritores UDP do emissor")
    return selected


def events(trace, selected, tids):
    pending = {}
    rows = []
    for line in trace:
        match = SEND.search(line)
        if not match:
            if "sendto" in line and not line.lstrip().startswith("#"):
                raise ValueError("formato inesperado para evento sendto")
            continue
        tid, cpu, at = match.groups()[:3]
        detail = match["pretty_entry"] or match["raw_entry"]
        tid, cpu, at = int(tid), int(cpu), int(Decimal(at) * 1_000_000_000)
        if tid not in tids:
            raise ValueError("trace contém TID fora do emissor inspecionado")
        if detail is not None:
            args = ARGUMENTS.search(detail)
            if args is None:
                raise ValueError("trace de entrada sem descritor ou tamanho")
            fd, length = (int(part, 16) for part in args.groups())
            if fd not in selected or tid in pending:
                raise ValueError("entrada de envio fora do filtro ou retorno ausente")
            pending[tid] = {"tid": tid, "cpu": cpu, "fd": fd, "enter_mono_ns": at, "bytes_requested": length}
        elif tid in pending:
            row = pending.pop(tid)
            result = int(match["exit"], 16)
            if result >= 1 << 63:
                result -= 1 << 64
            if result < -(1 << 31) or result > row["bytes_requested"] or at < row["enter_mono_ns"]:
                raise ValueError("retorno sendto incompatível com a entrada")
            rows.append({**row, "exit_mono_ns": at, "result": result})
    if pending:
        raise ValueError("captura encerrou com entrada sendto sem retorno")
    return sorted(rows, key=lambda row: row["enter_mono_ns"])


@contextmanager
def record(tracefs, pid, ports, report, helper, *, start_ns=None):
    if not 1 <= len(set(ports)) == len(ports) <= 64 or any(not 1 <= port < 65536 for port in ports):
        raise ValueError("selecione até 64 portas distintas")
    roster = binding(pid)
    if roster["pidns"] != os.readlink("/proc/self/ns/pid") or roster["netns"] != os.readlink("/proc/self/ns/net"):
        raise ValueError("execute a sonda no namespace PID e de rede do emissor")
    mapping, pause = calibrate(pid, roster, tracefs, helper, passive=True)
    tids = set(mapping.values())
    selected = sockets(pid, ports)
    instance = tracefs / "instances" / f"luminor_sipp_send_{uuid4().hex[:12]}"
    instance.mkdir()
    try:
        setting(instance / "tracing_on", 0)
        setting(instance / "trace_clock", "mono")
        if "[mono]" not in (instance / "trace_clock").read_text():
            raise ValueError("tracefs sem relógio comum monotônico")
        setting(instance / "buffer_size_kb", 2048)
        setting(instance / "options/overwrite", 0)
        setting(instance / "set_event_pid", " ".join(str(tid) for tid in sorted(tids)))
        entry = instance / "events/syscalls/sys_enter_sendto"
        exit_event = instance / "events/syscalls/sys_exit_sendto"
        setting(entry / "filter", " || ".join(f"fd == {fd}" for fd in sorted(selected)))
        setting(entry / "enable", 1)
        setting(exit_event / "enable", 1)
        if start_ns is not None:
            remaining_ns = start_ns - time.monotonic_ns()
            if remaining_ns < 0:
                raise ValueError("preparo terminou depois do início solicitado")
            time.sleep(remaining_ns / 1_000_000_000)
        initial = anchor()
        setting(instance / "tracing_on", 1)
        effective_start = time.monotonic_ns()
        if start_ns is not None and effective_start - start_ns > 5_000_000:
            setting(instance / "tracing_on", 0)
            raise ValueError("trace perdeu o início solicitado por mais de 5 ms")
        try:
            yield
        finally:
            setting(instance / "tracing_on", 0)
        effective_end = time.monotonic_ns()
        final = anchor()
        if binding(pid) != roster or sockets(pid, ports) != selected:
            raise ValueError("TID, namespace ou descritor mudou durante a coleta")
        loss = overruns(instance)
        if any(value for cpu in loss.values() for value in cpu.values()):
            raise ValueError("trace de envio com eventos perdidos")
        with (instance / "trace").open() as trace:
            rows = events(trace, selected, tids)
        if not rows:
            raise ValueError("trace sem envios selecionados: ausência de cobertura")
        with report.open("x", encoding="utf-8") as output:
            json.dump({"classification": "DIAGNOSTIC_ONLY", "clock": "mono",
                       "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                       "pid": pid, "roster": roster, "local_to_host_tid": mapping, "calibration_pause_ns": pause, "sockets": selected, "anchors": [initial, final],
                       "requested_start_ns": start_ns, "tracing_on_ns": effective_start,
                       "tracing_off_ns": effective_end, "overruns": loss, "events": rows}, output, indent=2)
            output.write("\n")
    finally:
        instance.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("seconds", type=float)
    parser.add_argument("report", type=Path)
    parser.add_argument("ports", type=int, nargs="+")
    parser.add_argument("--tracefs", type=Path, default=Path("/sys/kernel/tracing"))
    parser.add_argument("--start-ns", type=int)
    parser.add_argument("--helper", type=Path, required=True)
    args = parser.parse_args()
    if not 0.05 <= args.seconds <= 2:
        parser.error("a sonda aceita recortes entre 0,05 e 2 segundos")
    if args.start_ns is not None and not 0 < args.start_ns - time.monotonic_ns() <= 15_000_000_000:
        parser.error("informe um início monotônico até 15 segundos no futuro")
    with record(args.tracefs, args.pid, args.ports, args.report, args.helper, start_ns=args.start_ns):
        time.sleep(args.seconds)


if __name__ == "__main__":
    main()
