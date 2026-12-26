#!/usr/bin/env python3
"""Verify the two dialog legs of the isolated setup-confirmation race fixture."""

import argparse
import csv
import json
import subprocess


FIELDS = {
    "frame": "frame.number",
    "src": "ip.src",
    "dst": "ip.dst",
    "method": "sip.Method",
    "status": "sip.Status-Code",
    "cseq_method": "sip.CSeq.method",
    "cseq": "sip.CSeq.seq",
    "call": "sip.Call-ID",
    "from": "sip.from.tag",
    "to": "sip.to.tag",
}


def load_capture(path):
    command = ["tshark", "-n", "-r", path, "-Y", "sip", "-T", "fields", "-E", "occurrence=f"]
    for field in FIELDS.values():
        command.extend(("-e", field))
    decoded = subprocess.run(command, capture_output=True, text=True, check=True)
    return [
        dict(zip(FIELDS, row, strict=True))
        for row in csv.reader(decoded.stdout.splitlines(), delimiter="\t")
    ]


def check_capture(packets, expect):
    report = {}
    errors = []
    call_ids = set()
    for name, origin, peer in (
        ("ingress", "192.168.56.10", "192.168.56.20"),
        ("alternate", "192.168.56.20", "192.168.56.31"),
    ):
        requests = [p for p in packets if (p["src"], p["dst"]) == (origin, peer)]
        responses = [p for p in packets if (p["src"], p["dst"]) == (peer, origin)]
        invites = [p for p in requests if p["method"] == "INVITE" and not p["to"]]
        if len({(p["call"], p["from"], p["cseq"]) for p in invites}) != 1:
            errors.append(f"{name}: expected exactly one initial INVITE identity")
            continue
        invite = invites[0]
        call_ids.add(invite["call"])
        finals = [
            p for p in responses
            if p["call"] == invite["call"] and p["from"] == invite["from"]
            and p["cseq"] == invite["cseq"] and p["cseq_method"] == "INVITE"
            and p["status"].isdigit() and int(p["status"]) >= 200
        ]
        expected_status = "408" if name == "ingress" and expect == "expired" else "200"
        if {p["status"] for p in finals} != {expected_status}:
            errors.append(f"{name}: expected final {expected_status}")
            continue
        final = finals[0]
        dialog = tuple(final[key] for key in ("call", "from", "to"))
        if not all(dialog) or any(tuple(p[key] for key in ("call", "from", "to")) != dialog for p in finals):
            errors.append(f"{name}: expected one final dialog with both tags")
        acks = [
            p for p in requests if p["method"] == p["cseq_method"] == "ACK"
            and tuple(p[key] for key in ("call", "from", "to")) == dialog
            and p["cseq"] == final["cseq"] and int(p["frame"]) > int(final["frame"])
        ]
        report[name] = {"final": [int(p["frame"]) for p in finals], "ack": [int(p["frame"]) for p in acks]}
        if not acks:
            errors.append(f"{name}: missing ACK")
        if expect == "expired":
            continue
        byes = [
            p for p in requests if p["method"] == p["cseq_method"] == "BYE"
            and tuple(p[key] for key in ("call", "from", "to")) == dialog
            and int(p["cseq"]) > int(final["cseq"])
            and any(int(a["frame"]) < int(p["frame"]) for a in acks)
        ]
        bye_replies = [
            p for p in responses if p["status"] == "200" and p["cseq_method"] == "BYE"
            and tuple(p[key] for key in ("call", "from", "to")) == dialog
            and any(b["cseq"] == p["cseq"] and int(b["frame"]) < int(p["frame"]) for b in byes)
        ]
        report[name]["bye"] = [int(p["frame"]) for p in byes]
        report[name]["bye_200"] = [int(p["frame"]) for p in bye_replies]
        if len({p["cseq"] for p in byes}) != 1 or not bye_replies:
            errors.append(f"{name}: missing dialog BYE or its 200")
    if len(call_ids) != 2 or "" in call_ids:
        errors.append("expected independent Call-IDs on the two dialog legs")
    return {"passed": not errors, "errors": errors, "frames": report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    parser.add_argument("--expect", choices=("expired", "preserved"), required=True)
    args = parser.parse_args()
    result = check_capture(load_capture(args.capture), args.expect)
    print(json.dumps(result, indent=2))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
