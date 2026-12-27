#!/usr/bin/env python3
"""Check the isolated UDP late-final fixture using a decoded SIP capture."""

import argparse
import csv
import json
import subprocess


SBC = "192.168.56.20"
PEER = "192.168.56.31"
PEER_PORT = "5060"
TARGET_URI = f"sip:lab@{PEER}:{PEER_PORT}"
LOOSE_ROUTE = f"<sip:{PEER}:{PEER_PORT};lr>"
REJECTED_TAGS = ("wrong-from", "wrong-contact", "wrong-route", "multi-contact")
FIELDS = (
    "frame.number", "ip.src", "udp.srcport", "ip.dst", "udp.dstport",
    "sip.Method", "sip.Status-Code", "sip.CSeq.method", "sip.Call-ID",
    "sip.CSeq.seq", "sip.from.tag", "sip.to.tag", "sip.Via.branch", "sip.r-uri",
    "sip.Route",
)


def read_capture(path):
    command = ["tshark", "-n", "-r", path, "-Y", "sip", "-T", "fields",
               "-E", "header=y", "-E", "occurrence=a"]
    for field in FIELDS:
        command.extend(("-e", field))
    output = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    return list(csv.DictReader(output.splitlines(), delimiter="\t"))


def frame(packet):
    return int(packet["frame.number"])


def dialog(packet):
    return tuple(packet[key] for key in ("sip.Call-ID", "sip.from.tag", "sip.to.tag"))


def transaction(packet):
    return tuple(packet[key] for key in (
        "sip.Call-ID", "sip.from.tag", "sip.CSeq.seq", "sip.Via.branch"
    ))


def endpoints(packet):
    return tuple(packet[key] for key in ("ip.src", "udp.srcport", "ip.dst", "udp.dstport"))


def is_request(packet, method):
    return (packet["sip.Method"], packet["sip.Status-Code"], packet["sip.CSeq.method"]) == (
        method, "", method
    )


def is_ok(packet, method):
    return (packet["sip.Method"], packet["sip.Status-Code"], packet["sip.CSeq.method"]) == (
        "", "200", method
    )


def check_closed_dialog(tag, rows, invite, expected_finals, errors):
    finals = [row for row in rows if is_ok(row, "INVITE")]
    acks = [row for row in rows if is_request(row, "ACK")]
    byes = [row for row in rows if is_request(row, "BYE")]
    closed = [row for row in rows if is_ok(row, "BYE")]
    sent = sorted(acks + byes, key=frame)
    if len(finals) != expected_finals or len(acks) != expected_finals or not byes:
        errors.append(f"{tag}: expected {expected_finals} final(s) and ACK(s), and a BYE")
    if len(rows) != sum(map(len, (finals, acks, byes, closed))):
        errors.append(f"{tag}: unexpected packet for the tagged dialog")
    if not finals:
        return finals, sent

    initial_sequence = invite["sip.CSeq.seq"]
    expected_dialog = dialog(finals[0])
    expected_route = LOOSE_ROUTE if tag == "after-wait" else ""
    for request in sent:
        if endpoints(request) != endpoints(invite) or request["sip.r-uri"] != TARGET_URI:
            errors.append(f"{tag}: unexpected ACK/BYE endpoint or Request-URI at {frame(request)}")
        if request["sip.Route"].strip() != expected_route:
            errors.append(f"{tag}: unexpected ACK/BYE Route at {frame(request)}")
        if dialog(request) != expected_dialog or not request["sip.Via.branch"]:
            errors.append(f"{tag}: ACK/BYE dialog identity differs at {frame(request)}")

    # Match each ACK to its own earlier final, allowing several finals to queue.
    unacknowledged = 0
    for row in rows:
        if is_ok(row, "INVITE"):
            unacknowledged += 1
        elif is_request(row, "ACK"):
            if not unacknowledged or row["sip.CSeq.seq"] != initial_sequence:
                errors.append(f"{tag}: ACK at {frame(row)} has no matching earlier 2xx")
            else:
                unacknowledged -= 1
    if unacknowledged:
        errors.append(f"{tag}: {unacknowledged} final(s) without matching ACK")

    bye_transactions = {transaction(row) for row in byes}
    next_sequence = str(int(initial_sequence) + 1)
    if len(bye_transactions) != 1 or any(row["sip.CSeq.seq"] != next_sequence for row in byes):
        errors.append(f"{tag}: expected one BYE transaction with the next CSeq")
    for bye in byes:
        if not any(frame(finals[0]) < frame(ack) < frame(bye) for ack in acks):
            errors.append(f"{tag}: BYE at {frame(bye)} did not follow an ACK")

    def matches_bye(response, bye):
        source, source_port, destination, destination_port = endpoints(bye)
        return (frame(response) > frame(bye)
                and endpoints(response) == (destination, destination_port, source, source_port)
                and transaction(response) == transaction(bye)
                and dialog(response) == expected_dialog)

    if not closed or any(not any(matches_bye(response, bye) for bye in byes) for response in closed):
        errors.append(f"{tag}: missing or uncorrelated 200 BYE")
    return finals, sent


