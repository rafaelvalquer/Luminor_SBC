"""Análise de RTP em PCAP de amostragem para a campanha CAPS 10 (sem dependências externas).

Lê um PCAP curto capturado durante a janela de medição, identifica os fluxos RTP
das quatro pernas (UAC<->SBC<->UAS), calcula perdas por sequência, jitter RFC 3550,
SSRCs, payloads e atraso de encaminhamento por fluxo (casando SSRC/sequência entre
a entrada e a saída correspondente do RTPengine).
"""
from __future__ import annotations

import math
import struct
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class RtpPacket:
    at: float
    src: str
    dst: str
    sport: int
    dport: int
    seq: int
    ts: int
    ssrc: int
    pt: int
    marker: bool
    payload_len: int
    total_len: int


@dataclass
class Flow:
    key: tuple[str, int, str, int]
    ssrc: int
    pt: int
    packets: list[RtpPacket] = field(default_factory=list)


def _iter_pcap(path: Path, *, strict_records: bool = False):
    with path.open("rb") as stream:
        header = stream.read(24)
        if len(header) != 24:
            raise ValueError("PCAP truncado no cabeçalho")
        magic = header[:4]
        if magic == b"\xd4\xc3\xb2\xa1":
            endian, frac_mult = "<", 1000
        elif magic == b"\xa1\xb2\xc3\xd4":
            endian, frac_mult = ">", 1000
        elif magic == b"\x4d\x3c\xb2\xa1":
            endian, frac_mult = "<", 1
        elif magic == b"\xa1\xb2\x3c\x4d":
            endian, frac_mult = ">", 1
        else:
            raise ValueError("PCAP com magic desconhecido")
        linktype = struct.unpack_from(endian + "I", header, 20)[0]
        record = struct.Struct(endian + "IIII")
        while True:
            fields = stream.read(record.size)
            if not fields:
                break
            if len(fields) != record.size:
                if strict_records:
                    raise ValueError("PCAP truncado no cabeçalho de registro")
                break
            sec, fraction, incl, _orig = record.unpack(fields)
            data = stream.read(incl)
            if len(data) != incl:
                if strict_records:
                    raise ValueError("PCAP truncado nos dados do registro")
                break
            yield sec + fraction * frac_mult / 1_000_000_000, data, linktype


def _ipv4_udp(data: bytes, linktype: int):
    if linktype == 1:
        if len(data) < 14 or data[12:14] != b"\x08\x00":
            return None
        off = 14
        while len(data) >= off + 4 and data[off - 2:off] in (b"\x81\x00", b"\x88\xa8"):
            off += 4
    elif linktype == 113:
        if len(data) < 16 or data[14:16] != b"\x08\x00":
            return None
        off = 16
    elif linktype == 276:
        if len(data) < 20 or data[0:2] != b"\x08\x00":
            return None
        off = 20
    elif linktype == 101:
        off = 0
    else:
        raise ValueError(f"linktype {linktype} não suportado")
    ip = data[off:]
    if len(ip) < 20 or ip[0] >> 4 != 4 or ip[9] != 17:
        return None
    ihl = (ip[0] & 15) * 4
    total = struct.unpack_from("!H", ip, 2)[0]
    if total < ihl + 8 or ihl + 8 > len(ip):
        return None
    end = min(total, len(ip))
    sport, dport = struct.unpack_from("!HH", ip, ihl)
    src = ".".join(str(b) for b in ip[12:16])
    dst = ".".join(str(b) for b in ip[16:20])
    return src, dst, sport, dport, ip[ihl + 8:end], total


def _percentiles(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"min": None, "avg": None, "p50": None, "p95": None, "p99": None, "p99_9": None, "max": None}
    vals = sorted(values)

    def pick(p: float) -> float:
        index = max(0, min(len(vals) - 1, math.ceil(len(vals) * p) - 1))
        return vals[index]

    return {
        "min": round(vals[0], 3),
        "avg": round(sum(vals) / len(vals), 3),
        "p50": round(pick(0.50), 3),
        "p95": round(pick(0.95), 3),
        "p99": round(pick(0.99), 3),
        "p99_9": round(pick(0.999), 3),
        "max": round(vals[-1], 3),
    }


