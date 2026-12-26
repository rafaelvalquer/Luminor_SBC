"""Confronta bytes RTP de entrada e saída em uma captura Bridge PCMA do ensaio."""

import argparse
import json
import struct
import sys
from collections import Counter
from pathlib import Path

BENCH = Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"
sys.path.insert(0, str(BENCH))
from experiment import SBC_IP, digest
from rtp_analysis import _ipv4_udp, _iter_pcap


def compare(pcap, shards):
    # Separa os shards porque SIPp pode reutilizar SSRC entre pares de IP.
    paths = {}
    for index, shard in enumerate(shards):
        for role, address in (("uac", shard["uac_ip"]), ("uas", shard["uas_ip"])):
            paths[address] = index, role
    packets = {}
    for _, data, linktype in _iter_pcap(pcap):
        udp = _ipv4_udp(data, linktype)
        if not udp:
            continue
        src, dst, _, _, rtp, _ = udp
        if not ((src in paths and dst == SBC_IP) or (dst in paths and src == SBC_IP)):
            continue
        if len(rtp) < 12 or rtp[0] >> 6 != 2 or rtp[1] & 127 != 8:
            continue
        inbound = src in paths
        shard, role = paths[src if inbound else dst]
        direction = "forward" if (role == "uac") == inbound else "reverse"
        key = (shard, direction, *struct.unpack_from("!HII", rtp, 2))
        # A sonda verifica PCMA comum, sem extensões, CSRC ou padding.
        if rtp[0] != 0x80 or len(rtp) != 172:
            raise ValueError(f"cabeçalho ou tamanho de PCMA inesperado em {direction}")
        ingress, egress = packets.setdefault(key, ([], []))
        (ingress if inbound else egress).append(rtp[12:])

    results = {"forward": Counter(), "reverse": Counter()}
    for key, (ingress, egress) in packets.items():
        counts = results[key[1]]
        if len(ingress) > 1 or len(egress) > 1:
            counts["ambiguous_or_duplicate"] += 1
        elif not ingress or not egress:
            counts["ingress_only" if ingress else "egress_only"] += 1
        else:
            counts["matched"] += 1
            counts["different_payload"] += ingress[0] != egress[0]
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--all", action="store_true", help="verifica cada captura RTP da rodada")
    args = parser.parse_args()
    result = json.loads((args.run / "result.json").read_text())
    if result.get("mode") != "bridge":
        parser.error("use apenas a captura Bridge PCMA")
    evidence = [result["rtp_capture_file"]]
    if args.all and result.get("rtp_samples"):
        evidence = [sample["capture_file"] for sample in result["rtp_samples"]]
    verified = {}
    for item in evidence:
        capture = args.run / Path(item["path"]).name
        if capture.stat().st_size != item["bytes"] or digest(capture) != item["sha256"]:
            raise SystemExit(f"{capture.name} diverge do tamanho ou SHA-256 registrado")
        verified[capture.name] = compare(capture, result["parameters"]["shards"])
    print(json.dumps(verified if args.all else next(iter(verified.values())), indent=2))
    print("Comparação de payload amostral para os pacotes pareados. Pacotes sem par exigem inspeção.")
    return int(any(not m["matched"] or m["different_payload"] or m["ambiguous_or_duplicate"]
                   for comparison in verified.values() for m in comparison.values()))


if __name__ == "__main__":
    raise SystemExit(main())
