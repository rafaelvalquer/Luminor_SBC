"""Confirme o encaminhamento PCMA medido na tabela kernel durante a janela SIP."""
import argparse
import json
from pathlib import Path
import re


MAX_EDGE_NS = 2_000_000_000
MIN_PCMA_PACKETS_PER_S = 45
LOCAL = re.compile(r"^[ \t]*local[ \t]+inet([46])[ \t]+[^\r\n]*:(\d+)[ \t]*\r?$", re.MULTILINE)
PCMA = re.compile(r"RTP payload type[ \t]+8:[ \t]+\d+ bytes,[ \t]+(\d+) packets")


def packet_counters(table, max_port=20399):
    if not isinstance(table, str):
        raise ValueError("amostra sem conteúdo da tabela kernel")
    entries = list(LOCAL.finditer(table))
    counters = {}
    for index, entry in enumerate(entries):
        end = entries[index + 1].start() if index + 1 < len(entries) else len(table)
        counts = PCMA.findall(table, entry.end(), end)
        if not counts:
            continue
        family, port_text = entry.groups()
        port = int(port_text)
        if family != "4" or not 20000 <= port <= max_port:
            raise ValueError("fluxo PCMA kernel fora da faixa IPv4 reservada")
        if len(counts) != 1 or port in counters:
            raise ValueError("contador PCMA ambíguo na tabela kernel")
        counters[port] = int(counts[0])
    return counters


def summarize(samples, sip, calls, max_port=20399):
    report = {
        "valid": False, "reason": None, "ports": [],
        "window_start_ns": None, "window_end_ns": None,
        "first_sample_ns": None, "last_sample_ns": None, "sample_count": 0,
        "delta_packets": None, "min_port_delta_packets": None, "max_port_delta_packets": None,
        "min_port_packets_per_s": None,
    }
    try:
        start, end = sip["window_start_ns"], sip["window_end_ns"]
        if type(start) is not int or type(end) is not int or not 0 <= start < end:
            raise ValueError("janela SIP inválida")
        report.update(window_start_ns=start, window_end_ns=end)
        if type(calls) is not int or not 1 <= calls <= (max_port - 19999)//4:
            raise ValueError("quantidade de chamadas fora do pool kernel reservado")

        previous_ns = -1
        first = previous = None
        for sample in samples:
            if not isinstance(sample, dict):
                raise ValueError("amostra inválida")
            timestamp = sample.get("utc_ns")
            if type(timestamp) is not int or timestamp <= previous_ns:
                raise ValueError("timestamps de amostra fora de ordem")
            previous_ns = timestamp
            if not start <= timestamp <= end:
                continue
            if report["first_sample_ns"] is None:
                report["first_sample_ns"] = timestamp
            report["last_sample_ns"] = timestamp
            report["sample_count"] += 1

            current = packet_counters(sample.get("kernel_table"), max_port)
            if len(current) != 2 * calls:
                raise ValueError("quantidade de portas PCMA kernel difere de duas por chamada")
            if first is None:
                first = current
                report["ports"] = sorted(current)
                if any(count <= 0 for count in current.values()):
                    raise ValueError("contador PCMA sem pacotes antes da medição")
            elif current.keys() != previous.keys():
                raise ValueError("portas PCMA kernel mudaram durante a janela")
            elif any(count < previous[port] for port, count in current.items()):
                raise ValueError("contador PCMA kernel regrediu durante a janela")
            previous = current

        if report["sample_count"] < 2:
            raise ValueError("menos de duas amostras kernel dentro da janela SIP")
        if max(report["first_sample_ns"] - start, end - report["last_sample_ns"]) > MAX_EDGE_NS:
            raise ValueError("cobertura kernel distante mais de 2 s de uma borda da janela")
        deltas = [previous[port] - count for port, count in first.items()]
        report.update(delta_packets=sum(deltas), min_port_delta_packets=min(deltas),
                      max_port_delta_packets=max(deltas))
        if min(deltas) <= 0:
            raise ValueError("contador PCMA kernel sem crescimento em pelo menos uma porta")
        elapsed_ns = report["last_sample_ns"] - report["first_sample_ns"]
        minimum_rate = min(deltas) * 1_000_000_000 / elapsed_ns
        report["min_port_packets_per_s"] = minimum_rate
        # PCMA de 20 ms produz 50 pacotes/s por direção. A margem acomoda os limites da amostragem.
        if minimum_rate < MIN_PCMA_PACKETS_PER_S:
            raise ValueError("cadência PCMA kernel inferior a 45 pacotes/s em pelo menos uma porta")
        report["valid"] = True
    except (KeyError, TypeError):
        report["reason"] = "estrutura inválida dos dados SIP"
    except json.JSONDecodeError:
        report["reason"] = "amostra JSON inválida"
    except ValueError as exc:
        report["reason"] = str(exc)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path)
    parser.add_argument("--sip", type=Path, required=True)
    parser.add_argument("--calls", type=int, required=True)
    parser.add_argument("--max-port", type=int, default=20399)
    args = parser.parse_args()
    try:
        with args.sip.open(encoding="utf-8") as source:
            sip = json.load(source)
        with args.samples.open(encoding="utf-8") as source:
            report = summarize((json.loads(line) for line in source), sip, args.calls, args.max_port)
    except (OSError, UnicodeError, json.JSONDecodeError):
        report = {"valid": False, "reason": "não foi possível ler as evidências SIP e kernel"}
    print(json.dumps(report))


if __name__ == "__main__":
    main()
