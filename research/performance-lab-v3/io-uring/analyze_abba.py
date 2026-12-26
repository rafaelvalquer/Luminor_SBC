"""Compara blocos ABBA nativos do mesmo RTPengine com epoll e io_uring."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "performance-lab-v2/tools"))
from analyze_fp_a2b_pairs import paired_interval, sustained_cpu


def read_round(path, mode):
    try:
        raw = (path / "result.json").read_bytes()
        manifest = (path / "manifest.sha256").read_text().splitlines()
        result = json.loads(raw)
    except (OSError, ValueError):
        return None, None, ["resultado indisponível"]
    cpu, reasons = sustained_cpu(result, 500)
    if f"{hashlib.sha256(raw).hexdigest()}  result.json" not in manifest:
        reasons.append("manifesto divergente")
    topology = result.get("rtpengine_topology", {})
    rings = topology.get("sustained", {}).get("io_uring_fds", [])
    media_epolls = topology.get("media_epolls", [])
    if (topology.get("verified") is not True or topology.get("expected_poller_threads") != 4
            or bool(rings) != (mode == "uring") or len(media_epolls) != int(mode == "epoll")):
        reasons.append("método de polling não comprovado")
    if topology.get("executable_sha256") != result.get("hashes_inputs", {}).get("rtpengine"):
        reasons.append("hash do executável não comprovado")
    row = result["metrics_row"]
    cpu_times = result.get("system", {}).get("cpu", {})
    if (row.get("mode") != "bridge" or row.get("caps") != 10 or row.get("window_s") != 60
            or (row.get("active_avg") or 0) < 495 or (cpu_times.get("allocated_wall_s") or 0) < 57):
        reasons.append("carga ou cobertura da medição divergente")
    if ((row.get("success_ratio") or 0) < 0.999 or (row.get("setup_p99_ms") or 1000) > 200
            or row.get("ng_calls_after_bye") != 0 or row.get("ng_relayedpacketerrors_delta") != 0):
        reasons.append("gates SIP/relay/drenagem")
    samples = result.get("rtp_samples", [])
    if len(samples) != 3 or any(
        s.get("available") is not True or s.get("capture_log_dropped") != "0 packets dropped by kernel"
        or s.get("packet_cap_hit") or s.get("forward_loss_estimate") != 0 or s.get("reverse_loss_estimate") != 0
        or s.get("forwarding_delay_ms", {}).get("p99") is None
        or s["forwarding_delay_ms"]["p99"] > 5
        or set(s.get("directions", {})) != {"uac_to_sbc", "sbc_to_uas", "uas_to_sbc", "sbc_to_uac"}
        or any(d.get("payload_types") != [8] or not d.get("adjacent_packets")
               or d.get("adjacent_160_ticks", 0) < 0.99 * d["adjacent_packets"]
               for d in s["directions"].values())
        for s in samples
    ):
        reasons.append("gates RTP amostral")
    return result, cpu, reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    previous = ""
    expected_hashes = None
    block_deltas = []
    for block in (1, 2, 3):
        values = []
        for index, mode in enumerate(("epoll", "uring", "uring", "epoll"), 1):
            tag = f"block{block}-{index}-{mode}"
            result, cpu, reasons = read_round(args.output / tag, mode)
            if result is not None:
                started, ended = result["started_utc"], result["ended_utc"]
                if result["run_id"] != tag or not previous < started < ended:
                    reasons.append("ordem divergente")
                previous = max(previous, ended)
                if not reasons:
                    if expected_hashes is None:
                        expected_hashes = result["hashes_inputs"]
                    elif expected_hashes != result["hashes_inputs"]:
                        reasons.append("binários divergentes")
            print(tag, ("; ".join(reasons) if reasons else f"{cpu:.3f}% de um núcleo"))
            values.append(cpu if not reasons else None)
        if all(value is not None for value in values):
            ab = 100 * (values[1] / values[0] - 1)
            ba = 100 * (values[2] / values[3] - 1)
            block_deltas.append((ab + ba) / 2)
    if len(block_deltas) != 3:
        print(f"INCONCLUSIVE: {len(block_deltas)}/3 blocos ABBA elegíveis")
        return 1
    mean, low, high = paired_interval(block_deltas)
    print(f"Delta io_uring/epoll: {mean:+.2f}%, IC95% [{low:+.2f}%, {high:+.2f}%], n=3 blocos")
    print("Comparação exploratória c500 em VPS. A homologação exige a série completa em bancada dedicada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
