"""Renderize os p99 internos das janelas locais de 30 minutos no checkpoint 5f5634e.

Execute na raiz: python -B lab/performance/plot_long_window_p99.py
"""
from html import escape
import json
from pathlib import Path


EVIDENCE = Path(__file__).resolve().parent / "evidence"
INK = "#162739"
SUBTLE = "#4d6072"
GRID = "#dce5ec"
BLUE = "#1d638b"
RUST = "#a94825"
CHECKPOINT = "5f5634e"
CORE = "9ce3c1744d85bc00feae68e2681fae94373be468"
WIDTH, HEIGHT = 1120, 852
X_ORIGIN, STEP = 254, 44


def source(name):
    return json.loads((EVIDENCE / f"{name}.json").read_bytes())


def label(x, y, value, size=15, color=INK, *, bold=False, align="start"):
    weight = ' font-weight="700"' if bold else ""
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{align}"{weight}>'
            f'{escape(value)}</text>')


def link(caption, name):
    return f'<a href="{name}.json" aria-label="{escape(caption, quote=True)}">{caption}</a>'


def row(y, rep, name, *, partial=False):
    evidence = source(name)
    assert evidence["janela_s"] == 1800
    routing = evidence["roteamento"]
    p99 = routing["latency_ms"]["ingress_to_egress"]["p99"]
    assert 0 < p99 < 12 and routing["meta_p99_ms"] == 5
    assert routing["p99_dentro_da_meta"] == (p99 <= 5)
    x = X_ORIGIN + STEP * p99
    color = BLUE if p99 <= 5 else RUST
    status = "Dentro da meta" if p99 <= 5 else "Acima da meta"
    if partial:
        assert evidence["status"] == "SIP_RTP_E_LATENCIA_VALIDOS_COM_REANALISE"
        status = "Telemetria incompleta *"
    calls = evidence.get("calls", evidence.get("chamadas"))
    caption = f'{calls}/{evidence["caps_configurados"]} · R{rep}'
    p99_note = f"{p99:.3f}".replace(".", ",")
    marker_fill = "#fff" if partial else color
    dash = ' stroke-dasharray="4 4"' if partial else ""
    return "".join((
        f'<a href="{name}.json" aria-label="{escape(caption, quote=True)}, p99 {p99_note} ms, {status}">',
        f'<title>{escape(name)}.json</title>',
        label(74, y + 5, caption, bold=True),
        f'<path d="M {X_ORIGIN} {y} H {x:.2f}" stroke="{color}" stroke-width="2"{dash}/>',
        f'<circle cx="{x:.2f}" cy="{y}" r="5" fill="{marker_fill}" stroke="{color}" stroke-width="2"/>',
        label(800, y + 5, p99_note, bold=True),
        label(886, y + 5, status, color=color if not partial else SUBTLE),
        "</a>",
    ))


def section(y, title, scope, rounds):
    height = 64 + 34 * len(rounds)
    output = [f'<rect x="22" y="{y}" width="1076" height="{height}" fill="#fff" stroke="{GRID}" rx="10"/>',
              label(42, y + 27, title, 19, bold=True),
              label(42, y + 48, scope, 14, SUBTLE)]
    first, end = y + 57, y + height - 12
    for tick in (0, 2, 4, 5, 6, 8, 10, 12):
        xpos = X_ORIGIN + STEP * tick
        dash = ' stroke-dasharray="5 4"' if tick == 5 else ""
        color = SUBTLE if tick == 5 else GRID
        output.append(f'<path d="M {xpos} {first} V {end}" stroke="{color}"{dash}/>')
    for index, (rep, name, partial) in enumerate(rounds):
        output.append(row(y + 72 + index * 34, rep, name, partial=partial))
    return output


