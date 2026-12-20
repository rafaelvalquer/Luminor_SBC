"""Gere a figura de latência por ordem de ingresso a partir da prova Lightsail."""

from plot_local_sustained_compare import EVIDENCE, GRID, MUTED, PALE, RUST, BLUE, label, number, read


def main():
    proof = read("lightsail-ng-ordinal-threshold")
    rows = proof["rodadas"]
    assert [row["chamadas"] for row in rows] == [62, 63, 64]

    width, height = 960, 710
    x_start, x_end, plot_height, max_ms = 95, 916, 119, 26

    def x(ordinal):
        return x_start + (ordinal - 1) * (x_end - x_start) / 63

    def y(value, top):
        return top + plot_height * (1 - value / max_ms)

    output = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
        '<title id="title">Lightsail · latência interna por INVITE</title>',
        '<desc id="desc">Dois controles sem instrumentação de syscalls e um diagnóstico do RTPengine. '
        'O 63º INVITE concentra o maior atraso na última coorte de cada tipo.</desc>',
        f'<rect width="{width}" height="{height}" fill="{PALE}"/>',
        '<g font-family="DejaVu Sans, Arial, sans-serif">',
        label(30, 49, "Lightsail · latência interna por INVITE", 28, bold=True),
        label(30, 79, "Bridge PCMA Userspace · 16 CAPS de abertura · patamar de 30 s", 15, MUTED),
    ]
    for index, row in enumerate(rows):
        top = 155 + index * 182
        descriptor = "rastreio de sockets" if row["instrumentacao"] == "strace" else "captura SIP/NG"
        output.append(f'<rect x="27" y="{top-54}" width="906" height="165" rx="8" fill="#fff" stroke="{GRID}"/>')
        p99 = row["roteamento"]["latency_ms"]["ingress_to_egress"]["p99"]
        output.append(label(46, top - 28, f'{row["chamadas"]} chamadas · {descriptor}', 16, bold=True))
        output.append(label(738, top - 28, f"p99 {number(p99, 3)} ms", 14, RUST if p99 > 5 else BLUE))
        for ms in (0, 5, 15, 25):
            at = y(ms, top - 12)
            color = RUST if ms == 5 else GRID
            dash = ' stroke-dasharray="4 4"' if ms == 5 else ""
            output.append(f'<line x1="{x_start}" y1="{at:.2f}" x2="{x_end}" y2="{at:.2f}" stroke="{color}"{dash}/>')
            output.append(label(53, at + 4, f"{ms} ms", 11, MUTED))
        for entry in row["todos_convites"]:
            ordinal = entry["ordinal"]
            wait = entry["durations_ns"]["ingress_to_egress"] / 1e6
            color = RUST if wait > 5 else BLUE
            output.append(f'<circle cx="{x(ordinal):.2f}" cy="{y(wait, top - 12):.2f}" r="2.8" fill="{color}"/>')
        for socket in row.get("sockets_nos_limiares", []):
            ordinal, fd = socket["ordinal"], socket["fd"]
            anchor = x(ordinal) - (66 if ordinal == 63 else 22)
            output.append(label(anchor, top + 7, f"FD {fd}", 12, RUST, bold=True))
    output.extend((
        label(29, 657, "Eixo horizontal em ordem do 1º ao 64º INVITE. A linha tracejada marca 5 ms.", 13, MUTED),
        label(29, 682, "A captura com strace mede diagnóstico. O p99 tem sua própria série sem instrumentação.", 13, MUTED),
        "</g></svg>",
    ))
    path = EVIDENCE / "lightsail-ng-ordinal.svg"
    path.write_text("\n".join(output) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
