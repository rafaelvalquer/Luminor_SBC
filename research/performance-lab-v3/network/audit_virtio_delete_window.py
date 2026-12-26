#!/usr/bin/env python3
"""Classifica quadros PCMA sem par antes, durante e após o NG DELETE."""

import argparse
from collections import Counter
import json
from pathlib import Path

from audit_veth_bridge import capture
from audit_virtio_bridge import data, ng_dialogues, verify_load
from audit_virtio_delete_drain import index_directions, rtp_frame, timestamp_us
from rtp_analysis import _ipv4_udp, _iter_pcap
from virtio_bridge_host import recorded_load


def request_phase(at_us, direction):
    if at_us < direction.delete_us:
        return "before_request"
    if at_us == direction.delete_us == direction.confirmed_us:
        return "at_request_and_confirmation_tick"
    if at_us == direction.delete_us:
        return "at_request_tick"
    if at_us < direction.confirmed_us:
        return "during_delete"
    if at_us == direction.confirmed_us:
        return "at_confirmation_tick"
    return "after_confirmation"


def direction_report(direction, sent, relayed, window):
    lo, hi = window
    counts = {scope: Counter() for scope in ("full", "sustained")}
    examples = []
    missing_ingress = relayed.keys() - sent.keys()
    for key in missing_ingress:
        at, _ = relayed[key]
        counts["full"]["egress_without_ingress"] += 1
        if lo <= at < hi:
            counts["sustained"]["egress_without_ingress"] += 1
    for key, (at, payload) in sent.items():
        totals = [counts["full"]]
        if lo <= at < hi:
            totals.append(counts["sustained"])
        after = relayed.get(key)
        phase = request_phase(at, direction)
        for total in totals:
            total["ingress"] += 1
            total[f"ingress_{phase}"] += 1
            if after is None:
                total[f"unmatched_{phase}"] += 1
            else:
                total["matched"] += 1
                total["payload_mismatch"] += after[1] != payload
                total["time_inversion"] += after[0] < at
        if after is None and phase != "after_confirmation":
            examples.append({
                "direction": direction.label, "call_id": direction.call_id,
                "seq": key[0], "ssrc": key[2], "phase": phase, "ingress_epoch_us": at,
                "offset_from_request_us": at - direction.delete_us,
                "offset_from_confirmation_us": at - direction.confirmed_us,
            })
    return counts, examples


def inspect(root):
    profile, load = recorded_load(root)
    host, _, captured = capture(root, "host")
    ng, _, _ = capture(root, "ng")
    window, sip, _ = verify_load(root, host)
    sustained = tuple(timestamp_us(at) for at in window)
    cycles = ng_dialogues(ng)
    if len(cycles) != load.expected_calls:
        raise ValueError("ciclos NG insuficientes")
    if (data(root / "ng-drain.json") != {"calls": [], "count": 0, "limit_reached": False}
            or data(root / "ng-stopped.json") != {"listening": False}):
        raise ValueError("inventário ou listener NG residual")
    directions, by_tuple, _ = index_directions(cycles)
    if any(len(entries) != 1 for entries in by_tuple.values()):
        raise ValueError("reuso de tupla NG impede atribuição inequívoca de quadros tardios")
    streams = {id(stream): {} for direction in directions for stream in (direction.ingress, direction.egress)}
    records = unowned = duplicates = 0
    for at, raw, linktype in _iter_pcap(host, strict_records=True):
        records += 1
        packet = _ipv4_udp(raw, linktype)
        if packet is None:
            raise ValueError("datagrama inválido no TAP")
        src, dst, sport, dport, payload, _ = packet
        frame = rtp_frame(payload)
        if frame is None:
            continue
        key = src, sport, dst, dport
        at_us = timestamp_us(at)
        entries = by_tuple.get(key)
        if entries is None or at_us < entries[0][0].opened_us:
            unowned += 1
            continue
        stream = streams[id(entries[0][1])]
        identity, audio = frame
        if identity in stream:
            duplicates += 1
        else:
            stream[identity] = at_us, audio
    if records != captured or unowned or duplicates:
        raise ValueError(f"PCAP TAP não conciliado: registros={records}/{captured}, "
                         f"PCMA sem alocação={unowned}, identidades repetidas={duplicates}")

    totals = {scope: Counter() for scope in ("full", "sustained")}
    examples = []
    for direction in directions:
        counts, unmatched = direction_report(
            direction, streams.pop(id(direction.ingress)), streams.pop(id(direction.egress)), sustained
        )
        for scope in totals:
            totals[scope].update(counts[scope])
        examples.extend(unmatched)
    return {
        "profile": profile, "calls": len(cycles), "host_window": window, "host_pcap_records": records,
        "ng_call_envelope": [min(cycle[0][0] for cycle in cycles.values()),
                             max(cycle[-1][1] for cycle in cycles.values())],
        "sip_caps": sip["ingress"]["caps_observed"],
        "sip_active_avg": sip["ingress"]["active_calls"]["avg"],
        "sip_p99_ms": sip["ingress"]["setup_latency_ms"]["p99"],
        "sustained_scope": "ingress_timestamp_for_pairs_and_unmatched_ingress; egress_timestamp_for_orphan_egress",
        "scopes": {scope: dict(counts) for scope, counts in totals.items()},
        "examples_before_confirmation": sorted(examples, key=lambda row: row["ingress_epoch_us"])[:20],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    try:
        print(json.dumps(inspect(parser.parse_args().evidence), indent=2))
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
