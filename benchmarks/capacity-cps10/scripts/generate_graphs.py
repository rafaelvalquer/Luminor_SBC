#!/usr/bin/env python3
"""Gera os 10 graficos obrigatorios da campanha CAPS 10 em SVG puro.

Lista obrigatoria (secao 13 da missao):
 1. chamadas simultaneas maximas por maquina;
 2. chamadas simultaneas por modo de processamento;
 3. CPU versus chamadas simultaneas;
 4. RAM versus chamadas simultaneas;
 5. CAPS efetivo versus chamadas simultaneas;
 6. perda RTP versus chamadas simultaneas;
 7. jitter versus chamadas simultaneas;
 8. transcoding padrao versus Luminor Engine;
 9. eficiencia por nucleo;
10. escalabilidade conforme o numero de nucleos disponiveis.

Le somente ``results/summary.csv`` (dados reais coletados) e nao inventa
valores: rodadas sem a metrica ficam de fora do grafico correspondente.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
SUMMARY = RESULTS / "summary.csv"
GRAPHS = RESULTS / "graphs"

W, H = 1000.0, 560.0
ML, MR, MT, MB = 95.0, 35.0, 105.0, 95.0
PW = W - ML - MR
PH = H - MT - MB

PALETTE = [
    "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
    "#8c564b", "#e377c2", "#17becf", "#bcbd22", "#393b79",
]

MODE_LABELS = {
    "bridge": "Bridge",
    "passthrough_g711": "Pass-through G.711",
    "passthrough_g729": "Pass-through G.729",
    "standard": "Transcoding padrao",
    "luminor": "Luminor Engine",
}
MACHINE_LABELS = {"ryzen": "Ryzen 9 5950X", "hostinger": "Hostinger 4 vCPU", "lightsail": "Lightsail 2 vCPU"}
MACHINE_CORES = {"ryzen": 4, "hostinger": 2, "lightsail": 1}

NUMERIC = {
    "target_calls", "caps", "window_s", "call_duration_s", "total_calls_created",
    "successful_calls", "failed_calls", "success_ratio", "caps_observed", "cps_observed",
    "active_avg", "active_min", "active_max", "setup_p99_ms", "sbc_cpu_avg_pct",
    "rtpengine_cpu_avg_pct", "opensips_cpu_avg_pct", "rtpengine_core_avg_pct",
    "opensips_core_avg_pct", "gen_sipp_cpu_avg_pct", "sipp_single_core_pct",
    "sipp_uac_core_avg_pct", "sipp_uas_core_avg_pct", "sipp_max_process_core_pct",
    "sipp_processes_peak", "fds_peak", "fds_peak_per_process",
    "sipp_fds_peak_per_process", "threads_peak", "host_steal_avg_pct",
    "rtp_forward_loss_est", "rtp_reverse_loss_est", "rtp_forward_delay_p99_ms",
    "rtp_uac_to_sbc_jitter_avg_ms", "rtp_uas_to_sbc_jitter_avg_ms",
    "rtp_sbc_to_uas_jitter_avg_ms", "rtp_sbc_to_uac_jitter_avg_ms",
    "rtp_uac_to_sbc_packets", "rtp_sbc_to_uas_packets", "rtp_uas_to_sbc_packets",
    "rtp_sbc_to_uac_packets", "ng_transcoded_max", "ng_sessions_max",
    "sbc_rss_peak_mb", "sipp_rss_total_peak_mb", "ctxt_per_s",
}


def load_runs() -> list[dict]:
    with SUMMARY.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        for key in NUMERIC:
            raw = (row.get(key) or "").strip()
            try:
                row[key] = float(raw) if raw else None
            except ValueError:
                row[key] = None
    return rows


def label(row: dict) -> str:
    machine = {"ryzen": "rz", "hostinger": "hs", "lightsail": "ls",
               "generator-direct": "gen"}.get(row.get("machine") or "", row.get("machine") or "?")
    mode = {"bridge": "br", "passthrough_g711": "g711", "passthrough_g729": "g729",
            "standard": "std", "luminor": "lum"}.get(row.get("mode") or "", row.get("mode") or "?")
    target = row.get("target_calls") or 0
    tag = row.get("tag") or ""
    suffix = "" if "explore" not in tag else " e"
    return f"{machine} {mode} {int(target)}{suffix}"


def esc(text: object) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def fmt(value: float) -> str:
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    if abs(value) >= 100:
        return f"{value:.1f}"
    if abs(value) >= 10:
        return f"{value:.1f}"
    if abs(value) >= 1:
        return f"{value:.2f}"
    return f"{value:.3f}"


def nice_ticks(vmin: float, vmax: float, count: int = 5) -> list[float]:
    if vmax <= vmin:
        vmax = vmin + 1.0
    span = vmax - vmin
    raw = span / max(count - 1, 1)
    exp = 10 ** math.floor(math.log10(raw))
    for mult in (1, 2, 2.5, 5, 10):
        step = mult * exp
        if step >= raw:
            break
    start = math.floor(vmin / step) * step
    ticks = []
    value = start
    while value <= vmax + step * 0.5:
        if value >= vmin - step * 0.5:
            ticks.append(value)
        value += step
    return ticks


def yscale(value: float, ymin: float, ymax: float) -> float:
    if ymax <= ymin:
        ymax = ymin + 1.0
    return MT + PH - (value - ymin) / (ymax - ymin) * PH


def xscale(value: float, xmin: float, xmax: float) -> float:
    if xmax <= xmin:
        xmax = xmin + 1.0
    return ML + (value - xmin) / (xmax - xmin) * PW


def category_slots(n: int) -> list[float]:
    return [ML + (i + 0.5) * PW / max(n, 1) for i in range(n)]


def short_label(text: str, limit: int = 22) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "..."


class Chart:
    def __init__(self, title: str, subtitle: str = ""):
        self.title = title
        self.subtitle = subtitle
        self.items: list[str] = []
        self.legend: list[tuple[str, str]] = []

    def add(self, text: str) -> None:
        self.items.append(text)

    def render(self) -> str:
        legend = ""
        x = ML
        y = MT - 34
        for name, color in self.legend:
            legend += (f'<rect x="{x:.1f}" y="{y - 11:.1f}" width="14" height="14" '
                       f'fill="{color}"/><text x="{x + 20:.1f}" y="{y:.1f}" class="legend">{esc(name)}</text>')
            x += 32 + 7.2 * len(name)
        return "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}">',
            '<style>'
            'text{font-family:Segoe UI,Arial,sans-serif;fill:#1b2430}'
            '.title{font-size:20px;font-weight:600}'
            '.sub{font-size:12px;fill:#5a6673}'
            '.axis{font-size:12px;fill:#3c4650}'
            '.tick{font-size:11px;fill:#4a5560}'
            '.legend{font-size:12px;fill:#2d3742}'
            '.grid{stroke:#dfe4ea;stroke-width:1}'
            '.ref{stroke:#c0392b;stroke-width:1.4;stroke-dasharray:6 4}'
            '.reflabel{font-size:11px;fill:#c0392b}'
            '.note{font-size:11px;fill:#5a6673}'
            '</style>',
            f'<rect x="0" y="0" width="{W:.0f}" height="{H:.0f}" fill="#ffffff"/>',
            f'<text x="{ML:.0f}" y="34" class="title">{esc(self.title)}</text>',
            f'<text x="{ML:.0f}" y="55" class="sub">{esc(self.subtitle)}</text>',
            legend,
            *self.items,
            "</svg>",
            "",
        ])

    def axes(self, ymin: float, ymax: float, ylabel: str, yunit: str = "") -> None:
        self.add(f'<line x1="{ML}" y1="{MT + PH:.1f}" x2="{ML + PW:.1f}" y2="{MT + PH:.1f}" stroke="#48525c" stroke-width="1.2"/>')
        self.add(f'<line x1="{ML}" y1="{MT:.1f}" x2="{ML}" y2="{MT + PH:.1f}" stroke="#48525c" stroke-width="1.2"/>')
        for tick in nice_ticks(ymin, ymax, 6):
            y = yscale(tick, ymin, ymax)
            if not (MT - 1 <= y <= MT + PH + 1):
                continue
            self.add(f'<line x1="{ML}" y1="{y:.1f}" x2="{ML + PW:.1f}" y2="{y:.1f}" class="grid"/>')
            self.add(f'<text x="{ML - 12:.1f}" y="{y + 4:.1f}" class="tick" text-anchor="end">{esc(fmt(tick))}</text>')
        label = ylabel + (f" ({yunit})" if yunit else "")
        self.add(f'<text x="24" y="{MT + PH / 2:.1f}" class="axis" text-anchor="middle" '
                 f'transform="rotate(-90 24 {MT + PH / 2:.1f})">{esc(label)}</text>')

    def xlabel(self, text: str) -> None:
        self.add(f'<text x="{ML + PW / 2:.1f}" y="{H - 18:.1f}" class="axis" text-anchor="middle">{esc(text)}</text>')

    def reference(self, value: float, ymin: float, ymax: float, text: str) -> None:
        y = yscale(value, ymin, ymax)
        if MT <= y <= MT + PH:
            self.add(f'<line x1="{ML}" y1="{y:.1f}" x2="{ML + PW:.1f}" y2="{y:.1f}" class="ref"/>')
            self.add(f'<text x="{ML + PW - 4:.1f}" y="{y - 5:.1f}" class="reflabel" text-anchor="end">{esc(text)}</text>')

    def note(self, text: str) -> None:
        self.add(f'<text x="{ML}" y="{MT - 12:.1f}" class="note">{esc(text)}</text>')

    def save(self, filename: str) -> None:
        (GRAPHS / filename).write_text(self.render(), encoding="utf-8")


def grouped_bars(
    title: str,
    subtitle: str,
    labels: list[str],
    rows: list[dict],
    series: list[tuple[str, str]],
    ylabel: str,
    unit: str,
    filename: str,
    ref: tuple[float, str] | None = None,
    note: str | None = None,
) -> dict:
    present = [(name, key) for name, key in series if any(r.get(key) is not None for r in rows)]
    chart = Chart(title, subtitle)
    for name, _ in present:
        chart.legend.append((name, PALETTE[len(chart.legend) % len(PALETTE)]))
    values = [r[key] for _, key in present for r in rows if r.get(key) is not None]
    vmax = max(values) if values else 1.0
    if ref:
        vmax = max(vmax, ref[0])
    vmax *= 1.12
    ymin = 0.0
    if ref and ref[0] < 0:
        ymin = ref[0] * 1.2
    chart.axes(ymin, vmax, ylabel, unit)
    if ref:
        chart.reference(ref[0], ymin, vmax, ref[1])
    if note:
        chart.note(note)
    slots = category_slots(len(rows))
    group_w = PW / max(len(rows), 1) * 0.72
    bar_w = group_w / max(len(present), 1)
    for i, row in enumerate(rows):
        x0 = slots[i] - group_w / 2
        for j, (name, key) in enumerate(present):
            value = row.get(key)
            if value is None:
                continue
            color = PALETTE[j % len(PALETTE)]
            yv = yscale(value, ymin, vmax)
            base = yscale(max(ymin, 0.0), ymin, vmax)
            top = min(yv, base)
            height = abs(base - yv)
            if height < 0.5:
                height = 0.5
                top = yv
            chart.add(f'<rect x="{x0 + j * bar_w + 0.6:.1f}" y="{top:.1f}" '
                      f'width="{max(bar_w - 1.2, 0.8):.1f}" height="{height:.1f}" fill="{color}" opacity="0.9"/>')
        chart.add(f'<text x="{slots[i]:.1f}" y="{MT + PH + 16:.1f}" class="tick" '
                  f'text-anchor="end" transform="rotate(-35 {slots[i]:.1f} {MT + PH + 16:.1f})">{esc(labels[i])}</text>')
    chart.xlabel("Cenario")
    chart.save(filename)
    return {"file": filename, "runs": len(rows), "series": [n for n, _ in present]}


def points_chart(
    title: str,
    subtitle: str,
    rows: list[dict],
    xkey: str,
    series: list[tuple[str, str]],
    xlabel: str,
    ylabel: str,
    unit: str,
    filename: str,
    ref_y: tuple[float, str] | None = None,
) -> dict:
    pairs = [r for r in rows if r.get(xkey) is not None]
    xs = [r[xkey] for r in pairs]
    present = [(name, key) for name, key in series if any(r.get(key) is not None for r in pairs)]
    ys = [r[key] for _, key in present for r in pairs if r.get(key) is not None]
    chart = Chart(title, subtitle)
    for name, _ in present:
        chart.legend.append((name, PALETTE[len(chart.legend) % len(PALETTE)]))
    xmin, xmax = (min(xs), max(xs)) if xs else (0.0, 1.0)
    ymin, ymax = (min(ys), max(ys)) if ys else (0.0, 1.0)
    if ref_y:
        ymax = max(ymax, ref_y[0])
    if ymin > 0 and ymin / max(ymax, 1e-9) > 0.25:
        ymin = 0.0
    pad_x = (xmax - xmin) * 0.08 or 1.0
    pad_y = (ymax - ymin) * 0.12 or 1.0
    xlo, xhi = xmin - pad_x, xmax + pad_x
    ylo, yhi = ymin - (0 if ymin == 0 else pad_y), ymax + pad_y
    chart.axes(ylo, yhi, ylabel, unit)
    if ref_y:
        chart.reference(ref_y[0], ylo, yhi, ref_y[1])
    for tick in nice_ticks(xlo, xhi, 6):
        if xlo <= tick <= xhi:
            chart.add(f'<text x="{xscale(tick, xlo, xhi):.1f}" y="{MT + PH + 16:.1f}" class="tick" '
                      f'text-anchor="middle">{esc(fmt(tick))}</text>')
    for j, (name, key) in enumerate(present):
        color = PALETTE[j % len(PALETTE)]
        for row in sorted(pairs, key=lambda r: r[xkey]):
            value = row.get(key)
            if value is None:
                continue
            x = xscale(row[xkey], xlo, xhi)
            y = yscale(value, ylo, yhi)
            chart.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.2" fill="{color}" opacity="0.92"/>')
    chart.xlabel(xlabel)
    chart.save(filename)
    return {"file": filename, "runs": len(pairs), "series": [n for n, _ in present]}


def best_pass(rows: list[dict], value_key: str = "active_avg") -> dict:
    candidates = [r for r in rows if r.get("classification") == "PASS" and r.get(value_key) is not None]
    return max(candidates, key=lambda r: r[value_key]) if candidates else {}


def main() -> int:
    GRAPHS.mkdir(parents=True, exist_ok=True)
    runs = load_runs()
    sbc = [r for r in runs if (r.get("machine") or "") != "generator-direct" and r.get("classification")]
    machines = sorted({r.get("machine") for r in sbc if r.get("machine")})
    modes = [m for m in MODE_LABELS if any(r.get("mode") == m for r in sbc)]
    manifest: list[dict] = []

    def add(entry: dict) -> None:
        manifest.append(entry)

    # 1. Chamadas simultaneas maximas por maquina.
    rows = [best_pass([r for r in sbc if r.get("machine") == m]) for m in machines]
    rows = [r for r in rows if r]
    add(grouped_bars(
        "Chamadas simultaneas maximas por maquina",
        "Maior concorrencia media ativa em rodada PASS real; nao homologa capacidade.",
        [MACHINE_LABELS.get(r.get("machine"), r.get("machine")) for r in rows],
        rows, [("Maximo PASS", "active_avg")], "Chamadas simultaneas", "chamadas",
        "01_chamadas_maximas_por_maquina.svg"))

    # 2. Chamadas simultaneas por modo de processamento.
    rows = [best_pass([r for r in sbc if r.get("mode") == m]) for m in modes]
    rows = [r for r in rows if r]
    add(grouped_bars(
        "Chamadas simultaneas por modo de processamento",
        "Maior concorrencia media ativa em rodada PASS real, por modo.",
        [MODE_LABELS.get(r.get("mode"), r.get("mode")) for r in rows],
        rows, [("Maximo PASS", "active_avg")], "Chamadas simultaneas", "chamadas",
        "02_chamadas_por_modo.svg"))

    # 3. CPU versus chamadas simultaneas.
    add(points_chart(
        "CPU versus chamadas simultaneas",
        "CPU dos processos do SBC em % de um nucleo logico (100% = 1 nucleo).",
        sbc, "active_avg",
        [("RTPengine", "rtpengine_core_avg_pct"), ("OpenSIPS", "opensips_core_avg_pct")],
        "Chamadas simultaneas (media ativa)", "CPU", "% de um nucleo", "03_cpu_vs_chamadas.svg",
        ref_y=(400.0, "4 CPUs alocadas no Ryzen (400%)")))

    # 4. RAM versus chamadas simultaneas.
    add(points_chart(
        "RAM versus chamadas simultaneas",
        "RSS de pico dos processos do SBC (RTPS/OpenSIPS).",
        sbc, "active_avg", [("RSS do SBC", "sbc_rss_peak_mb")],
        "Chamadas simultaneas (media ativa)", "RAM", "MiB", "04_ram_vs_chamadas.svg"))

    # 5. CAPS efetivo versus chamadas simultaneas.
    add(points_chart(
        "CAPS efetivo versus chamadas simultaneas",
        "CAPS medido no PCAP SIP; o plano e CAPS 10 continuo.",
        sbc, "active_avg", [("CAPS observado", "caps_observed")],
        "Chamadas simultaneas (media ativa)", "CAPS", "chamadas/s", "05_caps_vs_chamadas.svg",
        ref_y=(10.0, "plano CAPS 10")))

    # 6. Perda RTP versus chamadas simultaneas.
    add(points_chart(
        "Perda RTP versus chamadas simultaneas",
        "Perda estimada por contagem de sequencia na amostra RTP independente.",
        sbc, "active_avg",
        [("UAC->UAS", "rtp_forward_loss_est"), ("UAS->UAC", "rtp_reverse_loss_est")],
        "Chamadas simultaneas (media ativa)", "Perda", "pacotes", "06_perda_rtp_vs_chamadas.svg"))

    # 7. Jitter versus chamadas simultaneas.
    add(points_chart(
        "Jitter versus chamadas simultaneas",
        "Jitter medio por direcao na amostra RTP (ms).",
        sbc, "active_avg",
        [("UAC->SBC", "rtp_uac_to_sbc_jitter_avg_ms"), ("UAS->SBC", "rtp_uas_to_sbc_jitter_avg_ms")],
        "Chamadas simultaneas (media ativa)", "Jitter", "ms", "07_jitter_vs_chamadas.svg"))

    # 8. Transcoding padrao versus Luminor Engine.
    std = next((r for r in sbc if r.get("mode") == "standard"), None)
    lum = next((r for r in sbc if r.get("mode") == "luminor"), None)
    rows = [r for r in (std, lum) if r]
    note = None
    if std and lum:
        note = (f"Atraso RTP p99: padrao {fmt(std.get('rtp_forward_delay_p99_ms') or 0)} ms | "
                f"Luminor {fmt(lum.get('rtp_forward_delay_p99_ms') or 0)} ms (mesma carga de qualificacao)")
    add(grouped_bars(
        "Transcoding padrao versus Luminor Engine",
        "Qualificacao funcional a 5 chamadas; compara CPU de midia e atraso. Nao homologa capacidade.",
        [MODE_LABELS.get(r.get("mode"), r.get("mode")) for r in rows],
        rows, [("RTPengine (% de nucleo)", "rtpengine_cpu_avg_pct")],
        "CPU de midia", "% de um nucleo", "08_standard_vs_luminor.svg", note=note))

    # 9. Eficiencia por nucleo.
    eff_rows = []
    for row in sbc:
        core = row.get("rtpengine_core_avg_pct")
        if row.get("active_avg") is not None and core:
            row = dict(row)
            row["_calls_per_core"] = row["active_avg"] / (core / 100.0)
            eff_rows.append(row)
    add(points_chart(
        "Eficiencia por nucleo",
        "Chamadas simultaneas por nucleo de RTPengine consumido (media ativa / CPU de midia).",
        eff_rows, "active_avg", [("Chamadas por nucleo", "_calls_per_core")],
        "Chamadas simultaneas (media ativa)", "Eficiencia", "chamadas/nucleo", "09_eficiencia_por_nucleo.svg"))

    # 10. Escalabilidade conforme o numero de nucleos disponiveis.
    rows = [r for r in (best_pass([x for x in sbc if x.get("machine") == m]) for m in machines) if r]
    chart = Chart("Escalabilidade conforme nucleos disponiveis",
                  "Maximo PASS explorado versus vCPUs alocadas ao SBC; nao representa limite homologado.")
    chart.legend.append(("Maximo PASS", PALETTE[0]))
    xs = [MACHINE_CORES.get(r.get("machine"), 1) for r in rows]
    ys = [r["active_avg"] for r in rows]
    xlo, xhi = 0.0, (max(xs) if xs else 1) * 1.3 + 0.2
    ylo, yhi = 0.0, (max(ys) if ys else 1) * 1.15
    chart.axes(ylo, yhi, "Chamadas simultaneas", "chamadas")
    for tick in nice_ticks(xlo, xhi, 6):
        if xlo <= tick <= xhi:
            chart.add(f'<text x="{xscale(tick, xlo, xhi):.1f}" y="{MT + PH + 16:.1f}" class="tick" '
                      f'text-anchor="middle">{esc(fmt(tick))}</text>')
    for row, x, y in zip(rows, xs, ys):
        px, py = xscale(x, xlo, xhi), yscale(y, ylo, yhi)
        chart.add(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5" fill="{PALETTE[0]}"/>')
        chart.add(f'<text x="{px + 8:.1f}" y="{py - 8:.1f}" class="tick">'
                  f'{esc(MACHINE_LABELS.get(row.get("machine"), row.get("machine")))}: {esc(fmt(y))}</text>')
    chart.xlabel("vCPUs alocadas ao SBC")
    chart.save("10_escalabilidade_por_nucleos.svg")
    add({"file": "10_escalabilidade_por_nucleos.svg", "runs": len(rows), "series": ["Maximo PASS"]})

    digest = hashlib.sha256(SUMMARY.read_bytes()).hexdigest()
    manifest_doc = {
        "source": "results/summary.csv",
        "source_sha256": digest,
        "runs_total": len(runs),
        "graphs": manifest,
        "note": "SVG gerado por scripts/generate_graphs.py; apenas dados reais do summary.csv.",
    }
    (GRAPHS / "manifest.json").write_text(json.dumps(manifest_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for entry in manifest:
        print(f"{entry['file']}: runs={entry.get('runs')} series={','.join(entry.get('series') or [])}")
    print(f"manifest: {GRAPHS / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
