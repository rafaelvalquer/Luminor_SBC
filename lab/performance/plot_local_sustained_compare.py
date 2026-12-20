"""Gere o gráfico de carga observada e sustentação local da campanha Performance Lab.

Execute na raiz: python -B lab/performance/plot_local_sustained_compare.py
"""
from html import escape
import json
from pathlib import Path


EVIDENCE = Path(__file__).resolve().parent / "evidence"
INK, MUTED = "#11283a", "#495e70"
PALE, GRID = "#f4f7fa", "#dce5ed"
BLUE, RUST = "#205f91", "#a34a29"
CORE = "9ce3c1744d85bc00feae68e2681fae94373be468"


def read(name):
    return json.loads((EVIDENCE / f"{name}.json").read_bytes())


def label(x, y, value, size=15, color=INK, *, bold=False):
    weight = ' font-weight="700"' if bold else ""
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}"{weight}>'
            f'{escape(value)}</text>')


def link(x, y, caption, filename):
    return f'<a href="{filename}.json">{label(x, y, caption, 13, BLUE, bold=True)}</a>'


def number(value, decimals=0):
    return f"{value:,.{decimals}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def p99(result):
    return result.get("roteamento", result.get("routing"))["latency_ms"]["ingress_to_egress"]["p99"]


def track(x, y, seconds, color):
    assert 0 < seconds <= 1800
    width = 224
    return (f'<rect x="{x}" y="{y}" width="{width}" height="5" rx="2" fill="{GRID}"/>'
            f'<rect x="{x}" y="{y}" width="{width * seconds / 1800:.2f}" height="5" rx="2" fill="{color}"/>')


def cell(x, y, calls, caps, seconds, count, tail, *, passed):
    minutes = f"{seconds} s" if seconds < 60 else f"{seconds // 60} min"
    duration = f"{count} × {minutes}" if count > 1 else minutes
    return [
        label(x, y, f"{number(calls)} chamadas", 23, bold=True),
        label(x, y + 25, f"{caps} CAPS de abertura · {duration}", 15, MUTED),
        track(x, y + 34, seconds, BLUE if passed else RUST),
        label(x, y + 59, tail, 14, BLUE if passed else RUST),
    ]


def repeated(names, calls):
    windows = [read(name) for name in names]
    for row in windows:
        assert row["status"].startswith("PASS") and row["janela_s"] == 1800 and p99(row) <= 5
        assert row.get("calls", row.get("chamadas")) == calls and row["caps_configurados"] == 4
        assert row["sessoes_ng_finais"] == row.get("descartes_captura_kernel", row.get("captura_descartes_kernel")) == 0
    values = [p99(row) for row in windows]
    return names, f"p99 de {number(min(values), 3)} a {number(max(values), 3)} ms", windows[0]


