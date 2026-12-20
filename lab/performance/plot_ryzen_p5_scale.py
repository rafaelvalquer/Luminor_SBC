"""Gere o gráfico da série P5 a carga fixa do checkpoint 1197342.

Execute na raiz: python -B lab/performance/plot_ryzen_p5_scale.py
"""
import csv
from html import escape
import json
import math
from pathlib import Path


EVIDENCE = Path(__file__).resolve().parent / "evidence"
STEM = "ryzen-p5-scale-1200"
WIDTH, HEIGHT = 1226, 553
INK, MUTED = "#122638", "#4b6074"
BLUE, TEAL, RUST = "#22608c", "#217461", "#a14422"
PALE, LINE = "#f4f7fa", "#dbe4ed"

PROFILE_ORDER = ("4c-4t", "4c-8t", "8c-8t", "8c-16t", "12c-12t", "12c-24t")


def number(value, decimals):
    return f"{value:.{decimals}f}".replace(".", ",")


def text(x, y, value, size=15, color=INK, *, bold=False, align="start"):
    weight = ' font-weight="700"' if bold else ""
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" text-anchor="{align}"{weight}>'
            f'{escape(value)}</text>')


def link(x, y, caption, href):
    return f'<a href="{href}">{text(x, y, caption, 13, BLUE, bold=True)}</a>'


def panel(x, title, unit, name, rows, maximum, ticks, decimals, base_color, *, guide=None):
    width, top, bottom = 226, 180, 423
    output = [text(x, 128, title, 18, bold=True), text(x, 151, unit, 13, MUTED)]
    for value in ticks:
        xx = x + width * value / maximum
        output.append(f'<path d="M {xx:.2f} {top} V {bottom}" stroke="{LINE}"/>')
        output.append(text(xx, 174, str(value), 12, MUTED, align="middle"))
    if guide is not None:
        xx = x + width * guide / maximum
        output.append(f'<path d="M {xx:.2f} {top} V {bottom}" stroke="{RUST}" stroke-dasharray="5 4"/>')
        output.append(text(xx, 174, str(guide), 12, RUST, bold=True, align="middle"))
    for index, row in enumerate(rows):
        position = 202 + index * 40
        value = float(row[name])
        bar_width = width * value / maximum
        color = RUST if guide is not None and value > guide else base_color
        words = f'{row["perfil"]}: {number(value, decimals)}'
        output.append(f'<rect x="{x}" y="{position - 8}" width="{bar_width:.2f}" height="16" fill="{color}" rx="2">'
                      f'<title>{escape(words)}</title></rect>')
        output.append(text(x + width + 10, position + 5, number(value, decimals), 14, color, bold=True))
    return output


def main():
    with (EVIDENCE / f"{STEM}.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    source = json.loads((EVIDENCE / f"{STEM}.json").read_bytes())
    runs = source["rodadas"]
    assert tuple(row["perfil"] for row in rows) == tuple(run["perfil"] for run in runs) == PROFILE_ORDER
    manifests = {run["sha256_manifesto_runtime"] for run in runs}
    assert len(manifests) == 1
    manifest, = manifests
    for row, run in zip(rows, runs, strict=True):
        routing = run["roteamento"]
        rtpengine, = (process for process in run["processos"] if process["nome"] == "rtpengine")
        assert run["calls"] == int(row["chamadas"]) == 1200 and run["caps_configurados"] == 240
        assert run["janela_s"] == 60 and run["status"] == "PASS_EXPLORATORIO"
        assert run["rtp_valid"] and run["captures_ok"] and run["ng_sessoes_finais"] == 0
        assert run["afinidade"]["gerador_cpus"] == [24, 26, 28, 30] and routing["meta_p99_ms"] == 5
        assert math.isclose(float(row["cpu_rtpengine_equiv"]), rtpengine["equivalentes_de_nucleo_na_janela"])
        assert math.isclose(float(row["p99_interno_ms"]), routing["latency_ms"]["ingress_to_egress"]["p99"])
        assert math.isclose(float(row["vCPU_gerador_mais_ocupada_pct"]), run["cpu_guest"]["gerador_mais_ocupada_pct"])

    output = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" '
        f'role="img" aria-labelledby="title desc">',
        '<title id="title">Ryzen P5 · Bridge PCMA com carga fixa de 1.200 chamadas</title>',
        '<desc id="desc">Seis perfis de afinidade do guest WSL2 comparados por três medidas: CPU média do processo RTPengine, '
        'latência de roteamento p99 e ocupação média da vCPU mais ocupada do gerador.</desc>',
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{PALE}"/>',
        '<g font-family="DejaVu Sans,Arial,sans-serif">',
        text(24, 42, "Ryzen P5 · Bridge PCMA com carga fixa", 32, bold=True),
        text(24, 70, "1.200 chamadas · 240 CAPS configurados · 60 s · SHM de 128 MiB · uma rodada por perfil", 16, MUTED),
        f'<rect x="22" y="96" width="{WIDTH - 44}" height="341" fill="#fff" stroke="{LINE}" rx="10"/>',
        text(42, 128, "Afinidade do SBC", 18, bold=True),
        text(42, 151, "Grupos SMT / threads do guest", 13, MUTED),
    ]
    for y in (262, 342):
        output.append(f'<path d="M 42 {y} H {WIDTH - 42}" stroke="{LINE}"/>')
    for index, row in enumerate(rows):
        output.append(text(42, 207 + index * 40, row["perfil"], 16, bold=True))
    output += panel(273, "CPU do RTPengine", "vCPUs equivalentes em média · processo", "cpu_rtpengine_equiv",
                    rows, 20, (0, 5, 10, 15, 20), 2, BLUE)
    output += panel(571, "Roteamento interno", "p99 em ms · meta de 5 ms", "p99_interno_ms",
                    rows, 40, (0, 10, 20, 30, 40), 3, BLUE, guide=5)
    output += panel(873, "CPU do gerador", "% médio na vCPU mais ocupada · 90% indicativo", "vCPU_gerador_mais_ocupada_pct",
                    rows, 100, (0, 25, 50, 75, 100), 2, TEAL, guide=90)
    output.extend((
        text(24, 462, "Docker/WSL2 · Gerador e captura fixos em 24, 26, 28 e 30 · Os grupos SMT são os expostos pelo guest.", 15, MUTED),
        text(24, 486, f"Checkpoint 1197342 · SHA-256 do manifesto do runtime legado {manifest}", 13, MUTED),
        link(24, 523, "Evidência da série (JSON)", f"{STEM}.json"),
        link(234, 523, "Métricas da série (CSV)", f"{STEM}.csv"),
        link(429, 523, "Qualificação direta do gerador a 1.440 chamadas (JSON)", source["controle_gerador"]),
        "</g></svg>",
    ))
    (EVIDENCE / "ryzen-p5-scale-profile.svg").write_text("\n".join(output) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
