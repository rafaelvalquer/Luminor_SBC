#!/usr/bin/env python3
"""Vincula as amostras da sonda NG aos datagramas no relógio do kernel."""
import argparse
from collections import Counter
from hashlib import file_digest, sha256
import json
from math import ceil
from pathlib import Path
import re
import sys

from ng_probe import DEADLINE_NS, FIRST_PORT, LIFETIME_NS, PERIOD_NS, PING, parse_pong

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "capacity/monotonic"))
from protocol_canary import MAX_CONTROL_BYTES, MAX_CONTROL_PACKETS, MAX_FRAME, MIN_FRAME
from protocol_canary import control_records, parse_udp, pcap_records

LOOPBACK = "127.0.0.1"
STATUSES = {"pong", "timeout", "socket_error", "not_sent"}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read_probe(path):
    if path.stat().st_size > MAX_CONTROL_BYTES:
        raise ValueError("JSONL da sonda excede o limite da coleta")
    with path.open(encoding="utf-8") as stream:
        start = json.loads(stream.readline())
        if start["kind"] != "start" or start["period_ns"] != PERIOD_NS or start["deadline_ns"] != DEADLINE_NS:
            raise ValueError("metadados de início da sonda divergentes")
        ports = start["ports"]
        if len(ports) not in (1, 2, 4) or ports != list(range(FIRST_PORT, FIRST_PORT + len(ports))):
            raise ValueError("portas da sonda fora do perfil P4")
        rows = {}
        batches = 0
        latest_batch = start["started_mono_ns"] - PERIOD_NS
        last_event = start["started_mono_ns"]
        for line in stream:
            row = json.loads(line)
            if row["kind"] == "end":
                if (row["coverage_incomplete"] is not False or row["batches"] != batches
                        or not batches or len(rows) != batches * len(ports) or stream.read(1)
                        or row["ended_mono_ns"] < last_event):
                    raise ValueError("encerramento ou cobertura da sonda incompletos")
                return ports, rows
            if row["kind"] != "ping" or row["status"] not in STATUSES or not re.fullmatch("[0-9a-f]{24}", row["cookie"]):
                raise ValueError("linha de sonda inválida")
            position = len(rows) % len(ports)
            batch = row["batch_start_mono_ns"]
            if position == 0:
                if batch < latest_batch + PERIOD_NS or batch - start["started_mono_ns"] >= LIFETIME_NS:
                    raise ValueError("cadência ou duração da sonda divergente")
                latest_batch = batch
                batches += 1
            cookie = row["cookie"].encode("ascii")
            send = row["mono_send_ns"]
            if (cookie in rows or row["port"] != ports[position] or batch != latest_batch
                    or not start["started_mono_ns"] <= row["scheduled_mono_ns"] <= batch <= send):
                raise ValueError("cookie, porta ou ordem de amostragem divergente")
            expired_before_send = send >= batch + DEADLINE_NS
            if expired_before_send != (row["status"] == "not_sent"):
                raise ValueError("estado de envio diverge do prazo absoluto da sonda")
            if row["status"] == "pong":
                reply = row["mono_reply_ns"]
                if not send <= reply < batch + DEADLINE_NS or row["rtt_ns"] != reply - send:
                    raise ValueError("latência reportada pela sonda é inconsistente")
            last_event = max(last_event, row.get("mono_reply_ns", send), send)
            rows[cookie] = row
    raise ValueError("JSONL da sonda sem registro final")


def selected_datagrams(records, rows):
    matches = {}
    for number, (timestamp, frame) in enumerate(records, 1):
        if number > MAX_CONTROL_PACKETS:
            raise ValueError("coletor excede o limite de datagramas")
        packet = parse_udp(frame)
        if packet.src != LOOPBACK or packet.dst != LOOPBACK:
            continue
        cookie = packet.payload.partition(b" ")[0]
        row = rows.get(cookie)
        if row is None:
            continue
        port = row["port"]
        if packet.dport == port and packet.payload == cookie + PING:
            kind, local_port = "request", packet.sport
        elif packet.sport == port and parse_pong(packet.payload, cookie):
            kind, local_port = "reply", packet.dport
        else:
            raise ValueError(f"datagrama com cookie da sonda fora do contrato no quadro {number}")
        identity = cookie, kind
        if identity in matches:
            raise ValueError(f"datagrama da sonda duplicado no quadro {number}")
        matches[identity] = (timestamp, number, local_port, sha256(frame).digest())
    return matches


