#!/usr/bin/env python3
"""Compara a cadência RTP no guest e no TAP, nos dois sentidos."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re

from audit_virtio_bridge import UAC_IP, UAS_IP, SBC_IP, verify_load
from audit_veth_bridge import capture
from audit_pcma_payload import rtp_frame
from rtp_analysis import _ipv4_udp, _iter_pcap, _percentiles
from virtio_bridge_host import recorded_shards

BUCKET_US = 10_000
ROLES = {UAC_IP: "uac", UAS_IP: "uas"}
COUNTERPARTS = {UAC_IP: UAS_IP, UAS_IP: UAC_IP}
QUEUE_WARNING = re.compile(r"^\[([\d.]+)\].*Too many packets in UDP receive queue", re.M)


def extract(path, expected, peers=ROLES):
    packets = {}
    records = 0
    latest_us = 0
    for at, raw, linktype in _iter_pcap(path, strict_records=True):
        records += 1
        now_us = round(at * 1_000_000)
        if latest_us - now_us >= BUCKET_US:
            raise ValueError(f"recuo do relógio da captura de pelo menos 10 ms em {path.name}")
        latest_us = max(latest_us, now_us)
        udp = _ipv4_udp(raw, linktype)
        if udp is None:
            raise ValueError(f"datagrama inválido em {path.name}")
        src, dst, sport, dport, payload, _ = udp
        if not ((src in peers and dst == SBC_IP) or (src == SBC_IP and dst in peers)):
            continue
        parsed = rtp_frame(payload)
        if parsed is None:
            continue
        identity, _ = parsed
        key = src, dst, sport, dport, *identity, payload
        if key in packets:
            raise ValueError(f"identidade RTP repetida em {path.name}")
        packets[key] = now_us
    if records != expected or not packets:
        raise ValueError(f"registros de {path.name} não conferem com o log de captura")
    return packets


def peak_span(keys, clocks, side, host_ingress=None, *, counterparts=COUNTERPARTS):
    """Usa a janela mais densa num relógio e mede o mesmo conjunto no outro."""
    local, other = clocks[side], clocks["guest" if side == "host" else "host"]
    ordered = sorted(keys, key=local.__getitem__)
    best_start = best_stop = start = 0
    for stop, key in enumerate(ordered, 1):
        while local[key] - local[ordered[start]] >= BUCKET_US:
            start += 1
        if stop - start > best_stop - best_start:
            best_start, best_stop = start, stop

    selected = ordered[best_start:best_stop]
    other_times = [other[key] for key in selected]
    result = {
        "packets": len(selected),
        "local_span_ms": (local[selected[-1]] - local[selected[0]]) / 1000,
        "peer_span_ms": (max(other_times) - min(other_times)) / 1000,
        "start_epoch_local": local[selected[0]] / 1_000_000,
    }
    if host_ingress is not None:
        pairs = []
        for key in selected:
            sender = counterparts[key[1]]
            before = host_ingress.get(relay_key(key, sender))
            if before is not None and before <= clocks["host"][key]:
                pairs.append((before, clocks["host"][key]))
        times = [before for before, _ in pairs]
        result["paired_ingress_on_host"] = {
            "packets": len(pairs),
            "span_ms": (max(times) - min(times)) / 1000 if times else None,
            "forward_delay_ms": _percentiles([(after - before) / 1000 for before, after in pairs]),
        }
    return result


def relay_key(key, sender):
    _, _, _, _, seq, ts, ssrc, raw = key
    return sender, seq, ts, ssrc, rtp_frame(raw)[1]


def relay_ingress(host, peers=ROLES):
    clock = {}
    for key, at in host.items():
        if key[0] in peers:
            identity = relay_key(key, key[0])
            # Qualquer reutilização torna a associação de timestamps ambígua.
            clock[identity] = None if identity in clock else at
    return clock


def sequence_gaps(keys, timestamps):
    flows = defaultdict(list)
    for key in sorted(keys, key=timestamps.__getitem__):
        src, dst, sport, dport, seq, rtp_time, ssrc, _ = key
        flows[src, dst, sport, dport, ssrc].append((timestamps[key], seq, rtp_time))
    gaps = []
    for packets in flows.values():
        for (before, seq, rtp_at), (after, next_seq, next_rtp_at) in zip(packets, packets[1:]):
            if ((next_seq - seq) & 0xffff) == 1 and ((next_rtp_at - rtp_at) & 0xffffffff) == 160:
                gaps.append((after - before) / 1000)
    return {"adjacent_pairs": len(gaps), "gap_ms": _percentiles(gaps)}


def cadence(keys, clocks, upstream, counterparts):
    return {
        "packets": len(keys),
        **{side: {
            "peak": peak_span(keys, clocks, side, upstream, counterparts=counterparts),
            "sequence": sequence_gaps(keys, clocks[side]),
        } for side in clocks},
    }


def audit(root):
    shards = recorded_shards(root)
    counterparts = {
        ip: peer for shard in shards
        for ip, peer in ((shard["uac_ip"], shard["uas_ip"]), (shard["uas_ip"], shard["uac_ip"]))
    }
    host_path, _, host_count = capture(root, "host")
    guest_path, _, guest_count = capture(root / "guest", "guest")
    host = extract(host_path, host_count, counterparts)
    guest = extract(guest_path, guest_count, counterparts)
    if host.keys() != guest.keys():
        raise ValueError("as duas capturas divergem no RTP que atravessou a interface")
    window, _, _ = verify_load(root, host_path)
    selected = [key for key in host if window[0] <= host[key] / 1_000_000 < window[1]]
    clocks = {"host": host, "guest": guest}
    directions = {}
    shard_reports = [
        {**{name: shard[name] for name in ("index", "uac_ip", "uas_ip")}, "directions": {}}
        for shard in shards
    ]
    for direction, peer_index, upstream in (
        ("guest_to_sbc", 0, None), ("sbc_to_guest", 1, relay_ingress(host, counterparts)),
    ):
        by_peer = {peer: [] for peer in counterparts}
        for key in selected:
            if key[peer_index] in by_peer:
                by_peer[key[peer_index]].append(key)
        cohorts = {"uac": [], "uas": []}
        for shard, report in zip(shards, shard_reports):
            for role in cohorts:
                peer = shard[f"{role}_ip"]
                keys = by_peer[peer]
                if not keys:
                    raise ValueError(f"janela do host sem RTP de {peer} em {direction}")
                cohorts[role].extend(keys)
                if len(shards) > 1:
                    report["directions"].setdefault(direction, {})[role] = cadence(
                        keys, clocks, upstream, counterparts
                    )
        cohorts["all"] = cohorts["uac"] + cohorts["uas"]
        directions[direction] = {
            role: cadence(keys, clocks, upstream, counterparts) for role, keys in cohorts.items()
        }
    warnings = [float(at) for at in QUEUE_WARNING.findall((root / "rtpengine.log").read_text())]
    offsets = [round(at - window[0], 6) for at in warnings if window[0] <= at < window[1]]
    result = {
        "host_window": window, "sliding_window_ms": BUCKET_US / 1000,
        "matched_rtp_total": len(host), "directions": directions,
        "rtpengine_queue_warning_offsets_host_s": offsets,
    }
    if len(shards) > 1:
        result["shards"] = shard_reports
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.run), indent=2))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
