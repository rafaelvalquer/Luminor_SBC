"""Replay diagnóstico dos pares históricos FP-A2b.

Uso: python analyze_fp_a2b_pairs.py <dir> [alvo_de_chamadas]
"""

import argparse
import json
import math
import re
import statistics
from pathlib import Path


MIN_ACTIVE_FRACTION = 0.90
MAX_STEAL_PCT = 5.0
GENERATOR_ALLOCATED_LIMIT_PCT = 90.0
GENERATOR_PROCESS_LIMIT_PCT = 95.0
PAIR_DIR = re.compile(r"(ctrl|a2b)-p([1-9][0-9]*)")


def number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def mapping(value):
    return value if isinstance(value, dict) else {}


def load(run_dir: Path, target: int, historical: bool = False) -> tuple[float | None, list[str]]:
    try:
        result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None, ["result.json ausente ou ilegível"]
    if not isinstance(result, dict):
        return None, ["result.json não contém um objeto"]
    if historical:
        row = mapping(result.get("metrics_row"))
        active = number(row.get("active_avg")) or 0
        cpu = number(row.get("rtpengine_core_avg_pct")) or 0
        if active < target * MIN_ACTIVE_FRACTION or cpu <= 0:
            return None, ["concorrência ou CPU sustentada insuficiente"]
        return cpu, []
    return sustained_cpu(result, target)


def sustained_cpu(result: dict, target: int) -> tuple[float | None, list[str]]:
    reasons = []
    if result.get("classification") != "PASS":
        reasons.append(f"classificação {result.get('classification') or 'ausente'}")

    window = mapping(result.get("window"))
    start = number(window.get("start_epoch"))
    end = number(window.get("end_epoch"))
    if start is None or end is None or end <= start:
        reasons.append("janela sustentada ausente ou inválida")

    system = mapping(result.get("system"))
    cpu = mapping(system.get("cpu"))
    row = mapping(result.get("metrics_row"))
    core_pct = number(cpu.get("rtpengine_process_core_avg_pct"))
    if system.get("valid") is not True or core_pct is None or core_pct <= 0:
        reasons.append("CPU sustentada ausente ou inválida")
    elif core_pct != number(row.get("rtpengine_core_avg_pct")):
        reasons.append("CPU sustentada diverge entre system e metrics_row")

    active = number(row.get("active_avg"))
    if number(row.get("target_calls")) != target or active is None or active < target * MIN_ACTIVE_FRACTION:
        reasons.append(f"alvo divergente ou atividade abaixo de {MIN_ACTIVE_FRACTION:.0%} do alvo")

    steal = number(cpu.get("host_selected_avg_steal_pct"))
    if steal is None or not 0 <= steal <= MAX_STEAL_PCT:
        reasons.append(f"steal fora de [0, {MAX_STEAL_PCT:g}]% ou ausente")

    gen_allocated = number(cpu.get("generator_process_cpu_avg_pct_of_allocated"))
    gen_process = number(cpu.get("sipp_max_process_core_avg_pct"))
    if gen_allocated is None or not 0 <= gen_allocated < GENERATOR_ALLOCATED_LIMIT_PCT:
        reasons.append(f"CPU do gerador ≥ {GENERATOR_ALLOCATED_LIMIT_PCT:g}% do alocado ou inválida")
    if gen_process is None or not 0 <= gen_process < GENERATOR_PROCESS_LIMIT_PCT:
        reasons.append(f"CPU do processo SIPp ≥ {GENERATOR_PROCESS_LIMIT_PCT:g}% de um núcleo ou inválida")

    return core_pct, reasons


