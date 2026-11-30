"""Verify rate isolation and transaction deduplication on two UDP ingress trunks."""

import argparse
from contextlib import ExitStack
import json
import os
import socket
import time
import uuid

from rtpengine_ng import request
from sip_cancel import SBC, answer, reply_fields, wire


def invite(number, source):
    token = uuid.uuid4().hex
    uri = f"sip:{number}@{SBC[0]}:{SBC[1]}"
    headers = [
        f"Via: SIP/2.0/UDP {source}:5060;branch=z9hG4bK{token};rport",
        f"From: <sip:lab@{source}>;tag={token}",
        f"Call-ID: {token}@{source}",
        "Max-Forwards: 70",
    ]
    body = (f"v=0\r\no=lab 1 1 IN IP4 {source}\r\ns=CAPS\r\nc=IN IP4 {source}\r\n"
            "t=0 0\r\nm=audio 21000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n")
    packet = wire([f"INVITE {uri} SIP/2.0", *headers, f"To: <{uri}>", "CSeq: 1 INVITE",
                   f"Contact: <sip:lab@{source}:5060>", "Content-Type: application/sdp"], body)
    return packet, headers, uri, headers[2]


def finish(caller, attempt, expected):
    _, headers, uri, call_id = attempt
    while True:
        reply = caller.recv(8192)
        fields = reply_fields(reply)
        code = int(reply.split(b" ", 2)[1])
        if fields.get("call-id") == call_id and code >= 200:
            break
    if code != expected or (code == 503 and not reply.startswith(b"SIP/2.0 503 Trunk Call Rate Exceeded")):
        raise RuntimeError(f"{call_id}: expected {expected}, got {reply.splitlines()[0]!r}")
    caller.send(wire([f"ACK {uri} SIP/2.0", *headers, fields["to"], "CSeq: 1 ACK"]))


def admitted(caller, callee, attempt, retransmit=False):
    caller.send(attempt[0])
    if retransmit:
        caller.send(attempt[0])
    packet, peer = callee.recvfrom(8192)
    fields = reply_fields(packet)
    if (not packet.startswith(b"INVITE ") or
            fields.get("x-luminor-inbound-call-id") != attempt[3].replace("Call-ID", "X-Luminor-Inbound-Call-ID")):
        raise RuntimeError("expected exactly one correlated INVITE on the egress trunk")
    if f"c=IN IP4 {SBC[0]}\r\n".encode() not in packet:
        raise RuntimeError("admitted INVITE bypassed media anchoring")
    answer(callee, packet, peer, "486 Busy Here", tag=True)
    finish(caller, attempt, 486)
    ack = callee.recv(8192)
    if not ack.startswith(b"ACK ") or reply_fields(ack)["call-id"] != fields["call-id"]:
        raise RuntimeError("egress transaction did not finish with ACK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("number", choices=("7000", "7001"))
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        parser.exit(1, "run the test only in an isolated network namespace\n")
    addresses = ("192.168.56.10", "192.168.56.41", "192.168.56.30" if args.number == "7000" else "192.168.56.31")
    with ExitStack() as stack:
        sockets = []
        for address in addresses:
            endpoint = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            endpoint.bind((address, 5060))
            endpoint.settimeout(2)
            sockets.append(endpoint)
        primary, secondary, callee = sockets
        primary.connect(SBC)
        secondary.connect(SBC)
        start = time.monotonic()
        admitted(primary, callee, invite(args.number, addresses[0]), retransmit=True)
        admitted(primary, callee, invite(args.number, addresses[0]))
        denied = invite(args.number, addresses[0])
        primary.send(denied[0])
        finish(primary, denied, 503)
        admitted(secondary, callee, invite(args.number, addresses[1]))
        elapsed = time.monotonic() - start
        if elapsed >= .8:
            raise RuntimeError(f"could not verify isolation within the same rate window ({elapsed:.3f}s)")
        if request("list")["calls"]:
            raise RuntimeError("rate test left media sessions after the 486 responses")
        print(json.dumps({"elapsed_s": round(elapsed, 3), "primary_admitted": 2,
                          "rejected_call_id": denied[3].split(": ", 1)[1], "secondary_admitted": 1}))


if __name__ == "__main__":
    main()
