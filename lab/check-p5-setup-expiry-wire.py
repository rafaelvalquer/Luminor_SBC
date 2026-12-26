#!/usr/bin/env python3
"""Verify SIP teardown in a capture of the isolated setup-deadline fixture."""

import argparse
import json
import subprocess


FIELDS = {
    "frame": "frame.number", "source": "ip.src", "destination": "ip.dst",
    "method": "sip.Method", "status": "sip.Status-Code", "cseq_method": "sip.CSeq.method",
    "cseq": "sip.CSeq.seq", "call_id": "sip.Call-ID", "from_tag": "sip.from.tag",
    "to_tag": "sip.to.tag", "branch": "sip.Via.branch",
}
CALLER, SBC, PRIMARY, ALTERNATE = ("192.168.56." + str(n) for n in (10, 20, 30, 31))


def read_capture(path):
    command = ["tshark", "-n", "-r", path, "-Y", "sip", "-T", "fields", "-E", "occurrence=f"]
    for field in FIELDS.values():
        command.extend(("-e", field))
    output = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    for line in output.splitlines():
        packet = dict(zip(FIELDS, line.split(chr(9)), strict=True))
        packet["frame"] = int(packet["frame"])
        packet["status"] = int(packet["status"] or 0)
        yield packet


def transaction(packet):
    return tuple(packet[key] for key in ("call_id", "from_tag", "cseq", "branch"))


def dialog(packet):
    return tuple(packet[key] for key in ("call_id", "from_tag", "to_tag"))


def check(packets, mode):
    errors = []
    frames = {}

    def requests(source, destination, method):
        return [p for p in packets if (p["source"], p["destination"]) == (source, destination)
                and p["method"] == p["cseq_method"] == method]

    def finals(invite, method):
        return [p for p in packets
                if (p["source"], p["destination"]) == (invite["destination"], invite["source"])
                and p["status"] >= 200 and p["cseq_method"] == method
                and transaction(p) == transaction(invite)]

    def acknowledgments(invite, final):
        return [p for p in requests(invite["source"], invite["destination"], "ACK")
                if p["frame"] > final["frame"] and dialog(p) == dialog(final) and p["cseq"] == final["cseq"]]

    legs = []
    for source, destination in ((CALLER, SBC), (SBC, PRIMARY), (SBC, ALTERNATE)):
        invites = [p for p in requests(source, destination, "INVITE") if not p["to_tag"]]
        keys = {transaction(p) for p in invites}
        if len(keys) != 1 or not all(next(iter(keys))):
            return frames, [f"expected one initial INVITE transaction from {source} to {destination}"]
        legs.append(invites[0])
    ingress, primary, alternate = legs
    if len({p["call_id"] for p in legs}) != 3:
        errors.append("expected different Call-IDs on the three legs")

    for invite, code in ((ingress, 408), (primary, 503)):
        replies = finals(invite, "INVITE")
        frames[str(code)] = [p["frame"] for p in replies]
        if {p["status"] for p in replies} != {code}:
            errors.append(f"expected SIP {code}")
        if any(not p["to_tag"] or not acknowledgments(invite, p) for p in replies):
            errors.append(f"missing matching ACK for SIP {code}")
    if frames["503"] and frames["503"][0] >= alternate["frame"]:
        errors.append("alternate INVITE preceded primary final")

    cancels = [p for p in requests(SBC, ALTERNATE, "CANCEL") if transaction(p) == transaction(alternate)]
    cancel_ok = [p for p in finals(alternate, "CANCEL") if p["status"] == 200]
    frames["alternate_cancel"] = [p["frame"] for p in cancels]
    if not cancels or not any(p["frame"] > cancels[0]["frame"] for p in cancel_ok):
        errors.append("missing matching alternate CANCEL or its 200 response")

    replies = finals(alternate, "INVITE")
    codes = {p["status"] for p in replies}
    if not codes or (codes != {487} if mode == "487" else any(code >= 300 for code in codes)):
        errors.append(f"missing or unexpected alternate INVITE final in {mode} case")
    if cancels and any(p["frame"] <= cancels[0]["frame"] for p in replies):
        errors.append("alternate final preceded CANCEL")
    frames["alternate_final"] = [p["frame"] for p in replies]
    frames["alternate_ack"] = sorted({a["frame"] for p in replies for a in acknowledgments(alternate, p)})
    frames["alternate_bye"] = []

    for identity in sorted({dialog(p) for p in replies}):
        if not identity[-1]:
            errors.append("missing alternate To-tag")
            continue
        tagged = [p for p in replies if dialog(p) == identity]
        first = tagged[0]["frame"]
        for position, final in enumerate(tagged):
            following = tagged[position + 1:position + 2]
            if not any(not following or ack["frame"] < following[0]["frame"]
                       for ack in acknowledgments(alternate, final)):
                errors.append(f"missing alternate ACK for final at frame {final['frame']}")
        byes = [p for p in requests(SBC, ALTERNATE, "BYE") if p["frame"] > first and dialog(p) == identity]
        frames["alternate_bye"].extend(p["frame"] for p in byes)
        if mode == "487":
            if byes:
                errors.append(f"unexpected BYE for rejected final at frame {first}")
        else:
            if len({(p["cseq"], p["branch"]) for p in byes}) != 1:
                errors.append(f"expected one BYE transaction for final at frame {first}")
            if not any(p["status"] == 200 and dialog(p) == identity and p["frame"] > b["frame"]
                       for b in byes for p in finals(b, "BYE")):
                errors.append(f"missing BYE 200 for final at frame {first}")
    return frames, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    parser.add_argument("--alternate-final", choices=("487", "late-2xx"), required=True)
    args = parser.parse_args()
    frames, errors = check(list(read_capture(args.capture)), args.alternate_final)
    print(json.dumps({"passed": not errors, "frames": frames, "errors": errors}, indent=2, sort_keys=True))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
