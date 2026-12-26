#!/usr/bin/env python3
"""Concilia o histograma tracefs arquivado com a prova de mídia do Bridge."""

import argparse
import json
from pathlib import Path
import tarfile

from recv_tracefs import read_histogram


def audit(archive, expected_sha):
    with tarfile.open(archive, "r:gz") as trial:
        bridge = json.load(trial.extractfile("./bridge/result.json"))
        proof = json.load(trial.extractfile("./audit.json"))
        binding = json.load(trial.extractfile("./bridge/tracefs-binding.json"))
        histogram = read_histogram(trial.extractfile("./bridge/tracefs-histogram.log").read().decode("ascii"))
    runtime = bridge["rtpengine_topology"]
    argv = runtime["startup"]["argv"]
    if (not runtime["verified"] or runtime["executable_sha256"] != expected_sha
            or "--luminor-p6-recv-batch" not in argv or "--table=-1" not in argv):
        raise ValueError("A identidade ou a configuração do RTPengine diverge.")
    inventory = {int(key): value for key, value in bridge["rtpengine_recvmmsg"].items()}
    if inventory != histogram:
        raise ValueError("O histograma bruto diverge do resultado Bridge.")
    drain = proof["delete_drain"]
    if proof["status"] != "PASS" or drain["status"] != "PASS" or proof["calls"] != 480:
        raise ValueError("O Bridge c128 ficou sem prova funcional completa.")
    kernel_tids = binding["kernel_tids"]
    mapped = {str(thread["local_tid"]) for thread in binding["threads"]["tasks"]}
    if mapped != set(kernel_tids) or len(mapped) != len(set(kernel_tids.values())):
        raise ValueError("Identidade dos threads ambígua ou incompleta.")
    batches = {ret: count for ret, count in sorted(histogram.items()) if ret > 0}
    pcma = drain["egress_packets"]
    datagrams = sum(ret * count for ret, count in batches.items())
    if pcma != 614400 or datagrams < pcma or max(batches, default=0) > 8:
        raise ValueError("O retorno não cobre o inventário PCMA ou excede o tamanho de lote.")
    batch_calls = sum(batches.values())
    multi_datagrams = datagrams - batches.get(1, 0)
    return {
        "scope": "diagnostico",
        "calls": proof["calls"], "pcma_forwarded": pcma, "mapped_threads": len(mapped),
        "positive_returns": batches,
        "nonpositive_returns": {ret: count for ret, count in sorted(histogram.items()) if ret <= 0},
        "datagrams": datagrams, "positive_calls": batch_calls, "multi_datagrams": multi_datagrams,
        "multi_datagrams_pct": round(100 * multi_datagrams / datagrams, 6),
        "datagrams_per_positive_call": round(datagrams / batch_calls, 6),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("rtpengine_sha256")
    args = parser.parse_args()
    print(json.dumps(audit(args.archive, args.rtpengine_sha256), indent=2))


if __name__ == "__main__":
    main()