def paired_interval(deltas):
    mean = statistics.mean(deltas)
    degrees = len(deltas) - 1
    # Quantis de Student t bilateral de 95%, arredondados para cima.
    quantiles = (12.706205, 4.302653, 3.182447, 2.776446, 2.570582, 2.446912,
                 2.364625, 2.306005, 2.262158, 2.228139, 2.200986, 2.178813,
                 2.160369, 2.144787, 2.131450, 2.119906, 2.109816, 2.100923,
                 2.093025, 2.085964, 2.079614, 2.073874, 2.068658, 2.063899,
                 2.059539, 2.055530, 2.051831, 2.048408, 2.045230, 2.042273)
    critical = quantiles[min(degrees, len(quantiles)) - 1]
    margin = critical * statistics.stdev(deltas) / math.sqrt(len(deltas))
    return mean, mean - margin, mean + margin


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", type=Path, default=Path("/tmp/fp-a2-runs"))
    parser.add_argument("target", nargs="?", type=int, default=1000)
    parser.add_argument("--first-pair", type=int, help="primeiro índice esperado")
    parser.add_argument("--last-pair", type=int, help="último índice esperado")
    parser.add_argument("--historical", action="store_true",
                        help="replay de sensibilidade com o filtro permissivo histórico")
    args = parser.parse_args()
    if args.target <= 0:
        parser.error("o alvo de chamadas deve ser positivo")
    if not args.base.is_dir():
        print(f"diretório de resultados ausente: {args.base}")
        return 1

    discovered = {}
    for run_dir in args.base.iterdir():
        match = PAIR_DIR.fullmatch(run_dir.name)
        if match and run_dir.is_dir():
            side, index = match.groups()
            discovered.setdefault(int(index), {})[side] = run_dir
    if not discovered:
        print(f"nenhum par encontrado em {args.base}")
        return 1

    first = args.first_pair if args.first_pair is not None else min(discovered)
    last = args.last_pair if args.last_pair is not None else max(discovered)
    if not 1 <= first <= min(discovered) <= max(discovered) <= last:
        parser.error("os limites precisam incluir todos os índices encontrados e começar em 1 ou mais")

    print("Replay diagnóstico. CPU média do RTPengine na janela sustentada (% de um núcleo).")
    if args.historical:
        print("Filtro histórico por concorrência. Inclui rodadas FAIL, DEGRADED ou com ruído.")
    print("A proveniência e a ordem exigidas para homologação devem ser verificadas fora deste replay.")
    print(f"Índices avaliados: {first}–{last}. Use --first-pair e --last-pair para detectar lacunas nas pontas.")
    deltas = []
    control_rates, candidate_rates, accepted_indices = [], [], []
    incomplete = False
    for index in range(first, last + 1):
        pair = discovered.get(index, {})
        missing = [side for side in ("ctrl", "a2b") if side not in pair]
        if missing:
            print(f"{index:>3} | excluído | diretório ausente ({', '.join(missing)})")
            incomplete = True
            continue

        control, control_reasons = load(pair["ctrl"], args.target, args.historical)
        candidate, candidate_reasons = load(pair["a2b"], args.target, args.historical)
        if control_reasons or candidate_reasons:
            reasons = [f"ctrl: {reason}" for reason in control_reasons]
            reasons.extend(f"a2b: {reason}" for reason in candidate_reasons)
            print(f"{index:>3} | excluído | {' / '.join(reasons)}")
            continue

        delta = 100.0 * (candidate - control) / control
        deltas.append(delta)
        control_rates.append(control)
        candidate_rates.append(candidate)
        accepted_indices.append(index)
        print(f"{index:>3} | ctrl {control:>7.2f} | a2b {candidate:>7.2f} | delta {delta:+.2f}%")

    print()
    print(f"Pares elegíveis para o replay: {len(deltas)}/{last - first + 1}")
    if len(deltas) >= 2:
        mean, lower, upper = paired_interval(deltas)
        median = statistics.median(deltas)
        degrees = len(deltas) - 1
        cv = [100 * statistics.stdev(rates) / statistics.mean(rates) for rates in (control_rates, candidate_rates)]
        slope, _ = statistics.linear_regression(accepted_indices, deltas)
        print(f"Delta médio {mean:+.2f}% | mediana {median:+.2f}% | DP {statistics.stdev(deltas):.2f} pp")
        print(f"CV controle {cv[0]:.2f}% | CV candidato {cv[1]:.2f}% | tendência descritiva {slope:+.2f} pp/par")
        print(f"IC bilateral de 95% nominal, t pareado (gl real {degrees}, quantil gl={min(degrees, 30)}): "
              f"[{lower:+.2f}%, {upper:+.2f}%]")
    else:
        print("Amostra insuficiente para estimar o intervalo de confiança.")
    return 1 if incomplete or not deltas else 0


if __name__ == "__main__":
    raise SystemExit(main())
