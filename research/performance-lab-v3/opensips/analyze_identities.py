"""Confere as origens SIP observadas e a distribuição das ofertas NG por bucket."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from sip_analysis import _headers, _ipv4_udp, _parse_pcap, _parse_sip

FROM_USER = re.compile(r"<sip:([0-9]+)@", re.I)
OFFER = re.compile(r"\[([0-9]+)\.([0-9]+)\]: \[control\] Received command 'offer'")
EDGE_METHODS = {"INVITE", "ACK", "BYE"}


def verify_files(directory, names):
    manifest = (directory / "manifest.sha256").read_text(encoding="utf-8").splitlines()
    for name in names:
        with (directory / name).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if f"{digest}  {name}" not in manifest:
            raise ValueError(f"evidência divergente do manifesto: {name}")


def read_calls(path, uac_ip, sbc_ip):
    users_by_method = defaultdict(lambda: defaultdict(set))
    for timestamp, raw, linktype in _parse_pcap(path):
        udp = _ipv4_udp(raw, linktype)
        if udp is None or udp[:2] != (uac_ip, sbc_ip):
            continue
        sip = _parse_sip(timestamp, *udp)
        if sip is None or sip.method not in EDGE_METHODS:
            continue
        headers = _headers(udp[-1].decode("utf-8", "replace"))
        user = FROM_USER.search(headers.get("from", ""))
        if user is None:
            raise ValueError("usuário From inválido no tráfego do gerador")
        users_by_method[sip.call_id][sip.method].add(int(user.group(1)))
    return users_by_method


def analyze(directory, sbc_ip):
    verify_files(directory, ("result.json", "capture.pcap", "rtpengine.log", "uac-callers.csv"))
    result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    params = result["parameters"]
    if len(params["shards"]) != 1:
        raise ValueError("a análise exige um shard explícito")
    plan = params["uac_identities"]
    expected = set(range(6000, 6000 + plan["count"]))
    callers = (directory / "uac-callers.csv").read_text(encoding="ascii").splitlines()
    if (callers[0] != "SEQUENTIAL" or len(callers) != len(expected) + 1
            or set(map(int, callers[1:])) != expected):
        raise ValueError("o CSV diverge do número de identidades planejado")
    calls = read_calls(directory / "capture.pcap", params["shards"][0]["uac_ip"], sbc_ip)
    invited = [by_method for by_method in calls.values() if by_method.get("INVITE")]
    observed = {user for by_method in invited for user in by_method["INVITE"]}
    inconsistent = sum(len(set.union(*by_method.values())) != 1 for by_method in calls.values())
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
        "planned_identities": len(expected),
        "invite_call_ids": len(invited),
        "observed_identities": len(observed),
        "unexpected_identities": sorted(observed - expected),
        "inconsistent_from_across_methods": inconsistent,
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
        print(json.dumps(analyze(args.directory, str(args.sbc_ip)), indent=2))
    except (ValueError, KeyError, OSError) as exc:
        cli.exit(2, f"Evidência indisponível: {exc}\n")
