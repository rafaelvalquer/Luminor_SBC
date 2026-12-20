"""Gere o painel a partir dos JSON versionados, com Python 3.11 ou superior.

Execute na raiz: python -B lab/performance/plot_campaign_controls.py
"""
from html import escape
import json
from pathlib import Path


EVIDENCE = Path(__file__).resolve().parent / "evidence"
CPU_COLOR = "#185a8a"
ALT_COLOR = "#a24b20"
INK = "#14273a"
MUTED = "#4b5d70"
GRID = "#dce4ec"
PALE = "#f4f7fa"
CORE = "9ce3c1744d85bc00feae68e2681fae94373be468"


def read(name):
    return json.loads((EVIDENCE / f"{name}.json").read_bytes())


def number(value, precision=0):
    return f"{value:.{precision}f}".replace(".", ",")


def label(x, y, value, *, size=14, color=INK, align="start", bold=False):
    weight = ' font-weight="700"' if bold else ""
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
            f'text-anchor="{align}"{weight}>{escape(str(value))}</text>')


def plot(x, y, heading, unit, maximum, ticks, *, x_range, x_ticks, lines=(), bars=(), goal=None):
    width, height = 485, 151
    left, top = x + 62, y + 77
    bottom, right = top + height, left + width
    lo, hi = x_range

    def px(value):
        return left + (value - lo) * width / (hi - lo)

    def py(value):
        return bottom - value * height / maximum

    parts = [f'<g><rect x="{x}" y="{y}" width="568" height="269" fill="white" stroke="{GRID}" rx="10"/>',
             label(x + 16, y + 29, heading, size=19, bold=True),
             label(x + 16, y + 54, unit, color=MUTED)]
    for tick in ticks:
        yy = py(tick)
        parts.extend((f'<path d="M {left} {yy} H {right}" stroke="{GRID}"/>',
                      label(left - 11, yy + 4, str(tick).replace(".", ","), align="end", color=MUTED)))
    for value, caption in x_ticks:
        xx = px(value)
        parts.append(label(xx, bottom + 23, caption, size=13, color=MUTED, align="middle"))
    if goal is not None:
        yy = py(goal)
        parts.append(f'<path d="M {left} {yy} H {right}" stroke="{MUTED}" stroke-dasharray="4 4"/>')
    for name, color, dashed, points in lines:
        description = "; ".join(f"{number(xx, 3)} CAPS, {number(yy, 3)}" for xx, yy in points)
        parts.append(f'<g><title>{escape(name + ": " + description)}</title>')
        polyline = " ".join(f"{px(xx):.2f},{py(yy):.2f}" for xx, yy in points)
        dash = ' stroke-dasharray="7 5"' if dashed else ""
        parts.append(f'<polyline points="{polyline}" fill="none" stroke="{color}" stroke-width="2.5"{dash}/>')
        for xx, yy in points:
            cx, cy = px(xx), py(yy)
            if dashed:
                parts.append(f'<rect x="{cx-4:.2f}" y="{cy-4:.2f}" width="8" height="8" fill="white" stroke="{color}" stroke-width="2"/>')
            else:
                parts.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="4.5" fill="{color}"/>')
        parts.append("</g>")
    for position, caption, value, color in bars:
        xx, yy = px(position), py(value)
        parts.append(f'<rect x="{xx-31:.2f}" y="{yy:.2f}" width="62" height="{bottom-yy:.2f}" fill="{color}">'
                     f'<title>{escape(caption + ": " + number(value, 3))}</title></rect>')
        parts.append(label(xx, yy - 6, number(value, 3), size=13, align="middle"))
    parts.append("</g>")
    return "".join(parts)


def p99(row):
    return row["roteamento"]["latency_ms"]["ingress_to_egress"]["p99"]


def bars(rows, classifications, metric):
    color = {classifications[0]: CPU_COLOR, classifications[1]: ALT_COLOR}
    return [(i, name, metric(row), color[name]) for i, (name, row) in enumerate(rows, 1)]


def section(y, heading, scope):
    return label(16, y, heading, size=23, bold=True) + label(16, y + 25, scope, size=15, color=MUTED)


