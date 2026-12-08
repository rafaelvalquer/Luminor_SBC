"""Check both SIP legs in the SBC capture from one P0 call."""

import argparse
import csv
from decimal import Decimal, InvalidOperation
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
from ipaddress import IPv4Address


FIELDS = ("ip.src", "ip.dst", "sip.Call-ID", "sip.CSeq.seq", "sip.CSeq.method", "sip.Status-Code")
SETUP_FIELDS = FIELDS + ("sip.Via.branch", "frame.number", "frame.time_epoch")


def read_signaling(capture, fields=FIELDS, display_filter="sip && ip"):
    command = ["tshark", "-n", "-r", capture, "-Y", display_filter, "-T", "fields"]
    for field in fields:
        command.extend(("-e", field))
    command.extend(("-E", "occurrence=f", "-E", "quote=d"))
    output = subprocess.check_output(command, text=True, encoding="utf-8")
    return list(csv.reader(output.splitlines(), delimiter="\t"))


def check_leg(rows, caller, callee, reinvite_origin=None, rejected_seq=None):
    messages = [
        (src == caller, call_id, seq, method, status)
        for src, dst, call_id, seq, method, status in rows
        if call_id and ((src, dst) == (caller, callee) or (src, dst) == (callee, caller))
    ]
    invites = list(dict.fromkeys((forward, call_id, seq) for forward, call_id, seq, method, status in messages
                                 if seq and method == "INVITE" and not status and
                                 (forward or reinvite_origin is not None)))
    if not invites or not invites[0][0]:
        raise ValueError(f"{caller} → {callee}: missing initial INVITE")
    _, call_id, _ = invites[0]
    if reinvite_origin is None:
        if len(invites) != 1:
            raise ValueError(f"{caller} → {callee}: expected one initial INVITE, got {len(invites)}")
    else:
        forward = reinvite_origin == caller
        if (len(invites) != 2 + bool(rejected_seq) or
                any(invite[:2] != (forward, call_id) for invite in invites[1:]) or
                (rejected_seq and invites[1][2] != rejected_seq)):
            raise ValueError(f"{caller} ↔ {callee}: unexpected re-INVITE transactions on {call_id}")
    cursor = 0
    for index, (forward, dialog, seq) in enumerate(invites):
        status = "488" if rejected_seq and index == 1 else "200"
        for step in ((forward, dialog, seq, "INVITE", ""),
                     (not forward, dialog, seq, "INVITE", status),
                     (forward, dialog, seq, "ACK", "")):
            try:
                cursor = messages.index(step, cursor) + 1
            except ValueError:
                raise ValueError(f"{caller} ↔ {callee}: missing {step[4] or 'request'} {step[3]}") from None
    for index, (forward, leg_id, seq, method, status) in enumerate(messages[cursor:], start=cursor):
        if leg_id == call_id and seq and method == "BYE" and not status:
            if (not forward, call_id, seq, "BYE", "200") in messages[index + 1:]:
                return call_id
    raise ValueError(f"{caller} → {callee}: missing BYE and matching 200")


def setup_leg_frames(rows, caller, callee, dialog):
    requests = [row for row in rows if row[:3] == [caller, callee, dialog] and row[4:6] == ["INVITE", ""]]
    transactions = {(row[3], row[6]) for row in requests}
    if len(transactions) != 1:
        raise ValueError(f"{caller} → {callee}: expected one setup transaction")
    (sequence, branch), = transactions
    if not sequence or not branch:
        raise ValueError(f"{caller} → {callee}: missing INVITE CSeq or Via branch")
    answers = [row for row in rows if row[:7] == [callee, caller, dialog, sequence, "INVITE", "200", branch]]
    if not answers:
        raise ValueError(f"{caller} → {callee}: missing matching 200 to setup INVITE")

    def capture_point(row):
        try:
            timestamp = Decimal(row[8]) * 1_000_000_000
            if not timestamp.is_finite() or timestamp < 0 or timestamp != timestamp.to_integral_value():
                raise ValueError("invalid timestamp")
            return int(row[7]), int(timestamp)
        except (InvalidOperation, ValueError):
            raise ValueError("invalid frame number or timestamp in setup capture") from None

    return capture_point(requests[0]), capture_point(answers[0])


