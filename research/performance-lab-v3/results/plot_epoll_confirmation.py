#!/usr/bin/env python3
"""Gera figura dos pares elegíveis do ABBA de epoll a partir do JSON auditado."""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, FuncFormatter


CONTROL = "#243d5a"
CANDIDATE = "#087f6c"
NEUTRAL = "#677787"
GRID = "#dfe6ee"


def decimal(value, _=None):
    return f"{value:g}".replace(".", ",")


def render(source, output):
    report = json.loads(source.read_bytes())
    pairs = report["paired_delta_pct"]
    if not pairs or len(pairs) != report["eligible_pairs"]:
        raise ValueError("O relatório deve conter pares elegíveis e sua contagem.")
    rounds = {row["run_id"]: row for row in report["rounds"]}
    metrics = {"control": [], "f": []}
    for pair in pairs:
        for arm in metrics:
            entry = rounds[f"block{pair['pair']}-{arm}"]
            if entry["status"] != "PASS_EXPLORATORIO":
                raise ValueError("O gráfico exige braços elegíveis.")
            rtp_p99 = max(delay for capture in entry["captures"]
                          for delay in capture["rtp_internal_p99_ms"].values())
            metrics[arm].append((entry["cpu_single_core_pct"], rtp_p99))

    plt.rcParams.update({"font.family": "DejaVu Sans", "svg.fonttype": "none", "svg.hashsalt": "epoll-abba"})
    fig, axes = plt.subplot_mosaic(
        [["cpu", "rtp"], ["delta", "delta"]], figsize=(10.4, 6.8), layout="constrained",
    )
    cpu, rtp, delta = (axes[name] for name in ("cpu", "rtp", "delta"))
    title = f"RTPengine no Ryzen WSL2 · ABBA de epoll · {len(pairs)}/6 pares"
    fig.suptitle(title, fontweight="bold", fontsize=15)
    cpu.set_title("CPU do RTPengine", loc="left", fontweight="bold")
    rtp.set_title("Maior p99 RTP interno na rodada", loc="left", fontweight="bold")
    delta.set_title("Variação pareada de CPU", loc="left", fontweight="bold")

    positions = [pair["pair"] for pair in pairs]
    for axis, index, ylabel in [(cpu, 0, "% de um núcleo"), (rtp, 1, "ms · escala logarítmica")]:
        for x, control, candidate in zip(positions, metrics["control"], metrics["f"]):
            axis.plot([x - 0.12, x + 0.12], [control[index], candidate[index]],
                      color="#a9bacb", linewidth=1.2, zorder=2)
        for arm, label, color, marker, offset in (
            ("control", "Controle 32/1", CONTROL, "s", -0.12),
            ("f", "F 16/16", CANDIDATE, "o", 0.12),
        ):
            axis.scatter([x + offset for x in positions], [row[index] for row in metrics[arm]],
                         color=color, label=label, marker=marker, s=42, zorder=3)
        axis.set(xlim=(0.55, 6.45), xticks=range(1, 7), xlabel="Par", ylabel=ylabel)
        axis.grid(axis="y", color=GRID)
        axis.yaxis.set_major_formatter(FuncFormatter(decimal))
        axis.spines[["top", "right"]].set_visible(False)

    cpu.legend(loc="best", frameon=False, fontsize=9)
    min_rtp = min(delay for values in metrics.values() for _, delay in values)
    if min_rtp <= 0:
        raise ValueError("O gráfico em escala logarítmica exige p99 positivo.")
    rtp.set(yscale="log", ylim=(min(0.12, min_rtp * 0.9), 6.3))
    rtp.yaxis.set_major_locator(FixedLocator([0.2, 0.5, 1, 2, 5]))
    rtp.yaxis.set_major_formatter(FuncFormatter(decimal))
    rtp.axhline(5, color=NEUTRAL, linestyle="--", linewidth=1.1)
    rtp.text(6.35, 5.25, "Gate de 5 ms", ha="right", color=NEUTRAL, fontsize=8)

    delta.axvline(0, color=NEUTRAL, linewidth=1)
    delta.axvline(-5, color=NEUTRAL, linestyle="--", linewidth=1, label="Redução mínima de 5%")
    delta.scatter([pair["delta_pct"] for pair in pairs], positions,
                  color=CANDIDATE, s=40, zorder=3, label="Par F/controle")
    blocks = report["complete_blocks"]
    if blocks:
        delta.scatter([block["delta_pct"] for block in blocks], [2 * block["block"] - 0.5 for block in blocks],
                      color=CONTROL, marker="D", s=36, zorder=3, label="Média de bloco")
    interval = report.get("ci95_pct")
    if interval is not None:
        low, high = interval
        mean = report["mean_delta_pct"]
        delta.errorbar(mean, 7.1, xerr=[[mean - low], [high - mean]], color=CONTROL,
                       fmt="D", capsize=4, label="Média e IC95%")
    labels = [f"Par {n}" for n in range(1, 7)]
    yticks = list(range(1, 7))
    if interval is not None:
        labels.append("IC95%")
        yticks.append(7.1)
    delta.set(yticks=yticks, yticklabels=labels, xlabel="CPU de F em relação ao controle (%)")
    delta.set_ylim(7.65 if interval is not None else 6.65, 0.45)
    delta.xaxis.set_major_formatter(FuncFormatter(decimal))
    delta.spines[["top", "right"]].set_visible(False)
    delta.grid(axis="x", color=GRID)
    delta.legend(loc="upper right", frameon=False, fontsize=9)

    fig.savefig(output, metadata={"Date": None, "Title": title})
    plt.close(fig)
    if output.suffix.lower() == ".svg":
        lines = output.read_bytes().splitlines()
        output.write_bytes(b"".join(line.rstrip() + b"\n" for line in lines))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    render(args.source, args.output)
