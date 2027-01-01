"""Render the eligible Ryzen capacity and CPU comparisons as portable SVGs."""

import argparse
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


def draw(filename, title, subtitle, rows, maximum, step, *, suffix="", footnote, reference=None):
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

    if reference is not None:
        x = PLOT_X + round(reference * PLOT_WIDTH / maximum)
        graphic.append(f'<line x1="{x}" x2="{x}" y1="{top - 12}" y2="{baseline}" '
                       'stroke="#833c2a" stroke-width="2" stroke-dasharray="5 5"/>')
    graphic.extend([label(35, baseline + 62, footnote, size=14, color="#475870"), "</g>", "</svg>"])
    (RESULTS / filename).write_text("\n".join(graphic) + "\n", encoding="utf-8", newline="\n")


def draw_legacy_campaign(campaign):
    references = campaign["historical_metrics"]
    names = {"bridge": "Bridge", "pcma": "G.711 PCMA", "pcmu": "G.711 PCMU",
             "g729": "G.729", "standard": "Standard", "luminor": "Luminor"}
    result_keys = {"g729": "g729_attempt", **{mode: f"{mode}_result" for mode in names if mode != "g729"}}
    results = {mode: campaign[key] for mode, key in result_keys.items()
               if key in campaign and campaign[key]["classification"].startswith("PASS")}
    blue, teal, gray = "#52729b", "#06756f", "#6b7280"
    rejected, replay = "#a2412b", "#835c18"
    diagnostics = (
        ("bridge", "bridge_2x2_attempt", "Perfil F inválido", rejected, "quality_decision"),
        ("standard", "standard_second_attempt", "replay Standard", replay, "replay_classification"),
    )
    labels = {mode: ("Perfil F aprovado", teal) for mode in results}
    for mode, key, description, color, evidence_key in diagnostics:
        if evidence_key in campaign.get(key, {}):
            results[mode] = campaign[key]
            labels[mode] = (description, color)

    calls, cpu, memory, quality = [], [], [], []
    for mode, name in names.items():
        reference = references[mode]
        calls.append((f"{name} · carga histórica", reference["calls"], gray))
        if mode not in results:
            continue
        arm = results[mode]
        description, color = labels[mode]
        requested = arm.get("calls_requested", arm.get("requested_calls", reference["calls"]))
        calls.append((f"{name} · {description}", requested, color))
        cpu.extend([(f"{name} · legado", reference["sbc_cpu_pct_four_vcpus"], blue),
                    (f"{name} · {description}", arm["sbc_cpu_pct_four_vcpus"], color)])
        memory.extend([(f"{name} · legado", reference["rss_mib"], blue),
                       (f"{name} · {description}", arm["rss_mib"], color)])
        quality.extend([(f"{name} · RTP p95", arm["max_rtp_directional_p95_ms"], blue),
                        (f"{name} · RTP p99", arm["max_rtp_directional_p99_ms"], color),
                        (f"{name} · Jitter p95", arm["max_rtp_leg_jitter_sample_p95_ms"], blue),
                        (f"{name} · Jitter p99", arm["max_rtp_leg_jitter_sample_p99_ms"], color)])

    draw("campanha-legado-chamadas.svg", "Campanha Ryzen · chamadas simultâneas",
         "Carga histórica e patamares observados no Perfil F",
         calls, 2200, 200, footnote="Vermelho indica Bridge inválido. O Standard passou em replay independente.")
    if cpu:
        draw("campanha-legado-cpu.svg", "Campanha Ryzen · CPU do SBC",
             "Percentual das quatro vCPUs no legado e no Perfil F", cpu, 100, 20, suffix="%",
             footnote="Gerador, serviços e instrumentos diferem entre o legado e o Perfil F.")
        draw("campanha-legado-memoria.svg", "Campanha Ryzen · memória RSS do SBC",
             "RSS somado dos processos do SBC por rodada", memory, 500, 100, suffix=" MiB",
             footnote="O RSS somado pode contar páginas compartilhadas em mais de um processo.")
        highest = max(value for _, value, _ in quality)
        limit = max(15, 5 * (int(highest / 5) + 1))
        draw("campanha-legado-latencia-jitter.svg", "Campanha Ryzen · latência e jitter",
             "Maior valor dos percentis calculados por direção nos recortes do Perfil F",
             quality, limit, 5, suffix=" ms",
             footnote="Percentis amostrais. Bridge em vermelho e Standard reavaliado em ocre.")