def _extend_seq(prev: int, cur: int, cycle: int) -> tuple[int, int]:
    if prev is None:
        return cur, cycle
    diff = cur - prev
    if diff < -32768:
        cycle += 65536
    elif diff > 32768:
        pass
    return cur + cycle, cycle


def analyze_flow(flow: Flow, *, jitter_observations: list[float] | None = None) -> dict[str, Any]:
    pkts = sorted(flow.packets, key=lambda p: p.at)
    if not pkts:
        return {}
    seen: dict[int, int] = {}
    duplicates = 0
    for p in pkts:
        if p.seq in seen:
            duplicates += 1
        seen[p.seq] = seen.get(p.seq, 0) + 1
    # Extensão da sequência considerando ordem de chegada.
    last_seq = pkts[0].seq
    cycle = 0
    extended: list[int] = []
    for p in pkts:
        delta = p.seq - last_seq
        if delta < -32768:
            cycle += 65536
        elif delta > 32768:
            cycle -= 65536
        extended.append(p.seq + cycle)
        last_seq = p.seq
    span = max(extended) - min(extended) + 1 if extended else 0
    received_unique = len(seen)
    lost = max(0, span - received_unique) if span else 0
    out_of_order = sum(1 for a, b in zip(extended, extended[1:]) if b < a)
    # Jitter RFC 3550 (ms)
    jitters_ms: list[float] = []
    jitter = 0.0
    prev_arrival = None
    prev_ts = None
    prev_seq = None
    adjacent_packets = 0
    adjacent_160_ticks = 0
    for p in pkts:
        if prev_arrival is not None and prev_ts is not None:
            arrival_diff = p.at - prev_arrival
            ts_diff = (p.ts - prev_ts) & 0xFFFFFFFF
            if (p.seq - prev_seq) & 0xFFFF == 1:
                adjacent_packets += 1
                adjacent_160_ticks += ts_diff == 160
            if ts_diff > 0x80000000:
                ts_diff -= 0x100000000
            d = arrival_diff - ts_diff / 8000.0
            jitter += (abs(d) - jitter) / 16.0
            jitters_ms.append(jitter * 1000.0)
        prev_arrival = p.at
        prev_ts = p.ts
        prev_seq = p.seq
    if jitter_observations is not None:
        jitter_observations.extend(jitters_ms)
    duration = max(1e-6, pkts[-1].at - pkts[0].at)
    return {
        "src": pkts[0].src,
        "dst": pkts[0].dst,
        "sport": pkts[0].sport,
        "dport": pkts[0].dport,
        "ssrc": flow.ssrc,
        "pt": flow.pt,
        "packets": len(pkts),
        "bytes": sum(p.total_len for p in pkts),
        "payload_bytes": sum(p.payload_len for p in pkts),
        "duration_s": round(duration, 3),
        "pps": round(len(pkts) / duration, 2),
        "bitrate_bps": round(sum(p.total_len for p in pkts) * 8 / duration, 1),
        "seq_first": pkts[0].seq,
        "seq_last": pkts[-1].seq,
        "seq_span": span,
        "received_unique": received_unique,
        "lost_estimate": lost,
        "duplicates": duplicates,
        "out_of_order": out_of_order,
        "adjacent_packets": adjacent_packets,
        "adjacent_160_ticks": adjacent_160_ticks,
        "jitter_ms": _percentiles(jitters_ms),
    }


