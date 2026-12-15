"""Prove SIP and RTP activity inside the measured mixed-benchmark sweep windows."""

import argparse
from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import runpy


LAB = Path(__file__).resolve().parent
capture_fields = runpy.run_path(str(LAB / "inspect-mixed-rtp-gaps.py"))["capture_fields"]
SBC = "192.168.57.20"
INGRESS = {"192.168.57.10": "pcma", "192.168.57.11": "pcma_g729"}
ENDPOINTS = {*INGRESS, "192.168.57.30", "192.168.57.31"}


def inspect_window(pcap, begin, end):
    if type(begin) is not int or type(end) is not int or not 0 < begin < end:
        raise RuntimeError("invalid archive sweep timestamps")
    lower = format(Decimal(begin) / 1_000_000_000, "f")
    upper = format(Decimal(end) / 1_000_000_000, "f")
    display = (f"frame.time_epoch >= {lower} && frame.time_epoch <= {upper} && "
               '(sip.CSeq.method == "INVITE" || (udp && !sip && !icmp))')
    fields = ("ip.src", "ip.dst", "udp.payload", "sip.Call-ID", "sip.CSeq.seq", "sip.Method", "sip.Status-Code")
    sent, received = Counter(), Counter()
    invites, answers = set(), set()
    for src, dst, payload, call, sequence, method, status in capture_fields(pcap, display, fields):
        if call and sequence:
            if src in INGRESS and dst == SBC and method == "INVITE":
                invites.add((src, call, sequence))
            if src == SBC and dst in INGRESS and status == "200":
                answers.add((dst, call, sequence))
            continue
        if len(payload) <= 24 or payload[:2] != "80" or int(payload[2:4], 16) & 0x7F not in (8, 18):
            continue
        if src == SBC and dst in ENDPOINTS:
            received[dst] += 1
        if dst == SBC and src in ENDPOINTS:
            sent[src] += 1
    if not ENDPOINTS <= sent.keys() or not ENDPOINTS <= received.keys():
        raise RuntimeError("archive sweep did not overlap RTP on all four private endpoints")
    initiated = Counter(INGRESS[key[0]] for key in invites)
    established = Counter(INGRESS[key[0]] for key in invites & answers)
    return {"elapsed_ms": (end - begin) / 1_000_000,
            "rtp_sent_by_endpoint": dict(sorted(sent.items())),
            "rtp_received_by_endpoint": dict(sorted(received.items())),
            "invites": {codec: initiated[codec] for codec in INGRESS.values()},
            "invite_200_pairs": {codec: established[codec] for codec in INGRESS.values()}}


def inspect(pcap, report):
    with pcap.open("rb") as capture:
        if hashlib.file_digest(capture, "sha256").hexdigest() != report["generator"]["pcap_sha256"]:
            raise RuntimeError("PCAP SHA-256 differs from the generator report")
    archive = report["archive_retention"]
    if archive["mode"] != "sweep" or set(archive["sweeps"]) != {"cdr", "routing"}:
        raise RuntimeError("expected both archive sweeps in the treatment block")
    return {
        stream: inspect_window(pcap, timing["start_ns"], timing["end_ns"])
        for stream, timing in archive["sweeps"].items()
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("pcap", type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.pcap, json.loads(args.report.read_text())), indent=2))
