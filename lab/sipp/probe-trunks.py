"""Loopback SIP endpoints for the OPTIONS routing regression."""

import argparse
from contextlib import ExitStack
import hashlib
from pathlib import Path
import selectors
import socket
import uuid


def serve(directory):
    with ExitStack() as stack:
        selector = stack.enter_context(selectors.DefaultSelector())
        for address in ("192.168.56.30", "192.168.56.31"):
            endpoint = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            endpoint.bind((address, 5060))
            selector.register(endpoint, selectors.EVENT_READ, address)
        while True:
            for event, _ in selector.select():
                endpoint, address = event.fileobj, event.data
                datagram, remote = endpoint.recvfrom(8192)
                start, *fields = datagram.decode("ascii").split("\r\n")
                assert remote[0] == "192.168.56.20"
                headers = dict(line.split(": ", 1) for line in fields if ": " in line)
                if start.startswith("OPTIONS "):
                    if (directory / "silence-all").is_file() or (
                            address.endswith(".30") and not (directory / "respond").is_file()):
                        continue
                    status = "200 OK"
                elif start.startswith("INVITE "):
                    case = next(name for name in ("retry", "during", "recovered", "unavailable")
                                if f"case-{name}" in headers["From"])
                    print(f"INVITE {case} {address}")
                    status = ("503 Service Unavailable" if address.endswith(".30") and (directory / "retry").is_file()
                              else "486 Busy Here")
                else:
                    continue
                reply = [f"SIP/2.0 {status}", f"Via: {headers['Via']}", f"From: {headers['From']}",
                         f"To: {headers['To']};tag=probe", f"Call-ID: {headers['Call-ID']}",
                         f"CSeq: {headers['CSeq']}", "Content-Length: 0", "", ""]
                endpoint.sendto("\r\n".join(reply).encode("ascii"), remote)


def invite(case):
    identifier = uuid.uuid4().hex
    # Use the first slot when both equal-weight members are available.
    while int(hashlib.md5(f"{identifier}@192.168.56.10".encode()).hexdigest()[:7], 16) % 2:
        identifier = uuid.uuid4().hex
    uri = "sip:7000@192.168.56.20:5060"
    from_header = f"From: <sip:case-{case}@192.168.56.10>;tag={identifier}"
    via = f"Via: SIP/2.0/UDP 192.168.56.10:5060;branch=z9hG4bK{identifier};rport"
    call_id = f"Call-ID: {identifier}@192.168.56.10"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller:
        caller.bind(("192.168.56.10", 5060))
        caller.connect(("192.168.56.20", 5060))
        caller.settimeout(5)
        fields = [f"INVITE {uri} SIP/2.0", via, from_header, f"To: <{uri}>", call_id,
                  "CSeq: 1 INVITE", "Contact: <sip:caller@192.168.56.10:5060>", "Max-Forwards: 70",
                  "Content-Length: 0", "", ""]
        caller.send("\r\n".join(fields).encode("ascii"))
        while True:
            reply = caller.recv(8192).decode("ascii").split("\r\n")
            if not reply[0].startswith("SIP/2.0 1"):
                break
        expected = "503" if case == "unavailable" else "486"
        assert reply[0].startswith(f"SIP/2.0 {expected} "), reply[0]
        to_header = next(line for line in reply if line.startswith("To:"))
        fields = [f"ACK {uri} SIP/2.0", via, from_header, to_header, call_id, "CSeq: 1 ACK",
                  "Max-Forwards: 70", "Content-Length: 0", "", ""]
        caller.send("\r\n".join(fields).encode("ascii"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("serve", "invite"))
    parser.add_argument("value")
    args = parser.parse_args()
    if args.mode == "serve":
        serve(Path(args.value))
    else:
        invite(args.value)
