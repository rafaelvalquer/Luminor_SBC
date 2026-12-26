"""Confere as origens SIP observadas e a distribuição das ofertas NG por bucket."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import ipaddress
import json
from pathlib import Path
from random import Random
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from sip_analysis import _headers, _ipv4_udp, _parse_pcap, _parse_sip

FROM_USER = re.compile(r"<sip:([0-9]+)@", re.I)
OFFER = re.compile(r"\[([0-9]+)\.([0-9]+)\]: \[control\] Received command 'offer'")
EDGE_METHODS = {"INVITE", "ACK", "BYE"}
CALL_NUMBER = re.compile(r"uac-([1-9][0-9]*)")


def verify_files(directory, names):
    manifest = (directory / "manifest.sha256").read_text(encoding="utf-8").splitlines()
    for name in names:
        with (directory / name).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if f"{digest}  {name}" not in manifest:
            raise ValueError(f"evidência divergente do manifesto: {name}")


def read_calls(path, uac_ip, sbc_ip):
    users_by_method = defaultdict(lambda: defaultdict(set))
    call_numbers = {}
    for timestamp, raw, linktype in _parse_pcap(path):
        udp = _ipv4_udp(raw, linktype)
        if udp is None or udp[:2] != (uac_ip, sbc_ip):
            continue
        sip = _parse_sip(timestamp, *udp)
        if sip is None or sip.method not in EDGE_METHODS:
            continue
        headers = _headers(udp[-1].decode("utf-8", "replace"))
        user = FROM_USER.search(headers.get("from", ""))
        ordinal = CALL_NUMBER.fullmatch(sip.from_tag or "")
        if user is None or ordinal is None:
            raise ValueError("identidade From ou tag inválida no tráfego do gerador")
        number = int(ordinal.group(1))
        if call_numbers.setdefault(sip.call_id, number) != number:
            raise ValueError("tag do gerador mudou no mesmo diálogo")
        users_by_method[sip.call_id][sip.method].add(int(user.group(1)))
    return users_by_method, call_numbers


def analyze(directory, sbc_ip):
    names = ["result.json", "capture.pcap", "rtpengine.log", "uac-callers.csv"]
    capture_log = directory / "capture.log"
    if capture_log.is_file():
        names.append("capture.log")
    verify_files(directory, names)
    result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    params = result["parameters"]
    if len(params["shards"]) != 1:
        raise ValueError("a análise exige um shard explícito")
    plan = params["uac_identities"]
    order = list(range(6000, 6000 + plan["count"]))
    if plan["seed"] is not None:
        Random(plan["seed"]).shuffle(order)
    expected = set(order)
    callers = (directory / "uac-callers.csv").read_bytes()
    if (plan["sha256"] != hashlib.sha256(callers).hexdigest()
            or callers.decode("ascii").splitlines() != ["SEQUENTIAL", *map(str, order)]):
        raise ValueError("o CSV diverge da lista ou da ordem planejada")
    calls, numbers = read_calls(directory / "capture.pcap", params["shards"][0]["uac_ip"], sbc_ip)
    invited = {call_id: by_method for call_id, by_method in calls.items() if by_method.get("INVITE")}
    observed = {user for by_method in invited.values() for user in by_method["INVITE"]}
    inconsistent = sum(len(set.union(*by_method.values())) != 1 for by_method in calls.values())
    unexpected_order = sum(
        by_method["INVITE"] != {order[(numbers[call_id] - 1) % len(order)]}
        for call_id, by_method in invited.items()
    )
    capture_drop_count = None
    if capture_log.is_file():
        match = re.search(r"^([0-9]+) packets dropped by kernel$", capture_log.read_text(), re.M)
        if match:
            capture_drop_count = int(match[1])
    attempts = result["metrics_row"]["total_calls_created"]
    complete = (len(invited) == attempts == len({numbers[call_id] for call_id in invited})
                and observed == expected and inconsistent == 0 and unexpected_order == 0
                and capture_drop_count == 0)
    buckets = Counter()
    sessions = set()
    with (directory / "rtpengine.log").open(encoding="utf-8") as stream:
        for line in stream:
            match = OFFER.search(line)
            if match:
                buckets[int(match[1])] += 1
                sessions.add(match.groups())
    if not invited or not buckets:
        raise ValueError("captura INVITE ou ofertas NG ausentes")
    return {
        "run_id": result["run_id"],
        "status": "VERIFIED" if complete else "PARTIAL_OR_INCONSISTENT",
        "planned_identities": len(expected),
        "attempts_from_sipp": attempts,
        "invite_call_ids": len(invited),
        "observed_identities": len(observed),
        "unexpected_identities": sorted(observed - expected),
        "inconsistent_from_across_methods": inconsistent,
        "unexpected_invite_order": unexpected_order,
        "sip_capture_kernel_drops": capture_drop_count,
        "number_of_buckets_in_offer_log": len(buckets),
        "offers": buckets.total(),
        "distinct_b2b_keys_in_offers": len(sessions),
        "offers_by_bucket": dict(sorted(buckets.items())),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--sbc-ip", type=ipaddress.IPv4Address, required=True)
    args = cli.parse_args()
    try:
        report = analyze(args.directory, str(args.sbc_ip))
        print(json.dumps(report, indent=2))
    except (ValueError, KeyError, OSError, IndexError) as exc:
        cli.exit(2, f"Evidência indisponível: {exc}\n")
    raise SystemExit(int(report["status"] != "VERIFIED"))
