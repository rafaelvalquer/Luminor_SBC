"""Mede concentração de chegada PCMA em bins de 1 ms numa captura Bridge."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from experiment import SBC_IP, digest
from rtp_analysis import _ipv4_udp, _iter_pcap


def summarize(bins, start, end):
    counts = [bins[i] for i in range(start, end)]
    if not counts or not sum(counts):
        return None
    ordered = sorted(counts)
    mean = statistics.mean(counts)
    phases = [0] * 20
    phase_bins = [0] * 20
    for i, count in enumerate(counts):
        phase = (start + i) % 20
        phases[phase] += count
        phase_bins[phase] += 1
    return {
        "bins_ms": len(counts),
        "packets": sum(counts),
        "mean_per_ms": mean,
        "p95_per_ms": ordered[math.ceil(len(ordered) * 0.95) - 1],
        "p99_per_ms": ordered[math.ceil(len(ordered) * 0.99) - 1],
        "peak_per_ms": max(counts),
        "empty_fraction": counts.count(0) / len(counts),
        "mean_per_ms_by_20ms_phase": [count / n if n else None for count, n in zip(phases, phase_bins)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--sample", type=int, default=1,
                        help="número da amostra RTP, começando em 1")
    args = parser.parse_args()
    result = json.loads((args.run / "result.json").read_text())
    if result.get("mode") != "bridge":
        parser.error("esperava uma rodada Bridge PCMA")
    samples = result.get("rtp_samples") or [
        {**result["rtp_sample"], "capture_file": result["rtp_capture_file"]}
    ]
    if not 1 <= args.sample <= len(samples):
        parser.error(f"esperava uma amostra de 1 a {len(samples)}")
    sample = samples[args.sample - 1]
    if sample.get("capture_log_dropped") != "0 packets dropped by kernel" or sample.get("packet_cap_hit"):
        raise SystemExit("amostra RTP com descarte ou teto de pacotes")
    metadata = sample["capture_file"]
    name = Path(metadata["path"])
    if name.name != str(name):
        raise SystemExit("arquivo de captura fora do diretório da rodada")
    capture = args.run / name
    if capture.stat().st_size != metadata["bytes"] or digest(capture) != metadata["sha256"]:
        raise SystemExit("PCAP não corresponde ao resultado")
    hosts = {}
    for shard in result["parameters"]["shards"]:
        hosts[shard["uac_ip"]] = "uac_to_sbc"
        hosts[shard["uas_ip"]] = "uas_to_sbc"
    bins = {"uac_to_sbc": Counter(), "uas_to_sbc": Counter(), "all_ingress": Counter()}
    first = last = None
    for at, data, linktype in _iter_pcap(capture):
        packet = _ipv4_udp(data, linktype)
        if not packet:
            continue
        src, dst, _, _, rtp, _ = packet
        if src not in hosts or dst != SBC_IP or len(rtp) < 12 or rtp[0] >> 6 != 2 or rtp[1] & 127 != 8:
            continue
        first = at if first is None else first
        last = at
        index = int((at - first) * 1000)
        bins[hosts[src]][index] += 1
        bins["all_ingress"][index] += 1
    if first is None or last - first < 0.020:
        raise SystemExit("sem janela RTP suficiente")
    # Descarta os bins das duas extremidades, que podem estar truncados.
    print(json.dumps({name: summarize(counts, 1, int((last - first) * 1000))
                      for name, counts in bins.items()}, indent=2))


if __name__ == "__main__":
    main()
