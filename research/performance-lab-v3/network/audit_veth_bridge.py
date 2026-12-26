#!/usr/bin/env python3
"""Audita a captura simultânea das duas pontas do veth e o controle NG."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [
    str(HERE.parents[2] / "benchmarks/capacity-cps10/generator"),
    str(HERE.parent / "multi-instance"),
    str(HERE.parent / "regression-tests"),
]
from analyze_ng_capture import ng_commands
from audit_pcma_payload import audit as audit_payload
from experiment import SBC_IP
from rtp_analysis import _ipv4_udp, _iter_pcap, analyze_rtp
from snapshot_network import compare as compare_snapshots


def read_json(path):
    return json.loads(path.read_text())


def capture(root, side):
    log = (root / f"{side}-tcpdump.log").read_text()
    count = re.findall(r"^(\d+) packets captured$", log, re.M)
    if len(count) != 1 or not int(count[0]) or "0 packets dropped by kernel" not in log.splitlines():
        raise ValueError(f"cobertura de captura insuficiente em {side}")
    return root / f"{side}.pcap", log, int(count[0])


def datagrams(path, count, window, peers):
    all_packets, in_window = Counter(), Counter()
    for at, raw, link_type in _iter_pcap(path, strict_records=True):
        packet = _ipv4_udp(raw, link_type)
        if packet is None:
            raise ValueError(f"datagrama inválido em {path.name}")
        src, dst, sport, dport, payload, _ = packet
        if not ((src == SBC_IP and dst in peers) or (dst == SBC_IP and src in peers)):
            raise ValueError(f"datagrama sem âncora SBC em {path.name}: {src} → {dst}")
        key = (src, dst, sport, dport, payload)
        all_packets[key] += 1
        if window[0] <= at < window[1]:
            in_window[key] += 1
    if all_packets.total() != count:
        raise ValueError(f"número de registros diverge do log em {path.name}")
    return all_packets, in_window


def network_snapshots(root, window):
    shared = {}
    for side in ("sbc", "gen"):
        first = read_json(root / f"{side}-before.json")
        last = read_json(root / f"{side}-after.json")
        delta = read_json(root / f"{side}-delta.json")
        if delta != compare_snapshots(first, last) or delta["status"] != "COMPARED":
            raise ValueError(f"contadores incompletos em {side}")
        udp = delta["metrics"]["udp"]["delta"]
        netdev = delta["metrics"]["netdev"]["delta"]
        if any(udp[key] for key in udp.keys() - {"InDatagrams", "OutDatagrams"}) or any(
            netdev[key] for key in ("rx_errors", "tx_errors", "rx_dropped", "tx_dropped")
        ):
            raise ValueError(f"descarte ou erro UDP/veth em {side}")
        shared[side] = {
            "namespace": first["context"]["netns"],
            "boot_id": first["context"]["boot_id"],
            "time_namespace": first["context"]["timens"],
            "start_snapshot_ns": [first["monotonic_start_ns"], first["monotonic_end_ns"]],
            "end_snapshot_ns": [last["monotonic_start_ns"], last["monotonic_end_ns"]],
            "duration_s": delta["window_midpoint_seconds"],
            "udp": udp,
            "netdev": netdev,
        }
    sbc, gen = shared.values()
    if (sbc["namespace"] == gen["namespace"] or sbc["boot_id"] != gen["boot_id"]
            or sbc["time_namespace"] != gen["time_namespace"]):
        raise ValueError("snapshots sem namespaces de rede distintos e relógio comum")
    for boundary in ("start_snapshot_ns", "end_snapshot_ns"):
        spread = (max(row[boundary][1] for row in (sbc, gen))
                  - min(row[boundary][0] for row in (sbc, gen))) / 1e9
        if spread > 0.25:
            raise ValueError(f"spread dos snapshots acima de 250 ms em {boundary}")
        shared[boundary + "_spread_s"] = spread
    edges = {}
    for name, expected in zip(("start", "end"), window):
        scheduled, observed_ns, *monotonic_ns = (root / f"{name}-edge.log").read_text().split()
        observed = int(observed_ns) / 1e9
        if float(scheduled) != expected or not 0 <= observed - expected <= 0.25:
            raise ValueError(f"borda {name} fora da janela monotorizada")
        edges[name + "_delay_s"] = observed - expected
        if len(monotonic_ns) != 1:
            raise ValueError(f"borda {name} sem amostra monotônica")
        if monotonic_ns:
            boundary = name + "_snapshot_ns"
            planned_ns = int(monotonic_ns[0]) - round((observed - expected) * 1e9)
            bounds = [(value - planned_ns) / 1e9 for row in (sbc, gen) for value in row[boundary]]
            if min(bounds) < -0.001 or max(bounds) > 0.25:
                raise ValueError(f"snapshots da borda {name} fora de 250 ms da janela comum")
            edges[name + "_snapshot_delay_ms"] = [1000 * min(bounds), 1000 * max(bounds)]
    return {**shared, **edges}


def analyze(root):
    for status in ("launcher-status", "exit-status"):
        if (root / status).read_text().strip() != "0":
            raise ValueError(f"{status} rejeitou a execução")
    if (root / "host.before").read_bytes() != (root / "host.after").read_bytes():
        raise ValueError("inventário de rede inicial divergente após desmontagem")
    result = read_json(root / "bridge/result.json")
    if result["mode"] != "bridge":
        raise ValueError("perfil de mídia inesperado")
    planned = read_json(root / "bridge/veth-window.json")
    window = planned["start_epoch"], planned["end_epoch"]
    if result["window"] != {**planned, "duration_s": result["parameters"]["window_s"]}:
        raise ValueError("janela do executor e janela das capturas divergentes")
    if not result["drain"].get("ng_calls_after_bye_list_complete") or result["drain"]["ng_calls_after_bye"] != 0:
        raise ValueError("inventário NG incompleto ou com resíduo")
    shards = result["parameters"]["shards"]
    callers = [row["uac_ip"] for row in shards]
    callees = [row["uas_ip"] for row in shards]
    peers = set(callers + callees)
    sbc_pcap, _, sbc_count = capture(root, "sbc")
    gen_pcap, _, gen_count = capture(root, "gen")
    sbc_full, sbc_window = datagrams(sbc_pcap, sbc_count, window, peers)
    gen_full, gen_window = datagrams(gen_pcap, gen_count, window, peers)
    if sbc_full != gen_full:
        raise ValueError(f"datagramas sem equivalente no enlace: {(sbc_full - gen_full).total()}/"
                         f"{(gen_full - sbc_full).total()}")
    if not sbc_window or not gen_window:
        raise ValueError("janela sustentada sem tráfego nas duas pontas")
    ng_pcap, ng_log, _ = capture(root, "ng")
    control = ng_commands(ng_pcap, ng_log, window=window)
    expected = result["schedule"]["total_calls"]
    operations = {op: control["commands"].get(op, {}) for op in ("offer", "answer", "delete")}
    if (control["orphan_reply_cookies"]
            or any(row.get("requests") != expected or row.get("ok") != expected for row in operations.values())
            or control["unanswered_in_window"]
            or any(row.get("no_reply") for op, row in control["commands"].items() if op != "ping")):
        raise ValueError("transações NG sem confirmação esperada")
    if (result.get("p5", {}).get("residual_groups_after_stop") != []
            or result["drain"].get("ng_ping_after_stop") is not False):
        raise ValueError("processos ou listener NG residuais")
    sip = result["metrics_row"]
    if result["classification"] != "PASS" or sip["successful_calls"] != expected:
        raise ValueError("SIP sem confirmação de todas as chamadas")
    media = audit_payload(sbc_pcap, shards, stream_delays=True, window=window)
    for row in media:
        if (not row["matched"] or row["payload_mismatches"] or row["time_inversions"]
                or row["duplicate_ingress_candidates"] or row["duplicate_egress_candidates"]
                or row["ingress_only"] or row["egress_only"]):
            raise ValueError(f"integridade PCMA inválida em {row['direction']} do shard {row['shard']}")
    rtp = analyze_rtp(sbc_pcap, uac_ip=callers, sbc_ip=SBC_IP, uas_ip=callees,
                      window=window, shard_pairs=list(zip(callers, callees)))
    rtp.pop("flows_sample", None)
    if not rtp["available"] or any(
        row["payload_types"] != [8] or not row["adjacent_packets"]
        or row["adjacent_160_ticks"] != row["adjacent_packets"]
        or row["lost_estimate"] or row["duplicates"] or row["out_of_order"]
        for row in rtp["directions"].values()
    ):
        raise ValueError("PCMA a 20 ms sem cobertura ou continuidade nas quatro pernas")
    return {
        "status": "PASS",
        "window": planned,
        "calls": expected,
        "capture_packets_each_side": sbc_count,
        "window_packets": {"sbc": sbc_window.total(), "gen": gen_window.total()},
        "window_boundary_packets": {"sbc_only": (sbc_window - gen_window).total(),
                                    "gen_only": (gen_window - sbc_window).total()},
        "ng": control, "sip": sip, "pcma": media, "rtp": rtp,
        "network": network_snapshots(root, window),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        report = analyze(args.run)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
