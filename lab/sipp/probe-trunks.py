"""Loopback SIP endpoints for the OPTIONS routing regression."""

import argparse
import asyncio
from contextlib import ExitStack
import hashlib
from pathlib import Path
import selectors
import socket
import ssl
import uuid


def serve(directory, routing_v2=False):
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
                    if routing_v2:
                        # The B2BUA supplies its own From tag. Label the observation by the fixture's probe state.
                        if (directory / "silence-all").is_file():
                            case = "unavailable"
                        else:
                            case = "recovered" if (directory / "respond").is_file() else "during"
                    else:
                        case = next(name for name in ("retry", "during", "recovered", "unavailable")
                                    if f"case-{name}" in headers["From"])
                    print(f"INVITE {case} {address}")
                    print(f"RURI {case} {start.split()[1]}")
                    status = ("503 Service Unavailable" if address.endswith(".30") and (directory / "retry").is_file()
                              else "486 Busy Here")
                else:
                    continue
                reply = [f"SIP/2.0 {status}", f"Via: {headers['Via']}", f"From: {headers['From']}",
                         f"To: {headers['To']};tag=probe", f"Call-ID: {headers['Call-ID']}",
                         f"CSeq: {headers['CSeq']}", "Content-Length: 0", "", ""]
                endpoint.sendto("\r\n".join(reply).encode("ascii"), remote)


async def serve_stream(directory, transport):
    context = None
    port = 5060
    if transport == "tls":
        pki = directory / "pki"
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH, cafile=str(pki / "ca.pem"))
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_cert_chain(pki / "uas.pem", pki / "uas-key.pem")
        port = 5061

    async def respond(reader, writer):
        try:
            assert writer.get_extra_info("peername")[0] == "192.168.56.20"
            while True:
                packet = await reader.readuntil(b"\r\n\r\n")
                start, *fields = packet.decode("ascii").split("\r\n")
                assert start.startswith("OPTIONS "), start
                headers = dict(line.split(": ", 1) for line in fields if ": " in line)
                assert headers["Content-Length"] == "0"
                if not (directory / "respond").is_file():
                    continue
                reply = ["SIP/2.0 200 OK", f"Via: {headers['Via']}", f"From: {headers['From']}",
                         f"To: {headers['To']};tag=probe", f"Call-ID: {headers['Call-ID']}",
                         f"CSeq: {headers['CSeq']}", "Content-Length: 0", "", ""]
                writer.write("\r\n".join(reply).encode("ascii"))
                await writer.drain()
                tls = writer.get_extra_info("ssl_object")
                print(f"OPTIONS 200 over {tls.version() if tls else 'TCP'}")
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    async with await asyncio.start_server(respond, "192.168.56.30", port, ssl=context):
        await asyncio.Future()

def invite(case, caller_user=None):
    identifier = uuid.uuid4().hex
    # Use the first slot when both equal-weight members are available.
    while int(hashlib.md5(f"{identifier}@192.168.56.10".encode()).hexdigest()[:7], 16) % 2:
        identifier = uuid.uuid4().hex
    uri = "sip:7000@192.168.56.20:5060"
    caller_user = caller_user or f"case-{case}"
    from_header = f"From: <sip:{caller_user}@192.168.56.10>;tag={identifier}"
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
    parser.add_argument("--transport", choices=("udp", "tcp", "tls"), default="udp")
    parser.add_argument("--routing-v2", action="store_true")
    args = parser.parse_args()
    if args.mode == "serve":
        if args.transport == "udp":
            serve(Path(args.value), args.routing_v2)
        else:
            asyncio.run(serve_stream(Path(args.value), args.transport))
    else:
        invite(args.value)
