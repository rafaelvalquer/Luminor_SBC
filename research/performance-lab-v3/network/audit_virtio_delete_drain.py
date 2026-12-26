#!/usr/bin/env python3
"""Verifica o último quadro PCMA de cada diálogo antes do pedido NG DELETE."""

import argparse
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import struct

from audit_veth_bridge import capture
from audit_virtio_bridge import ng_dialogues
from audit_pcma_payload import rtp_frame
from bridge_capture import media_address
from rtp_analysis import _ipv4_udp, _iter_pcap
from virtio_bridge_host import DRAIN_PROFILES, recorded_load


MIN_QUIET_US = 20_000
SPAN_TOLERANCE_US = 100_000


@dataclass
class Stream:
    times_us: list[int] = field(default_factory=list)
    previous: tuple[int, int, int] | None = None
    discontinuities: int = 0
    digest: object = field(default_factory=hashlib.sha256)
    source_frames: tuple[bytes, ...] | None = None
    source_mismatches: int = 0
    first_source_mismatch: int | None = None

    def append(self, at_us, identity, payload):
        if self.source_frames is not None:
            ordinal = len(self.times_us)
            if ordinal >= len(self.source_frames) or payload != self.source_frames[ordinal]:
                self.source_mismatches += 1
                if self.first_source_mismatch is None:
                    self.first_source_mismatch = ordinal
        seq, tick, ssrc = identity
        if self.previous is not None:
            before_seq, before_tick, before_ssrc = self.previous
            if ((seq - before_seq) & 0xffff != 1 or (tick - before_tick) & 0xffffffff != 160
                    or ssrc != before_ssrc or at_us < self.times_us[-1]):
                self.discontinuities += 1
        self.previous = identity
        self.times_us.append(at_us)
        self.digest.update(struct.pack("!HII", *identity))
        self.digest.update(payload)


@dataclass
class Direction:
    label: str
    opened_us: int
    delete_us: int
    confirmed_us: int
    call_id: str = ""
    ingress: Stream = field(default_factory=Stream)
    egress: Stream = field(default_factory=Stream)

    def report(self, expected):
        sent, relayed = self.ingress.times_us, self.egress.times_us
        quiet = self.delete_us - max(sent[-1], relayed[-1]) if sent and relayed else None
        span = sent[-1] - sent[0] if sent else None
        report = {
            "direction": self.label, "call_id": self.call_id,
            "ingress_packets": len(sent), "egress_packets": len(relayed),
            "last_media_to_delete_us": quiet,
            "ingress_span_us": span,
            "continuous_media": not (self.ingress.discontinuities or self.egress.discontinuities),
            "full_media_matched": len(sent) == len(relayed) == expected
            and self.ingress.digest.digest() == self.egress.digest.digest()
            and all(after >= before for before, after in zip(sent, relayed)),
        }
        if self.ingress.source_frames is not None:
            report.update({
                "source_matched": len(sent) == len(relayed) == expected
                and not (self.ingress.source_mismatches or self.egress.source_mismatches),
                "ingress_source_mismatches": self.ingress.source_mismatches,
                "egress_source_mismatches": self.egress.source_mismatches,
                "first_ingress_source_mismatch": self.ingress.first_source_mismatch,
                "first_egress_source_mismatch": self.egress.first_source_mismatch,
            })
        return report


def timestamp_us(at):
    return round(at * 1_000_000)