def measure_setup(rows, uac, sbc, uas, inbound, outbound):
    ingress, upstream = setup_leg_frames(rows, uac, sbc, inbound)
    egress, downstream = setup_leg_frames(rows, sbc, uas, outbound)
    ordered = (ingress, egress, downstream, upstream)
    if any(a[0] >= b[0] or a[1] > b[1] for a, b in zip(ordered, ordered[1:])):
        raise ValueError("INVITE and 200 capture points out of sequence")
    return {
        "frames": dict(zip(("ingress_invite", "egress_invite", "egress_200", "ingress_200"), (point[0] for point in ordered))),
        "routing_ns": egress[1] - ingress[1],
        "downstream_answer_ns": downstream[1] - egress[1],
        "answer_relay_ns": upstream[1] - downstream[1],
        "setup_ns": upstream[1] - ingress[1],
    }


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


def check_retry_primary(capture, rows, sbc, primary, alternate, inbound, outbound):
    invites = read_signaling(capture, display_filter=f'ip.src == {sbc} && sip.Method == "INVITE" && !sip.to.tag')
    attempts = list(dict.fromkeys(tuple(row) for row in invites))
    if len(attempts) != 2 or [attempt[1] for attempt in attempts] != [primary, alternate]:
        raise ValueError("expected only the primary and alternate initial INVITEs in order")
    _, _, call_id, seq, _, _ = attempts[0]
    if not call_id or not seq or call_id in (inbound, outbound) or attempts[1][2] != outbound:
        raise ValueError("unexpected dialog identity on DTMF failover")
    reply = [primary, sbc, call_id, seq, "INVITE", "503"]
    ack = [sbc, primary, call_id, seq, "ACK", ""]
    if (reply not in rows or rows.index(reply) > rows.index(list(attempts[1])) or
            ack not in rows[rows.index(reply) + 1:]):
        raise ValueError("expected primary 503 before the alternate INVITE and a matching ACK")
    if read_signaling(capture, ("frame.number",), f"ip.addr == {primary} && udp && !sip"):
        raise ValueError("unexpected UDP media on the failed primary")
    print("PASS: primary 503 acknowledged, mixed DTMF on the alternate")


def check_mixed_info(capture, info, sbc, rtp, dialog, info_leg, reinvite_from=None, retry_primary=None):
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
                         'sdp.mime.type == "telephone-event" && sip.CSeq.method == "INVITE" && sdp.media.port != 27000')
    expected_sdp = [[rtp, sbc, "INVITE", ""], [sbc, rtp, "INVITE", "200"]] if info_leg == "callee" else [
        [sbc, rtp, "INVITE", ""], [rtp, sbc, "INVITE", "200"]
    ]
    if retry_primary and info_leg == "caller":
        expected_sdp.append([sbc, retry_primary, "INVITE", ""])
    if reinvite_from:
        source, destination = (sbc, rtp) if reinvite_from == info_leg else (rtp, sbc)
        expected_sdp.extend([[source, destination, "INVITE", ""], [destination, source, "INVITE", "200"]])
    if sorted(sdp) != sorted(expected_sdp):
        raise ValueError(f"unexpected telephone-event negotiation: {sdp}")
    print(f"PASS: INFO and matching 200 only on the {info_leg} dialog. SDP matches the media policy")


def check_reinvite_media(capture, uac, sbc, uas, initiator):
    ports = read_signaling(capture, ("ip.src", "ip.dst", "sdp.media.port"),
                           'sdp && sip.CSeq.method == "INVITE"')
    for endpoint, old, new in ((uac, "25000", "21000"), (uas, "26000", "22000")):
        advertised = [port for src, dst, port in ports if src == endpoint and dst == sbc]
        expected = [old, "27000", new] if endpoint == initiator else [old, new]
        if advertised != expected:
            raise ValueError(f"{endpoint}: expected SDP ports {expected}, got {advertised}")
    timeline = read_signaling(capture, ("sip.Method", "sip.CSeq.method", "rtp.p_type"),
                              'sip.Method == "ACK" || sip.CSeq.method == "INFO" || rtp')
    last_ack = max(index for index, row in enumerate(timeline) if row[0] == "ACK")
    if any(method == "INFO" or payload for _, method, payload in timeline[:last_ack]):
        raise ValueError("expected mixed DTMF and RTP to start after the re-INVITE ACK")
    stale = read_signaling(capture, ("udp.dstport",), "udp.dstport in {25000, 26000, 27000}")
    if stale:
        raise ValueError(f"media reached old or rejected ports: {stale}")
    print("PASS: incompatible re-INVITE rejected locally with 488 and ACK")
    print("PASS: compatible re-INVITE and ACK on both dialogs before DTMF, media ports changed to 21000 and 22000")