def correlate(rows, monotonic, wall):
    if monotonic.keys() != wall.keys() or any(monotonic[key][3] != wall[key][3] for key in wall):
        raise ValueError("PCAP e sidecar divergiram nos datagramas da sonda")
    for cookie, row in rows.items():
        key = cookie, "request"
        request = monotonic.get(key)
        reply = monotonic.get((cookie, "reply"))
        if request is None and (reply is not None or row["status"] in {"pong", "timeout"}):
            raise ValueError("solicitação transmitida diverge da captura")
        if request is not None and (row["status"] == "not_sent" or request[0] < row["mono_send_ns"]):
            raise ValueError("solicitação capturada diverge da amostra da sonda")
        result = {
            "port": row["port"], "status": row["status"],
            "send_wall_ns": wall[key][0] if request else row["wall_send_ns"],
            "launcher_lag_ns": row["batch_start_mono_ns"] - row["scheduled_mono_ns"],
        }
        if request:
            result.update(pre_wire_ns=request[0] - row["mono_send_ns"], request_wall_frame=wall[key][1],
                          request_monotonic_frame=request[1], request_mono_ns=request[0])
        if reply:
            if reply[2] != request[2] or reply[0] < request[0]:
                raise ValueError("resposta da sonda sem ordem ou porta de retorno correspondente")
            result.update(wire_rtt_ns=reply[0] - request[0], reply_wall_frame=wall[(cookie,"reply")][1],
                          reply_monotonic_frame=reply[1], reply_mono_ns=reply[0])
        if row["status"] == "pong":
            if not reply or row["mono_reply_ns"] < reply[0]:
                raise ValueError("pong observado sem resposta anterior na captura")
            result.update(post_wire_ns=row["mono_reply_ns"] - reply[0], probe_rtt_ns=row["rtt_ns"])
        elif reply:
            result["wire_pong_without_observation"] = (
                "before_deadline" if reply[0] < row["batch_start_mono_ns"] + DEADLINE_NS else "after_deadline"
            )
        yield result


def summarize(samples, ports):
    result = {}
    for port in ports:
        rows = [row for row in samples if row["port"] == port]
        delays = {}
        for field in ("launcher_lag_ns","pre_wire_ns","wire_rtt_ns","post_wire_ns","probe_rtt_ns"):
            values = sorted(row[field] for row in rows if field in row)
            if values:
                delays[field] = {"count":len(values),"p50":values[ceil(len(values)*0.5)-1],
                                 "p99":values[ceil(len(values)*0.99)-1],"max":values[-1]}
        result[str(port)] = {
            "samples": len(rows),
            "statuses": dict(Counter(row["status"] for row in rows)),
            "wire_pong_without_observation": dict(Counter(
                row["wire_pong_without_observation"] for row in rows if "wire_pong_without_observation" in row
            )),
            "delays_ns": delays,
        }
    return result


def audit(run):
    telemetry = run / "ng-diagnostic.jsonl"
    control = run / "clock-control"
    monotonic_path = control / "monotonic.bin"
    wall_path = control / "wall.pcap"
    log = control / "tcpdump.log"
    if any(path.stat().st_size > MAX_CONTROL_BYTES for path in (monotonic_path,wall_path,log)):
        raise ValueError("artefato de controle excede o limite")
    if b"0 packets dropped by kernel" not in log.read_bytes().splitlines():
        raise ValueError("tcpdump sem prova de zero descartes")
    ports,rows = read_probe(telemetry)
    monotonic = selected_datagrams(control_records(monotonic_path), rows)
    wall = selected_datagrams(pcap_records(wall_path,minimum=MIN_FRAME,maximum=MAX_FRAME,full=True),rows)
    samples = list(correlate(rows,monotonic,wall))
    if not any("wire_rtt_ns" in row for row in samples):
        raise ValueError("nenhuma resposta NG vinculada à captura")
    fingerprints = {path.name:digest(path) for path in (telemetry,monotonic_path,wall_path,log)}
    protocol_report = control / "protocol-report.json"
    if protocol_report.exists():
        protocol = json.loads(protocol_report.read_bytes())
        if protocol["status"] != "PASS" or any(
            protocol["inputs_sha256"].get(path.name) != fingerprints[path.name]
            for path in (monotonic_path,wall_path,log)
        ):
            raise ValueError("artefatos divergem da verificação anterior do sidecar")
        fingerprints[protocol_report.name] = digest(protocol_report)
    report = {
        "status":"PASS_CORRELATION","scope":"ng_probe_diagnostic_only",
        "inputs_sha256":fingerprints,
        "capture":summarize(samples,ports),
        "samples": samples,
    }
    result_path = run / "bridge/result.json"
    if result_path.exists():
        window = json.loads(result_path.read_bytes())["window"]
        start, stop = (round(window[name]*1e9) for name in ("start_epoch","end_epoch"))
        if start >= stop:
            raise ValueError("janela sustentada inválida")
        sustained = [row for row in samples if start <= row["send_wall_ns"] < stop]
        report["sustained"] = summarize(sustained,ports)
        report["inputs_sha256"]["bridge/result.json"] = digest(result_path)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(audit(args.run),indent=2))
    except (OSError,ValueError,KeyError,TypeError) as error:
        parser.exit(1,f"{error}\n")


if __name__ == "__main__":
    main()
