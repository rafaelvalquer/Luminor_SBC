"""Gera a figura CPU e atraso da triagem EXP-EPOLL-001."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, FuncFormatter


def render(source, output):
    with source.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    scenarios = [(row["round"].split("-")[1], float(row["cpu_rtpengine_one_core_pct"]),
                  float(row["rtp_internal_p99_ms"])) for row in rows]
    if len(scenarios) != 30 or any(delay <= 0 for _, _, delay in scenarios):
        raise ValueError("esperadas 30 rodadas com p99 positivo")
    series = {
        "control": ("Controle · 32 pollers, 1 epoll", "#182c4c", "s"),
        "g": ("G · 8 pollers, 8 epolls", "#00785c", "o"),
        "d": ("D · 2 pollers, 1 epoll", "#b43c2e", "^"),
        "i": ("I · 2 pollers, 2 epolls", "#9a4a11", "D"),
    }
    fig, axis = plt.subplots(figsize=(9, 5.25), layout="constrained")
    other = [(cpu, delay) for label, cpu, delay in scenarios if label not in series]
    axis.scatter(*zip(*other), color="#aeb8c4", label="Demais configurações", s=32)
    for key, (label, color, marker) in series.items():
        points = [(cpu, delay) for scenario, cpu, delay in scenarios if scenario == key]
        axis.scatter(*zip(*points), color=color, marker=marker, label=label, s=58)
    axis.axhline(5, color="#526079", linewidth=1.1, linestyle="--", label="Gate de confirmação · 5 ms")
    axis.set(
        title="RTPengine no Ryzen · Bridge PCMA, 1.000 chamadas",
        xlabel="CPU do RTPengine (% de um núcleo)",
        ylabel="p99 do encaminhamento RTP (ms, escala logarítmica)",
        yscale="log",
    )
    axis.yaxis.set_major_locator(FixedLocator([0.3, 0.5, 1, 2, 5, 10, 20, 40]))
    axis.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:g}".replace(".", ",")))
    axis.set_ylim(0.27, 42)
    axis.grid(axis="y", color="#e0e5eb", linewidth=0.75)
    axis.set_axisbelow(True)
    axis.legend(loc="upper right", ncol=2, fontsize=8, frameon=False)
    fig.savefig(output, metadata={"Date": None, "Title": axis.get_title()})
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    render(args.source, args.output)
