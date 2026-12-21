#!/usr/bin/env python3
"""Gera os 10 graficos obrigatorios da campanha CAPS 10 em SVG puro.

Le somente ``results/summary.csv`` (dados reais coletados) e nao inventa
valores: series/rodadas sem metrica ficam de fora do grafico correspondente.

Uso:
    python scripts/generate_graphs.py
"""
from __future__ import annotations

import csv
import hashlib
import json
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
    exp = 10 ** __import__("math").floor(__import__("math").log10(raw))
    for mult in (1, 2, 2.5, 5, 10):
        step = mult * exp
        if step >= raw:
            break
    start = __import__("math").floor(vmin / step) * step
    ticks = []
    value = start
    while value <= vmax + step * 0.5:
        if value >= vmin - step * 0.5:
            ticks.append(value)
        value += step
    return ticks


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


def yscale(value: float, ymin: float, ymax: float) -> float:
    if ymax <= ymin:
        ymax = ymin + 1.0
    return MT + PH - (value - ymin) / (ymax - ymin) * PH


def category_slots(n: int) -> list[float]:
    return [ML + (i + 0.5) * PW / max(n, 1) for i in range(n)]


def short_label(text: str, limit: int = 22) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def grouped_bars(
    title: str,
    subtitle: str,
    rows: list[dict],
    series: list[tuple[str, str]],
    ylabel: str,
    unit: str,
    filename: str,
    ref: tuple[float, str] | None = None,
    ymin_force: float | None = None,
) -> dict:
    """series: [(nome, chave do summary.csv)]. Barras agrupadas por rodada."""
    labels = [short_label(label(r), 20) for r in rows]
    present = [(name, key) for name, key in series if any(r.get(key) is not None for r in rows)]
    chart = Chart(title, subtitle)
    for name, _ in present:
        chart.legend.append((name, PALETTE[len(chart.legend) % len(PALETTE)]))
    values = [r[key] for _, key in present for r in rows if r.get(key) is not None]
    vmax = max(values) if values else 1.0
    if ref:
        vmax = max(vmax, ref[0])
    vmax *= 1.12
    ymin = ymin_force if ymin_force is not None else 0.0
    if ref and ref[0] < 0:
        ymin = min(ymin, ref[0] * 1.2)
    chart.axes(ymin, vmax, ylabel, unit)
    if ref:
        chart.reference(ref[0], ymin, vmax, ref[1])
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
    chart.xlabel("Rodada (maquina, modo e concorrencia alvo; e = exploratoria)")
    path = GRAPHS / filename
    path.write_text(chart.render(), encoding="utf-8")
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
            x = ML + (tick - xlo) / (xhi - xlo) * PW
            chart.add(f'<text x="{x:.1f}" y="{MT + PH + 16:.1f}" class="tick" text-anchor="middle">{esc(fmt(tick))}</text>')
    for j, (name, key) in enumerate(present):
        color = PALETTE[j % len(PALETTE)]
        for row in sorted(pairs, key=lambda r: r[xkey]):
            value = row.get(key)
            if value is None:
                continue
            x = ML + (row[xkey] - xlo) / (xhi - xlo) * PW
            y = yscale(value, ylo, yhi)
            chart.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.2" fill="{color}" opacity="0.92"/>')
    chart.xlabel(xlabel)
    path = GRAPHS / filename
    path.write_text(chart.render(), encoding="utf-8")
    return {"file": filename, "runs": len(pairs), "series": [n for n, _ in present]}