def main():
    caps = read("caps-lightsail-bridge-userspace")["series"]
    bridge = read("bridge-kernel-userspace-lightsail-local-abba")
    evi = read("observability-evi-native-hostinger")
    assert [(s["calls"], s["window_s"], len(s["rodadas"])) for s in caps] == [(36, 60, 3), (64, 30, 2)]
    assert all(s["sha256_indice_runtime"] == bridge["sha256_indice_runtime"] for s in caps)
    assert bridge["status"] == evi["status"] == "PASS_EXPLORATORIO"
    assert all(r["status"] == "PASS" for s in [*caps, bridge] for r in s["rodadas"])
    assert [r["mode"] for r in bridge["rodadas"]] == ["userspace", "kernel", "kernel", "userspace"]
    assert [r["evi"] for r in evi["blocks"]] == ["individual", "batch", "batch", "individual"]

    def caps_lines(metric, dashed=False):
        return [(f'{s["calls"]} chamadas', color, dashed,
                 [(r["caps_observados"], metric(r)) for r in s["rodadas"]])
                for s, color in zip(caps, (CPU_COLOR, ALT_COLOR), strict=True)]

    caps_axis = {"x_range": (10, 70), "x_ticks": [(i, str(i)) for i in range(10, 71, 10)]}
    bridge_rows = [(r["mode"].capitalize(), r) for r in bridge["rodadas"]]
    evi_rows = [("Individual" if r["evi"] == "individual" else "Lote", r) for r in evi["blocks"]]

    def block_axis(rows):
        return {"x_range": (0.4, 4.6), "x_ticks": [(i, f"{i} {name}") for i, (name, _) in enumerate(rows, 1)]}

    elements = [
        section(105, "Lightsail · CPU e p99 por CAPS", "Bridge PCMA Userspace local. Uma vCPU do SBC e uma para SIPp e captura."),
        label(16, 157, "36 chamadas · janela de 60 s", color=CPU_COLOR, bold=True),
        label(266, 157, "64 chamadas · janela de 30 s", color=ALT_COLOR, bold=True),
        label(605, 157, "Círculos = roteamento interno · quadrados = INVITE → 200 OK", color=MUTED),
        plot(16, 170, "CPU da vCPU do SBC", "% médio de execução durante a janela · eixo x em CAPS observados",
             16, range(0, 17, 4), **caps_axis, lines=caps_lines(lambda r: r["cpu_sbc"]["execucao_pct"])),
        plot(605, 170, "Latência SIP e roteamento interno", "p99 em ms · eixo x em CAPS observados · linha da meta interna em 5 ms",
             20, range(0, 21, 5), **caps_axis,
             lines=caps_lines(p99) + caps_lines(lambda r: r["sip_p99_ms"], dashed=True), goal=5),
        label(16, 462, "Os CAPS medem a abertura da coorte. Compare taxas dentro de cada série de concorrência e janela.", color=MUTED),
        section(507, "Lightsail · Bridge Kernel e Userspace", "ABBA local, 36 chamadas a 8 CAPS e janela de 60 s. Quatro rodadas válidas em SIP e RTP."),
        plot(16, 545, "CPU da vCPU do SBC", "% médio de execução por bloco na ordem do ensaio", 9, (0, 2, 4, 6, 8),
             **block_axis(bridge_rows), bars=bars(bridge_rows, ("Userspace", "Kernel"), lambda r: r["cpu_sbc"]["execucao_pct"])),
        plot(605, 545, "Roteamento interno", "p99 em ms por bloco · linha da meta interna em 5 ms",
             10, (0, 2, 4, 6, 8, 10), **block_axis(bridge_rows),
             bars=bars(bridge_rows, ("Userspace", "Kernel"), p99), goal=5),
        section(860, "Hostinger · publicação EVI individual e em lote",
                "ABBA local, 40 chamadas por bloco, 10 s de oferta. Mix 50% Bridge PCMA e 50% PCMA ↔ G.729. Journal CDR v1."),
        plot(16, 898, "CPU do cgroup do SBC", "CPU-s por bloco na ordem do ensaio", 1.6, (0, 0.5, 1, 1.5),
             **block_axis(evi_rows), bars=bars(evi_rows, ("Individual", "Lote"), lambda r: r["cpu_usage_usec"] / 1e6)),
        plot(605, 898, "Pico de memória do SBC", "MB decimais por bloco na ordem do ensaio", 100, (0, 25, 50, 75, 100),
             **block_axis(evi_rows), bars=bars(evi_rows, ("Individual", "Lote"), lambda r: r["peak_memory_bytes"] / 1e6)),
        label(16, 1194, f"Core de referência {CORE} · runner e binários têm proveniências separadas.", color=MUTED),
        label(16, 1217, f'Lightsail · SHA-256 do índice do runtime {bridge["sha256_indice_runtime"]}', size=13, color=MUTED),
        label(16, 1239, f'Hostinger · SHA-256 do perfil EVI {evi["perfil_sha256"]}', size=13, color=MUTED),
        label(16, 1261, "Fontes · caps-lightsail-bridge-userspace.json · bridge-kernel-userspace-lightsail-local-abba.json · observability-evi-native-hostinger.json",
              size=13, color=MUTED),
    ]
    output = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1189" height="1280" viewBox="0 0 1189 1280" role="img" aria-labelledby="title desc">',
        '<title id="title">Performance Lab do Luminor SBC, ensaios locais controlados</title>',
        '<desc id="desc">Seis gráficos de CPU e latência por CAPS, CPU e latência por modo Bridge, e CPU e pico de memória por modo EVI.</desc>',
        f'<rect width="1189" height="1280" fill="{PALE}"/>',
        '<g font-family="DejaVu Sans, Arial, sans-serif">',
        label(16, 43, "Performance Lab · ensaios locais controlados", size=31, bold=True),
        label(16, 70, "Oferta SIP, Bridge e publicação de eventos · 20 de dezembro de 2026", size=16, color=MUTED),
        *elements,
        '</g></svg>',
    ]
    (EVIDENCE / "campaign-controls.svg").write_text("\n".join(output) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
