"""Check both SIP legs in the SBC capture from one P0 call."""

import argparse
import csv
import subprocess
from ipaddress import IPv4Address


FIELDS = ("ip.src", "ip.dst", "sip.Call-ID", "sip.CSeq.seq", "sip.CSeq.method", "sip.Status-Code")


def read_signaling(capture, fields=FIELDS, display_filter="sip && ip"):
    command = ["tshark", "-n", "-r", capture, "-Y", display_filter, "-T", "fields"]
    for field in fields:
        command.extend(("-e", field))
    command.extend(("-E", "occurrence=f", "-E", "quote=d"))
    output = subprocess.check_output(command, text=True, encoding="utf-8")
    return list(csv.reader(output.splitlines(), delimiter="\t"))


def check_leg(rows, caller, callee):
    messages = [
        (src == caller, call_id, seq, method, status)
        for src, dst, call_id, seq, method, status in rows
        if call_id and ((src, dst) == (caller, callee) or (src, dst) == (callee, caller))
    ]
    invites = {(call_id, seq) for forward, call_id, seq, method, status in messages
               if forward and seq and method == "INVITE" and not status}
    if len(invites) != 1:
        raise ValueError(f"{caller} → {callee}: expected one initial INVITE, got {len(invites)}")
    (call_id, invite_seq), = invites
    required = [(True, call_id, invite_seq, "INVITE", ""),
                (False, call_id, invite_seq, "INVITE", "200"),
                (True, call_id, invite_seq, "ACK", "")]
    cursor = 0
    for step in required:
        try:
            cursor = messages.index(step, cursor) + 1
        except ValueError:
            raise ValueError(f"{caller} → {callee}: missing {step[4] or 'request'} {step[3]}") from None
    for index, (forward, leg_id, seq, method, status) in enumerate(messages[cursor:], start=cursor):
        if leg_id == call_id and seq and method == "BYE" and not status:
            if (not forward, call_id, seq, "BYE", "200") in messages[index + 1:]:
                return call_id
    raise ValueError(f"{caller} → {callee}: missing BYE and matching 200")


def check_info(capture, uac, sbc, uas, inbound, outbound):
    rows = read_signaling(capture, FIELDS + ("sip.Content-Type", "sip.msg_body"),
                          'sip.CSeq.method == "INFO" && ip')
    for origin, relay, target, first, second, digit, duration in (
        (uac, sbc, uas, inbound, outbound, 5, 120),
        (uas, sbc, uac, outbound, inbound, 9, 240),
    ):
        for sender, recipient, dialog in ((origin, relay, first), (relay, target, second)):
            # A retransmission may repeat the same CSeq and body.
            requests = {(seq, content_type, bytes.fromhex(body.replace(":", "")))
                        for src, dst, call_id, seq, _, status, content_type, body in rows
                        if (src, dst, call_id) == (sender, recipient, dialog) and not status}
            expected = f"Signal={digit}\r\nDuration={duration}\r\n".encode("ascii")
            if len(requests) != 1:
                raise ValueError(f"{sender} → {recipient}: expected one INFO transaction for digit {digit}")
            (seq, content_type, body), = requests
            if not seq or content_type != "application/dtmf-relay" or body != expected:
                raise ValueError(f"{sender} → {recipient}: wrong INFO body for digit {digit}")
            if not any(row[:6] == [recipient, sender, dialog, seq, "INFO", "200"] for row in rows):
                raise ValueError(f"{sender} → {recipient}: missing matching 200 for digit {digit}")
        print(f"PASS: SIP INFO {digit}, {duration} ms, {origin} → {target} with 200 on both dialogs")


def check_info_from_rtp(capture, uac, sbc, uas, inbound, outbound):
    rows = read_signaling(capture, FIELDS + ("sip.Content-Type", "sip.msg_body"),
                          'sip.CSeq.method == "INFO" && ip')
    expected = []
    for target, call_id, digit, duration in ((uac, inbound, 9, 240), (uas, outbound, 5, 120)):
        body = f"Signal={digit}\r\nDuration={duration}\r\n".encode("ascii")
        requests = [row for row in rows
                    if row[:3] == [sbc, target, call_id] and not row[5]]
        if len(requests) != 1:
            raise ValueError(f"{sbc} → {target}: expected one locally generated INFO for digit {digit}")
        request, = requests
        if request[6] != "application/dtmf-relay" or bytes.fromhex(request[7].replace(":", "")) != body:
            raise ValueError(f"{sbc} → {target}: incorrect generated INFO body")
        expected.extend([request[:6], [target, sbc, call_id, request[3], "INFO", "200"]])
        print(f"PASS: SIP INFO digit {digit} ({duration} ms) on dialog {call_id} to {target}")
    if sorted(row[:6] for row in rows) != sorted(expected):
        raise ValueError("expected one INFO and one matching 200 per B2BUA dialog")


