#!/usr/bin/env python3
"""Identifica suspeitas de stall em artefatos locais de uma rodada SIPp."""

import argparse
from bisect import bisect_right
import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path


@dataclass(frozen=True)
class Process:
    pid: int
    start_ticks: int


@dataclass(frozen=True)
class SipRow:
    wall: float
    attempts: int
    successful: int


@dataclass(frozen=True)
class Reading:
    mono: float
    attempts: int
    successful: int
    sessions: int
    managed: int

    def progress(self, previous):
        return (self.successful > previous.successful or self.sessions != previous.sessions
                or self.managed > previous.managed)


def clock(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("relógio inválido")
    return float(value)


def count(value):
    if type(value) is not int or value < 0:
        raise ValueError("contador inválido")
    return value


def parse_process(text):
    try:
        pid, start = (int(part) for part in text.split(":"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use PID:START_TICKS") from exc
    if pid < 1 or start < 1:
        raise argparse.ArgumentTypeError("PID e start_ticks devem ser positivos")
    return Process(pid, start)


def parse_uac(text):
    identity, sep, path = text.partition("=")
    if not sep or not path:
        raise argparse.ArgumentTypeError("use PID:START_TICKS=CAMINHO")
    return parse_process(identity), Path(path)


def read_uac(path):
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=";")
        required = {"CurrentTime", "OutgoingCall(C)", "SuccessfulCall(C)"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("campos do CSV SIPp ausentes")
        for row in reader:
            timestamp = row.get("CurrentTime")
            if not timestamp:
                raise ValueError("relógio SIPp ausente")
            wall = clock(float(timestamp.rsplit("\t", 1)[-1]))
            attempts = count(int(row["OutgoingCall(C)"]))
            successful = count(int(row["SuccessfulCall(C)"]))
            if rows and wall < rows[-1].wall:
                raise ValueError("relógio SIPp retrocedeu")
            if rows and (attempts < rows[-1].attempts or successful < rows[-1].successful):
                raise ValueError("contador SIPp retrocedeu")
            if successful > attempts:
                raise ValueError("sucessos SIPp acima das tentativas")
            rows.append(SipRow(wall, attempts, successful))
    return [row.wall for row in rows], rows


def has_processes(row, expected):
    # Arrays históricos podiam conter daemons estrangeiros. Apenas entradas
    # esperadas são usadas e dados como cmdline não entram no relatório.
    processes = row.get("processes")
    if not isinstance(processes, list):
        return False
    found = {}
    for p in processes:
        if not isinstance(p, dict) or type(p.get("pid")) is not int:
            continue
        pid = p["pid"]
        if pid in expected:
            if pid in found or type(p.get("start_ticks")) is not int:
                return False
            found[pid] = p["start_ticks"], p.get("comm")
    return found == expected


def align(row, mono, wall, expected, uac, max_gap, max_skew, offset):
    if "ng_error" in row or not has_processes(row, expected):
        return None
    wall_age = wall - (mono + offset)
    if abs(wall_age) > max_skew:
        return None
    attempts = successful = 0
    for times, records in uac:
        index = bisect_right(times, wall) - 1
        if index < 0 or wall - times[index] > max_gap:
            return None
        attempts += records[index].attempts
        successful += records[index].successful
    try:
        ng = row["ng"]
        sessions = count(ng["current"]["sessionsown"])
        managed = count(ng["total"]["managedsessions"])
    except (KeyError, TypeError, ValueError):
        return None
    return Reading(mono, attempts, successful, sessions, managed)


def replay(lines, expected, uac, *, duration, min_attempts, max_gap, max_skew):
    first_mono = previous_mono = offset = None
    previous = anchor = active_since = last_activity = None
    adequate_coverage = False
    total_attempts = 0
    valid = excluded = 0
    events = []
    event = None
    for line in lines:
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError("amostra inválida")
        mono, wall = clock(row.get("ts_mono")), clock(row.get("ts_wall"))
        if first_mono is None:
            first_mono = mono
            offset = wall - mono
        if previous_mono is not None and mono <= previous_mono:
            raise ValueError("relógio monotônico retrocedeu ou repetiu")
        previous_mono = mono
        current = align(row, mono, wall, expected, uac, max_gap, max_skew, offset)
        if current:
            valid += 1
        continuous = previous is not None and current is not None and (
            mono - previous.mono <= max_gap
            and current.managed >= previous.managed
            and current.attempts >= previous.attempts
            and current.successful >= previous.successful
        )
        if not continuous:
            excluded += 1
            if event is not None:
                event["fim"] = "telemetria_interrompida"
            previous = anchor = current
            event = active_since = last_activity = None
            continue

        delta = current.attempts - previous.attempts
        total_attempts += delta
        if last_activity is None or mono - last_activity > max_gap:
            if event is not None:
                event["fim"] = "tentativas_interrompidas"
            event = last_activity = None
            active_since = anchor = previous
        if delta:
            last_activity = mono
        if last_activity is not None:
            adequate_coverage |= (mono - active_since.mono >= duration
                                  and current.attempts - active_since.attempts >= min_attempts)
        if current.progress(previous) or last_activity is None:
            if event is not None:
                event["fim"] = "progresso"
            anchor = current
            event = None
        else:
            stalled = mono - anchor.mono
            attempts = current.attempts - anchor.attempts
            if stalled >= duration and attempts >= min_attempts:
                if event is None:
                    event = {
                        "inicio_s": round(anchor.mono - first_mono, 3),
                        "alerta_s": round(mono - first_mono, 3),
                        "sessoes_ng": current.sessions,
                        "fim": "fim_da_coleta",
                    }
                    events.append(event)
                event["ultimo_s"] = round(mono - first_mono, 3)
                event["tentativas"] = attempts
        previous = current

    status = "STALL_SUSPECT" if events else "NO_STALL_OBSERVED" if adequate_coverage else "INSUFFICIENT_EVIDENCE"
    return {
        "schema": 1,
        "status": status,
        "amostras_com_identidade_e_contadores": valid,
        "intervalos_excluidos": max(0, excluded - 1),
        "tentativas_em_intervalos_verificados": total_attempts,
        "eventos": events,
        "limiares": {
            "duracao_s": duration,
            "tentativas_minimas": min_attempts,
            "intervalo_s": max_gap,
            "desvio_entre_relogios_s": max_skew,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sampler", type=Path, required=True)
    parser.add_argument("--uac", type=parse_uac, action="append", required=True, metavar="PID:START_TICKS=CSV")
    parser.add_argument("--rtpengine", type=parse_process, required=True, metavar="PID:START_TICKS")
    parser.add_argument("--duration", type=float, default=15.0, help="duração mínima sem progresso")
    parser.add_argument("--min-attempts", type=int, default=20)
    parser.add_argument("--max-gap", type=float, default=3.0, help="intervalo máximo em segundos")
    parser.add_argument("--max-clock-skew", type=float, default=0.25)
    args = parser.parse_args()
    for seconds in (args.duration, args.max_gap, args.max_clock_skew):
        if not math.isfinite(seconds) or seconds <= 0:
            parser.error("os limites de tempo devem ser positivos e finitos")
    if args.min_attempts < 1:
        parser.error("o mínimo de tentativas deve ser positivo")
    expected = {args.rtpengine.pid: (args.rtpengine.start_ticks, "rtpengine")}
    uac_sources = set()
    for process, path in args.uac:
        resolved = path.resolve()
        if process.pid in expected or resolved in uac_sources:
            parser.error("processo ou CSV repetido")
        uac_sources.add(resolved)
        expected[process.pid] = process.start_ticks, "sipp"
    try:
        uac = [read_uac(path) for _, path in args.uac]
        with args.sampler.open(encoding="utf-8-sig") as samples:
            result = replay(samples, expected, uac, duration=args.duration, min_attempts=args.min_attempts,
                            max_gap=args.max_gap, max_skew=args.max_clock_skew)
    except (OSError, ValueError, TypeError, csv.Error, OverflowError):
        result = {"schema": 1, "status": "INPUT_ERROR"}
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 2 if result["status"] in ("INPUT_ERROR", "INSUFFICIENT_EVIDENCE") else 0


if __name__ == "__main__":
    raise SystemExit(main())