def check_withdrawal(capture, rows, inbound, outbound):
    sdp = read_signaling(capture, FIELDS, 'sdp && sip.CSeq.method == "INVITE"')
    events = read_signaling(capture, FIELDS, 'sdp.mime.type == "telephone-event" && sip.CSeq.method == "INVITE"')
    payloads = read_signaling(capture, FIELDS, 'sdp.media.format == "101" && sip.CSeq.method == "INVITE"')
    expected_events = set()
    for dialog in (inbound, outbound):
        invites = list(dict.fromkeys((src, dst, seq) for src, dst, call_id, seq, method, status in rows
                                     if (call_id, method, status) == (dialog, "INVITE", "")))
        if len(invites) != 2:
            raise ValueError(f"{dialog}: expected an initial INVITE and a re-INVITE")
        for index, (sender, receiver, seq) in enumerate(invites):
            exchange = {(sender, receiver, dialog, seq, "INVITE", ""),
                        (receiver, sender, dialog, seq, "INVITE", "200")}
            if not exchange.issubset(map(tuple, sdp)):
                raise ValueError(f"{dialog}: missing SDP offer or answer for CSeq {seq}")
            if index == 0:
                expected_events.update(exchange)
    if set(map(tuple, events)) != expected_events or set(map(tuple, payloads)) != expected_events:
        raise ValueError("expected telephone-event only in the initial offer and answer on each dialog")
    print("PASS: telephone-event negotiated initially and withdrawn by re-INVITE on both dialogs")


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
    info.add_argument("--withdraw-telephone-event", action="store_true")
    parser.add_argument("--reinvite-from", choices=("caller", "callee"))
    parser.add_argument("--retry-primary", type=IPv4Address)
    parser.add_argument("--setup-json", type=Path, help="write setup timing for a single direct call")
    args = parser.parse_args()
    if len({args.uac, args.sbc, args.uas}) != 3:
        parser.error("use three distinct IPv4 addresses")
    if args.reinvite_from and not (args.mixed_info_leg or args.withdraw_telephone_event):
        parser.error("--reinvite-from requires --mixed-info-leg or --withdraw-telephone-event")
    if args.retry_primary and (not args.mixed_info_leg or args.retry_primary in {args.uac, args.sbc, args.uas}):
        parser.error("--retry-primary requires mixed DTMF and a distinct IPv4 address")
    if args.setup_json and (args.reinvite_from or args.withdraw_telephone_event or args.retry_primary):
        parser.error("--setup-json requires a direct call without re-INVITE or retry")
    try:
        rows = read_signaling(args.capture)
        uac, sbc, uas = str(args.uac), str(args.sbc), str(args.uas)
        origins = {"caller": (uac, sbc), "callee": (sbc, uas)}
        initiator = args.reinvite_from or ("caller" if args.withdraw_telephone_event else None)
        ingress_origin, egress_origin = origins.get(initiator, (None, None))
        rejected = args.mixed_info_leg and args.reinvite_from
        inbound = check_leg(rows, uac, sbc, ingress_origin, "2" if rejected == "caller" else None)
        outbound = check_leg(rows, sbc, uas, egress_origin, "8" if rejected == "callee" else None)
        if inbound == outbound:
            raise ValueError("expected distinct SIP Call-IDs")
        retry_primary = str(args.retry_primary) if args.retry_primary else None
        if retry_primary:
            check_retry_primary(args.capture, rows, sbc, retry_primary, uas, inbound, outbound)
        if args.verify_info:
            check_info(args.capture, str(args.uac), str(args.sbc), str(args.uas), inbound, outbound)
        if args.verify_info_from_rtp:
            check_info_from_rtp(args.capture, str(args.uac), str(args.sbc), str(args.uas), inbound, outbound)
        if args.mixed_info_leg == "caller":
            check_mixed_info(args.capture, uac, sbc, uas, inbound, "caller", args.reinvite_from, retry_primary)
        elif args.mixed_info_leg == "callee":
            check_mixed_info(args.capture, uas, sbc, uac, outbound, "callee", args.reinvite_from, retry_primary)
        if rejected:
            check_reinvite_media(args.capture, uac, sbc, uas, uac if args.reinvite_from == "caller" else uas)
        if args.withdraw_telephone_event:
            check_withdrawal(args.capture, rows, inbound, outbound)
        if args.setup_json:
            setup_rows = read_signaling(args.capture, SETUP_FIELDS, 'ip && sip.CSeq.method == "INVITE"')
            timing = measure_setup(setup_rows, uac, sbc, uas, inbound, outbound)
            with open(args.capture, "rb") as capture:
                timing["capture_sha256"] = file_digest(capture, "sha256").hexdigest()
            args.setup_json.write_text(json.dumps(timing, indent=2) + "\n")
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"FAIL: {exc}")
        return 1
    print(f"PASS: UAC ↔ SBC Call-ID={inbound}, SBC ↔ UAS Call-ID={outbound}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
