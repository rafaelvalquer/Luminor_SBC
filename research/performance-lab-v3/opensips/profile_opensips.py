"""Amostra pilhas de usuário dos processos OpenSIPS verificados pelo sampler."""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time

from collect_threads import ProcDirectory, identity
from replay_stall import parse_process
from watch_threads import SamplerTail, target_processes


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
                        "-F", "97", "--call-graph", "dwarf,4096", "--no-inherit",
                        "-p", ",".join(str(process.pid) for process in processes),
                        "-o", str(args.out), "--", "/usr/bin/sleep", str(args.duration)]
                result["argv"] = argv
                result["start_s"] = time.monotonic()
                completed = subprocess.run(argv, check=False, timeout=args.duration + 30)
                result["end_s"] = time.monotonic()
                result["exit_code"] = completed.returncode
                validate(proc, processes, args.opensips_sha256)
                if completed.returncode != 0 or not args.out.is_file() or not args.out.stat().st_size:
                    raise ValueError("perf não produziu um perfil utilizável")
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
    parser.add_argument("--opensips-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    now = time.monotonic()
    if (not math.isfinite(arguments.target_mono) or not now <= arguments.target_mono <= now + 180
            or not 5 <= arguments.duration <= 60 or len(arguments.opensips_sha256) != 64):
        parser.error("janela ou hash inválido")
    raise SystemExit(profile(arguments))
