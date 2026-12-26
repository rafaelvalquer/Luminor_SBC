"""Verify W2 records and SIP/CDR identity for crossed reliable bodyless finals."""

import argparse
import json
from pathlib import Path
from runpy import run_path


LAB = Path(__file__).resolve().parent


def verify(directory):
    wire = run_path(str(LAB / "check-p7-media-call-correlation.py"))
    w2 = run_path(str(LAB / "check-p7-w2-deferred-sip-journal.py"))
    pcap = directory / "wire.pcap"
    assert "0 packets dropped by kernel" in (directory / "tcpdump.log").read_text().splitlines()
    sip = wire["fields"](pcap, 'sip.CSeq.method == "INVITE"', "frame.number",
                         "ip.src", "ip.dst", "sip.Method", "sip.Status-Code",
                         "sip.Call-ID", "sip.CSeq.seq")
    calls = w2["group_ng_calls"](wire["ng_exchanges"](pcap))
    assert len(calls) == 4, len(calls)
    commercial = w2["cdr_identities"](directory / "cdr.journal")
    expected = []
    lower = 0
    for (digest, exchanges), peer in zip(calls, ("192.168.56.30", "192.168.56.30",
                                                "192.168.56.31", "192.168.56.31"), strict=True):
        branch = exchanges[0][1].get("via-branch")
        assert exchanges[2][1].get("codec-project-negotiated") == 1
        records = w2["records_for_phases"](exchanges, ("committed",), branch=branch)
        caller = w2["sip_call_digest"](sip, lower, exchanges, True, peer=peer)
        identity = commercial.pop(caller)
        prefix = ("w2", *identity, "1", digest, branch or "-")
        expected.extend("|".join((*prefix, *record)) for record in records)
        lower = exchanges[-1][2]
    assert not commercial
    actual = (directory / "windows.w2").read_text().splitlines()
    assert actual == expected, {"journal": len(actual), "expected": len(expected),
                                "first_difference": next((index for index, pair in enumerate(zip(actual, expected))
                                                          if pair[0] != pair[1]), None)}
    endpoints = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert {(row["law"], row["offerer"]) for row in endpoints} == {(8, 0), (8, 1), (0, 0), (0, 1)}
    assert len(endpoints) == 4
    for row in endpoints:
        assert row["invite_status"] == 200 and row["final_before_prack"] and row["rtcp_bidirectional"]
        assert row["sessions_remaining"] == 0
        assert list(row["windows"]) == ["before", "pending", "settled"]
        assert all(len(pair) == 2 and min(pair) >= 11 for pair in row["windows"].values())
    print(json.dumps({"calls": len(calls), "w2_receipts": len(actual), "rtp_rtcp_windows": 12,
                      "sessions_remaining": 0}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    verify(parser.parse_args().evidence)