def main():
    ryzen_name, host_name = "bridge-ryzen-partitioned", "rc2-local-pcma-150-300"
    ryzen, = (row for row in read(ryzen_name)["rodadas"] if row.get("chamadas_estabelecidas") == 2400)
    host, = (row for row in read(host_name)["rodadas"] if row.get("engine") == "optimized")
    assert ryzen["status"] == "PASS_EXPLORATORIO" and not ryzen["p99_interno_dentro_da_meta"]
    assert host["status"] == "PASS_REFINAMENTO" and not host["roteamento"]["p99_dentro_da_meta"]
    light_names = ("bridge-kernel-lightsail-150-capture-sink", "discovery-gzip-lightsail")
    light_short = read(light_names[0])["rodadas"][0]
    light_long = [row for row in read(light_names[1])["rodadas"]
                  if (row["chamadas"], row["caps_configurados"], row["janela_s"]) == (36, 8, 1800)
                  and row["rtp_integral"] and row["teardown"]]
    assert light_short["calls"] == 150 and light_short["status"] == "FAIL_P99_INTERNO"
    assert len(light_long) == 2 and p99(light_long[0]) <= 5 < p99(light_long[1])
    assert all(row["sessoes_ng_finais"] == row["descartes_captura_kernel"] == 0 for row in light_long)
    tail_light = "p99 de " + " a ".join(number(p99(row), 3) for row in light_long) + " ms · pendente"
    ryzen_margin = read("bridge-ryzen-36-4-1800-margin-from-48")
    host_margin_32 = read("rc2-local-pcma-32-4-1800-margin")
    assert p99(ryzen_margin) <= 5 < p99(host_margin_32)
    margin_caption = (
        f"Margem local · Ryzen 36 chamadas, p99 {number(p99(ryzen_margin), 3)} ms · "
        f"Hostinger 32 chamadas, p99 {number(p99(host_margin_32), 3)} ms"
    )
    host_margin_28 = EVIDENCE / "rc2-local-pcma-28-4-1800-margin.json"
    if host_margin_28.is_file():
        result = read(host_margin_28.stem)
        margin_caption += f" · Hostinger 28 chamadas, p99 {number(p99(result), 3)} ms"
    ryzen_windows = ("bridge-ryzen-48-4-1800", "bridge-ryzen-48-4-1800-r2", "bridge-ryzen-48-4-1800-r3")
    host_windows = [f"rc2-local-pcma-44-4-1800-r{index}" for index in (1, 2, 3)]
    proof_ryzen, tail_ryzen, baseline_ryzen = repeated(ryzen_windows, 48)
    proof_host, tail_host, baseline_host = repeated(host_windows, 44)
    assert host["sha256_elf"] == baseline_host["rc2"]["elf_sha256"]

    size = 'width="1200" height="690" viewBox="0 0 1200 690"'
    output = [
        f'<svg xmlns="http://www.w3.org/2000/svg" {size} role="img" aria-labelledby="title desc">',
        '<title id="title">Luminor SBC · carga exploratória e sustentação local</title>',
        '<desc id="desc">Comparação de duração, concorrência, CAPS de abertura e critério de latência na bancada local. '
        'Ryzen comprova três janelas a 48 chamadas e Hostinger comprova três a 44. A Lightsail continua com sustentação pendente.</desc>',
        f'<rect width="1200" height="690" fill="{PALE}"/>',
        '<g font-family="DejaVu Sans, Arial, sans-serif">',
        label(22, 45, "Carga exploratória e sustentação local", 32, bold=True),
        label(22, 73, "Performance Lab · p99 interno com meta de 5 ms", 16, MUTED),
        label(339, 111, "Exploração e refinamento", 18, bold=True),
        label(756, 111, "Janelas de 30 min", 18, bold=True),
    ]
    for y in (129, 277, 425):
        output.append(f'<rect x="22" y="{y}" width="1156" height="133" rx="10" fill="#fff" stroke="{GRID}"/>')

    output.extend((
        label(39, 165, "Ryzen 9 5950X", 23, bold=True),
        label(39, 190, "Bridge PCMA Userspace", 16),
        label(39, 213, "Docker/WSL2 · 4 CPUs no SBC", 14, MUTED),
        label(39, 313, "Hostinger", 23, bold=True),
        label(39, 338, "RC.2 Optimized PCMA ↔ G.729", 16),
        label(39, 361, "Loopback · 2 vCPUs no SBC", 14, MUTED),
        label(39, 461, "AWS Lightsail", 23, bold=True),
        label(39, 486, "Bridge PCMA Kernel", 16),
        label(39, 509, "Loopback · 1 vCPU no SBC", 14, MUTED),
    ))
    output += cell(339, 165, ryzen["chamadas_estabelecidas"], ryzen["caps_configurados"], ryzen["janela_alvo_s"], 1,
                   f"SIP/RTP válidos · p99 {number(p99(ryzen), 3)} ms", passed=False)
    output += cell(339, 313, host["chamadas"], host["caps_configurados"], host["janela_s"], 1,
                   f"SIP/RTP válidos · p99 {number(p99(host), 3)} ms", passed=False)
    output += cell(339, 461, light_short["calls"], light_short["caps_configurados"], light_short["janela_s"], 1,
                   f"SIP/RTP válidos · p99 {number(p99(light_short), 3)} ms", passed=False)
    output += cell(756, 165, 48, 4, 1800, len(proof_ryzen), tail_ryzen, passed=True)
    output += cell(756, 313, 44, 4, 1800, len(proof_host), tail_host, passed=True)
    output += cell(756, 461, 36, 8, 1800, len(light_long), tail_light, passed=False)
    output.extend((
        link(339, 244, "Série exploratória · JSON", ryzen_name),
        link(339, 392, "Refinamento · JSON", host_name),
        link(339, 540, "Captura integral · JSON", light_names[0]),
        link(756, 540, "Janelas · JSON", light_names[1]),
    ))
    for y, names in ((244, proof_ryzen), (392, proof_host)):
        for index, name in enumerate(names):
            output.append(link(756 + index * 86, y, f"R{index + 1} · JSON", name))
    output.extend((
        label(22, 591, "A barra indica a duração de cada janela na escala de 0 a 30 min. CAPS descrevem a abertura da coorte.", 15, MUTED),
        label(22, 618, margin_caption, 15, MUTED),
        label(22, 647, f"Core de referência {CORE}", 13, MUTED),
        label(22, 670, f'Ryzen · manifesto legado {baseline_ryzen["sha256_manifesto_runtime"][:12]}…  ·  '
              f'Hostinger · ELF Optimized {baseline_host["rc2"]["elf_sha256"][:12]}…  ·  '
              f'Lightsail · índice de runtime {light_short["sha256_indice_runtime"][:12]}…', 13, MUTED),
        "</g></svg>",
    ))
    (EVIDENCE / "local-sustained-compare.svg").write_text("\n".join(output) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
