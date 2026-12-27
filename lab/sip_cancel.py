"""Exercise CANCEL on two B2BUA dialogs in an isolated SIP lab."""

import argparse
import socket
import uuid

from rtpengine_ng import request


SBC = ("192.168.56.20", 5060)
CALLER = ("192.168.56.10", 5060)


def wire(lines, body=""):
    return ("\r\n".join([*lines, f"Content-Length: {len(body)}", "", ""]) + body).encode("ascii")


def reply_fields(packet):
    section = packet.decode("ascii").split("\r\n\r\n", 1)[0]
    return {line.split(":", 1)[0].lower(): line for line in section.split("\r\n")[1:] if ":" in line}


def answer(endpoint, packet, address, status, tag=False):
    fields = reply_fields(packet)
    to = fields["to"] + (";tag=lab-callee" if tag and ";tag=" not in fields["to"] else "")
    endpoint.sendto(wire([f"SIP/2.0 {status}", fields["via"], fields["from"], to, fields["call-id"], fields["cseq"]]),
                    address)


def invite(number, source, caller_user="lab"):
    token = uuid.uuid4().hex
    uri = f"sip:{number}@{SBC[0]}:{SBC[1]}"
    headers = [
        f"Via: SIP/2.0/UDP {source}:5060;branch=z9hG4bK{token};rport",
        f"From: <sip:{caller_user}@{source}>;tag={token}",
        f"Call-ID: {token}@{source}",
        "Max-Forwards: 70",
    ]
    body = (f"v=0\r\no=lab 1 1 IN IP4 {source}\r\ns=CAPS\r\nc=IN IP4 {source}\r\n"
            "t=0 0\r\nm=audio 21000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n")
    packet = wire([f"INVITE {uri} SIP/2.0", *headers, f"To: <{uri}>", "CSeq: 1 INVITE",
                   f"Contact: <sip:lab@{source}:5060>", "Content-Type: application/sdp"], body)
    return packet, headers, uri, headers[2]


def finish(caller, attempt, expected, reason=""):
    _, headers, uri, call_id = attempt
    while True:
        reply = caller.recv(8192)
        fields = reply_fields(reply)
        code = int(reply.split(b" ", 2)[1])
        if fields.get("call-id") == call_id and fields.get("cseq") == "CSeq: 1 INVITE" and code >= 200:
            break
    if code != expected or (reason and reply.split(b"\r\n", 1)[0] != f"SIP/2.0 {expected} {reason}".encode()):
        raise RuntimeError(f"{call_id}: expected {expected}, got {reply.splitlines()[0]!r}")
    caller.send(wire([f"ACK {uri} SIP/2.0", *headers, fields["to"], "CSeq: 1 ACK"]))


def check_session_capacity(caller, category, caller_user="lab"):
    active = request("list")["calls"]
    if len(active) != 1:
        raise RuntimeError(f"expected one anchored failover session: {active}")
    denied = invite("7000", CALLER[0], caller_user)
    caller.send(denied[0])
    finish(caller, denied, 503, f"{category} Session Capacity Unavailable")
    if request("list")["calls"] != active:
        raise RuntimeError("quota rejection disturbed the active failover session")
    print(f"quota_rejected_call_id={denied[3].split(': ', 1)[1]}")
    print(f"PASS: pending retry retained the {category} slot and media session {active[0]}", flush=True)


def cancel_pending(caller, callee, attempt, pending):
    _, headers, uri, call_id = attempt
    invite, peer = pending
    original_to = reply_fields(attempt[0])["to"]
    caller.send(wire([f"CANCEL {uri} SIP/2.0", *headers, original_to, "CSeq: 1 CANCEL"]))
    for _ in range(8):
        pending, peer = callee.recvfrom(8192)
        if pending.startswith(b"CANCEL "):
            break
    else:
        raise RuntimeError("callee did not receive CANCEL")
    original = reply_fields(invite)
    cancelled = reply_fields(pending)
    if (cancelled["call-id"] != original["call-id"] or
            cancelled["via"] != original["via"] or
            cancelled["cseq"] != original["cseq"].replace("INVITE", "CANCEL")):
        raise RuntimeError("CANCEL did not target the pending egress INVITE transaction")
    answer(callee, pending, peer, "200 OK", tag=True)
    answer(callee, invite, peer, "487 Request Terminated", tag=True)
    received = set()
    for _ in range(12):
        response = caller.recv(8192)
        fields = reply_fields(response)
        if fields["call-id"].lower() != call_id.lower():
            continue
        code = int(response.split(b" ", 2)[1])
        if code == 200 and fields["cseq"] == "CSeq: 1 CANCEL":
            received.add("cancel")
        if code == 487 and fields["cseq"] == "CSeq: 1 INVITE" and "invite" not in received:
            received.add("invite")
            caller.send(wire([f"ACK {uri} SIP/2.0", *headers, fields["to"], "CSeq: 1 ACK"]))
        if received == {"cancel", "invite"}:
            break
    if received != {"cancel", "invite"}:
        raise RuntimeError(f"incomplete caller transaction: {received}")
    for _ in range(8):
        packet, _ = callee.recvfrom(8192)
        if packet.startswith(b"ACK "):
            ack = reply_fields(packet)
            if (ack["call-id"] != original["call-id"] or ack["via"] != original["via"] or
                    ack["cseq"] != original["cseq"].replace("INVITE", "ACK")):
                raise RuntimeError("egress ACK did not match the rejected INVITE transaction")
            break
    else:
        raise RuntimeError("callee did not receive ACK for the 487")
    return original["call-id"].split(":", 1)[1].strip()


