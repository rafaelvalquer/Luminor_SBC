"""Render the eligible Ryzen capacity and CPU comparisons as portable SVGs."""

import json
from pathlib import Path
from xml.sax.saxutils import escape


RESULTS = Path(__file__).resolve().parent
WIDTH = 940
PLOT_X = 367
PLOT_WIDTH = 466


def label(x, y, value, *, size=16, color="#172a47", weight=400, anchor="start"):
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
        f'font-weight="{weight}" text-anchor="{anchor}">{escape(value)}</text>'
    )


def draw(filename, title, subtitle, rows, maximum, step, *, suffix="", footnote):
    top, row_height = 132, 43
    baseline = top + row_height * len(rows)
    height = baseline + 84
    graphic = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
        f'viewBox="0 0 {WIDTH} {height}" role="img" aria-labelledby="title description">',
        f'<title id="title">{escape(title)}</title>',
        f'<desc id="description">{escape(subtitle + " " + footnote)}</desc>',
        f'<rect width="{WIDTH}" height="{height}" fill="#f7f9fc"/>',
        '<g font-family="Inter, Segoe UI, sans-serif">',
        label(34, 54, title, size=30, weight=700),
        label(35, 86, subtitle, color="#475870"),
    ]
    for tick in range(0, maximum + 1, step):
        x = PLOT_X + round(tick * PLOT_WIDTH / maximum)
        graphic.append(f'<line x1="{x}" x2="{x}" y1="{top - 12}" y2="{baseline}" stroke="#d9e1ec"/>')
        graphic.append(label(x, baseline + 24, f"{tick}{suffix}", size=13, color="#475870", anchor="middle"))

    for index, (name, value, color) in enumerate(rows):
        y = top + index * row_height
        width = round(value * PLOT_WIDTH / maximum)
        graphic.append(label(35, y + 18, name, size=15))
        graphic.append(f'<rect x="{PLOT_X}" y="{y}" width="{width}" height="25" rx="4" fill="{color}"/>')
        formatted = str(value) if isinstance(value, int) else f"{value:.2f}".replace(".", ",")
        graphic.append(label(PLOT_X + width + 9, y + 18, f"{formatted}{suffix}", size=15, weight=650))

    graphic.extend([label(35, baseline + 62, footnote, size=14, color="#475870"), "</g>", "</svg>"])
    (RESULTS / filename).write_text("\n".join(graphic) + "\n", encoding="utf-8", newline="\n")


def main():
    state = json.loads((RESULTS.parent / "EXECUTION_STATE.json").read_text(encoding="utf-8"))
    native = state["ryzen_native_g729_c600_pair_approved"]
    refined = state["ryzen_native_g729_c624_pair_approved"]
    sustained = state["ryzen_native_g729_c624_w300_control_230608"]
    docker = state["final_engine_g729_c496"]
    bridge = state["ryzen_full_bridge_capacity"]
    first = state["ryzen_full_pass_through"]["g729_c496_first_pair"]
    limit = state["ryzen_native_g729_c640_candidate_terminal_rtp_limit"]
    limit_p99 = f'{limit["reverse_p99_ms"]:.3f}'.replace(".", ",")
    dark, teal, blue = "#243e68", "#06756f", "#52729b"
    draw(
        "ryzen-g729-capacidade-atual.svg",
        "G.729 no Ryzen · patamares aprovados",
        "Quatro vCPUs para o SBC completo · 10 CAPS · chamadas simultâneas nominais",
        [
            ("1×4 · WSL2 nativo · 300 s", refined["target_calls"], dark),
            ("4×1 · WSL2 nativo · 300 s", refined["target_calls"], teal),
            ("2×2 · Docker · 60 s", 496, blue),
        ],
        700,
        100,
        footnote=f"O 4×1 a c{refined['next_target_calls']} ficou fora por p99 RTP de {limit_p99} ms na volta.",
    )
    draw(
        "ryzen-eficiencia-pareada-atual.svg",
        "Ryzen · redução de CPU SBC por pacote",
        "Pares exploratórios elegíveis · cada topologia comparada com seu controle 1×4",
        [
            ("G.729 c600 · nativo · 4×1", -native["candidate_sbc_cpu_delta_pct"], teal),
            ("G.729 c624 · 4×1 · 90 s", -refined["candidate_sbc_cpu_delta_pct"], teal),
            ("G.729 c624 · 4×1 · 300 s", -sustained["sbc_cpu_delta_percent"], teal),
            ("G.729 c496 · Docker · 4×1", -docker["pair_4x1"]["sbc_cpu_per_packet_delta_percent"], blue),
            ("G.729 c496 · Docker · 2×2 (1)", -first["sbc_cpu_us_per_ng_packet_delta_pct"], blue),
            ("G.729 c496 · Docker · 2×2 (2)", -docker["pair_2x2"]["sbc_cpu_per_packet_delta_percent"], blue),
            ("Bridge c688 · Docker · 2×2 (1)", -bridge["paired_clock_c688"]["dual_sbc_cpu_per_packet_delta_percent"], dark),
            ("Bridge c688 · Docker · 2×2 (2)", -bridge["reverse_clock_c688"]["dual_sbc_cpu_per_packet_delta_percent"], dark),
        ],
        40,
        10,
        suffix="%",
        footnote="Cada barra mede economia de CPU na carga indicada. A comparação de capacidade exige patamares pareados.",
    )


if __name__ == "__main__":
    main()
