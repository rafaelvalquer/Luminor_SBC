"""Exercise the inbound SHA-256 Digest policy inside the P1 lab namespace."""

import argparse
import hashlib
import os
import re
import socket
import uuid


SOURCE, SBC, DESTINATION = "192.168.56.10", "192.168.56.20", "192.168.56.30"
URI = f"sip:7000@{SBC}:5060"
SDP = (f"v=0\r\no=lab 1 1 IN IP4 {SOURCE}\r\ns=lab\r\nc=IN IP4 {SOURCE}\r\n"
       "t=0 0\r\nm=audio 21000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n")


def request(sock, call, sequence, authorization=""):
    branch = f"z9hG4bK{call}{sequence}"
    message = (f"INVITE {URI} SIP/2.0\r\nVia: SIP/2.0/UDP {SOURCE}:5060;branch={branch}\r\n"
               f"From: <sip:pbx@{SOURCE}>;tag={call}\r\nTo: <{URI}>\r\nCall-ID: {call}@{SOURCE}\r\n"
               f"CSeq: {sequence} INVITE\r\nContact: <sip:pbx@{SOURCE}:5060>\r\nMax-Forwards: 70\r\n"
               + authorization + f"Content-Type: application/sdp\r\nContent-Length: {len(SDP)}\r\n\r\n" + SDP)
    sock.send(message.encode("ascii"))


def final_response(sock, call, sequence):
    while True:
        response = sock.recv(8192).decode("ascii")
        status = int(response.split(" ", 2)[1])
        if (status >= 200 and f"Call-ID: {call}@{SOURCE}\r\n" in response
                and f"CSeq: {sequence} INVITE\r\n" in response):
            return status, response


def digest(response, password):
    header = re.search(r"^Proxy-Authenticate: Digest ([^\r\n]+)", response, re.M | re.I)
    if header is None:
        raise RuntimeError("missing Digest challenge")
    fields = {name.lower(): quoted or plain for name, quoted, plain in
              re.findall(r'(\w+)\s*=\s*(?:"([^"]*)"|([^, ]+))', header[1])}
    if fields.get("algorithm", "").upper() != "SHA-256" or "auth" not in fields.get("qop", "").split(","):
        raise RuntimeError("expected SHA-256 with qop auth")
    realm, nonce = fields["realm"], fields["nonce"]
    cnonce = uuid.uuid4().hex
    def hashed(value):
        return hashlib.sha256(value.encode("ascii")).hexdigest()
    answer = hashed(f"{hashed(f'pbx:{realm}:{password}')}:{nonce}:00000001:{cnonce}:auth:{hashed(f'INVITE:{URI}')}")
    return (f'Proxy-Authorization: Digest username="pbx", realm="{realm}", nonce="{nonce}", '
            f'uri="{URI}", response="{answer}", algorithm=SHA-256, qop=auth, nc=00000001, '
            f'cnonce="{cnonce}"\r\n')


def no_egress(peer):
    peer.settimeout(0.3)
    try:
        peer.recv(8192)
    except TimeoutError:
        return
    raise RuntimeError("unexpected packet on the outbound trunk")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secret-missing", action="store_true")
    args = parser.parse_args()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        client.bind((SOURCE, 5060))
        client.connect((SBC, 5060))
        client.settimeout(3)
        peer.bind((DESTINATION, 5060))
        if args.secret_missing:
            call = uuid.uuid4().hex
            request(client, call, 1)
            status, _ = final_response(client, call, 1)
            if status != 503:
                raise RuntimeError(f"expected 503 without secret, got {status}")
            no_egress(peer)
            print("PASS: missing secret -> 503, no outbound packet")
            return
        for correct in (False, True):
            call = uuid.uuid4().hex
            request(client, call, 1)
            status, challenge = final_response(client, call, 1)
            if status != 407:
                raise RuntimeError(f"expected 407 challenge, got {status}")
            no_egress(peer)
            password = os.environ["LUMINOR_SIP_PBX_PASSWORD"] + ("" if correct else "-incorrect")
            request(client, call, 2, digest(challenge, password))
            if not correct:
                status, _ = final_response(client, call, 2)
                if status != 407:
                    raise RuntimeError(f"expected 407 for wrong secret, got {status}")
                no_egress(peer)
                print("PASS: unauthenticated and incorrect SHA-256 -> 407, no outbound packet")
                continue
            peer.settimeout(3)
            outbound, source = peer.recvfrom(8192)
            if source != (SBC, 5060) or not outbound.startswith(f"INVITE sip:7000@{DESTINATION}:5060 ".encode()):
                raise RuntimeError("unexpected outbound INVITE")
            if b"\nproxy-authorization:" in outbound.lower():
                raise RuntimeError("outbound INVITE leaked inbound credentials")
            print("PASS: correct SHA-256 -> outbound INVITE without Proxy-Authorization")


if __name__ == "__main__":
    main()