def check_capture(packets):
    errors = []
    rejected = {}
    emitted = {}
    result = {"passed": False, "errors": errors, "rejected": rejected, "emitted": emitted}
    packets = sorted(packets, key=frame)
    tag_rows = {}
    for packet in packets:
        tag_rows.setdefault(packet["sip.to.tag"], []).append(packet)

    # Anchor the checks to the actual egress INVITE, allowing its retransmissions.
    first_finals = [row for row in tag_rows.get("within-wait", []) if is_ok(row, "INVITE")]
    if not first_finals:
        errors.append("missing within-wait 200 INVITE")
        return result
    first_final = first_finals[0]
    source, source_port, destination, destination_port = endpoints(first_final)
    reverse_leg = (destination, destination_port, source, source_port)
    invites = [
        row for row in tag_rows.get("", [])
        if is_request(row, "INVITE") and endpoints(row) == reverse_leg
        and transaction(row) == transaction(first_final) and frame(row) < frame(first_final)
    ]
    if ((destination, source, source_port) != (SBC, PEER, PEER_PORT)
            or not destination_port or not all(transaction(first_final))
            or not first_final["sip.CSeq.seq"].isascii()
            or not first_final["sip.CSeq.seq"].isdecimal() or not invites):
        errors.append("late finals do not identify an earlier authorized egress INVITE")
        return result
    invite = invites[0]
    invite_identity = transaction(invite)

    def matching_final(row, expected_identity):
        return (is_ok(row, "INVITE") and endpoints(row) == endpoints(first_final)
                and transaction(row) == expected_identity and frame(row) > frame(invite))

    for tag in REJECTED_TAGS:
        rows = tag_rows.get(tag, [])
        if len(rows) == 1:
            row = rows[0]
            identity = invite_identity
            if tag == "wrong-from":
                from_tag = row["sip.from.tag"]
                if from_tag and from_tag != identity[1]:
                    identity = (identity[0], from_tag, *identity[2:])
                else:
                    errors.append(f"{tag}: the fixture must differ only in the From-tag")
            if matching_final(row, identity) and frame(row) < frame(first_final):
                rejected[tag] = frame(row)
                continue
        errors.append(f"{tag}: expected only its 200 INVITE control before the first accepted final")

    preceding_frame = frame(first_final)
    for tag, expected_finals in (("within-wait", 2), ("after-wait", 1)):
        rows = tag_rows.get(tag, [])
        finals, sent = check_closed_dialog(tag, rows, invite, expected_finals, errors)
        if any(not matching_final(row, invite_identity) or frame(row) < preceding_frame for row in finals):
            errors.append(f"{tag}: final does not match the original INVITE or arrived out of order")
        if rows:
            preceding_frame = frame(rows[-1])
        emitted[tag] = [frame(row) for row in sent]

    out_of_window = tag_rows.get("after-retention", [])
    if (len(out_of_window) != 1 or not matching_final(out_of_window[0], invite_identity)
            or frame(out_of_window[0]) <= preceding_frame):
        errors.append("after-retention: expected only a 200 INVITE after both dialog closures")

    result["passed"] = not errors
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    args = parser.parse_args()
    result = check_capture(read_capture(args.capture))
    print(json.dumps(result, indent=2))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