def draw_transcoding_followup(campaign):
    pair = campaign.get("transcoding_c200_corrected_pair")
    if not pair:
        return

    blue, teal = "#52729b", "#06756f"
    standard, luminor = pair["arms"]
    cpu = [
        ("Standard Reference · c200", standard["sbc_cpu_us_per_packet"], blue),
        ("Luminor Optimized · c200", luminor["sbc_cpu_us_per_packet"], teal),
    ]
    capacities = [
        (f'Standard 1×4 · {pair["window_s"]} s', pair["target_calls"], blue),
        (f'Luminor 1×4 · {pair["window_s"]} s', pair["target_calls"], teal),
    ]
    followups = sorted(
        (row for name, row in campaign.items()
         if name.startswith("luminor_c") and name.endswith("_followup")
         and row["classification"].startswith("PASS")),
        key=lambda row: (row["target_calls"], row["window_s"]),
    )
    for row in followups:
        capacities.append((f'Luminor 1×4 · {row["window_s"]} s', row["target_calls"], teal))
    high_pair = campaign.get("transcoding_c600_pair")
    if high_pair:
        high_standard, high_luminor = sorted(high_pair["arms"], key=lambda arm: arm["mode"] != "standard")
        capacities.append((f'Standard 1×4 · {high_pair["window_s"]} s', high_pair["target_calls"], blue))
        cpu.extend([
            ("Standard Reference · c600", high_standard["sbc_cpu_us_per_packet"], blue),
            ("Luminor Optimized · c600", high_luminor["sbc_cpu_us_per_packet"], teal),
        ])
    maximum = 100 * (1 + max(value for _, value, _ in capacities) // 100)
    draw(
        "ryzen-transcoding-capacidade-atual.svg",
        "Transcoding no Ryzen · patamares aprovados",
        "SBC completo 1×4 · 10 CAPS · quatro vCPUs para o SBC",
        capacities,
        maximum,
        100,
        footnote="Resultados exploratórios. A cauda RTP nos patamares maiores consta no relatório.",
    )
    draw(
        "ryzen-transcoding-cpu-pareada-atual.svg",
        "Transcoding no Ryzen · CPU do SBC",
        "Rodadas pareadas a 10 CAPS · custo por pacote NG",
        cpu,
        60,
        10,
        suffix=" µs",
        footnote="Cada par usa a mesma concorrência, revisão e orçamento de CPUs.",
    )


def draw_g729_capacity(state):
    refined = state["ryzen_native_g729_c624_pair_approved"]
    dark, teal, blue = "#243e68", "#06756f", "#52729b"
    capacities = [
        ("1×4 · WSL2 nativo · 300 s", refined["target_calls"], dark),
        ("4×1 · WSL2 nativo · 300 s", refined["target_calls"], teal),
        ("2×2 · Docker · 60 s", 496, blue),
    ]
    nice_attempts = (value for key, value in state.items()
                     if key.startswith("ryzen_native_g729_cdr_nice5_c")
                     and value["classification"].startswith("PASS"))
    best_nice = max(nice_attempts, key=lambda value: (value["target_calls"], value["window_s"]), default=None)
    if best_nice:
        capacities.append((f'4×1 · nice 5 · {best_nice["window_s"]} s', best_nice["target_calls"], teal))
    sealed_runs = (
        ("rc1_g729_sealed_capacity_confirmation", "retry_classification"),
        ("rc1_g729_sealed_c1640", "classification"),
        ("rc1_g729_sustained_30min", "classification"),
        ("rc1_g729_sustained_10min", "classification"),
        ("rc1_g729_c2000_v381", "classification"),
    )
    for key, verdict in sealed_runs:
        trial = state.get(key, {})
        if trial.get(verdict, "").endswith("_INDEPENDENT_AUDIT") and trial[verdict].startswith("PASS_SUSTAINED_"):
            capacities.append((f'RC.1 4×1 selada · {trial["window_seconds"]} s', trial["requested_calls"], teal))
    highest = max(value for _, value, _ in capacities)
    step = 200 if highest >= 1200 else 100
    maximum = step * ((highest + step - 1) // step)
    draw(
        "ryzen-g729-capacidade-atual.svg",
        "G.729 no Ryzen · patamares aprovados",
        "Quatro vCPUs para o SBC completo · 10 CAPS · chamadas simultâneas nominais",
        capacities,
        maximum,
        step,
        footnote="Os pontos selados exigem replay independente. A duração está indicada em cada perfil.",
    )


def draw_approved_calls_per_vcpu(state):
    bridge = state["ryzen_full_bridge_capacity"]["bridge_4x1_c752_300s_sipp_379"]
    campaign = state["legacy_competition_campaign"]
    cases = [
        ("Bridge · 4×1", bridge, "calls_requested", "seconds", "maximum_rtp_direction_p99_ms", "#243e68"),
        ("PCMA · 2×2", campaign["pcma_c1000_followup"], "requested_calls", "duration_s",
         "max_rtp_directional_p99_ms", "#52729b"),
    ]
    pcmu = state.get("ryzen_pcmu_c848_followup", {})
    replay = pcmu.get("independent_replay", {})
    if (pcmu.get("classification") == "PASS_FULL_SBC_RTP_SIP_CDR_EXPLORATORY"
            and pcmu.get("instances") == 2 and pcmu.get("caps") == 10
            and all(replay.get(gate) == 0 for gate in ("conventional_exit", "monotonic_exit", "eligibility_exit"))):
        cases.append(("PCMU · 2×2", {**pcmu, **replay}, "calls", "window_seconds",
                      "max_rtp_directional_p99_ms", "#52729b"))
    else:
        cases.append(("PCMU · 2×2", campaign["pcmu_c800_followup"], "requested_calls", "duration_s",
                      "max_rtp_directional_p99_ms", "#52729b"))
    sealed = [state.get(key, {}) for key in
              ("rc1_g729_sealed_c1640", "rc1_g729_sustained_10min", "rc1_g729_c2000_v381")]
    g729 = max((case for case in sealed
                if case.get("classification", "").startswith("PASS_SUSTAINED_")
                and case["classification"].endswith("_INDEPENDENT_AUDIT")
                and case.get("cpus") == 4 and case.get("rtp_directional_sample_p99_max_ms", float("inf")) <= 5),
               key=lambda case: (case["requested_calls"], case["window_seconds"]), default=None)
    if g729:
        cases.append(("G.729 RC.1 · 4×1", g729, "requested_calls", "window_seconds",
                      "rtp_directional_sample_p99_max_ms", "#06756f"))
    rows = []
    for name, case, calls, window, p99, color in cases:
        if case["classification"].startswith("PASS") and case[p99] <= 5:
            count = case[calls]
            rows.append((f"{name} · c{count} / {case[window]} s", count / 4, color))
    step = 100
    maximum = step * (1 + int(max(value for _, value, _ in rows) / step))
    draw(
        "ryzen-chamadas-por-vcpu-aprovadas.svg",
        "Ryzen · chamadas por vCPU",
        "SBC completo · quatro vCPUs · 10 CAPS · RTP p99 direcional de até 5 ms",
        rows, maximum, step,
        footnote="Chamadas nominais divididas por quatro. Cada barra usa a duração indicada.",
    )


def draw_g729_application_pair(state):
    pair = state["g729_sipp_rx_both_arms_complete"]
    rows = []
    for sample, phase in enumerate(("Inicial", "Console", "Final")):
        for direction, direction_name in enumerate(("ida", "volta")):
            for arm, label_text, color in (("shared", "API compartilhada", "#52729b"),
                                            ("cpu6", "API na CPU 6", "#06756f")):
                rows.append((f"{phase} · {direction_name} · {label_text}",
                             pair[arm]["rtp_p99_by_sample_ms"][sample][direction], color))
    draw(
        "ryzen-g729-rtp-p99-recepcao-sipp.svg",
        "G.729 no Ryzen · RTP p99 por recorte",
        "SBC completo 4×1 · 1.720 chamadas · 10 CAPS · 300 s · recepção SIPp verificada",
        rows, 40, 5, suffix=" ms", reference=5,
        footnote="Linha tracejada em 5 ms. Três recortes da rodada, com replay integral pendente.",
    )


def draw_g729_confirmation(state):
    reference = state["g729_sipp_rx_both_arms_complete"]["cpu6"]["rtp_p99_by_sample_ms"]
    confirmation = json.loads(
        (RESULTS / "ryzen-g729-c1720-w600-raw-summary.json").read_text(encoding="utf-8")
    )
    rows = []
    for index, (phase, recut) in enumerate(zip(
        ("Inicial", "Central", "Final"), confirmation["samples"], strict=True
    )):
        rows.extend((
            (f"{phase} · 300 s", max(reference[index]), "#06756f"),
            (f"{phase} · 600 s", max(recut["p99_forward_ms"], recut["p99_reverse_ms"]), "#a2412b"),
        ))
    draw(
        "ryzen-g729-c1720-confirmacao-rtp.svg",
        "G.729 no Ryzen · maior p99 RTP por recorte",
        "SBC completo 4×1 · 1.720 chamadas · API na CPU 6 · 10 CAPS",
        rows, 10, 2, suffix=" ms", reference=5,
        footnote="Linha tracejada em 5 ms. A rodada de 600 s excedeu o limite no primeiro recorte.",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--g729-only", action="store_true", help="atualiza somente o gráfico de capacidade G.729")
    modes.add_argument("--g729-application-pair", action="store_true", help="atualiza os recortes RTP do par com recepção SIPp")
    modes.add_argument("--g729-confirmation", action="store_true", help="compara os recortes RTP de 300 s e 600 s")
    args = parser.parse_args()
    state = json.loads((RESULTS.parent / "EXECUTION_STATE.json").read_text(encoding="utf-8"))
    if args.g729_application_pair:
        draw_g729_application_pair(state)
        return
    if args.g729_confirmation:
        draw_g729_confirmation(state)
        return
    draw_g729_capacity(state)
    if args.g729_only:
        return
    draw_approved_calls_per_vcpu(state)
    if "legacy_competition_campaign" in state and "historical_metrics" in state["legacy_competition_campaign"]:
        draw_legacy_campaign(state["legacy_competition_campaign"])
        draw_transcoding_followup(state["legacy_competition_campaign"])
    native = state["ryzen_native_g729_c600_pair_approved"]
    refined = state["ryzen_native_g729_c624_pair_approved"]
    sustained = state["ryzen_native_g729_c624_w300_control_230608"]
    docker = state["final_engine_g729_c496"]
    bridge = state["ryzen_full_bridge_capacity"]
    first = state["ryzen_full_pass_through"]["g729_c496_first_pair"]
    dark, teal, blue = "#243e68", "#06756f", "#52729b"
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
