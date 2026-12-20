"""Gere os painéis pass-through Ryzen e Lightsail em coortes de quatro segundos."""
from math import ceil

from plot_campaign_controls import ALT_COLOR, CPU_COLOR, EVIDENCE, MUTED, PALE, label, plot, read


COLORS = {"pcmu": CPU_COLOR, "g722": ALT_COLOR, "g729": "#367453", "opus": "#7651a2"}


def render(rows, colors, name, environment, maximum_caps, step_caps):
    assert all(row["sip"]["completed"] == row["chamadas"] and row["ng_sessoes_finais"] == 0
               for row in rows)

    def lines(metric):
        series = []
        for codec, color in colors.items():
            selected = sorted((row for row in rows if row["codec"] == codec),
                              key=lambda row: row["sip"]["caps_observed"])
            series.append((codec.upper(), color, False,
                           [(row["sip"]["caps_observed"], metric(row)) for row in selected]))
        return series

    axis = dict(x_range=(0, maximum_caps + 10), x_ticks=[(n, str(n)) for n in range(0, maximum_caps + 1, step_caps)])
    metrics = (
        (16, 120, "p99 interno de roteamento", "ms · meta de 5 ms tracejada", lambda row: row["p99_interno_ms"], 10, 5),
        (586, 120, "CPU do processo RTPengine", "segundos de CPU da coorte", lambda row: row["cpu"]["processo_s"], 1, None),
        (16, 403, "Pico RSS do RTPengine", "MiB · durante a coorte", lambda row: row["rtpengine_rss_pico_bytes"] / 2**20, 25, None),
        (586, 403, "Maior jitter RTP", "ms · máximo entre os fluxos", lambda row: max(leg["max_jitter_ms"] for leg in row["rtp_por_perna"].values()), 5, None),
    )
    output = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1170 715" role="img" aria-labelledby="title desc">',
        f'<title id="title">Pass-through {environment} · expansão de coortes</title>',
        '<desc id="desc">Latência, CPU, memória e jitter nas coortes de quatro segundos com SIP, RTP e drenagem válidos.</desc>',
        f'<rect width="1170" height="715" fill="{PALE}"/>',
        '<g font-family="DejaVu Sans, Arial, sans-serif">',
        label(22, 45, f"Pass-through {environment} · expansão de coortes", size=29, bold=True),
        label(22, 72, "Eixo horizontal em CAPS observados · carga de mídia de 4 s", size=15, color=MUTED),
    ]
    for x, (codec, color) in zip((22, 168, 308, 450), colors.items()):
        output.append(label(x, 103, codec.upper(), size=15, color=color, bold=True))
    for x, y, heading, unit, metric, step, goal in metrics:
        top = max(step, step * ceil(max(metric(row) for row in rows) / step))
        output.append(plot(x, y, heading, unit, top, range(0, top + 1, step),
                           **axis, lines=lines(metric), goal=goal))
    output.append(label(22, 700, "As linhas unem medições válidas. Invalidações e limites de gerador ficam registrados no JSON.", size=13, color=MUTED))
    output.append("</g></svg>")
    (EVIDENCE / f"{name}.svg").write_text("\n".join(output) + "\n", encoding="utf8", newline="\n")


def main():
    rows = []
    for name in ("pass-through-ryzen-capacity-growth", "pass-through-ryzen-capacity-expansion"):
        rows.extend(row for row in read(name)["rodadas"] if row["exit_code"] == 0)
    render(rows, COLORS, "pass-through-ryzen-capacity-expansion", "Ryzen Docker/WSL2", 500, 100)
    light = [dict(row, codec=row["codec"].lower(), p99_interno_ms=row["p99"])
             for row in read("pass-through-lightsail-capacity-growth")["rodadas"]
             if row["retorno"] == 0]
    render(light, {codec: COLORS[codec] for codec in ("g722", "g729", "opus")},
           "pass-through-lightsail-capacity-growth", "Lightsail", 150, 30)


if __name__ == "__main__":
    main()