def cancel_call(callee_ip, number="7000", before_cancel=None, expected_payload=None, *, caller_user="lab",
                early_ringing=False):
    uri = f"sip:{number}@{SBC[0]}:{SBC[1]}"
    identifier = uuid.uuid4().hex
    source = f"From: <sip:{caller_user}@{CALLER[0]}>;tag={identifier}"
    via = f"Via: SIP/2.0/UDP {CALLER[0]}:5060;branch=z9hG4bK{identifier};rport"
    call_id = f"Call-ID: {identifier}@{CALLER[0]}"
    original_to = f"To: <{uri}>"
    sdp = (f"v=0\r\no=lab 1 1 IN IP4 {CALLER[0]}\r\ns=cancel\r\nc=IN IP4 {CALLER[0]}\r\n"
           "t=0 0\r\nm=audio 21000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as callee:
        caller.bind(CALLER)
        caller.connect(SBC)
        callee.bind((callee_ip, 5060))
        caller.settimeout(5)
        callee.settimeout(5)
        packet = wire([f"INVITE {uri} SIP/2.0", via, source, original_to, call_id, "CSeq: 1 INVITE",
                          "Max-Forwards: 70", f"Contact: <sip:lab@{CALLER[0]}:5060>", "Content-Type: application/sdp"], sdp)
        caller.send(packet)
        invite, peer = callee.recvfrom(8192)
        if not invite.startswith(b"INVITE ") or f"c=IN IP4 {SBC[0]}\r\n".encode() not in invite:
            raise RuntimeError("callee did not receive a media-anchored initial INVITE")
        if expected_payload is not None:
            audio, = [line.split() for line in invite.splitlines() if line.startswith(b"m=audio ")]
            if audio[3:] != [str(expected_payload).encode("ascii")]:
                raise RuntimeError(f"unexpected egress audio payloads: {audio[3:]}")
        answer(callee, invite, peer, "100 Trying")
        provisional = caller.recv(8192)
        if not provisional.startswith(b"SIP/2.0 1") or reply_fields(provisional)["call-id"] != call_id:
            raise RuntimeError("expected a provisional response for the pending INVITE")
        if early_ringing:
            answer(callee, invite, peer, "180 Ringing", tag=True)
            ringing = caller.recv(8192)
            fields = reply_fields(ringing)
            if (not ringing.startswith(b"SIP/2.0 180 ") or fields.get("call-id") != call_id
                    or fields.get("cseq") != "CSeq: 1 INVITE" or ";tag=" not in fields.get("to", "")):
                raise RuntimeError("expected a tagged 180 for the pending INVITE")
        if before_cancel is not None:
            before_cancel(caller)
        return cancel_pending(caller, callee, (packet, [via, source, call_id, "Max-Forwards: 70"], uri, call_id),
                              (invite, peer))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-session-capacity", nargs="?", const="Trunk",
                        choices=("Trunk", "Route Group", "Direction"))
    parser.add_argument("--caller-user", choices=("lab", "6000"), default="lab")
    args = parser.parse_args()
    before_cancel = None
    if args.check_session_capacity:
        before_cancel = lambda caller: check_session_capacity(caller, args.check_session_capacity, args.caller_user)
    cancel_call("192.168.56.31", before_cancel=before_cancel, caller_user=args.caller_user)
    print("PASS: CANCEL reached alternate; caller received 200 for CANCEL and 487 for INVITE")
