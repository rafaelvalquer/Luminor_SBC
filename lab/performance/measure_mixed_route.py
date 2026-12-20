"""Measure internal routing from the native SIP and NG captures on one host clock."""

import argparse
from collections import defaultdict
from hashlib import file_digest
import json
from math import ceil
from pathlib import Path
import re
import runpy
import subprocess


LAB = Path(__file__).resolve().parents[1]
SBC = "192.168.57.20"
ROUTES = {
    "192.168.57.10": ("bridge", "192.168.57.30"),
    "192.168.57.11": ("transcode", "192.168.57.31"),
}
CONNECTION = re.compile(r"^c=IN IP4 ([0-9.]+)$", re.MULTILINE)
AUDIO = re.compile(r"^m=audio ([1-9][0-9]{0,4}) RTP/AVP ", re.MULTILINE)


def fields(path, predicate, *names):
    cmd = ["tshark", "-n", "-r", str(path), "-Y", predicate, "-T", "fields", "-E", "occurrence=f"]
    cmd.extend(option for name in names for option in ("-e", name))
    return [row.split("\t") for row in subprocess.check_output(cmd, text=True, timeout=90).splitlines()]


def endpoint(sdp):
    sdp = sdp.replace("\r\n", "\n")
    addresses = set(CONNECTION.findall(sdp))
    ports = AUDIO.findall(sdp)
    if len(addresses) != 1 or len(ports) != 1 or int(ports[0]) >= 65536:
        raise ValueError("SDP does not identify one unambiguous IPv4 audio endpoint")
    return addresses.pop(), int(ports[0])


def nanoseconds(value):
    seconds, fraction = value.split(".")
    if len(fraction) > 9:
        raise ValueError("unexpected PCAP timestamp resolution")
    return int(seconds) * 10**9 + int(fraction.ljust(9, "0"))


def sip_invites(path):
    ingress = {}
    egress = defaultdict(list)
    rows = fields(path, 'sip.Method == "INVITE"', "frame.time_epoch", "ip.src", "ip.dst", "udp.payload")
    for at, source, target, payload in rows:
        if target == SBC and source in ROUTES:
            peer, advertised = source, source
        elif source == SBC and any(target == host for _, host in ROUTES.values()):
            peer, advertised = target, SBC
        else:
            raise ValueError("unexpected route in dedicated mixed workload")
        header, sep, sdp = bytes.fromhex(payload).partition(b"\r\n\r\n")
        if not sep or not header.startswith(b"INVITE "):
            raise ValueError("malformed INVITE evidence")
        key = endpoint(sdp.decode("ascii"))
        if key[0] != advertised:
            raise ValueError("INVITE audio endpoint inconsistent with the route")
        sample = peer, nanoseconds(at)
        if target == SBC:
            if key in ingress:
                raise ValueError("ingress audio endpoint reused within the workload")
            ingress[key] = sample
        else:
            egress[key].append(sample)
    return ingress, egress


def ng_offers(path):
    decode = runpy.run_path(str(LAB / "check-p7-media-call-correlation.py"))["decode"]
    requests = {}
    offers = {}
    rows = fields(path, "udp.port == 2223", "frame.time_epoch", "udp.srcport", "udp.dstport", "udp.payload")
    for at, source, target, payload in rows:
        cookie, sep, body = bytes.fromhex(payload).partition(b" ")
        if not cookie or not sep:
            raise ValueError("malformed NG message")
        if target == "2223":
            request = decode(body)
            if request.get("command") == "offer":
                key = source, cookie
                if key in requests:
                    raise ValueError("duplicate NG offer transaction")
                requests[key] = endpoint(request["sdp"]), nanoseconds(at)
        else:
            request = requests.pop((target, cookie), None)
            if request is None:
                continue
            reply = decode(body)
            source_media, sent = request
            if reply.get("result") != "ok" or source_media in offers:
                raise ValueError("failed NG offer or reused ingress audio endpoint")
            offers[source_media] = endpoint(reply["sdp"]), sent, nanoseconds(at)
    if requests:
        raise ValueError("NG offer reply missing")
    return offers


STAGES = ("ingress_to_offer", "offer_to_ng_response", "ng_response_to_egress")


def percentiles(samples):
    samples = sorted(samples)
    return {"samples": len(samples),
            **{f"p{p}_ms": round(samples[ceil(len(samples) * p / 100) - 1] / 10**6, 6)
               for p in (50, 95, 99)},
            "max_ms": samples[-1] / 10**6}


def correlate(ingress, egress, offers, expected):
    if ingress.keys() != offers.keys() or len(ingress) != sum(map(len, egress.values())):
        raise ValueError("SIP/NG coverage differs")
    by_media = defaultdict(list)
    for media_in, offer in offers.items():
        media_out, ng_start, ng_end = offer
        by_media[media_out].append((ng_start, ng_end, media_in))
    if by_media.keys() != egress.keys():
        raise ValueError("NG offers and egress SDP endpoints differ")
    results = {group: [] for group, _ in ROUTES.values()}
    for media_out, session_offers in by_media.items():
        ordered = sorted(session_offers)
        invites = sorted(egress[media_out], key=lambda sample: sample[1])
        if len(ordered) != len(invites):
            raise ValueError("NG offers do not uniquely identify the egress INVITEs")
        for index, (ng_start, ng_end, media_in) in enumerate(ordered):
            source, ingress_at = ingress[media_in]
            group, target = ROUTES[source]
            peer, egress_at = invites[index]
            if peer != target or not ingress_at <= ng_start <= ng_end <= egress_at:
                raise ValueError("SIP/NG chronology or egress route differs")
            if index + 1 < len(ordered) and egress_at >= ordered[index + 1][0]:
                raise ValueError("reused relay endpoint has overlapping candidate offers")
            results[group].append((ng_start - ingress_at, ng_end - ng_start, egress_at - ng_end))
    if {group: len(samples) for group, samples in results.items()} != expected or min(expected.values()) <= 0:
        raise ValueError("routing coverage does not match the workload")
    results["total"] = [row for group in results.values() for row in group]
    routes = {}
    stages = {}
    for group, samples in results.items():
        routes[group] = percentiles(map(sum, samples))
        tail = sorted(samples, key=sum)[-ceil(len(samples) / 100):]
        slowest = dict.fromkeys((*STAGES, "tie"), 0)
        for row in tail:
            largest = max(row)
            winner = STAGES[row.index(largest)] if row.count(largest) == 1 else "tie"
            slowest[winner] += 1
        stages[group] = {
            "percentiles": {stage: percentiles(values) for stage, values in zip(STAGES, zip(*samples), strict=True)},
            "tail_1pct": {"samples": len(tail), "largest_interval": slowest},
        }
    return routes, stages


def summarize(case):
    report = json.loads((case / "result.json").read_bytes())
    sip = case / "generator/mixed.pcap"
    ng = case / "state/ng.pcap"
    for path, digest in ((sip, report["generator"]["pcap_sha256"]), (ng, report["ng_pcap_sha256"])):
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("PCAP differs from the validated benchmark report")
    ingress, egress = sip_invites(sip)
    route, stages = correlate(ingress, egress, ng_offers(ng), report["calls_by_class"])
    return {"route": route, "stages": stages,
            "sip_pcap_sha256": report["generator"]["pcap_sha256"], "ng_pcap_sha256": report["ng_pcap_sha256"]}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("case", type=Path)
    args = cli.parse_args()
    print(json.dumps(summarize(args.case), indent=2))