def check_mixed_info(capture, info, sbc, rtp, dialog, info_leg):
    rows = read_signaling(capture, FIELDS + ("sip.Content-Type", "sip.msg_body"),
                          'sip.CSeq.method == "INFO" && ip')
    sent_digit, sent_duration, received_digit, received_duration = (
        (5, 120, 9, 240) if info_leg == "caller" else (9, 240, 5, 120)
    )
    expected = []
    for src, dst, digit, duration in (
        (info, sbc, sent_digit, sent_duration), (sbc, info, received_digit, received_duration),
    ):
        requests = [row for row in rows if row[:3] == [src, dst, dialog] and not row[5]]
        if len(requests) != 1:
            raise ValueError(f"{src} → {dst}: expected one INFO transaction")
        request, = requests
        body = f"Signal={digit}\r\nDuration={duration}\r\n".encode("ascii")
        if request[6] != "application/dtmf-relay" or bytes.fromhex(request[7].replace(":", "")) != body:
            raise ValueError(f"{src} → {dst}: incorrect INFO body")
        expected.extend([request[:6], [dst, src, dialog, request[3], "INFO", "200"]])
    if sorted(row[:6] for row in rows) != sorted(expected):
        raise ValueError("unexpected INFO or response on mixed DTMF call")
    sdp = read_signaling(capture, ("ip.src", "ip.dst", "sip.CSeq.method", "sip.Status-Code"),
                         'sdp.mime.type == "telephone-event" && sip.CSeq.method == "INVITE"')
    expected_sdp = ([rtp, sbc, "INVITE", ""], [sbc, rtp, "INVITE", "200"]) if info_leg == "callee" else (
        [sbc, rtp, "INVITE", ""], [rtp, sbc, "INVITE", "200"]
    )
    if sorted(sdp) != sorted(expected_sdp):
        raise ValueError(f"unexpected telephone-event negotiation: {sdp}")
    print(f"PASS: INFO and matching 200 only on the {info_leg} dialog, telephone-event only on the other leg")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    parser.add_argument("--uac", type=IPv4Address, default="192.168.56.10")
    parser.add_argument("--sbc", type=IPv4Address, default="192.168.56.20")
    parser.add_argument("--uas", type=IPv4Address, default="192.168.56.30")
    info = parser.add_mutually_exclusive_group()
    info.add_argument("--verify-info", action="store_true")
    info.add_argument("--verify-info-from-rtp", action="store_true")
    info.add_argument("--mixed-info-leg", choices=("caller", "callee"))
    args = parser.parse_args()
    if len({args.uac, args.sbc, args.uas}) != 3:
        parser.error("use three distinct IPv4 addresses")
    try:
        rows = read_signaling(args.capture)
        inbound = check_leg(rows, str(args.uac), str(args.sbc))
        outbound = check_leg(rows, str(args.sbc), str(args.uas))
        if inbound == outbound:
            raise ValueError("expected distinct SIP Call-IDs")
        if args.verify_info:
            check_info(args.capture, str(args.uac), str(args.sbc), str(args.uas), inbound, outbound)
        if args.verify_info_from_rtp:
            check_info_from_rtp(args.capture, str(args.uac), str(args.sbc), str(args.uas), inbound, outbound)
        if args.mixed_info_leg == "caller":
            check_mixed_info(args.capture, str(args.uac), str(args.sbc), str(args.uas), inbound, "caller")
        elif args.mixed_info_leg == "callee":
            check_mixed_info(args.capture, str(args.uas), str(args.sbc), str(args.uac), outbound, "callee")
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"PASS: UAC ↔ SBC Call-ID={inbound}, SBC ↔ UAS Call-ID={outbound}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
