"""Compara cada configuração com o controle do mesmo bloco do EXP-EPOLL-001."""

import argparse
import hashlib
import json
from pathlib import Path

from analyze_fp_a2b_pairs import paired_interval, sustained_cpu
from run_epoll_matrix import SCENARIOS


def load_round(directory, scenario, plan):
    try:
        data = (directory / "result.json").read_bytes()
        manifest = (directory / "manifest.sha256").read_text().splitlines()
        result = json.loads(data)
    except FileNotFoundError:
        return None, None, ["rodada pendente ou cópia parcial"]
    except (OSError, ValueError):
        return None, None, ["evidência ilegível"]
    cpu, reasons = sustained_cpu(result, plan["calls"])
    if f"{hashlib.sha256(data).hexdigest()}  result.json" not in manifest:
        reasons.append("hash de result.json diverge do manifesto")
    topology = result.get("rtpengine_topology", {})
    threads, epolls = SCENARIOS[scenario]
    if (topology.get("verified") is not True
            or topology.get("expected_poller_threads") != threads
            or len(topology.get("media_epolls", [])) != epolls):
        reasons.append("topologia divergente")
    hashes = result.get("hashes_inputs", {})
    if (any(not hashes.get(key) for key in ("rtpengine", "opensips", "sipp", "compile_trunks"))
            or hashes.get("rtpengine") != topology.get("executable_sha256")):
        reasons.append("proveniência incompleta")
    params = result.get("parameters", {})
    if (result.get("mode") != "bridge" or params.get("caps") != plan["caps"]
            or params.get("window_s") != plan["window"]
            or params.get("sbc_cpus") != list(map(int, plan["sbc_cpus"].split(",")))
            or params.get("gen_cpus") != list(map(int, plan["gen_cpus"].split(",")))
            or params.get("tcpdump_cpu") != plan["support_cpu"] or params.get("shard_count") != 2):
        reasons.append("parâmetros divergentes do plano")
    cpu_data = result.get("system", {}).get("cpu", {})
    if not 0.95 * plan["window"] <= cpu_data.get("allocated_wall_s", 0) <= plan["window"]:
        reasons.append("cobertura de CPU inferior a 95% da janela ou duração inválida")
    if len(cpu_data.get("process_pids", {}).get("rtpengine", [])) != 1:
        reasons.append("CPU não atribuível a um único RTPengine")
    cpu_busy = cpu_data.get("per_cpu_busy_avg_pct", {})
    if any(not 0 <= cpu_busy.get(n, 100) < 95 for n in plan["gen_cpus"].split(",")):
        reasons.append("CPU lógica do gerador saturada ou sem amostras")

    row = result.get("metrics_row", {})
    if (row.get("success_ratio", 0) < 0.999 or row.get("active_avg", 0) < 0.99 * plan["calls"]
            or row.get("active_min", 0) < 0.99 * plan["calls"]
            or not 0 < row.get("setup_p99_ms", -1) <= 200
            or row.get("ng_calls_after_bye") != 0 or row.get("ng_relayedpacketerrors_delta") != 0):
        reasons.append("gates de carga, SIP ou drenagem")

    rtp = result.get("rtp_sample", {})
    directions = rtp.get("directions", {})
    if (rtp.get("available") is not True or rtp.get("packet_cap_hit") is not False
            or rtp.get("capture_log_dropped") != "0 packets dropped by kernel"
            or rtp.get("forward_loss_estimate") != 0 or rtp.get("reverse_loss_estimate") != 0):
        reasons.append("perda RTP amostral ou captura incompleta")
    if set(directions) != {"uac_to_sbc", "sbc_to_uas", "uas_to_sbc", "sbc_to_uac"} or any(
        d.get("payload_types") != [8] or not d.get("adjacent_packets")
        or d.get("adjacent_160_ticks", 0) / d["adjacent_packets"] < 0.99
        for d in directions.values()
    ):
        reasons.append("PCMA de 20 ms sem confirmação nas quatro pernas")
    return result, cpu, reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    plan = json.loads((args.output / "plan.json").read_text())
    deltas = {name: [] for name in SCENARIOS if name != "control"}
    previous_end = ""
    campaign_hashes = None
    for block, order in enumerate(plan["blocks"], 1):
        if sorted(order) != sorted(SCENARIOS):
            raise SystemExit(f"ordem inválida no bloco {block}")
        rounds = {}
        for name in order:
            run_id = f"block{block}-{name}"
            result, cpu, reasons = load_round(args.output / run_id, name, plan)
            if result is not None:
                if result.get("run_id") != run_id or not previous_end < result["started_utc"] < result["ended_utc"]:
                    reasons.append("ordem de execução divergente")
                previous_end = result["ended_utc"]
                if not reasons:
                    hashes = result["hashes_inputs"]
                    if campaign_hashes is None:
                        campaign_hashes = hashes
                    elif hashes != campaign_hashes:
                        reasons.append("hashes divergentes entre blocos")
            rounds[name] = result, cpu, reasons
            print(f"{run_id}: " + ("; ".join(reasons) if reasons else f"{cpu:.3f}% de um núcleo"))
        control, control_cpu, control_reasons = rounds["control"]
        if control_reasons:
            continue
        for name in deltas:
            candidate, cpu, reasons = rounds[name]
            if reasons:
                continue
            if candidate["hashes_inputs"] != control["hashes_inputs"]:
                print(f"block{block}-{name}: par excluído por divergência de hashes")
                continue
            deltas[name].append(100 * (cpu - control_cpu) / control_cpu)

    print("\nTriagem exploratória com IC95% por configuração, sem ajuste para múltiplas comparações.")
    for name, values in deltas.items():
        if len(values) < 2:
            print(f"{name}: {len(values)} pares, IC indisponível")
            continue
        mean, lower, upper = paired_interval(values)
        print(f"{name}: {len(values)} pares, delta médio {mean:+.2f}%, IC95 [{lower:+.2f}%, {upper:+.2f}%]")


if __name__ == "__main__":
    main()
