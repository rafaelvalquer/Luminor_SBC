# Analise pareada dos resultados FP-A2b na Hostinger.
# Uso: python analyze_fp_a2b_pairs.py <dir_dos_resultados>
# Le ctrl-pN/a2b-pN (result.json) e calcula deltas pareados de CPU do RTPengine.
# Pares com concorrencia media < 90% do alvo sao marcados invalidos (nao entram nas estatisticas).
# Uso: python analyze_fp_a2b_pairs.py <dir> [alvo_de_chamadas]
import json
import statistics
import sys
from pathlib import Path

TARGET_CALLS = int(sys.argv[2]) if len(sys.argv) > 2 else 1000


def load(run_dir: Path) -> dict | None:
    f = run_dir / "result.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text(encoding="utf-8"))
    cpu = (d.get("system_full") or d.get("system") or {}).get("cpu", {})
    row = d.get("metrics_row") or {}
    return {
        "classification": d.get("classification"),
        "active_avg": row.get("active_avg"),
        "rtpengine_core_pct": cpu.get("rtpengine_process_core_avg_pct"),
        "sbc_pct_of_allocated": cpu.get("sbc_process_cpu_avg_pct_of_allocated"),
        "jitter_fwd_max": ((d.get("rtp_sample") or {}).get("directions") or {})
        .get("uac_to_sbc", {}).get("jitter_ms_max_per_flow"),
        "loss_fwd": (d.get("rtp_sample") or {}).get("forward_loss_estimate"),
        "loss_rev": (d.get("rtp_sample") or {}).get("reverse_loss_estimate"),
        "steal": cpu.get("host_selected_avg_steal_pct"),
    }


def main() -> int:
    base = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/fp-a2-runs")
    pairs = []
    i = 1
    while (base / f"ctrl-p{i}").exists() and (base / f"a2b-p{i}").exists():
        pairs.append((i, load(base / f"ctrl-p{i}"), load(base / f"a2b-p{i}")))
        i += 1
    if not pairs:
        print("nenhum par encontrado em", base)
        return 1

    print(f"{'par':>3} | {'ctrl core%':>10} {'a2b core%':>10} {'delta%':>7} | "
          f"{'ctrl jit':>8} {'a2b jit':>8} | {'ctrl loss':>9} {'a2b loss':>9} | "
          f"{'steal c/a':>11} | {'ativo c/a':>13}")
    deltas = []
    for i, c, a in pairs:
        if not c or not a or c["rtpengine_core_pct"] is None or a["rtpengine_core_pct"] is None:
            print(f"{i:>3} | dados incompletos")
            continue
        d = 100.0 * (a["rtpengine_core_pct"] - c["rtpengine_core_pct"]) / c["rtpengine_core_pct"]
        av = (c["active_avg"] or 0, a["active_avg"] or 0)
        valid = av[0] >= 0.9 * TARGET_CALLS and av[1] >= 0.9 * TARGET_CALLS
        if valid:
            deltas.append(d)
        else:
            mark = " INV"
            print(f"{i:>3} | {c['rtpengine_core_pct']:>10.1f} {a['rtpengine_core_pct']:>10.1f} "
                  f"{d:>+7.2f}{mark} | {c['jitter_fwd_max'] or 0:>8.2f} {a['jitter_fwd_max'] or 0:>8.2f} | "
                  f"{c['loss_fwd']}/{c['loss_rev']} {a['loss_fwd']}/{a['loss_rev']} | "
                  f"{c['steal'] or 0:>5.1f}/{a['steal'] or 0:<5.1f} | {av[0]:>6.0f}/{av[1]:<6.0f}")
            continue
        print(f"{i:>3} | {c['rtpengine_core_pct']:>10.1f} {a['rtpengine_core_pct']:>10.1f} "
              f"{d:>+7.2f} | {c['jitter_fwd_max'] or 0:>8.2f} {a['jitter_fwd_max'] or 0:>8.2f} | "
              f"{c['loss_fwd']}/{c['loss_rev']} {a['loss_fwd']}/{a['loss_rev']} | "
              f"{c['steal'] or 0:>5.1f}/{a['steal'] or 0:<5.1f} | {av[0]:>6.0f}/{av[1]:<6.0f}")

    print(f"\npares validos: {len(deltas)}")
    if len(deltas) >= 2:
        m = statistics.mean(deltas)
        med = statistics.median(deltas)
        sd = statistics.stdev(deltas)
        se = sd / (len(deltas) ** 0.5)
        # t de Student 95% bicaudal para gl pequenos
        t95 = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36}[min(len(deltas) - 1, 7)]
        print(f"delta medio = {m:+.2f}%  mediana = {med:+.2f}%  sd = {sd:.2f}  ep = {se:.2f}")
        print(f"IC95 ~ [{m - t95 * se:+.2f}%, {m + t95 * se:+.2f}%] (t gl={len(deltas)-1})")
        print("criterio: reducao >= 5% com IC95 inteiro abaixo de 0 => WINNER")
        print("sinal: %d de %d pares favorecem A2b" %
              (sum(1 for d in deltas if d < 0), len(deltas)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
