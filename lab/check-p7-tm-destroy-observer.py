"""Verify timer-driven destruction of the SIP re-INVITE transactions in the lab capture."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from runpy import run_path


RECORD = re.compile(
    r"luminor lab tm destroyed role=(uas|uac) callid=(\S+) cseq=(\d+) "
    r"refs=(\d+) hash=(\d+) label=(\d+)$",
)


def require(condition, error):
    if not condition:
        raise ValueError(error)


def reinvites(pcap):
    wire = run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))
    fields = wire["fields"]
    sbc, caller, callee = "192.168.56.20", "192.168.56.10", "192.168.56.30"
    legs = defaultdict(set)
    for src, dst, call_id, cseq in fields(
        pcap, 'sip.Method == "INVITE" && sip.to.tag',
        "ip.src", "ip.dst", "sip.Call-ID", "sip.CSeq.seq",
    ):
        require((src == sbc and dst in (caller, callee)) or
                (dst == sbc and src in (caller, callee)), "unexpected SIP leg")
        require(call_id and cseq.isdecimal(), "re-INVITE lacks its transaction identity")
        side, role = (src, "uas") if dst == sbc else (dst, "uac")
        legs[(role, side)].add((call_id, int(cseq)))
    require(set(legs) == {(role, side) for role in ("uas", "uac") for side in (caller, callee)}
            and all(len(txs) == 1 for txs in legs.values()),
            "expected exactly one distinct re-INVITE per role and side")
    expected = {(role, call_id, cseq) for (role, _), txs in legs.items() for call_id, cseq in txs}
    require(len(expected) == 4 and len({call_id for _, call_id, _ in expected}) == 4,
            "transaction identities are ambiguous across SIP legs")
    return expected


def verify(pcap, log):
    expected = reinvites(pcap)
    destroyed = defaultdict(list)
    for line in log.read_text(encoding="ascii", errors="replace").splitlines():
        match = RECORD.search(line)
        if match:
            role, call_id, cseq, refs, bucket, label = match.groups()
            destroyed[(role, call_id, int(cseq))].append((int(refs), int(bucket), int(label)))
    identities = set()
    for transaction in sorted(expected):
        matches = destroyed[transaction]
        require(len(matches) == 1, f"expected one runtime destruction for {transaction}")
        refs, bucket, label = matches[0]
        require(refs == 0, f"nonzero TM references for {transaction}")
        identities.add((bucket, label))
    require(len(identities) == len(expected), "the observer reused TM cells")
    return {"uas_destroyed": 2, "uac_destroyed": 2, "references_remaining": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.pcap, args.log)))
    except (AssertionError, OSError, ValueError) as error:
        parser.exit(1, f"TM transaction lifecycle: {error}\n")
