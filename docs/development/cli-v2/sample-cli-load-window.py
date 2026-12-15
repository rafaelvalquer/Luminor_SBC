#!/usr/bin/env python3
"""Measure an authorized SBC load window with the CLI off or sampled."""
import argparse
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time

COMMANDS = (("health",), ("doctor",), ("media", "sessions"))


def positive(value):
    quantity = int(value)
    if quantity <= 0:
        raise argparse.ArgumentTypeError("use um inteiro positivo")
    return quantity


def emit(output, event, **fields):
    print(json.dumps({"event": event, "utc_ns": time.time_ns(), **fields}), file=output, flush=True)


class Stop:
    requested = False

    def request(self, *_):
        self.requested = True

    def wait_until(self, target):
        while not self.requested:
            remaining = target - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(remaining, 0.2))
        return True


def run_probe(verified, command, deadline, timeout, stop):
    started = time.monotonic()
    if started >= deadline or stop.requested:
        return None
    started_utc = time.time_ns()
    limit = min(deadline, started + timeout)
    outcome, code = "exited", None
    try:
        process = subprocess.Popen(
            ["/proc/self/fd/" + str(verified), "--json", *command],
            pass_fds=(verified,), start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except OSError:
        outcome = "start_failed"
    else:
        try:
            while not stop.requested:
                remaining = limit - time.monotonic()
                if remaining <= 0:
                    outcome = "timed_out"
                    break
                try:
                    code = process.wait(timeout=min(remaining, 0.2))
                    break
                except subprocess.TimeoutExpired:
                    continue
            else:
                outcome = "cancelled"
        finally:
            if code is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
    return {"command": " ".join(command), "outcome": outcome, "exit_code": code,
            "started_utc_ns": started_utc, "elapsed_ns": round((time.monotonic() - started) * 1_000_000_000)}


def record_window(args, candidate, output, stop, scheduled):
    emit(output, "scheduled", schema_version=1, window_id=args.window_id, condition=args.condition,
         scheduled_utc=args.start_at, duration_s=args.duration, interval_s=args.interval,
         command_timeout_s=args.timeout, binary_sha256=args.sha256)
    if stop.wait_until(scheduled):
        emit(output, "finished", outcome="cancelled_before_start", probes=0, skipped_slots=0)
        return 1

    deadline = scheduled + args.duration
    started = time.monotonic()
    if started >= deadline:
        emit(output, "finished", outcome="window_missed", probes=0, skipped_slots=0)
        return 1
    emit(output, "started", lag_ns=max(0, round((started - scheduled) * 1_000_000_000)))

    count, skipped = 0, 0
    if args.condition == "baseline":
        stop.wait_until(deadline)
    else:
        slots = (args.duration + args.interval - 1) // args.interval
        slot = skipped = min(slots, int((started - scheduled) // args.interval))
        while slot < slots and not stop.wait_until(scheduled + slot * args.interval):
            for command in COMMANDS:
                result = run_probe(candidate.fileno(), command, deadline, args.timeout, stop)
                if result is None:
                    break
                emit(output, "probe", slot=slot, **result)
                count += 1
            next_slot = max(slot + 1, int((time.monotonic() - scheduled) // args.interval) + 1)
            skipped += max(0, min(next_slot, slots) - slot - 1)
            slot = next_slot
        stop.wait_until(deadline)

    elapsed = max(0, round((time.monotonic() - started) * 1_000_000_000))
    candidate.seek(0)
    verified = hashlib.file_digest(candidate, "sha256").hexdigest() == args.sha256
    outcome = "completed"
    if not verified:
        outcome = "candidate_changed"
    elif stop.requested:
        outcome = "cancelled"
    emit(output, "finished", outcome=outcome, elapsed_ns=elapsed, probes=count,
         skipped_slots=skipped, candidate_verified=verified)
    return 0 if outcome == "completed" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, help="candidato Linux em staging somente leitura")
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", required=True, help="novo arquivo JSONL")
    parser.add_argument("--window-id", required=True, help="identificador usado também nos dados do gerador")
    parser.add_argument("--condition", required=True, choices=("baseline", "diagnostics"))
    parser.add_argument("--start-at", required=True, type=positive, help="início em segundos Unix UTC")
    parser.add_argument("--duration", required=True, type=positive, help="duração em segundos")
    parser.add_argument("--interval", type=positive, default=10, help="intervalo entre rodadas em segundos")
    parser.add_argument("--timeout", type=positive, default=10, help="prazo máximo de cada diagnóstico em segundos")
    args = parser.parse_args()
    args.sha256 = args.sha256.lower()
    if not re.fullmatch(r"[0-9a-f]{64}", args.sha256) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", args.window_id):
        parser.error("SHA-256 ou ID de janela inválido")
    if sys.platform != "linux":
        parser.error("o amostrador exige Linux")

    stop = Stop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, stop.request)
    try:
        descriptor = os.open(args.binary, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as candidate:
            mode = os.fstat(candidate.fileno()).st_mode
            if not stat.S_ISREG(mode) or mode & 0o111 == 0:
                parser.error("o candidato deve ser um arquivo regular executável")
            if hashlib.file_digest(candidate, "sha256").hexdigest() != args.sha256:
                parser.error("SHA-256 do candidato divergente")
            remaining = args.start_at - time.time()
            if remaining <= 0:
                parser.error("o início da janela já passou")
            scheduled = time.monotonic() + remaining
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                return record_window(args, candidate, output, stop, scheduled)
    except OSError:
        print("arquivo de candidato ou saída indisponível", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
