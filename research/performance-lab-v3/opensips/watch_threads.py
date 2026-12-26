#!/usr/bin/env python3
"""Acompanha o sampler P2 e coleta tarefas em offsets previamente escolhidos."""

import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import stat
import sys
import time

from collect_threads import ProcDirectory, Rejected, collect, identity, unavailable
from replay_stall import Process, clock, parse_process


SCOPE = "pid_start_ticks_tree_session"
MAX_LINE_BYTES = 1_048_576
MAX_LINES_PER_POLL = 512
MAX_PROCESSES = 64


class InvalidSampler(ValueError):
    """O arquivo de amostras deixou de seguir o contrato append-only."""


class SamplerTail:
    def __init__(self, path):
        self.path = path
        self.stream = None
        self.latest = None
        self.last_timestamp = None

    def close(self):
        if self.stream is not None:
            self.stream.close()

    def poll(self):
        if self.stream is None:
            try:
                flags = os.O_RDONLY
                for flag in ("O_NOFOLLOW", "O_CLOEXEC", "O_NONBLOCK", "O_BINARY"):
                    flags |= getattr(os, flag, 0)
                fd = os.open(self.path, flags)
            except FileNotFoundError:
                return None
            self.stream = os.fdopen(fd, "rb")
        opened = os.fstat(self.stream.fileno())
        current = self.path.stat(follow_symlinks=False)
        if (not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)
                or opened.st_size < self.stream.tell()):
            raise InvalidSampler()
        for _ in range(MAX_LINES_PER_POLL):
            position = self.stream.tell()
            line = self.stream.readline(MAX_LINE_BYTES + 1)
            if len(line) > MAX_LINE_BYTES:
                raise InvalidSampler()
            if not line.endswith(b"\n"):
                self.stream.seek(position)
                return self.latest
            try:
                message = json.loads(line)
                timestamp = clock(message["ts_mono"])
            except (ValueError, TypeError, KeyError, OverflowError):
                self.latest = None
                continue
            if self.last_timestamp is not None and timestamp <= self.last_timestamp:
                raise InvalidSampler()
            self.last_timestamp = timestamp
            self.latest = timestamp, message
        # Ainda não foi possível garantir que esta é a última linha completa.
        return None


def positive_int(value):
    return type(value) is int and value > 0


def target_processes(sample, root):
    if sample.get("process_scope") != SCOPE or "error" in sample:
        return None
    rows = sample.get("processes")
    if not isinstance(rows, list):
        return None
    found = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        owner, owner_start = row.get("scope_root_pid"), row.get("scope_root_start_ticks")
        if (row.get("comm") != "opensips" or not positive_int(owner) or owner != root.pid
                or not positive_int(owner_start) or owner_start != root.start_ticks):
            continue
        pid, start = row.get("pid"), row.get("start_ticks")
        if (not positive_int(pid) or not positive_int(start) or start < root.start_ticks
                or pid in found or len(found) == MAX_PROCESSES):
            return None
        found[pid] = start
    if found.get(root.pid) != root.start_ticks:
        return None
    return [Process(pid, start) for pid, start in sorted(found.items())]


def capture(proc, root, processes, uid):
    try:
        with proc.directory(str(root.pid)) as directory:
            identity(directory, root.pid, root.pid, uid, start_ticks=root.start_ticks, require_opensips=True)
            snapshot = collect(proc, processes, uid)
            identity(directory, root.pid, root.pid, uid, start_ticks=root.start_ticks, require_opensips=True)
    except Rejected:
        return {"estado": "indisponivel", "motivo": "raiz_divergente"}
    except (OSError, ValueError, KeyError, IndexError) as exc:
        return {"estado": "indisponivel", "motivo": unavailable(exc)}
    return {"estado": "coletado", "tarefas": snapshot}


def watch(tail, proc, root, uid, anchor, offsets, tolerance, emit, *,
          monotonic=time.monotonic, sleep=time.sleep):
    missed = 0
    for offset in offsets:
        target = anchor + offset
        deadline = target + tolerance
        report = {"schema": 1, "offset_s": offset}
        reason = "janela_expirada"
        while (now := monotonic()) <= deadline:
            sample = tail.poll()
            now = monotonic()
            if now > deadline:
                break
            if sample is not None:
                timestamp, row = sample
                if target <= timestamp <= now:
                    processes = target_processes(row, root)
                    reason = "escopo_sem_raiz_verificada"
                    if processes and monotonic() <= deadline:
                        report["offset_amostra_s"] = round(timestamp - anchor, 6)
                        report.update(capture(proc, root, processes, uid))
                        break
                else:
                    reason = "sem_amostra_na_janela"
            else:
                reason = "sem_amostra_completa"
            if now >= deadline:
                break
            sleep(min(0.2, deadline - now))
        if "estado" not in report:
            report.update(estado="indisponivel", motivo=reason)
        if report["estado"] != "coletado":
            missed += 1
        emit(report)
    return missed


def bounded(values, *, low, high):
    return all(math.isfinite(value) and low <= value <= high for value in values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sampler", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="arquivo JSONL novo")
    parser.add_argument("--opensips-root", type=parse_process, required=True, metavar="PID:START_TICKS")
    parser.add_argument("--anchor-mono", type=float, required=True, help="tempo monotônico de referência, em s")
    parser.add_argument("--at", type=float, action="append", required=True, metavar="OFFSET_S")
    parser.add_argument("--tolerance", type=float, default=2.0)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("o watcher ao vivo requer Linux")
    if not bounded([args.anchor_mono], low=0, high=time.monotonic() + 30):
        parser.error("âncora monotônica inválida")
    if not bounded([args.tolerance], low=0.2, high=5):
        parser.error("a tolerância deve estar entre 0,2 e 5 s")
    offsets = args.at
    if (len(offsets) > 12 or not bounded(offsets, low=0, high=1800)
            or any(right - left <= args.tolerance for left, right in zip(offsets, offsets[1:]))):
        parser.error("informe até 12 offsets crescentes entre 0 e 1800 s, com janelas disjuntas")

    try:
        with ExitStack() as cleanup:
            fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
            out = cleanup.enter_context(os.fdopen(fd, "w", encoding="utf-8"))

            def emit(row):
                print(json.dumps(row, allow_nan=False, separators=(",", ":")), file=out, flush=True)

            proc = cleanup.enter_context(ProcDirectory.open("/proc"))
            tail = SamplerTail(args.sampler)
            cleanup.callback(tail.close)
            try:
                missed = watch(tail, proc, args.opensips_root, os.geteuid(), args.anchor_mono,
                               offsets, args.tolerance, emit)
            except (OSError, InvalidSampler):
                emit({"schema": 1, "estado": "indisponivel", "motivo": "sampler_invalido_ou_inacessivel"})
                return 2
    except OSError:
        print("watcher: evidência ou procfs indisponível", file=sys.stderr)
        return 2
    return int(bool(missed))


if __name__ == "__main__":
    raise SystemExit(main())
