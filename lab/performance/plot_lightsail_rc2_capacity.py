"""Gere as curvas RC.2 da Lightsail com base nas janelas locais verificadas."""

from csv import DictWriter
from math import ceil
from plot_local_sustained_compare import BLUE, EVIDENCE, GRID, INK, MUTED, PALE, RUST, number, read
from plot_long_window_p99 import label


SERIES = {"optimized": ("Optimized", BLUE), "reference": ("Standard", INK)}
LOADS = (50, 75, 100, 125, 150)


def render_panel(left, top, name, unit, field, step, rows, *, gate=None):
    x0, x1 = left + 49, left + 427
    y0, y1 = top + 204, top + 47
    ceiling = max(step, ceil(max(row[field] for row in rows) / step) * step)

    def position(calls, value):
        x = x0 + (calls - LOADS[0]) * (x1 - x0) / (LOADS[-1] - LOADS[0])
        y = y0 + value * (y1 - y0) / ceiling
        return x, y

    panel = [
        f'<rect x="{left}" y="{top}" width="455" height="246" fill="#fff" stroke="{GRID}" rx="8"/>',
        label(left + 17, top + 28, name, 17, bold=True),
        label(x1, top + 28, unit, 12, MUTED, align="end"),
    ]
    ticks = 4
    for tick in range(ticks + 1):
        value = tick * ceiling / ticks
        _, y = position(LOADS[0], value)
        panel.extend((f'<path d="M{x0} {y:.2f}H{x1}" stroke="{GRID}"/>',
                      label(x0 - 7, y + 4, number(value, 2 if ceiling <= 1 else 0), 11, MUTED, align="end")))
    for calls in LOADS:
        x, _ = position(calls, 0)
        panel.append(label(x, y0 + 18, str(calls), 11, MUTED, align="middle"))
    if gate is not None:
        _, y = position(LOADS[0], gate)
        panel.extend((f'<path d="M{x0} {y:.2f}H{x1}" stroke="{RUST}" stroke-dasharray="4 4"/>',
                      label(x1, y - 5, "Meta de 5 ms", 11, RUST, align="end")))
    for variant, (caption, color) in SERIES.items():
        points = [(row, position(row["chamadas"], row[field])) for row in rows if row["engine"] == variant]
        if len(points) > 1:
            coords = " ".join(f"{x:.2f},{y:.2f}" for _, (x, y) in points)
            panel.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="1.8"/>')
        for row, (x, y) in points:
            panel.append(f'<g><title>{caption} · {row["chamadas"]} chamadas · {number(row[field], 3)} {unit}</title>')
            if variant == "optimized":
                panel.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="5" fill="{color}"/>')
            else:
                panel.append(f'<rect x="{x-4:.2f}" y="{y-4:.2f}" width="8" height="8" fill="{color}"/>')
            panel.append(f'</g>')
    return panel


def main():
    source = read("rc2-local-lightsail-pcma-capacity")["rodadas"]
    rows = []
    for row in source:
        if "latencia" not in row:
            continue
        rows.append(dict(chamadas=row["chamadas"], engine=row["engine"],
                         cpu_nucleos=row["rtpengine_cpu_nucleos_equivalentes"],
                         rss_mib=row["rtpengine_rss_max_bytes"] / (1024**2),
                         p99_interno_ms=row["latencia"]["ingress_to_egress"]["p99"],
                         jitter_max_ms=row["jitter_rtp_max_ms"]))
    rows.sort(key=lambda row: (row["chamadas"], row["engine"]))
    target = EVIDENCE / "rc2-local-lightsail-pcma-capacity"
    with target.with_suffix(".csv").open("w", encoding="utf-8", newline="") as stream:
        writer = DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    image = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="955" height="675" viewBox="0 0 955 675" role="img" aria-labelledby="title desc">',
        '<title id="title">Lightsail · PCMA ↔ G.729 em janelas de 60 s</title>',
        '<desc id="desc">Quatro gráficos por concorrência configurada. Inclui só janelas com mídia e drenagem válidas. A meta de p99 é 5 ms.</desc>',
        f'<rect width="955" height="675" fill="{PALE}"/>',
        '<g font-family="DejaVu Sans, Arial, sans-serif">',
        label(15, 43, "Lightsail · PCMA ↔ G.729", 28, bold=True),
        label(15, 72, "Janelas de 60 s · uma vCPU para o SBC · chamadas simultâneas no eixo horizontal", 14, MUTED),
    ]
    image += render_panel(14, 91, "CPU do RTPengine", "núcleos", "cpu_nucleos", .25, rows)
    image += render_panel(485, 91, "Pico de RSS do RTPengine", "MiB", "rss_mib", 16, rows)
    image += render_panel(14, 351, "P99 interno de roteamento", "ms", "p99_interno_ms", 40, rows, gate=5)
    image += render_panel(485, 351, "Jitter RTP máximo", "ms", "jitter_max_ms", 10, rows)
    image += [
        f'<circle cx="23" cy="621" r="5" fill="{BLUE}"/>',
        label(36, 625, "Optimized", 14, MUTED),
        f'<rect x="136" y="617" width="8" height="8" fill="{INK}"/>',
        label(153, 625, "Standard", 14, MUTED),
        label(15, 654, "OOM da bancada · Standard a 75 e 100 chamadas · Optimized a 150 chamadas", 14, RUST),
        '</g></svg>',
    ]
    target.with_suffix(".svg").write_text("\n".join(image) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