def index_directions(cycles, source_frames=None):
    directions = []
    by_tuple = defaultdict(list)
    for call_id, (offer, answer, delete) in cycles.items():
        caller = media_address(offer[2][b"sdp"])
        callee = media_address(answer[2][b"sdp"])
        relay_offer = media_address(offer[3][b"sdp"])
        relay_answer = media_address(answer[3][b"sdp"])
        for label, sent, received in (
            ("forward", (*caller, *relay_answer), (*relay_offer, *callee)),
            ("reverse", (*callee, *relay_offer), (*relay_answer, *caller)),
        ):
            direction = Direction(
                label, timestamp_us(offer[0]), timestamp_us(delete[0]), timestamp_us(delete[1]),
                call_id.decode("ascii", errors="backslashreplace"),
            )
            if source_frames is not None:
                direction.ingress.source_frames = direction.egress.source_frames = source_frames[label]
            directions.append(direction)
            by_tuple[sent].append((direction, direction.ingress))
            by_tuple[received].append((direction, direction.egress))
    for entries in by_tuple.values():
        entries.sort(key=lambda entry: entry[0].opened_us)
        if any(left[0].confirmed_us >= right[0].opened_us for left, right in zip(entries, entries[1:])):
            raise ValueError("alocações NG sobrepostas na mesma tupla")
    starts = {key: [direction.opened_us for direction, _ in entries] for key, entries in by_tuple.items()}
    return directions, by_tuple, starts


def audit(root):
    profile, load = recorded_load(root)
    if profile not in DRAIN_PROFILES:
        raise ValueError("auditoria de drenagem requer perfil com intervalo antes do DELETE")
    ng, _, _ = capture(root, "ng")
    host, _, captured = capture(root, "host")
    return audit_captures(host, captured, ng_dialogues(ng), load.expected_calls, load.call_seconds)


def audit_captures(host, captured, cycles, expected_calls, call_seconds, source_frames=None):
    if len(cycles) != expected_calls:
        raise ValueError("ciclos NG insuficientes na prova de drenagem")
    expected = round(call_seconds * 50)
    if source_frames is not None and (
        set(source_frames) != {"forward", "reverse"} or any(len(frames) != expected for frames in source_frames.values())
    ):
        raise ValueError("inventário PCMA incompatível com a carga de cada direção")
    directions, by_tuple, starts = index_directions(cycles, source_frames)
    records = unowned = 0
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
        index = bisect_right(starts.get(key, ()), at_us) - 1
        if index < 0:
            unowned += 1
        else:
            by_tuple[key][index][1].append(at_us, *frame)
    if captured != records:
        raise ValueError("PCAP no TAP diverge do total capturado")
    rows = [direction.report(expected) for direction in directions]
    gaps = [row["last_media_to_delete_us"] for row in rows if row["last_media_to_delete_us"] is not None]
    spans = [row["ingress_span_us"] for row in rows if row["ingress_span_us"] is not None]
    expected_span = (expected - 1) * 20_000
    failures = [row for row in rows if not (
        row["continuous_media"] and row["full_media_matched"]
        and row.get("source_matched", True)
        and abs(row["ingress_span_us"] - expected_span) <= SPAN_TOLERANCE_US
        and row["last_media_to_delete_us"] >= MIN_QUIET_US
    )]
    report = {
        "status": "FAIL" if failures or unowned else "PASS",
        "calls": len(cycles), "directions": len(rows), "expected_packets_per_direction": expected,
        "ingress_packets": sum(row["ingress_packets"] for row in rows),
        "egress_packets": sum(row["egress_packets"] for row in rows),
        "minimum_required_quiet_us": MIN_QUIET_US,
        "minimum_observed_quiet_us": min(gaps, default=None), "maximum_observed_quiet_us": max(gaps, default=None),
        "minimum_ingress_span_us": min(spans, default=None), "maximum_ingress_span_us": max(spans, default=None),
        "unowned_pcma_packets": unowned, "failed_directions": len(failures), "first_failures": failures[:10],
    }
    if source_frames is not None:
        report["source_payload"] = {
            "matched_directions": sum(row["source_matched"] for row in rows),
            "ingress_mismatches": sum(row["ingress_source_mismatches"] for row in rows),
            "egress_mismatches": sum(row["egress_source_mismatches"] for row in rows),
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    try:
        report = audit(parser.parse_args().evidence)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(report, indent=2))
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
