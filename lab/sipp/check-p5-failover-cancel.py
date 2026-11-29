"""Cancel the initial call once the compiled retry reaches the alternate trunk."""

import socket
import uuid


SBC = ("192.168.56.20", 5060)
CALLER = ("192.168.56.10", 5060)
ALTERNATE = ("192.168.56.31", 5060)
URI = f"sip:7000@{SBC[0]}:{SBC[1]}"


def wire(lines, body=""):
    return ("\r\n".join([*lines, f"Content-Length: {len(body)}", "", ""]) + body).encode("ascii")


def reply_fields(packet):
    section = packet.decode("ascii").split("\r\n\r\n", 1)[0]
    return {line.split(":", 1)[0].lower(): line for line in section.split("\r\n")[1:] if ":" in line}


def answer(endpoint, packet, address, status, tag=False):
    fields = reply_fields(packet)
    to = fields["to"] + (";tag=lab-alternate" if tag and ";tag=" not in fields["to"] else "")
    endpoint.sendto(wire([f"SIP/2.0 {status}", fields["via"], fields["from"], to, fields["call-id"], fields["cseq"]]),
                    address)


def main():
    identifier = uuid.uuid4().hex
    source = f"From: <sip:lab@{CALLER[0]}>;tag={identifier}"
    via = f"Via: SIP/2.0/UDP {CALLER[0]}:5060;branch=z9hG4bK{identifier};rport"
    call_id = f"Call-ID: {identifier}@{CALLER[0]}"
    original_to = f"To: <{URI}>"
    sdp = (f"v=0\r\no=lab 1 1 IN IP4 {CALLER[0]}\r\ns=cancel\r\nc=IN IP4 {CALLER[0]}\r\n"
           "t=0 0\r\nm=audio 21000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as alternate:
        caller.bind(CALLER)
        caller.connect(SBC)
        alternate.bind(ALTERNATE)
        caller.settimeout(5)
        alternate.settimeout(5)
        caller.send(wire([f"INVITE {URI} SIP/2.0", via, source, original_to, call_id, "CSeq: 1 INVITE",
                          "Max-Forwards: 70", f"Contact: <sip:lab@{CALLER[0]}:5060>", "Content-Type: application/sdp"], sdp))
        invite, peer = alternate.recvfrom(8192)
        if not invite.startswith(b"INVITE ") or f"c=IN IP4 {SBC[0]}\r\n".encode() not in invite:
            raise RuntimeError("alternate did not receive a media-anchored initial INVITE")
        answer(alternate, invite, peer, "100 Trying")
        caller.send(wire([f"CANCEL {URI} SIP/2.0", via, source, original_to, call_id, "CSeq: 1 CANCEL", "Max-Forwards: 70"]))
        for _ in range(8):
            pending, peer = alternate.recvfrom(8192)
            if pending.startswith(b"CANCEL "):
                break
        else:
            raise RuntimeError("alternate did not receive CANCEL")
        if reply_fields(pending)["call-id"] != reply_fields(invite)["call-id"]:
            raise RuntimeError("CANCEL did not target the alternate dialog")
        answer(alternate, pending, peer, "200 OK", tag=True)
        answer(alternate, invite, peer, "487 Request Terminated", tag=True)
        received = set()
        for _ in range(12):
            response = caller.recv(8192)
            if reply_fields(response)["call-id"].lower() != call_id.lower():
                continue
            code = int(response.split(b" ", 2)[1])
            if code == 200 and reply_fields(response)["cseq"].endswith("CANCEL"):
                received.add("cancel")
            if code == 487 and reply_fields(response)["cseq"].endswith("INVITE") and "invite" not in received:
                received.add("invite")
                caller.send(wire([f"ACK {URI} SIP/2.0", via, source, reply_fields(response)["to"], call_id,
                                  "CSeq: 1 ACK", "Max-Forwards: 70"]))
            if received == {"cancel", "invite"}:
                break
        if received != {"cancel", "invite"}:
            raise RuntimeError(f"incomplete caller transaction: {received}")
    print("PASS: CANCEL reached alternate; caller received 200 for CANCEL and 487 for INVITE")


if __name__ == "__main__":
    main()