def main():
    host = [
        (1, "rc2-local-pcma-40-4-1800-r1", False),
        (1, "rc2-local-pcma-50-4-1800", False),
        (2, "rc2-local-pcma-50-4-1800-r2", False),
        (3, "rc2-local-pcma-50-4-1800-r3", False),
    ]
    ryzen = [
        (1, "bridge-ryzen-40-4-1800-r1", False),
        (2, "bridge-ryzen-40-4-1800-r2", False),
        (1, "bridge-ryzen-52-4-1800", True),
        (2, "bridge-ryzen-52-4-1800-r2", False),
    ]
    lightsail = [(1, "bridge-kernel-lightsail-20-1800", False)]
    elf = source(host[0][1])["rc2"]["elf_sha256"]
    assert all(source(name)["rc2"]["elf_sha256"] == elf for _, name, _ in host)
    ryzen_manifest = source(ryzen[0][1])["sha256_manifesto_runtime"]
    assert source(ryzen[1][1])["sha256_manifesto_runtime"] == ryzen_manifest
    lightsail_runtime = source(lightsail[0][1])
    assert lightsail_runtime["core"] == CORE
    output = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="title desc">',
        '<title id="title">Luminor SBC · p99 interno em janelas locais de 30 minutos</title>',
        '<desc id="desc">Nove observações em três perfis distintos. A linha pontilhada marca 5 ms. '
        'Cada ponto tem seu relatório JSON. O primeiro Ryzen a 52 chamadas tem telemetria incompleta.</desc>',
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#f4f7fa"/>',
        '<g font-family="DejaVu Sans, Arial, sans-serif">',
        label(22, 45, "p99 interno em janelas locais de 30 minutos", 32, bold=True),
        label(22, 73, f"Performance Lab · checkpoint {CHECKPOINT} · Escalas comuns em topologias distintas", 16, SUBTLE),
        label(74, 106, "Chamadas/CAPS · rodada", 14, SUBTLE),
        label(800, 106, "p99 (ms)", 14, SUBTLE),
        label(886, 106, "Meta de roteamento", 14, SUBTLE),
    ]
    for tick in (0, 2, 4, 5, 6, 8, 10, 12):
        output.append(label(X_ORIGIN + STEP * tick, 106, str(tick), 13, SUBTLE, align="middle"))
    output += section(118, "Hostinger · RC.2 Optimized PCMA ↔ G.729",
                      "Loopback · duas vCPUs do SBC · mesmo ELF nas quatro rodadas", host)
    output += section(328, "Ryzen 9 5950X · Bridge PCMA Userspace",
                      "Docker/WSL2 · quatro CPUs lógicas do guest para o SBC · runtime legado", ryzen)
    output += section(538, "AWS Lightsail · Bridge PCMA Kernel",
                      "Loopback · uma vCPU do SBC · tabela e portas de mídia verificadas", lightsail)
    output.extend((
        label(22, 663, "* Ryzen 52/4 R1: SIP, RTP e p99 recuperados. I/O indisponível, executor terminou sem a prova final de sockets.",
              14, SUBTLE),
        label(22, 689, "Fora do recorte", 15, bold=True),
        f'<text x="22" y="711" font-size="14" fill="{SUBTLE}">'
        f'Hostinger {link("100/8", "rc2-local-pcma-100-8-1800")} e {link("150/30", "rc2-local-pcma-150-1800")} '
        f'com falha RTP · RC.2 externo {link("interrompido", "rc2-routed-pcma-1800-interrompido")} '
        f'ou {link("com perda no enlace", "rc2-routed-pcma-1800-network")} · '
        f'{link("Ryzen 200/40", "bridge-ryzen-200-1800")} de série anterior.</text>',
        label(22, 742, f"Core de referência dos candidatos pareados {CORE}", 13, SUBTLE),
        label(22, 764, f"Hostinger · SHA-256 ELF Optimized {elf}", 13, SUBTLE),
        label(22, 786, f"Ryzen 40/4 · SHA-256 do manifesto de runtime {ryzen_manifest}", 13, SUBTLE),
        label(22, 808, f'Lightsail · SHA-256 do índice de runtime {lightsail_runtime["sha256_indice_runtime"]}', 13, SUBTLE),
        label(22, 832, "Abra o SVG isoladamente para acessar os JSON por rodada. A meta de 5 ms avalia o p99 interno medido.", 13, SUBTLE),
        "</g></svg>",
    ))
    (EVIDENCE / "long-window-p99.svg").write_text("\n".join(output) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
