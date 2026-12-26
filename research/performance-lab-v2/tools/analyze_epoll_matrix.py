"""Compara cada configuração com o controle do mesmo bloco do EXP-EPOLL-001."""

import argparse
import hashlib
import json
from pathlib import Path

from analyze_fp_a2b_pairs import number, paired_interval, sustained_cpu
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
    if not isinstance(result, dict):
        return None, None, ["result.json inválido"]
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
            or params.get("tcpdump_cpu") != plan["support_cpu"]
            or params.get("shard_count") != plan.get("shards", 2)):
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
    if ((number(row.get("success_ratio")) or 0) < 0.999
            or (number(row.get("active_avg")) or 0) < 0.99 * plan["calls"]
            or (number(row.get("active_min")) or 0) < 0.99 * plan["calls"]
            or not 0 < (number(row.get("setup_p99_ms")) or 0) <= 200
            or row.get("ng_calls_after_bye") != 0 or row.get("ng_relayedpacketerrors_delta") != 0):
        reasons.append("gates de carga, SIP ou drenagem")

    samples = result.get("rtp_samples", [result.get("rtp_sample", {})])
    if len(samples) != plan.get("rtp_samples", 1):
        reasons.append("quantidade de amostras RTP divergente do plano")
    for index, rtp in enumerate(samples, 1):
        directions = rtp.get("directions", {})
        if (rtp.get("available") is not True or rtp.get("packet_cap_hit") is not False
                or rtp.get("capture_log_dropped") != "0 packets dropped by kernel"
                or rtp.get("forward_loss_estimate") != 0 or rtp.get("reverse_loss_estimate") != 0):
            reasons.append(f"amostra {index}: perda RTP estimada ou captura incompleta")
        if set(directions) != {"uac_to_sbc", "sbc_to_uas", "uas_to_sbc", "sbc_to_uac"} or any(
            d.get("payload_types") != [8] or not d.get("adjacent_packets")
            or d.get("adjacent_160_ticks", 0) / d["adjacent_packets"] < 0.99
            for d in directions.values()
        ):
            reasons.append(f"amostra {index}: PCMA de 20 ms sem confirmação nas quatro pernas")
        if plan.get("finalist"):
            delay = number(rtp.get("forwarding_delay_ms", {}).get("p99"))
            if delay is None or delay > 5:
                reasons.append(f"amostra {index}: p99 interno não demonstrado dentro de 5 ms")
    return result, cpu, reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    plan = json.loads((args.output / "plan.json").read_text())
    finalist = plan.get("finalist")
    candidates = [finalist] if finalist else [name for name in SCENARIOS if name != "control"]
    if finalist and plan["blocks"] != [["control", finalist], [finalist, "control"]] * 3:
        raise SystemExit("ordem ABBA divergente")
    deltas = {name: [] for name in candidates}
    previous_end = ""
    campaign_hashes = None
    for block, order in enumerate(plan["blocks"], 1):
        if sorted(order) != sorted(["control", *candidates]):
            raise SystemExit(f"ordem inválida no bloco {block}")
        rounds = {}
        for name in order:
            run_id = f"block{block}-{name}"
            result, cpu, reasons = load_round(args.output / run_id, name, plan)
            if result is not None:
                started, ended = result.get("started_utc", ""), result.get("ended_utc", "")
                if result.get("run_id") != run_id or not previous_end < started < ended:
                    reasons.append("ordem de execução divergente")
                previous_end = max(previous_end, ended)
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

    if finalist:
        print("\nConfirmação ABBA. Cada bloco de quatro rodadas é uma unidade para o IC95%.")
        values = deltas[finalist]
        if len(values) == 6:
            # Os pares AB e BA dentro do mesmo bloco podem compartilhar ruído.
            deltas[finalist] = [(ab + ba) / 2 for ab, ba in zip(values[::2], values[1::2])]
        else:
            print(f"Apenas {len(values)}/6 pares elegíveis. Confirmação incompleta.")
            return 1
    else:
        print("\nTriagem exploratória com IC95% por configuração, sem ajuste para múltiplas comparações.")
    for name, values in deltas.items():
        if len(values) < 2:
            print(f"{name}: {len(values)} pares, IC indisponível")
            continue
        mean, lower, upper = paired_interval(values)
        unit = "blocos ABBA" if finalist else "pares"
        print(f"{name}: {len(values)} {unit}, delta médio {mean:+.2f}%, IC95 [{lower:+.2f}%, {upper:+.2f}%]")


if __name__ == "__main__":
    raise SystemExit(main())
