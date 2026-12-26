"""Resume a comparação ABBA de incidência de stall c350."""
from __future__ import annotations

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re

from analyze_identities import verify_files
from replay_stall import read_uac, replay

SEQUENCE = ["standard", "recovery", "recovery", "standard"]
P2_FILES = ("result.json", "sampler.jsonl", "uac.csv", "capture.log", "opensips.cfg")


def process_scope(directory):
    with (directory / "sampler.jsonl").open(encoding="utf-8") as evidence:
        for line in evidence:
            sample = json.loads(line)
            if sample.get("process_scope") != "pid_start_ticks_tree_session":
                continue
            rows = sample.get("processes", [])
            media = [row for row in rows if row["comm"] == "rtpengine"]
            callers = [row for row in rows if row["comm"] == "sipp"
                       and re.search(r"/uac\.xml(?:\s|$)", row.get("cmdline", ""))]
            if len(media) == len(callers) == 1:
                return {row["pid"]: (row["start_ticks"], row["comm"]) for row in media + callers}
    raise ValueError("escopo de RTPengine e UAC ausente")


def summary(directory, plan, variant):
    verify_files(directory, P2_FILES)
    run = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    parameters = run["parameters"]
    row = run["metrics_row"]
    if (run["mode"] != plan["mode"] or parameters["target_calls"] != plan["calls"]
            or parameters["caps"] != plan["caps"] or parameters["window_s"] != plan["window_s"]):
        raise ValueError("carga diverge do plano")
    if variant == "recovery":
        verified = (directory / "recovery-modules.check").read_text(encoding="utf-8").splitlines()
        expected = ["tm.so: OK", "rtp_relay.so: OK", "b2b_logic.so: OK", "b2b_entities.so: OK",
                    "rtpengine.so: OK"]
        if verified != expected:
            raise ValueError("validação dos módulos recovery ausente")
    with (directory / "opensips.cfg").open("rb") as config:
        if file_digest(config, "sha256").hexdigest() != run["config_sha256"]:
            raise ValueError("hash da configuração diverge do resultado")
    config = (directory / "opensips.cfg").read_text(encoding="utf-8")
    config = config.replace(parameters["runtime"] + "/modules", "<runtime>/modules")
    expected_processes = process_scope(directory)
    with (directory / "sampler.jsonl").open(encoding="utf-8") as samples:
        replay_report = replay(samples, expected_processes, [read_uac(directory / "uac.csv")],
                               duration=15, min_attempts=20, max_gap=3, max_skew=0.25)
    dropped = re.search(r"^([0-9]+) packets dropped by kernel$", (directory / "capture.log").read_text(), re.M)
    reasons = []
    if not dropped or int(dropped[1]) != 0:
        reasons.append("captura SIP sem prova de ausência de descartes")
    steal = row["host_steal_avg_pct"]
    if steal is None or steal > 5:
        reasons.append("steal ausente ou acima de 5%")
    attempts = row["total_calls_created"]
    if attempts != run["schedule"]["total_calls"] or attempts != replay_report["tentativas_em_intervalos_verificados"]:
        reasons.append("tentativas planejadas sem cobertura íntegra")
    if replay_report["status"] not in ("STALL_SUSPECT", "NO_STALL_OBSERVED"):
        reasons.append("replay inconclusivo")
    return {"round": directory.name, "variant": variant, "classification": run["classification"],
            "stall": replay_report["status"], "events": replay_report["eventos"],
            "success": row["successful_calls"], "attempts": attempts, "residual": row["ng_calls_after_bye"],
            "sip_p99_ms": row["setup_p99_ms"], "steal_pct": steal, "exclusions": reasons,
            "started": run["started_utc"], "ended": run["ended_utc"]}, run["hashes_inputs"], config


def campaign(directory):
    plan = json.loads((directory / "plan.json").read_text(encoding="utf-8-sig"))
    if plan["schema"] != 1 or plan["order"] != SEQUENCE * 3:
        raise ValueError("plano ABBA divergente")
    results = []
    reference = None
    previous_end = ""
    for index, variant in enumerate(plan["order"], 1):
        path = directory / f"{index:02d}-{variant}"
        try:
            row, hashes, config = summary(path, plan, variant)
        except FileNotFoundError:
            results.append({"round": path.name, "variant": variant, "exclusions": ["rodada pendente"]})
            continue
        if not previous_end < row["started"] < row["ended"]:
            row["exclusions"].append("ordem temporal divergente")
        previous_end = max(previous_end, row["ended"])
        if reference is None:
            reference = hashes, config
        elif reference != (hashes, config):
            row["exclusions"].append("binários compartilhados ou configuração diferem")
        results.append(row)
    blocks = []
    for start in range(0, len(results), len(SEQUENCE)):
        rows = results[start:start + len(SEQUENCE)]
        block = {"block": len(blocks) + 1, "eligible": not any(row["exclusions"] for row in rows)}
        if block["eligible"]:
            block["stalls"] = {variant: sum(row["stall"] == "STALL_SUSPECT" for row in rows
                                           if row["variant"] == variant) for variant in SEQUENCE[:2]}
        blocks.append(block)
    return {"rounds": results, "blocks": blocks,
            "complete": all(block["eligible"] for block in blocks)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(campaign(args.directory), indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(2, f"Falha ao verificar evidência: {exc}\n")