def rtcp_report_types(payload: bytes) -> tuple[int, ...]:
    """Reconhece SR/RR e os demais blocos do datagrama RTCP observado."""
    if len(payload) < 8 or payload[1] not in (200, 201):
        return ()
    offset = 0
    kinds = []
    while offset < len(payload):
        if offset + 4 > len(payload):
            return ()
        first, kind, words = struct.unpack_from("!BBH", payload, offset)
        size = (words + 1) * 4
        end = offset + size
        if first >> 6 != 2 or not 192 <= kind <= 223 or end > len(payload):
            return ()
        padding = payload[end - 1] if first & 0x20 else 0
        if first & 0x20 and (end != len(payload) or not 0 < padding <= size - 4):
            return ()
        if kind in (200, 201):
            minimum = (28 if kind == 200 else 8) + (first & 31) * 24
            if size - padding < minimum:
                return ()
        kinds.append(kind)
        offset = end
    return tuple(kinds)


def analyze_rtp(path: Path, *, uac_ip: str | list[str] | set[str],
                sbc_ip: str | list[str] | set[str],
                uas_ip: str | list[str] | set[str],
                window: tuple[float, float] | None = None,
                shard_pairs: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    uac_set = {uac_ip} if isinstance(uac_ip, str) else set(uac_ip)
    sbc_set = {sbc_ip} if isinstance(sbc_ip, str) else set(sbc_ip)
    uas_set = {uas_ip} if isinstance(uas_ip, str) else set(uas_ip)
    grouped: dict[tuple, Flow] = {}
    total_packets = 0
    non_rtp = 0
    rtcp_datagrams = {}
    first_at = last_at = None
    for at, data, linktype in _iter_pcap(path):
        if window and not (window[0] <= at <= window[1]):
            continue
        parsed = _ipv4_udp(data, linktype)
        if not parsed:
            continue
        src, dst, sport, dport, payload, total = parsed
        if not ((src in uac_set and dst in sbc_set) or (src in sbc_set and dst in uac_set)
                or (src in sbc_set and dst in uas_set) or (src in uas_set and dst in sbc_set)):
            continue
        if sport in (5060,) or dport in (5060,):
            continue
        total_packets += 1
        control_types = rtcp_report_types(payload)
        if control_types:
            endpoints = (src, dst)
            counters = rtcp_datagrams.setdefault(endpoints, {"datagrams": 0, "sr": 0, "rr": 0})
            counters["datagrams"] += 1
            counters["sr"] += control_types.count(200)
            counters["rr"] += control_types.count(201)
            non_rtp += 1
            continue
        if len(payload) < 12 or payload[0] >> 6 != 2:
            non_rtp += 1
            continue
        first = payload[0]
        second = payload[1]
        pt = second & 0x7F
        marker = bool(second & 0x80)
        seq, ts, ssrc = struct.unpack_from("!HII", payload, 2)
        if first_at is None:
            first_at = at
        last_at = at
        key = (src, sport, dst, dport, ssrc, pt)
        flow = grouped.get(key)
        if flow is None:
            flow = Flow(key=(src, sport, dst, dport), ssrc=ssrc, pt=pt)
            grouped[key] = flow
        flow.packets.append(RtpPacket(at=at, src=src, dst=dst, sport=sport, dport=dport,
                                      seq=seq, ts=ts, ssrc=ssrc, pt=pt, marker=marker,
                                      payload_len=len(payload) - 12, total_len=total))
    directions = ("uac_to_sbc", "sbc_to_uas", "uas_to_sbc", "sbc_to_uac")
    rtcp_by_direction = {
        direction: {
            key: sum(counters[key] for (src, dst), counters in rtcp_datagrams.items()
                     if src in source and dst in destination)
            for key in ("datagrams", "sr", "rr")
        }
        for direction, (source, destination) in zip(
            directions, ((uac_set, sbc_set), (sbc_set, uas_set), (uas_set, sbc_set), (sbc_set, uac_set)), strict=True)
    }
    flows_by_direction: dict[str, list[Flow]] = {d: [] for d in directions}
    for flow in grouped.values():
        src, _sp, dst, _dp = flow.key
        if src in uac_set and dst in sbc_set:
            flows_by_direction["uac_to_sbc"].append(flow)
        elif src in sbc_set and dst in uas_set:
            flows_by_direction["sbc_to_uas"].append(flow)
        elif src in uas_set and dst in sbc_set:
            flows_by_direction["uas_to_sbc"].append(flow)
        elif src in sbc_set and dst in uac_set:
            flows_by_direction["sbc_to_uac"].append(flow)

    flow_metrics: dict[str, list[dict[str, Any]]] = {}
    direction_summary: dict[str, Any] = {}
    for direction in directions:
        packet_jitter_ms = []
        metrics = [analyze_flow(f, jitter_observations=packet_jitter_ms) for f in flows_by_direction[direction]]
        metrics = [m for m in metrics if m]
        flow_metrics[direction] = metrics
        packets = sum(m["packets"] for m in metrics)
        bytes_ = sum(m["bytes"] for m in metrics)
        duration = 0.0
        jitter_values: list[float] = []
        for m in metrics:
            duration = max(duration, m["duration_s"])
            # Cada fluxo contribui com seu p99 de jitter.
            if m["jitter_ms"]["p99"] is not None:
                jitter_values.append(m["jitter_ms"]["p99"])
        direction_summary[direction] = {
            "flows": len(metrics),
            "ssrcs": len({m["ssrc"] for m in metrics}),
            "payload_types": sorted({m["pt"] for m in metrics}),
            "packets": packets,
            "bytes": bytes_,
            "pps": round(packets / max(duration, 1e-6), 2),
            "bitrate_bps": round(bytes_ * 8 / max(duration, 1e-6), 1),
            "lost_estimate": sum(m["lost_estimate"] for m in metrics),
            "duplicates": sum(m["duplicates"] for m in metrics),
            "out_of_order": sum(m["out_of_order"] for m in metrics),
            "adjacent_packets": sum(m["adjacent_packets"] for m in metrics),
            "adjacent_160_ticks": sum(m["adjacent_160_ticks"] for m in metrics),
            "jitter_ms": _percentiles(packet_jitter_ms),
            "jitter_ms_max_per_flow": round(max(jitter_values), 3) if jitter_values else None,
            "jitter_ms_avg_per_flow": round(sum(jitter_values) / len(jitter_values), 3) if jitter_values else None,
        }

    # Atraso de encaminhamento: casa SSRC/seq entre a entrada e a saída do RTPengine.
    # Cada shard SIPp gera a mesma sequência determinística de SSRC; por isso o
    # casamento é restrito ao par de IPs (UAC, UAS) do shard, evitando colisões
    # entre fluxos distintos de shards diferentes.
    delays_ms: dict[str, list[float]] = {"forward": [], "reverse": []}
    matched_packets = 0
    unmatched_ssrc = 0
    loss_forward = 0
    loss_reverse = 0
    tail_forward = 0
    tail_reverse = 0
    if shard_pairs:
        pairs = list(shard_pairs)
    elif len(uac_set) == 1 and len(uas_set) == 1:
        pairs = [(next(iter(uac_set)), next(iter(uas_set)))]
    else:
        pairs = [(u, v) for u in sorted(uac_set) for v in sorted(uas_set)]

    def match_path(ingress_flows: list[Flow], egress_flows: list[Flow],
                   direction: str) -> tuple[int, int, int, int]:
        egress_index: dict[tuple[int, int], RtpPacket] = {}
        egress_ssrcs: set[int] = set()
        egress_seqs_by_ssrc: dict[int, set[int]] = defaultdict(set)
        egress_first: dict[int, RtpPacket] = {}
        for flow in egress_flows:
            for p in flow.packets:
                egress_index.setdefault((p.ssrc, p.seq), p)
                egress_ssrcs.add(p.ssrc)
                egress_seqs_by_ssrc[p.ssrc].add(p.seq)
                if p.ssrc not in egress_first or p.at < egress_first[p.ssrc].at:
                    egress_first[p.ssrc] = p
        matched_here = 0
        unmatched_here = 0
        loss_here = 0
        tail_here = 0
        for flow in ingress_flows:
            if flow.ssrc not in egress_ssrcs:
                unmatched_here += 1
                continue
            anchor = egress_first[flow.ssrc].seq
            # A amostra curta pode cruzar o wrap de 16 bits.
            ingress_seqs = {((p.seq - anchor + 32768) & 0xFFFF) - 32768 for p in flow.packets}
            egress_seqs = {((seq - anchor + 32768) & 0xFFFF) - 32768 for seq in egress_seqs_by_ssrc[flow.ssrc]}
            # Perda no interior do fluxo: sequências ausentes entre o menor e o
            # maior seq observados na saída (evita contar o corte de cauda no BYE).
            if egress_seqs:
                lo, hi = min(egress_seqs), max(egress_seqs)
                interior = {seq for seq in ingress_seqs if lo <= seq <= hi}
                missing = interior - egress_seqs
                loss_here += len(missing)
                tail_here += len({seq for seq in ingress_seqs if seq > hi} | {seq for seq in ingress_seqs if seq < lo})
            for p in flow.packets:
                q = egress_index.get((p.ssrc, p.seq))
                if q is None:
                    continue
                delta_ms = (q.at - p.at) * 1000.0
                if delta_ms >= -1.0:  # ignora casamentos fora de ordem/negativos
                    delays_ms[direction].append(max(0.0, delta_ms))
                    matched_here += 1
        return matched_here, unmatched_here, loss_here, tail_here

    for uac_addr, uas_addr in pairs:
        fwd_ingress = [f for f in flows_by_direction["uac_to_sbc"] if f.key[0] == uac_addr and f.key[2] in sbc_set]
        fwd_egress = [f for f in flows_by_direction["sbc_to_uas"] if f.key[0] in sbc_set and f.key[2] == uas_addr]
        m, u, l, t = match_path(fwd_ingress, fwd_egress, "forward")
        matched_packets += m
        unmatched_ssrc += u
        loss_forward += l
        tail_forward += t
        rev_ingress = [f for f in flows_by_direction["uas_to_sbc"] if f.key[0] == uas_addr and f.key[2] in sbc_set]
        rev_egress = [f for f in flows_by_direction["sbc_to_uac"] if f.key[0] in sbc_set and f.key[2] == uac_addr]
        m, u, l, t = match_path(rev_ingress, rev_egress, "reverse")
        matched_packets += m
        unmatched_ssrc += u
        loss_reverse += l
        tail_reverse += t

    summary = {
        "available": True,
        "packets_analyzed": total_packets,
        "non_rtp_packets": non_rtp,
        "rtcp_by_direction": rtcp_by_direction,
        "first_at": first_at,
        "last_at": last_at,
        "directions": direction_summary,
        "forwarding_delay_ms": _percentiles(delays_ms["forward"] + delays_ms["reverse"]),
        "forwarding_delay_by_direction_ms": {key: _percentiles(value) for key, value in delays_ms.items()},
        "matched_packets": matched_packets,
        "unmatched_ingress_ssrcs": unmatched_ssrc,
        "forward_loss_estimate": loss_forward,
        "reverse_loss_estimate": loss_reverse,
        "forward_tail_missing": tail_forward,
        "reverse_tail_missing": tail_reverse,
        "shard_pairs": [[u, v] for u, v in pairs],
        "flows_sample": {
            direction: [
                {k: m[k] for k in ("src", "sport", "dst", "dport", "ssrc", "pt", "packets", "bytes",
                                   "pps", "seq_span", "received_unique", "lost_estimate", "duplicates",
                                   "out_of_order", "jitter_ms")}
                for m in metrics[:8]
            ]
            for direction, metrics in flow_metrics.items()
        },
    }
    return summary
