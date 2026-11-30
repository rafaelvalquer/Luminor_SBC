"""Answer one lab SIP call and exchange authenticated PCMA over SDES-SRTP."""

import argparse
import base64
import os
from pathlib import Path
import re
import socket
import struct
import threading
import time

from pylibsrtp import Policy, Session


def message(stream):
    start = stream.readline().decode("ascii").strip()
    if not start:
        raise RuntimeError("SIP connection closed")
    headers = {}
    while line := stream.readline().strip():
        name, value = line.decode("ascii").split(":", 1)
        headers[name.lower()] = value.strip()
    return start.split()[1 if start.startswith("SIP/2.0 ") else 0], headers, stream.read(int(headers.get("content-length", "0"))).decode("ascii")


def reply(connection, headers, address, body=""):
    to = headers["to"]
    if ";tag=" not in to:
        to += ";tag=sdes-lab"
    lines = ["SIP/2.0 200 OK", f"Via: {headers['via']}", f"From: {headers['from']}",
             f"To: {to}", f"Call-ID: {headers['call-id']}", f"CSeq: {headers['cseq']}",
             f"Contact: <sips:7000@{address}:5061>"]
    if body:
        lines.append("Content-Type: application/sdp")
    lines += [f"Content-Length: {len(body)}", "", body]
    connection.sendall("\r\n".join(lines).encode("ascii"))


def send_tone(media, destination, session, samples):
    start = time.monotonic()
    for index in range(200):
        header = struct.pack("!BBHII", 128, 8, index, index * 160, 0x12345678)
        start_sample = index * 160
        packet = header + samples[start_sample:start_sample + 160]
        media.sendto(session.protect(packet) if session else packet, destination)
        time.sleep(max(0, start + (index + 1) / 50 - time.monotonic()))


def receive_tone(media, destination, session):
    packets = {}
    while len(packets) < 200:
        encrypted, source = media.recvfrom(2048)
        if source != destination:
            raise RuntimeError(f"unexpected SRTP source {source}")
        packet = session.unprotect(encrypted) if session else encrypted
        if packet[:2] not in (b"\x80\x08", b"\x80\x88") or len(packet) != 172:
            raise RuntimeError("expected PCMA RTP with 160 samples")
        sequence = struct.unpack_from("!H", packet, 2)[0]
        packets[sequence] = packet[12:]
    ordered = sorted(packets)
    if ordered[-1] - ordered[0] != 199:
        raise RuntimeError("SRTP sequence has a gap")
    return b"".join(packets[number] for number in ordered)


