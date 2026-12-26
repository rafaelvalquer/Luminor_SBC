"""Compare the installed fixed-codec W2 transactions, wire and journals."""

import argparse
from collections import Counter
import json
from pathlib import Path
from runpy import run_path

LAB = Path(__file__).resolve().parent


def verify(directory):
    wire = run_path(str(LAB / "check-p7-media-call-correlation.py"))
    w2 = run_path(str(LAB / "check-p7-w2-deferred-sip-journal.py"))
    pcap = directory / "wire.pcap"
    assert "0 packets dropped by kernel" in (directory / "tcpdump.log").read_text().splitlines()
    calls = w2["group_ng_calls"](wire["ng_exchanges"](pcap))
    assert len(calls) == 2, len(calls)
    sip = wire["fields"](pcap, 'sip.CSeq.method == "INVITE"', "frame.number",
                         "ip.src", "ip.dst", "sip.Method", "sip.Status-Code",
                         "sip.Call-ID", "sip.CSeq.seq")
    commercial = w2["cdr_identities"](directory / "cdr.journal")
    actual = (directory / "windows.w2").read_text().splitlines()
    expected = []
    lower = 0
    totals = Counter()
    for (digest, exchanges), peer in zip(calls, ("192.168.56.30", "192.168.56.31"), strict=True):
        request = exchanges[0][1]
        branch = request.get("via-branch")
        phases = ("aborted", "committed", "committed")
        for tx in exchanges[2:-1:2]:
            assert tx[1].get("codec-project-negotiated") == 1, tx[1].get("codec-project-negotiated")
        for tx in exchanges[3:-1:2]:
            assert "codec-project-negotiated" not in tx[1], tx[1].get("command")
        records = w2["records_for_phases"](exchanges, phases, branch=branch)
        caller = w2["sip_call_digest"](sip, lower, exchanges, peer=peer)
        identity = commercial.pop(caller)
        assert identity[0] == "fixture-node"
        prefix = ("w2", *identity, "1", digest, branch or "-")
        expected.extend("|".join((*prefix, *record)) for record in records)
        totals.update(record[0] for record in records)
        lower = exchanges[-1][2]
    assert not commercial, commercial.keys()
    assert actual == expected, {"journal_count": len(actual), "expected_count": len(expected),
                                "first_difference": next((i for i, pair in enumerate(zip(actual, expected))
                                                          if pair[0] != pair[1]), None)}
    endpoints = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    windows = [row for row in endpoints if "phase" in row]
    phases = ["before", "pending", "after-abort", "pending", "after-commit", "pending", "after-commit"]
    for law in (8, 0):
        assert [row["phase"] for row in windows if row["law"] == law] == phases
        final, = [row for row in endpoints if row["law"] == law and "sessions_remaining" in row]
        assert final["sessions_remaining"] == 0 and final["windows"] == len(phases)
    assert len(windows) == 14 and all(len(row["rtcp"]) == len(row["rtp"]) == 2 for row in windows)
    assert all(result["packets"] >= 38 and not result["unexpected"] and not result["discontinuities"]
               for row in windows for result in row["rtp"])
    print(json.dumps({"calls": len(calls), "ng_projection_prepares": 6, "matched_w2_receipts": len(actual),
                      "cut": totals["cut"], "open": totals["open"], "close": totals["close"],
                      "media_windows": len(windows), "rtcp_packets": 2 * len(windows)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    verify(parser.parse_args().evidence)
