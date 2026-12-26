#!/usr/bin/env python3
"""Audita uma rodada instrumentada ou um bloco de sobrecarga epoll no Bridge."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

from bridge_bracket import PLAN, inspect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "network"))
from analyze_ng_capture import ng_commands, verified_files
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opensips"))
from audit_sip_ng_teardown import audit as audit_sip_ng


DESIGN = {**PLAN, "window": 30, "shards": 1}
ORDER = ("control-a", "observed-a", "observed-b", "control-b")


def observer_summary(directory, result, size):
    info = result["rtpengine_epoll_observer"]
    report = directory / "epoll-observer.tsv"
    raw = report.read_bytes()
    report_sha = hashlib.sha256(raw).hexdigest()
    manifest = (directory / "manifest.sha256").read_text().splitlines()
    [daemon] = result["system"]["cpu"]["process_pids"]["rtpengine"]
    if (not info["loaded"] or info["library"] not in result["rtpengine_topology"]["loaded_libraries"]
            or info["daemon_exit_code"] != 0
            or info["pid"] != daemon[0] or info["report_sha256"] != report_sha
            or f"{report_sha}  {report.name}" not in manifest):
        raise ValueError("Biblioteca ou relatório do observador sem proveniência.")
    header, *table, footer = raw.decode().splitlines()
    snapshot = result["rtpengine_topology"]["sustained"]
    expected = {thread["tid"]: thread.get("name", "poller") for thread in snapshot["pollers"]}
    expected.update({t["tid"]: t["name"] for t in snapshot["auxiliary_threads"] if t["name"] == "cpoller"})
    rows = list(csv.DictReader(table, delimiter="\t"))
    if (header != f"schema\tepoll-wait-summary-v1\tpid\t{info['pid']}"
            or footer != f"end\treported\t{len(expected)}\tomitted\t0\tdropped\t0"
            or len(rows) != len(expected)
            or {int(row["tid"]) for row in rows} != expected.keys()):
        raise ValueError("PID, TIDs ou cobertura do observador divergem.")
    media, control = [], []
    for row in rows:
        tid = int(row["tid"])
        role = expected[tid]
        if row["name"] not in (role, "rtpengine"):
            raise ValueError("Nome inicial do worker incompatível com a topologia.")
        calls, ready, empty, errors, events, timed = (
            int(row[key]) for key in ("calls", "ready", "empty", "errors", "events", "timed")
        )
        histogram = [int(count) for count in row["returned_bins"].split(",")]
        peak, full = int(row["peak_events"]), int(row["full"])
        if (min(ready, empty, errors, *histogram) < 0 or len(histogram) != 9
                or calls != ready + empty + errors or timed != calls or sum(histogram) != ready
                or not 0 <= full <= ready or not 0 <= peak <= events or not ready <= events <= ready * peak):
            raise ValueError("Contadores ou histograma do observador incompatíveis.")
        if role == "poller":
            if peak > size or (calls and (int(row["min_request"]) != size or int(row["max_request"]) != size)):
                raise ValueError("O limite de eventos observado nos pollers diverge do plano.")
            media.append({"tid": tid, "name_at_registration": row["name"], "calls": calls,
                          "ready": ready, "events": events, "peak_events": peak, "full": full,
                          "returned_bins": histogram})
        else:
            control.append(events)
    if not any(row["events"] for row in media) or (control and not any(control)):
        raise ValueError("Atividade ausente nos pollers monitorados.")
    return {"sha256": info["sha256"], "report_sha256": report_sha, "media": media}


def audit_round(root, size, calls, *, observed):
    directory = root / "bridge"
    entry = inspect(directory, calls, plan=DESIGN if calls == 128 else PLAN)
    if entry["status"] != "PASS_EXPLORATORIO":
        raise ValueError(f"{root.name}: " + "; ".join(entry["reasons"]))
    result = json.loads((directory / "result.json").read_bytes())
    topology = result["rtpengine_topology"]
    if (f"--poller-size={size}" not in topology["sustained"]["argv"]
            or not result["parameters"]["sipp_no_stdin"]):
        raise ValueError(f"{root.name}: parâmetros do poller ou do gerador divergentes.")

    ng = root / "ng"
    verified_files(ng)
    wire = ng_commands(ng / "ng.pcap", (ng / "tcpdump.log").read_text())
    deletes = wire["commands"]["delete"]
    if (wire["orphan_reply_cookies"]
            or not deletes["ok"] == deletes["requests"] == entry["metrics"]["successful_calls"]):
        raise ValueError(f"{root.name}: cobertura dos DELETEs NG divergente.")
    teardown = audit_sip_ng(directory, "192.168.56.20")
    if (not teardown["full_identity_coverage"] or teardown["ng_residual_count"] != 0
            or teardown["counts"]["with_delete"] != deletes["ok"]):
        raise ValueError(f"{root.name}: diálogo SIP ou identidade NG sem comprovação de encerramento.")
    entry["sip_ng_teardown"] = teardown
    if observed:
        entry["observer"] = observer_summary(directory, result, size)
    elif "rtpengine_epoll_observer" in result or (directory / "epoll-observer.tsv").exists():
        raise ValueError(f"{root.name}: relatório inesperado no controle.")
    entry["rtp_internal_p99_max_ms"] = max(
        p99 for capture in entry["captures"] for p99 in capture["rtp_internal_p99_ms"].values()
    )
    return result, entry


def audit(root, size, calls=128):
    rounds = {}
    identity, observer_identity, prev_end = None, None, ""
    for arm in ORDER:
        observed = arm.startswith("observed-")
        result, entry = audit_round(root / arm, size, calls, observed=observed)
        if result["run_id"] != arm or not prev_end < result["started_utc"] < result["ended_utc"]:
            raise ValueError(f"{arm}: ordem ou identificação da rodada divergente.")
        prev_end = result["ended_utc"]
        topology = result["rtpengine_topology"]
        argv = topology["sustained"]["argv"]
        libraries = set(topology["loaded_libraries"])
        info = result.get("rtpengine_epoll_observer")
        if info:
            libraries.discard(info["library"])
        environment = tuple(result["environment"][key] for key in ("hostname", "kernel", "cpu_model"))
        provenance = (result["hashes_inputs"], result["config_sha256"],
                      result["opensips_rtpengine_module"]["sha256"], result["parameters"], argv,
                      libraries, environment)
        if identity is None:
            identity = provenance
        if provenance != identity:
            raise ValueError(f"{arm}: entradas ou configuração divergentes.")
        if observed:
            library = info["library"], info["sha256"]
            if observer_identity is None:
                observer_identity = library
            if library != observer_identity:
                raise ValueError("As bibliotecas dos braços observados divergem.")
        rounds[arm] = entry
    cpu = {arm: row["cpu_single_core_pct"] for arm, row in rounds.items()}
    return {"status": "PASS_EXPLORATORIO", "size": size, "rounds": rounds,
            "paired_cpu_delta_pct": [100 * (cpu[f"observed-{n}"] / cpu[f"control-{n}"] - 1) for n in ("a", "b")],
            "paired_rtp_p99_delta_ms": [
                rounds[f"observed-{n}"]["rtp_internal_p99_max_ms"] - rounds[f"control-{n}"]["rtp_internal_p99_max_ms"]
                for n in ("a", "b")
            ],
            "control_cpu_delta_pct": 100 * (cpu["control-b"] / cpu["control-a"] - 1)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--size", required=True, type=int, choices=(16, 32, 64, 128, 256))
    parser.add_argument("--calls", type=int, choices=(128, 1000), default=128)
    parser.add_argument("--single", action="store_true", help="audita uma rodada instrumentada")
    args = parser.parse_args()
    try:
        if args.single:
            _, report = audit_round(args.root, args.size, args.calls, observed=True)
        else:
            report = audit(args.root, args.size, args.calls)
        print(json.dumps(report, indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Evidência do observador inválida: {exc}\n")