def run(address, signaling_port, sbc, answer_mode):
    with socket.socket() as listener, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as media:
        listener.settimeout(20)
        listener.bind((address, signaling_port))
        listener.listen(1)
        media.bind((address, 22000))
        media.settimeout(6)
        connection, _ = listener.accept()
        with connection, connection.makefile("rb") as stream:
            connection.settimeout(10)
            method, headers, offer = message(stream)
            if method != "INVITE":
                raise RuntimeError("expected INVITE")
            ip = re.search(r"^c=IN IP4 ([0-9.]+)\r?$", offer, re.M)
            protocol = "RTP/AVP" if answer_mode == "rtp" else "RTP/SAVP"
            port = re.search(rf"^m=audio ([0-9]+) {protocol} 8\r?$", offer, re.M)
            inbound = re.search(r"^a=crypto:(\d+) AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)", offer, re.M)
            if not ip or ip[1] != sbc or not port or (answer_mode != "rtp" and not inbound):
                media_lines = [line for line in offer.splitlines() if line.startswith(("c=", "m="))]
                raise RuntimeError(f"expected anchored PCMA offer, received {media_lines}")
            destination = sbc, int(port[1])
            key = os.urandom(30)
            incoming = Session(Policy(base64.b64decode(inbound[2]), Policy.SSRC_ANY_INBOUND)) if inbound else None
            outgoing = Session(Policy(key, Policy.SSRC_ANY_OUTBOUND)) if inbound else None
            if answer_mode in ("plain", "rtp"):
                answer = "\r\n".join(("v=0", f"o=plain 1 1 IN IP4 {address}", "s=SDES lab",
                                      f"c=IN IP4 {address}", "t=0 0", "m=audio 22000 RTP/AVP 8",
                                      "a=rtpmap:8 PCMA/8000", ""))
            else:
                answer = "\r\n".join(("v=0", f"o=sdes 1 1 IN IP4 {address}", "s=SDES lab",
                                      f"c=IN IP4 {address}", "t=0 0", "m=audio 22000 RTP/SAVP 8",
                                      "a=rtpmap:8 PCMA/8000", "a=sendrecv",
                                      f"a=crypto:{inbound[1]} AES_CM_128_HMAC_SHA1_80 inline:{base64.b64encode(key).decode()}",
                                      ""))
            if answer_mode == "no-key":
                answer = re.sub(r"^a=crypto:[^\r\n]*\r\n", "", answer, flags=re.M)
            elif answer_mode == "bad-key":
                answer = re.sub(r"inline:[A-Za-z0-9+/=]+", "inline:" + "!" * 40, answer)
            if answer_mode in ("mixed", "disabled-video"):
                if not re.search(r"^m=video [1-9][0-9]* RTP/SAVP 31\r?$", offer, re.M):
                    raise RuntimeError("expected active SRTP video in mixed fixture")
                video_port = 0 if answer_mode == "disabled-video" else 22002
                answer += f"m=video {video_port} RTP/AVP 31\r\na=rtpmap:31 H261/90000\r\n"
            reply(connection, headers, address, answer)
            if answer_mode not in ("secure", "disabled-video", "rtp"):
                print(f"Sent incompatible 200 in {answer_mode} mode", flush=True)
                if message(stream)[0] != "ACK":
                    raise RuntimeError("expected ACK to incompatible 200")
                method, headers, _ = message(stream)
                if method != "BYE":
                    raise RuntimeError("expected BYE to release incompatible dialog")
                reply(connection, headers, address)
                print("Incompatible dialog received ACK and BYE")
                return
            if message(stream)[0] != "ACK":
                raise RuntimeError("expected ACK")
            sender = threading.Thread(target=send_tone, args=(media, destination, outgoing, Path("uas.alaw").read_bytes()))
            sender.start()
            try:
                Path("received-uas.alaw").write_bytes(receive_tone(media, destination, incoming))
            finally:
                sender.join()
            method, headers, _ = message(stream)
            if method != "BYE":
                raise RuntimeError("expected BYE")
            reply(connection, headers, address)
            print(f"Call-ID: {headers['call-id']}")
            print(f"PASS: received 200 PCMA packets over {protocol}" if answer_mode == "rtp"
                  else "PASS: authenticated and decrypted 200 PCMA packets over SRTP")


