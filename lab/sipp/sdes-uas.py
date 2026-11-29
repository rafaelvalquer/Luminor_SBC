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
    return start.split()[0], headers, stream.read(int(headers.get("content-length", "0"))).decode("ascii")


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
        media.sendto(session.protect(header + samples[start_sample:start_sample + 160]), destination)
        time.sleep(max(0, start + (index + 1) / 50 - time.monotonic()))


def receive_tone(media, destination, session):
    packets = {}
    while len(packets) < 200:
        encrypted, source = media.recvfrom(2048)
        if source != destination:
            raise RuntimeError(f"unexpected SRTP source {source}")
        packet = session.unprotect(encrypted)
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
            port = re.search(r"^m=audio ([0-9]+) RTP/SAVP 8\r?$", offer, re.M)
            inbound = re.search(r"^a=crypto:(\d+) AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)", offer, re.M)
            if not ip or ip[1] != sbc or not port or not inbound:
                raise RuntimeError("expected anchored PCMA SDES offer")
            destination = sbc, int(port[1])
            key = os.urandom(30)
            incoming = Session(Policy(base64.b64decode(inbound[2]), Policy.SSRC_ANY_INBOUND))
            outgoing = Session(Policy(key, Policy.SSRC_ANY_OUTBOUND))
            if answer_mode == "plain":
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
            if answer_mode not in ("secure", "disabled-video"):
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
            print("PASS: authenticated and decrypted 200 PCMA packets over SRTP")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    parser.add_argument("signaling_port", type=int)
    parser.add_argument("sbc")
    parser.add_argument("--answer-mode", choices=("plain", "mixed", "no-key", "bad-key", "secure", "disabled-video"), default="secure")
    args = parser.parse_args()
    run(args.address, args.signaling_port, args.sbc, args.answer_mode)
