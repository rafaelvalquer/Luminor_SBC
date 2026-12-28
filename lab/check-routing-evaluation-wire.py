"""Verify r3 facts against SIP in the existing loopback-only routing lab."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
from pathlib import Path
import selectors
import socket
import sys
from threading import Event
import time
from uuid import uuid4


def peers(stopping, observed):
    with ExitStack() as stack:
        selector = stack.enter_context(selectors.DefaultSelector())
        for octet in (30, 31, 32):
            address = f"192.168.56.{octet}"
            endpoint = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            endpoint.bind((address, 5060))
            selector.register(endpoint, selectors.EVENT_READ, address)
        while not stopping.is_set():
            for key, _ in selector.select(.1):
                data, remote = key.fileobj.recvfrom(8192)
                assert remote[0] == "192.168.56.20"
                start, *fields = data.decode("ascii").split("\r\n")
                method, uri, _ = start.split()
                if method not in ("OPTIONS", "INVITE"):
                    continue
                if method == "OPTIONS":
                    status = "503 Service Unavailable" if key.data.endswith(".32") else "200 OK"
                else:
                    observed.append((key.data, uri))
                    status = "503 Service Unavailable" if uri == "sip:9220403031@192.168.56.30:5060" else "486 Busy Here"
                headers = dict(line.split(": ", 1) for line in fields if ": " in line)
                to = headers["To"]
                if ";tag=" not in to:
                    to += ";tag=r3-peer"
                response = [f"SIP/2.0 {status}", f'Via: {headers["Via"]}', f'From: {headers["From"]}',
                            f"To: {to}", f'Call-ID: {headers["Call-ID"]}', f'CSeq: {headers["CSeq"]}',
                            "Content-Length: 0", "", ""]
                key.fileobj.sendto("\r\n".join(response).encode("ascii"), remote)


def call(number, with_sdp):
    identity = uuid4().hex
    uri = f"sip:{number}@192.168.56.20:5060"
    via = f"Via: SIP/2.0/UDP 192.168.56.10:5060;branch=z9hG4bK{identity};rport"
    source = f"From: <sip:6000@192.168.56.10>;tag={identity}"
    call_id = f"Call-ID: {identity}@192.168.56.10"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller:
        caller.bind(("192.168.56.10", 5060))
        caller.connect(("192.168.56.20", 5060))
        caller.settimeout(5)
        invite = [f"INVITE {uri} SIP/2.0", via, source, f"To: <{uri}>", call_id,
                  "CSeq: 1 INVITE", "Contact: <sip:6000@192.168.56.10:5060>", "Max-Forwards: 70"]
        body = ""
        if with_sdp:
            body = ("v=0\r\no=fixture 1 1 IN IP4 192.168.56.10\r\ns=routing\r\n"
                    "c=IN IP4 192.168.56.10\r\nt=0 0\r\nm=audio 40000 RTP/AVP 8\r\n"
                    "a=rtpmap:8 PCMA/8000\r\n")
            invite.append("Content-Type: application/sdp")
        invite.extend((f"Content-Length: {len(body)}", "", body))
        caller.send("\r\n".join(invite).encode("ascii"))
        while True:
            reply = caller.recv(8192).decode("ascii").split("\r\n")
            if not reply[0].startswith("SIP/2.0 1"):
                break
        assert reply[0].startswith("SIP/2.0 486 "), reply[0]
        target = next(line for line in reply if line.startswith("To:"))
        ack = [f"ACK {uri} SIP/2.0", via, source, target, call_id,
               "CSeq: 1 ACK", "Max-Forwards: 70", "Content-Length: 0", "", ""]
        caller.send("\r\n".join(ack).encode("ascii"))


def wait_for(check, worker, message):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        if worker.done():
            worker.result()
        value = check()
        if value:
            return value
        time.sleep(.1)
    raise AssertionError(message)


def main():
    assert {name for _, name in socket.if_nameindex()} == {"lo"}
    log, journal = map(Path, sys.argv[1:3])
    assert sys.argv[3:] in ([], ["--with-sdp"])
    with_sdp = bool(sys.argv[3:])
    stop = Event()
    observed = []
    with ThreadPoolExecutor(max_workers=1) as executor:
        worker = executor.submit(peers, stop, observed)
        try:
            markers = ("operator_a up (200)", "operator_b up (200)", "operator_c down (503)")
            wait_for(lambda: all(marker in log.read_text(errors="replace") for marker in markers),
                     worker, "unexpected OPTIONS availability")

            def rows():
                return [line.split("|") for line in journal.read_text().splitlines()
                        if line.startswith(("r2|", "r3|"))]

            call("220", with_sdp)
            wait_for(lambda: len(rows()) == 1, worker, "missing first r3 attempt")
            call("22040303", with_sdp)
            short, first, retry = wait_for(lambda: rows() if len(rows()) == 3 else None,
                                           worker, "missing r3 and r2 failover attempts")
            assert observed == [
                ("192.168.56.30", "sip:92201@192.168.56.30:5060"),
                ("192.168.56.30", "sip:9220403031@192.168.56.30:5060"),
                ("192.168.56.31", "sip:80303@192.168.56.31:5060"),
            ], observed
            assert short[0] == first[0] == "r3" and retry[0] == "r2"
            assert short[4] == first[4] == "1" and retry[4] == "2"
            assert short[3] != first[3] and first[3] == retry[3]
            assert short[16] == first[16] == "operator_a" and retry[16] == "operator_b"
            assert retry[15] == "503" and len(retry) == 18
            assert set(short[18].split(" ")) == {"operator_b:number_policy", "operator_c:probe_ineligible"}
            assert first[18] == "operator_c:probe_ineligible"
            admissions = {"rate:trunk", "rate:route_group", "rate:direction", "rate:global",
                          "session:trunk", "session:ip_group", "session:route_group", "session:direction"}
            assert set(short[19].split(" ")) == set(first[19].split(" ")) == admissions, (short[19], first[19])
            print(json.dumps({"outbound": observed, "first_exclusions": short[18].split(" "),
                              "admission": short[19].split(" "), "retry_sip": int(retry[15])}, sort_keys=True))
        finally:
            stop.set()
        worker.result()


if __name__ == "__main__":
    main()