def run_caller(sbc, signaling_port, expect_rejection, offer_mode):
    address = "192.168.56.10"
    target = f"sips:7000@{sbc}:5061"
    call_id = os.urandom(16).hex() + "@" + address
    origin = f"<sips:caller@{address}>;tag=caller"
    contact = f"<sips:caller@{address}:5061>"

    def send(connection, method, uri, destination, sequence, body="", *, branch=None):
        if branch is None:
            branch = os.urandom(12).hex()
        lines = [f"{method} {uri} SIP/2.0", f"Via: SIP/2.0/TLS {address}:5061;branch=z9hG4bK{branch}",
                 f"From: {origin}", f"To: {destination}", f"Call-ID: {call_id}",
                 f"CSeq: {sequence} {method}", f"Contact: {contact}", "Max-Forwards: 70"]
        if body:
            lines.append("Content-Type: application/sdp")
        lines += [f"Content-Length: {len(body)}", "", body]
        connection.sendall("\r\n".join(lines).encode("ascii"))
        return branch

    def final_response(stream, expected="200"):
        status, headers, body = message(stream)
        while status.startswith("1"):
            status, headers, body = message(stream)
        if status != expected:
            raise RuntimeError(f"expected {expected}, received {status}")
        return headers, body

    key = os.urandom(30)
    offer = "\r\n".join(("v=0", f"o=sdes 1 1 IN IP4 {address}", "s=SDES lab",
                         f"c=IN IP4 {address}", "t=0 0", "m=audio 21000 RTP/SAVP 8",
                         "a=rtpmap:8 PCMA/8000", "a=sendrecv",
                         f"a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:{base64.b64encode(key).decode()}", ""))
    if offer_mode in ("plain", "no-key"):
        offer = re.sub(r"^a=crypto:[^\r\n]*\r\n", "", offer, flags=re.M)
        if offer_mode == "plain":
            offer = offer.replace("RTP/SAVP", "RTP/AVP")
    elif offer_mode == "bad-key":
        offer = re.sub(r"inline:[A-Za-z0-9+/=]+", "inline:" + "!" * 40, offer)
    elif offer_mode == "mixed":
        offer += "m=video 21002 RTP/AVP 31\r\na=rtpmap:31 H261/90000\r\n"
    elif offer_mode == "empty":
        offer = ""
    with socket.create_connection((sbc, signaling_port), 10) as connection, \
            connection.makefile("rb") as stream, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as media:
        media.bind((address, 21000))
        media.settimeout(6)
        branch = send(connection, "INVITE", target, f"<{target}>", 1, offer)
        if expect_rejection or offer_mode != "secure":
            headers, _ = final_response(stream, expected="488")
            send(connection, "ACK", target, headers["to"], 1, branch=branch)
            print("PASS: caller received and acknowledged final 488")
            return
        headers, answer = final_response(stream)
        ip = re.search(r"^c=IN IP4 ([0-9.]+)\r?$", answer, re.M)
        port = re.search(r"^m=audio ([1-9][0-9]*) RTP/SAVP 8\r?$", answer, re.M)
        crypto = re.search(r"^a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)", answer, re.M)
        if not ip or ip[1] != sbc or not port or not crypto:
            raise RuntimeError("expected anchored SDES answer")
        destination = sbc, int(port[1])
        incoming = Session(Policy(base64.b64decode(crypto[1], validate=True), Policy.SSRC_ANY_INBOUND))
        outgoing = Session(Policy(key, Policy.SSRC_ANY_OUTBOUND))
        uri = headers["contact"].split("<", 1)[1].split(">", 1)[0]
        send(connection, "ACK", uri, headers["to"], 1)
        sender = threading.Thread(target=send_tone, args=(media, destination, outgoing, Path("uac.alaw").read_bytes()))
        sender.start()
        try:
            Path("received-uac.alaw").write_bytes(receive_tone(media, destination, incoming))
        finally:
            sender.join()
        send(connection, "BYE", uri, headers["to"], 2)
        final_response(stream)
        print(f"Call-ID: {call_id}")
        print("PASS: authenticated and decrypted 200 PCMA packets over SRTP")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    parser.add_argument("signaling_port", type=int)
    parser.add_argument("sbc")
    parser.add_argument("--answer-mode", choices=("plain", "mixed", "no-key", "bad-key", "secure", "disabled-video", "rtp"), default="secure")
    parser.add_argument("--caller", action="store_true")
    parser.add_argument("--expect-rejection", action="store_true")
    parser.add_argument("--offer-mode", choices=("secure", "plain", "no-key", "bad-key", "mixed", "empty"), default="secure")
    args = parser.parse_args()
    if args.caller:
        run_caller(args.sbc, args.signaling_port, args.expect_rejection, args.offer_mode)
    else:
        if args.expect_rejection or args.offer_mode != "secure":
            parser.error("--expect-rejection and --offer-mode require --caller")
        run(args.address, args.signaling_port, args.sbc, args.answer_mode)
