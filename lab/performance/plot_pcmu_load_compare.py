"""Exporte as coortes PCMU locais nas três bancadas a partir das provas JSON."""

import csv
from math import ceil

from plot_campaign_controls import ALT_COLOR, CPU_COLOR, EVIDENCE, MUTED, PALE, label, plot, read


def main():
    sources = (
        ("Ryzen Docker/WSL2", "pcmu-load-ryzen", CPU_COLOR),
        ("Hostinger", "pcmu-load-hostinger", ALT_COLOR),
        ("Lightsail", "pcmu-load-lightsail-stress", "#367453"),
    )
    series = []
    rows = []
    for machine, filename, color in sources:
        runs = list(read(filename)["rodadas"])
        if filename == "pcmu-load-lightsail-stress":
            runs += read("pcmu-load-lightsail")["rodadas"]
        measurements = []
        for run in sorted(runs, key=lambda item: item["chamadas"]):
            if run["status"] != "PASS_EXPLORATORIO":
                continue
            roster = {leg["fluxos"] for leg in run["rtp"].values()}
            assert roster == {run["chamadas"]} and run["midia_s"] == 4
            assert run["ng_sessoes_finais"] == 0
            sip = run["sip"]
            result = {
                "máquina": machine,
                "CPUs SBC": len(run["cpus_sbc"]),
                "chamadas": run["chamadas"],
                "CAPS observados": round(sip["caps_observed"], 3),
                "CPS estabelecidos": round(sip["cps_established_observed"], 3),
                "p99 interno ms": run["latencia_interna"]["latency_ms"]["ingress_to_egress"]["p99"],
                "maior jitter ms": round(max(leg["max_jitter_ms"] for leg in run["rtp"].values()), 3),
                "PCAP SHA-256": run["pcap_sha256"],
            }
            rows.append(result)
            measurements.append(result)
        series.append((machine, color, measurements))
    with (EVIDENCE / "pcmu-load-compare.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    def lines(field):
        return [
            (machine, color, False, [(m["CAPS observados"], m[field]) for m in measurements])
            for machine, color, measurements in series
        ]

    axis = {"x_range": (0, 165), "x_ticks": [(x, str(x)) for x in (0, 25, 50, 75, 100, 125, 150)]}
    latency_max = max(45, 5 * ceil(max(row["p99 interno ms"] for row in rows) / 5))
    jitter_max = max(20, 5 * ceil(max(row["maior jitter ms"] for row in rows) / 5))
    width, height = 1170, 427
    output = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
        '<title id="title">Bridge PCMU local · três bancadas</title>',
        '<desc id="desc">Latência interna e maior jitter em coortes de quatro segundos com SIP, RTP e drenagem válidos.</desc>',
        f'<rect width="{width}" height="{height}" fill="{PALE}"/>',
        '<g font-family="DejaVu Sans, Arial, sans-serif">',
        label(22, 45, "Bridge PCMU local · três bancadas", size=29, bold=True),
        label(22, 72, "Coortes de quatro segundos · payload íntegro em ambas as direções · eixo horizontal em CAPS observados", size=14, color=MUTED),
    ]
    for x, (machine, color, measurements) in zip((22, 320, 580), series, strict=True):
        cpus, = {m["CPUs SBC"] for m in measurements}
        output.append(label(x, 102, f"{machine} · {cpus} CPU{'s' if cpus > 1 else ''} SBC", size=14, color=color, bold=True))
    output.extend((
        plot(16, 118, "p99 interno de roteamento", "ms · meta em linha tracejada", latency_max, (0, 5, *range(15, latency_max, 10), latency_max),
             **axis, lines=lines("p99 interno ms"), goal=5),
        plot(586, 118, "Maior jitter por coorte", "ms · máximo entre pernas e fluxos", jitter_max, range(0, jitter_max + 1, 5),
             **axis, lines=lines("maior jitter ms")),
        label(22, 414, "As linhas conectam somente os pontos coletados. As cargas e afinidades registradas são locais.", size=13, color=MUTED),
        "</g></svg>",
    ))
    (EVIDENCE / "pcmu-load-compare.svg").write_text("\n".join(output) + "\n", encoding="utf8", newline="\n")


if __name__ == "__main__":
    main()
