#!/usr/bin/env python3
"""Mede estabelecimento SIP e recortes RTP das rodadas Perfil F de cinco minutos."""

import argparse
from collections import defaultdict
import csv
from decimal import Decimal
import json
from math import ceil
import re
import shlex
import subprocess
import sys

from replay_hostinger_profile_f import ROOT, remote, remote_path, ssh_command

sys.path.insert(0, str(ROOT / "benchmarks" / "capacity-cps10" / "generator"))
from rtp_analysis import Flow, RtpPacket, _percentiles, analyze_flow


SBC = "192.168.57.20"
ENDPOINTS = {
    "192.168.57.10": ("bridge", "uac"),
    "192.168.57.30": ("bridge", "uas"),
    "192.168.57.11": ("transcode", "uac"),
    "192.168.57.31": ("transcode", "uas"),
}
WINDOWS = ((35, 40), (145, 150), (255, 260))


def capture_fields(tshark, pcap, predicate, fields, *, media=False):
    command = [tshark, "-n", "-r", pcap]
    if media:
        command.extend(("-d", "udp.port==20000-23999,rtp"))
    command.extend(("-Y", predicate, "-T", "fields", "-E", "occurrence=f"))
    for field in fields:
        command.extend(("-e", field))
    result = subprocess.run(ssh_command(shlex.join(command)), stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=180, check=True, text=True, encoding="utf-8")
    return csv.reader(result.stdout.splitlines(), delimiter="\t")


def sip_establishment(tshark, pcap, calls_per_class):
    predicate = (
        f'sip.CSeq.method == "INVITE" && ((ip.dst == {SBC} && sip.Method == "INVITE") '
        f'|| (ip.src == {SBC} && sip.Status-Code == 200))'
    )
    fields = ("frame.time_epoch", "ip.src", "ip.dst", "sip.Call-ID", "sip.CSeq.seq", "sip.Method",
              "sip.Status-Code")
    callers = {ip: mode for ip, (mode, side) in ENDPOINTS.items() if side == "uac"}
    invites, established = {}, {}
    for at, src, dst, call, cseq, method, status in capture_fields(tshark, pcap, predicate, fields):
        if src in callers and dst == SBC and method == "INVITE":
            invites.setdefault((callers[src], call, cseq), Decimal(at))
        if src == SBC and dst in callers and status == "200":
            established.setdefault((callers[dst], call, cseq), Decimal(at))
    if invites.keys() != established.keys():
        raise ValueError("cobertura INVITE/200 incompleta")
    report = {}
    for mode in callers.values():
        delays = sorted((established[key] - at) * 1000 for key, at in invites.items() if key[0] == mode)
        if len(delays) != calls_per_class or delays[0] < 0:
            raise ValueError(f"cobertura ou cronologia SIP inválida em {mode}")
        report[mode] = {"samples": len(delays), **{
            f"p{p}_ms": float(delays[ceil(len(delays) * p / 100) - 1]) for p in (50, 95, 99)
        }}
    return report


def bridge_delay(packets):
    indexes = {}
    for direction, series in packets.items():
        index = indexes[direction] = {}
        for packet in series:
            key = packet.ssrc, packet.seq, packet.ts
            index[key] = packet.at if key not in index else None
    report = {}
    for source, target in (("uac", "uas"), ("uas", "uac")):
        ingress, egress = indexes[f"{source}_to_sbc"], indexes[f"sbc_to_{target}"]
        delays = [(end - ingress[key]) * 1000 for key, end in egress.items()
                  if end is not None and ingress.get(key) is not None]
        if len(delays) < 0.95 * max(len(ingress), len(egress)) or any(delay < 0 for delay in delays):
            raise ValueError(f"cobertura ou cronologia da latência RTP inválida em {source}")
        report[source] = {"matched": len(delays), "ingress_keys": len(ingress), "egress_keys": len(egress),
                          "delay_ms": _percentiles(delays)}
    return report


