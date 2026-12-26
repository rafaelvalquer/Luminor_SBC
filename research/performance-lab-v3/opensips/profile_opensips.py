"""Amostra pilhas de usuário dos processos OpenSIPS verificados pelo sampler."""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time

from collect_threads import ProcDirectory, identity
from replay_stall import parse_process
from watch_threads import SamplerTail, target_processes

SAMPLE = re.compile(r"\s*([0-9]+)\s*/\s*[0-9]+\s+([0-9]+\.[0-9]+):\s+cpu-clock:u:\s*")


def validate(proc, processes, executable_hash):
    for process in processes:
        with proc.directory(str(process.pid)) as directory:
            identity(directory, process.pid, process.pid, os.geteuid(),
                     start_ticks=process.start_ticks, require_opensips=True)
            with open(f"/proc/{process.pid}/exe", "rb") as stream:
                observed = hashlib.file_digest(stream, "sha256").hexdigest()
            if observed != executable_hash:
                raise ValueError("executável do processo diverge da build")
            identity(directory, process.pid, process.pid, os.geteuid(),
                     start_ticks=process.start_ticks, require_opensips=True)


def next_scope(tail, root, target):
    deadline = target + 3
    while time.monotonic() <= deadline:
        latest = tail.poll()
        if latest is not None and target <= latest[0] <= time.monotonic():
            selected = target_processes(latest[1], root)
            if selected:
                return selected
        time.sleep(0.2)
    raise ValueError("janela sem escopo de processos verificado")


def check_samples(perf, path, processes, started, ended):
    env = {**os.environ, "DEBUGINFOD_URLS": "", "LC_ALL": "C"}
    result = subprocess.run(
        [str(perf), "script", "--ns", "-F", "pid,tid,time,event", "-i", str(path)],
        check=True, capture_output=True, text=True, timeout=30, env=env,
    )
    counts = {}
    times = []
    allowed = {process.pid for process in processes}
    for line in result.stdout.splitlines():
        match = SAMPLE.fullmatch(line)
        if match is None:
            continue
        pid, timestamp = int(match[1]), float(match[2])
        if pid not in allowed or not started <= timestamp <= ended:
            raise ValueError("amostra de perf fora dos PIDs ou da janela esperada")
        counts[pid] = counts.get(pid, 0) + 1
        times.append(timestamp)
    if not times:
        raise ValueError("perf gravou um arquivo sem amostras cpu-clock:u verificadas")
    return {"count": len(times), "first_mono_s": min(times), "last_mono_s": max(times),
            "per_pid": counts}


def profile(args):
    perf = args.perf.resolve(strict=True)
    with args.out.with_suffix(".json").open("x", encoding="utf-8") as evidence:
        result = {"schema": 1, "status": "indisponivel", "target_s": args.target_mono,
                  "duration_s": args.duration, "opensips_sha256": args.opensips_sha256}
        try:
            with closing(SamplerTail(args.sampler)) as tail, ProcDirectory.open("/proc") as proc:
                processes = next_scope(tail, args.root, args.target_mono)
                validate(proc, processes, args.opensips_sha256)
                result["processes"] = [{"pid": p.pid, "start_ticks": p.start_ticks} for p in processes]
                if args.out.exists() or args.out.is_symlink():
                    raise ValueError("arquivo perf já existe")
                argv = [str(perf), "record", "--clockid", "CLOCK_MONOTONIC", "-e", "cpu-clock:u",
                        "-F", "97", "--call-graph", f"dwarf,{args.stack_bytes}", "--no-inherit",
                        "-p", ",".join(str(process.pid) for process in processes),
                        "-o", str(args.out), "--", "/usr/bin/sleep", str(args.duration)]
                result["argv"] = argv
                result["start_s"] = time.monotonic()
                try:
                    completed = subprocess.run(argv, check=False, timeout=args.duration + 30)
                finally:
                    result["end_s"] = time.monotonic()
                    if args.out.is_file():
                        result["file_bytes"] = args.out.stat().st_size
                result["exit_code"] = completed.returncode
                validate(proc, processes, args.opensips_sha256)
                if completed.returncode != 0 or not args.out.is_file() or not args.out.stat().st_size:
                    raise ValueError("perf não produziu um perfil utilizável")
                with args.out.open("rb") as stream:
                    result["perf_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
                result["samples"] = check_samples(
                    perf, args.out, processes, result["start_s"], result["end_s"]
                )
                result["status"] = "coletado"
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError) as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        json.dump(result, evidence, indent=2)
        evidence.write("\n")
    return int(result["status"] != "coletado")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--perf", type=Path, required=True)
    parser.add_argument("--sampler", type=Path, required=True)
    parser.add_argument("--root", type=parse_process, required=True)
    parser.add_argument("--target-mono", type=float, required=True)
    parser.add_argument("--duration", type=int, required=True)
    parser.add_argument("--stack-bytes", type=int, choices=(4096, 8192, 16384), default=4096)
    parser.add_argument("--opensips-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    now = time.monotonic()
    if (not math.isfinite(arguments.target_mono) or not now <= arguments.target_mono <= now + 180
            or not 5 <= arguments.duration <= 60 or len(arguments.opensips_sha256) != 64):
        parser.error("janela ou hash inválido")
    raise SystemExit(profile(arguments))