def main() -> int:
    GRAPHS.mkdir(parents=True, exist_ok=True)
    runs = load_runs()
    sbc = [r for r in runs if (r.get("machine") or "") != "generator-direct" and r.get("classification")]
    manifest: list[dict] = []

    def add(entry: dict) -> None:
        manifest.append(entry)

    # 1. CAPS observado por rodada (plano fixo de 10).
    add(grouped_bars(
        "CAPS observado por rodada", "Plano CAPS 10 continuo; barras = CAPS medido no PCAP SIP. Somente rodadas reais.",
        sbc, [("CAPS observado", "caps_observed")], "CAPS", "chamadas/s",
        "01_caps_observado.svg", ref=(10.0, "plano CAPS 10")))

    # 2. Concorrencia ativa media vs alvo.
    add(grouped_bars(
        "Concorrencia ativa media vs alvo", "Dialogos SIP ativos na janela; alvo = patamar configurado.",
        sbc, [("Concorrencia media", "active_avg"), ("Alvo", "target_calls")], "Chamadas ativas", "chamadas",
        "02_concorrencia_ativa.svg"))

    # 3. Razao de sucesso SIP.
    add(grouped_bars(
        "Razao de sucesso SIP", "Chamadas estabelecidas/completadas sobre tentativas (UAC->SBC e SBC->UAS).",
        sbc, [("Sucesso", "success_ratio")], "Razao", "", "03_sucesso_sip.svg",
        ref=(1.0, "alvo 1,0"), ymin_force=0.0))

    # 4. Latencia de setup p99.
    add(grouped_bars(
        "Latencia de setup SIP p99", "INVITE->200 OK por rodada, em milissegundos.",
        sbc, [("p99", "setup_p99_ms")], "Latencia", "ms", "04_setup_p99.svg"))

    # 5. CPU do SBC vs concorrencia.
    add(points_chart(
        "CPU dos processos do SBC vs concorrencia", "RTPengine e OpenSIPS em % de um nucleo logico; 100% = 1 nucleo.",
        sbc, "target_calls",
        [("RTPengine", "rtpengine_core_avg_pct"), ("OpenSIPS", "opensips_core_avg_pct")],
        "Concorrencia alvo (chamadas)", "CPU", "% de um nucleo", "05_cpu_sbc.svg",
        ref_y=(400.0, "4 CPUs alocadas (400%)")))

    # 6. CPU do gerador vs concorrencia.
    add(points_chart(
        "CPU do gerador SIPp vs concorrencia", "Soma do gerador e pico por processo; 100% por processo = saturacao.",
        [r for r in runs if r.get("target_calls") is not None], "target_calls",
        [("Gerador (soma)", "gen_sipp_cpu_avg_pct"), ("Pico por processo", "sipp_max_process_core_pct")],
        "Concorrencia alvo (chamadas)", "CPU", "% de um nucleo", "06_cpu_gerador.svg",
        ref_y=(100.0, "saturacao por processo (100%)")))

    # 7. Perda RTP por sentido.
    add(grouped_bars(
        "Perda RTP estimada por sentido", "Contagem de sequencia na amostra RTP independente; 0 = sem lacunas.",
        [r for r in runs if r.get("rtp_forward_loss_est") is not None],
        [("UAC->UAS", "rtp_forward_loss_est"), ("UAS->UAC", "rtp_reverse_loss_est")],
        "Pacotes perdidos", "pacotes", "07_perda_rtp.svg"))

    # 8. FDs por processo vs limite do SIPp.
    fd_rows = []
    for row in runs:
        fd = row.get("fds_peak_per_process") or row.get("sipp_fds_peak_per_process")
        if fd is not None:
            row = dict(row)
            row["_fd_pp"] = fd
            fd_rows.append(row)
    add(grouped_bars(
        "Descritores por processo vs FD_SETSIZE", "Pico de FDs por processo (SBC ou SIPp); limite classico do SIPp ~1014.",
        fd_rows, [("FDs pico/processo", "_fd_pp")], "Descritores", "fds", "08_fds_processo.svg",
        ref=(1014.0, "FD_SETSIZE ~1014")))

    # 9. Atraso de encaminhamento RTP p99 por modo.
    delay_rows = [r for r in sbc if r.get("rtp_forward_delay_p99_ms") is not None]
    add(grouped_bars(
        "Atraso de encaminhamento RTP p99", "Entrada->saida no RTPengine, por modo; transcoding G.729 tende a elevar o atraso.",
        delay_rows, [("p99", "rtp_forward_delay_p99_ms")], "Atraso", "ms", "09_atraso_rtp.svg"))

    # 10. Capacidade explorada por maquina (maximo PASS real).
    machines: dict[str, float] = {}
    for row in runs:
        if row.get("classification") != "PASS" or row.get("active_avg") is None:
            continue
        name = row.get("machine") or "?"
        machines[name] = max(machines.get(name, 0.0), row["active_avg"])
    chart = Chart("Capacidade maxima explorada por maquina",
                  "Maior concorrencia media ativa em rodada PASS real; nao homologa capacidade.")
    chart.legend.append(("Maximo PASS", PALETTE[0]))
    names = sorted(machines)
    values = [machines[n] for n in names]
    vmax = (max(values) if values else 1.0) * 1.15
    chart.axes(0.0, vmax, "Conc. media ativa", "chamadas")
    slots = category_slots(len(names))
    bar_w = PW / max(len(names), 1) * 0.45
    for i, name in enumerate(names):
        yv = yscale(machines[name], 0.0, vmax)
        base = yscale(0.0, 0.0, vmax)
        chart.add(f'<rect x="{slots[i] - bar_w / 2:.1f}" y="{yv:.1f}" width="{bar_w:.1f}" '
                  f'height="{base - yv:.1f}" fill="{PALETTE[0]}" opacity="0.9"/>')
        chart.add(f'<text x="{slots[i]:.1f}" y="{yv - 6:.1f}" class="tick" text-anchor="middle">{esc(fmt(machines[name]))}</text>')
        chart.add(f'<text x="{slots[i]:.1f}" y="{MT + PH + 18:.1f}" class="tick" text-anchor="middle">{esc(name)}</text>')
    chart.xlabel("Maquina")
    path = GRAPHS / "10_capacidade_por_maquina.svg"
    path.write_text(chart.render(), encoding="utf-8")
    add({"file": path.name, "runs": sum(1 for r in runs if r.get("classification") == "PASS"),
         "series": ["Maximo PASS"], "machines": machines})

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