def rtp_samples(tshark, pcap):
    windows = " || ".join(f"(frame.time_relative >= {lo} && frame.time_relative < {hi})" for lo, hi in WINDOWS)
    fields = ("frame.time_epoch", "ip.src", "ip.dst", "udp.srcport", "udp.dstport", "rtp.seq", "rtp.timestamp",
              "rtp.ssrc", "rtp.p_type")
    flows = {}
    for at, src, dst, sport, dport, seq, ts, ssrc, pt in capture_fields(
        tshark, pcap, f"rtp && ({windows})", fields, media=True,
    ):
        if src == SBC and dst in ENDPOINTS:
            mode, side = ENDPOINTS[dst]
            direction = f"sbc_to_{side}"
        elif dst == SBC and src in ENDPOINTS:
            mode, side = ENDPOINTS[src]
            direction = f"{side}_to_sbc"
        else:
            continue
        endpoints = src, int(sport), dst, int(dport)
        packet = RtpPacket(float(at), *endpoints, int(seq), int(ts), int(ssrc, 16), int(pt), False, 0, 0)
        key = mode, direction, endpoints, packet.ssrc, packet.pt
        if key not in flows:
            flows[key] = Flow(endpoints, packet.ssrc, packet.pt)
        flows[key].packets.append(packet)
    complete = defaultdict(list)
    by_path = defaultdict(list)
    for (mode, direction, *_), flow in flows.items():
        if len(flow.packets) == 100:
            complete[mode, direction].append(analyze_flow(flow))
        by_path[mode, direction].extend(flow.packets)
    if len(complete) != 8 or any(len(items) < 60 for items in complete.values()):
        raise ValueError("cobertura insuficiente de fluxos RTP completos")
    quality = {}
    for (mode, direction), items in sorted(complete.items()):
        jitter = [item["jitter_ms"]["p99"] for item in items]
        quality.setdefault(mode, {})[direction] = {
            "complete_flows": len(items), "packets_sampled": len(by_path[mode, direction]),
            "out_of_order": sum(item["out_of_order"] for item in items),
            "missing_sequences": sum(item["lost_estimate"] for item in items),
            "duplicate_sequences": sum(item["duplicates"] for item in items),
            "jitter_ms_flow_p99_avg": round(sum(jitter) / len(jitter), 3),
            "jitter_ms_flow_p99_max": max(jitter),
        }
    return {"windows_s": WINDOWS, "media": quality, "bridge_delay": bridge_delay({
        direction: packets for (mode, direction), packets in by_path.items() if mode == "bridge"
    })}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=remote_path)
    parser.add_argument("capture_sha256")
    parser.add_argument("--calls-per-class", type=int, default=4800)
    parser.add_argument("--generator", type=remote_path, default="/var/tmp/luminor-p7-sipp377.RvuCFBmY")
    args = parser.parse_args()
    if not re.fullmatch(r"/var/tmp/lf\.[a-zA-Z0-9]{8}/luminor-p7-native\.[a-zA-Z0-9]{8}/1-individual", args.case):
        parser.error("informe o diretório 1-individual de uma execução Perfil F")
    if not re.fullmatch("[a-f0-9]{64}", args.capture_sha256) or not (1 <= args.calls_per_class <= 5100):
        parser.error("informe o SHA-256 da captura e a quantidade de chamadas por classe")

    pcap = f"{args.case}/generator/mixed.pcap"
    tshark = f"{args.generator}/path/tshark"
    check = shlex.quote(f"{args.capture_sha256}  {pcap}")
    try:
        remote(f"printf '%s\\n' {check} | sha256sum --strict --status -c -", timeout=60,
               action="validação da captura de qualificação")
        report = {"case": args.case, "capture_sha256": args.capture_sha256,
                  "sip_establishment": sip_establishment(tshark, pcap, args.calls_per_class),
                  "rtp_sample": rtp_samples(tshark, pcap)}
    except (RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Auditoria do Perfil F não concluída ({type(exc).__name__}).\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
