"""Verify the two test digits and their RFC 4733 event framing in a SIPp capture."""

import argparse
from collections import Counter, defaultdict
from ipaddress import IPv4Address
import json
from pathlib import Path
import struct
import subprocess


def verify_event(packets, digit, milliseconds=100, volume=10):
    samples = milliseconds * 8
    expected_durations = [*range(160, samples, 160), samples, samples, samples]
    if len(packets) != len(expected_durations):
        raise ValueError(f"digit {digit}: expected {len(expected_durations)} event packets, got {len(packets)}")
    sequence, timestamp, _, _ = packets[0]
    for index, ((seq, ts, marker, payload), duration) in enumerate(zip(packets, expected_durations)):
        expected = struct.pack("!BBH", digit, volume | (0x80 if duration == samples else 0), duration)
        if (seq, ts, marker, payload) != ((sequence + index) % 65536, timestamp, index == 0, expected):
            raise ValueError(f"digit {digit}: unexpected event, duration, marker or sequence at packet {index + 1}")


def verify_info(capture, mode, legs, uac, sbc, uas, retransmit):
    command = ["tshark", "-n", "-r", capture, "-Y", 'sip.CSeq.method == "INFO"', "-T", "fields"]
    for field in ("ip.src", "ip.dst", "sip.CSeq.seq", "sip.Method", "sip.Status-Code", "sip.Via.branch"):
        command.extend(("-e", field))
    transactions = [(uac, "2"), (uas, "10")]
    expected = Counter()
    for source, sequence in transactions:
        expected[(source, sbc, sequence, "INFO", "")] += 1
        expected[(sbc, source, sequence, "", "200" if mode == "convert" else "488")] += 1
    if mode == "convert":
        expected[(uac, sbc, "3", "INFO", "")] += 1
        expected[(sbc, uac, "3", "", "400")] += 1
    if retransmit:
        expected[(uac, sbc, "2", "INFO", "")] += 1
        expected[(sbc, uac, "2", "", "200")] += 1
    rows = [line.split("\t") for line in subprocess.check_output(command, text=True).splitlines()]
    actual = Counter(tuple(row[:-1]) for row in rows)
    if actual != expected:
        raise ValueError(f"unexpected SIP INFO transactions: {actual}")
    if mode == "convert":
        verify_event(legs.pop((sbc, uas), []), 5, 120, 63)
        verify_event(legs.pop((sbc, uac), []), 9, 240, 63)
        print("PASS: local 200 responses and RFC 4733 digits 5 (120 ms) and 9 (240 ms) with three final reports each")
        print("PASS: invalid duration received local 400")
        if retransmit:
            branches = {branch for src, dst, seq, _, _, branch in rows
                        if seq == "2" and (src, dst) in ((uac, sbc), (sbc, uac))}
            if len(branches) != 1 or "" in branches:
                raise ValueError(f"unexpected INFO retransmission branches: {branches}")
            print("PASS: duplicate UDP transaction received 200 and emitted only one RTP event")
    else:
        print("PASS: both INFO requests received local 488 with no negotiated telephone-event")
    if legs:
        raise ValueError(f"unexpected RFC 4733 traffic on {list(legs)}")
    print("PASS: no INFO requests forwarded and no extra RFC 4733 events")


