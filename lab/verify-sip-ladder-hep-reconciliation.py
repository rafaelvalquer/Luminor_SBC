"""Compare SIP HEP wire metadata with SQL rows without emitting SIP payloads."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import json
import re
import struct
import subprocess


TRACKED = {"INVITE", "ACK", "BYE", "CANCEL", "OPTIONS", "REGISTER", "PRACK", "SUBSCRIBE",
           "NOTIFY", "PUBLISH", "INFO", "REFER", "MESSAGE", "UPDATE"}
IDENTITY = re.compile(rb"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}:[a-f0-9]{32}:[a-f0-9]{64}$")
CSEQ = re.compile(rb"(?im)^CSeq:[ \t]*(\d+)[ \t]+([A-Z]+)[ \t]*\r?$")


def hep_event(payload):
    assert 6 <= len(payload) <= 32768
    assert payload[:4] == b"HEP3" and int.from_bytes(payload[4:6], "big") == len(payload)
    chunks = {}
    offset = 6
    while offset < len(payload):
        vendor, kind, size = struct.unpack_from("!HHH", payload, offset)
        assert size >= 6 and offset + size <= len(payload)
        if vendor == 0 and 0 < kind < 18:
            assert kind not in chunks and kind != 16
            chunks[kind] = payload[offset + 6:offset + size]
        offset += size
    assert chunks[11] == b"\x01" and IDENTITY.fullmatch(chunks[17])
    assert len(chunks[9]) == len(chunks[10]) == 4
    seconds, micros = int.from_bytes(chunks[9], "big"), int.from_bytes(chunks[10], "big")
    assert seconds > 0 and micros < 1_000_000
    stamp = seconds * 1_000_000 + micros
    headers = chunks[15].split(b"\r\n\r\n", 1)[0]
    match = CSEQ.search(headers)
    assert match, "missing SIP CSeq in HEP"
    numeric, method = match.groups()
    method = method.decode("ascii")
    method = method if method in TRACKED else "OTHER"
    first = headers.split(b"\r\n", 1)[0]
    code = int(first.split(b" ", 2)[1]) if first.startswith(b"SIP/2.0 ") else 0
    return chunks[17].decode("ascii"), stamp, method, int(numeric), code


def read_capture(path):
    cmd = ["tshark", "-n", "-r", str(path), "-Y", "udp.dstport == 9060",
           "-T", "fields", "-e", "udp.payload", "-E", "occurrence=f"]
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return Counter(hep_event(bytes.fromhex(line.replace(":", ""))) for line in result.stdout.splitlines() if line)


def compact(counts):
    methods = Counter()
    for (_, _, method, _, code), count in counts.items():
        methods[(method, code)] += count
    return [{"method": method, "status": code, "count": count}
            for (method, code), count in sorted(methods.items())]


def reconcile(evidence):
    rows = defaultdict(Counter)
    partial = defaultdict(set)
    for line in (evidence / "ladder.tsv").read_text().splitlines():
        node, boot, logical, stamp, method, cseq, code, flag = line.split("|")
        identity = ":".join((node, boot, logical))
        assert flag in {"t", "f"}
        partial[identity].add(flag == "t")
        rows[identity][(identity, int(stamp), method, int(cseq), int(code))] += 1

    output = {}
    seen = set()
    for mode in ("control", "postgres-offline"):
        window = json.loads((evidence / f"{mode}.json").read_text())
        wire = read_capture(evidence / f"{mode}.pcap")
        identities = {key[0] for key in wire}
        assert len(identities) == 1 and not identities & seen, "unmatched or shared HEP trace identity"
        seen.update(identities)
        identity = next(iter(identities))
        assert len(partial[identity]) == 1
        persisted = rows[identity]
        assert not persisted - wire, "SQL has unmatched metadata keys"
        missing = wire - persisted
        start, end = window["window_start_ns"] // 1_000, window["window_end_ns"] // 1_000
        inside = sum(count for key, count in missing.items() if start <= key[1] <= end)
        before = sum(count for key, count in missing.items() if key[1] < start)
        after = sum(count for key, count in missing.items() if key[1] > end)
        after_window_us = max((key[1] - end for key in missing if key[1] > end), default=0)
        assert any(method == "BYE" and code == 200 for _, _, method, _, code in wire)
        output[mode] = {"hep": wire.total(), "sql": persisted.total(), "missing": missing.total(),
                        "missing_in_window": inside, "missing_before_window": before,
                        "missing_after_window": after, "last_missing_after_window_us": after_window_us,
                        "partial_reported": next(iter(partial[identity])),
                        "missing_by_method_status": compact(missing)}
        if mode == "control":
            assert not missing, "the online call must reconcile exactly before interpreting outage losses"
    assert set(rows) == seen
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--expect-outage", choices=("report", "unmarked", "marked", "complete"),
                        default="report", help="require the chosen outage outcome")
    args = parser.parse_args()
    result = reconcile(args.evidence)
    print(json.dumps(result, indent=2, sort_keys=True))
    if args.expect_outage == "report":
        return
    outage = result["postgres-offline"]
    if args.expect_outage == "complete":
        if outage["missing"]:
            parser.exit(1, "the outage left SIP messages missing\n")
        return
    if not outage["missing_in_window"]:
        parser.exit(1, "expected missing messages during the PostgreSQL outage window\n")
    if outage["partial_reported"] != (args.expect_outage == "marked"):
        parser.exit(1, "the partial flag differed from the expected outage outcome\n")


if __name__ == "__main__":
    main()
