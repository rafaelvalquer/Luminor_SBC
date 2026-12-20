"""Gere a curva de p99 interno do mix Hostinger a partir dos PCAPs conciliados."""

from csv import DictWriter
from math import ceil
from pathlib import Path

from plot_local_sustained_compare import BLUE, EVIDENCE, GRID, INK, MUTED, PALE, RUST, label, number, read


def records():
    latencies = read("mixed-route-latency-hostinger")["medicoes"]
    for name, measurement in latencies.items():
        full = name.startswith("perfil_f_")
        caps = int(name.split("_")[2 if full else 1])
        route = measurement["route"]
        samples = route["total"]["samples"]
        if samples % caps:
            raise ValueError("contagem por janela divergente da carga configurada")
        yield {"perfil": "Perfil F" if full else "Mix individual", "caps": caps,
               "janela_s": samples // caps, "chamadas": samples,
               "p99_total_ms": route["total"]["p99_ms"], "p99_bridge_ms": route["bridge"]["p99_ms"],
               "p99_transcoding_ms": route["transcode"]["p99_ms"]}


def main():
    observations = sorted(records(), key=lambda row: (row["caps"], row["janela_s"]))
    # Show the longest measured window per profile and load. The CSV keeps all windows.
    plotted = {(row["perfil"], row["caps"]): row for row in observations}
    rows = list(plotted.values())
    out = EVIDENCE / "mixed-route-latency-hostinger"
    with out.with_suffix(".csv").open("w", encoding="utf8", newline="") as stream:
        writer = DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(observations)
    maximum = max(10, ceil(max(row["p99_total_ms"] for row in rows) / 5) * 5)
    max_caps = ceil(max(row["caps"] for row in rows) / 10) * 10

    def x(caps):
        return 82 + 812 * caps / max_caps

    def y(ms):
        return 361 - 234 * ms / maximum

    drawing = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="970" height="459" viewBox="0 0 970 459" role="img" aria-labelledby="title desc">',
        '<title id="title">Hostinger · p99 interno sob carga mista</title>',
        '<desc id="desc">Latência do INVITE recebido ao encaminhado. Círculos mostram o Perfil F completo. '
        'Os quadrados mostram o mix individual. A linha de referência marca 5 milissegundos.</desc>',
        f'<rect width="970" height="459" fill="{PALE}"/>',
        '<g font-family="DejaVu Sans, Arial, sans-serif">',
        label(40, 47, "Hostinger · p99 interno sob carga mista", 28, bold=True),
        label(40, 75, "Do INVITE recebido ao INVITE encaminhado, com pareamento pela oferta NG", 15, MUTED),
        label(41, 109, "p99 (ms)", 14, bold=True),
    ]
    for value in range(0, maximum + 1, 5):
        at = y(value)
        color = RUST if value == 5 else GRID
        dash = ' stroke-dasharray="6 4"' if value == 5 else ""
        drawing.extend((f'<path d="M82 {at:.2f}H894" stroke="{color}"{dash}/>',
                        label(48, at + 5, str(value), 13, MUTED)))
    for caps in range(0, max_caps + 1, 10):
        drawing.append(label(x(caps) - 7, 382, str(caps), 13, MUTED))
    full = [row for row in rows if row["perfil"] == "Perfil F"]
    points = " ".join(f"{x(row['caps']):.2f},{y(row['p99_total_ms']):.2f}" for row in full)
    drawing.append(f'<polyline points="{points}" fill="none" stroke="{BLUE}" stroke-width="2"/>')
    individual = [row for row in rows if row["perfil"] == "Mix individual"]
    points = " ".join(f"{x(row['caps']):.2f},{y(row['p99_total_ms']):.2f}" for row in individual)
    drawing.append(f'<polyline points="{points}" fill="none" stroke="{INK}" stroke-width="1.5" stroke-dasharray="3 5"/>')
    accepted = [row["caps"] for row in full if row["p99_total_ms"] <= 5]
    highest = max(accepted, default=0)
    first_failure = next((row["caps"] for row in full if row["caps"] > highest), 0)
    prominent = {full[0]["caps"], highest, first_failure, full[-1]["caps"]}
    for row in rows:
        at, level = x(row["caps"]), y(row["p99_total_ms"])
        value = number(row["p99_total_ms"], 3)
        drawing.append(f'<g><title>{row["perfil"]} · {row["caps"]} CAPS · {row["janela_s"]} s · {value} ms</title>')
        if row["perfil"] == "Perfil F":
            drawing.append(f'<circle cx="{at:.2f}" cy="{level:.2f}" r="5.5" fill="{BLUE}"/>')
        else:
            drawing.append(f'<rect x="{at-5:.2f}" y="{level-5:.2f}" width="10" height="10" fill="{INK}"/>')
        if row["perfil"] == "Mix individual" or row["caps"] in prominent:
            label_y = level - 11 if row["perfil"] == "Perfil F" or row["p99_total_ms"] > 8 else level + 17
            drawing.append(label(at - 20, label_y, value, 13, bold=True))
        drawing.append("</g>")
    drawing.extend((label(704, 407, "CAPS configurados", 14, bold=True),
                    '<circle cx="48" cy="428" r="5.5" fill="' + BLUE + '"/>',
                    label(62, 433, "Perfil F completo", 14, MUTED),
                    f'<rect x="253" y="423" width="10" height="10" fill="{INK}"/>',
                    label(273, 433, "Mix individual", 14, MUTED),
                    f'<path d="M439 428h28" stroke="{RUST}" stroke-dasharray="6 4"/>',
                    label(479, 433, "Meta de 5 ms", 14, MUTED),
                    '</g></svg>'))
    out.with_suffix(".svg").write_text("\n".join(drawing) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