def verify_notifications(capture, sessions, uac, uas):
    call_id, = json.loads(sessions.read_text())["calls"]
    command = ["tshark", "-n", "-r", capture, "-Y", "ip.dst == 127.0.0.1 && udp.dstport == 41999",
               "-T", "fields", "-e", "udp.payload"]
    events = [json.loads(bytes.fromhex(payload)) for payload in subprocess.check_output(command, text=True).splitlines()]
    actual = Counter((event["type"], event["callid"], event["source_tag"], event["source_ip"],
                      event["event"], event["duration"]) for event in events)
    expected = Counter([("DTMF", call_id, "from_tag", uac, 5, 100), ("DTMF", call_id, "to_tag", uas, 9, 100)])
    if actual != expected:
        raise ValueError(f"unexpected RTPengine notifications: {actual}")
    print(f"PASS: session {call_id} emitted one loopback notification per source leg with event and duration")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    parser.add_argument("mode", choices=("keep", "probe-strip", "convert", "unnegotiated", "to-info",
                                         "mixed-caller", "mixed-callee"))
    parser.add_argument("--uas", type=IPv4Address, default=IPv4Address("192.168.56.30"))
    parser.add_argument("--retransmit", action="store_true")
    parser.add_argument("--notification-sessions", type=Path)
    frame = parser.add_mutually_exclusive_group()
    frame.add_argument("--through-frame", type=int)
    frame.add_argument("--after-frame", type=int)
    args = parser.parse_args()
    if args.notification_sessions and args.mode != "keep":
        parser.error("--notification-sessions requires keep mode")
    payload_filter = "rtp.p_type == 101"
    if args.mode.startswith("mixed-"):
        payload_filter += " || rtp.p_type == 96"
    command = ["tshark", "-n", "-r", args.capture]
    if args.through_frame is not None or args.after_frame is not None:
        command.extend(("-d", "udp.port==21000,rtp", "-d", "udp.port==22000,rtp"))
        if args.through_frame is not None:
            payload_filter = f"({payload_filter}) && frame.number <= {args.through_frame}"
        else:
            payload_filter = f"({payload_filter}) && frame.number > {args.after_frame}"
    command.extend(("-Y", payload_filter, "-T", "fields"))
    for field in ("ip.src", "ip.dst", "rtp.seq", "rtp.timestamp", "rtp.marker", "rtp.payload"):
        command.extend(("-e", field))
    try:
        captured = subprocess.check_output(command, text=True)
        legs = defaultdict(list)
        for line in captured.splitlines():
            src, dst, sequence, timestamp, marker, payload = line.split("\t")
            legs[src, dst].append((int(sequence), int(timestamp), marker == "True", bytes.fromhex(payload)))

        uac, sbc, uas = "192.168.56.10", "192.168.56.20", str(args.uas)
        if args.mode in ("convert", "unnegotiated"):
            verify_info(args.capture, args.mode, legs, uac, sbc, uas, args.retransmit)
            return
        if args.mode.startswith("mixed-"):
            rtp, digit, duration, injected_digit, injected_duration = (
                (uas, 9, 240, 5, 120) if args.mode == "mixed-caller" else (uac, 5, 120, 9, 240)
            )
            verify_event(legs.pop((rtp, sbc), []), digit, duration)
            verify_event(legs.pop((sbc, rtp), []), injected_digit, injected_duration, 63)
            if legs:
                raise ValueError(f"unexpected RFC 4733 traffic on {list(legs)}")
            print(f"PASS: RFC 4733 leg sent digit {digit} ({duration} ms) and received "
                  f"digit {injected_digit} ({injected_duration} ms)")
            return
        forwarded = []
        for source, target, digit in ((uac, uas, 5), (uas, uac, 9)):
            duration = {5: 120, 9: 240}[digit] if args.mode == "to-info" else 100
            verify_event(legs[source, sbc], digit, duration)
            print(f"PASS: source {source} emitted digit {digit} with {duration} ms duration and three final reports")
            received = legs[sbc, target]
            if args.mode == "keep":
                verify_event(received, digit)
                print(f"PASS: destination {target} received digit {digit}")
            else:
                forwarded.append((target, len(received)))
        if legs[uac, uas] or legs[uas, uac]:
            raise ValueError("DTMF media bypassed the SBC")
        if any(count for _, count in forwarded):
            raise ValueError("disabled telephone-event was forwarded to " + ", ".join(
                f"{target} ({count} packets)" for target, count in forwarded if count))
        if args.mode in ("probe-strip", "to-info"):
            print("PASS: no test events reached either destination")
        if args.notification_sessions:
            verify_notifications(args.capture, args.notification_sessions, uac, uas)
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError) as error:
        parser.exit(1, f"FAIL: {error}\n")


if __name__ == "__main__":
    main()
