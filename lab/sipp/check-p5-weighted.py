"""Compare the weighted simulation with real outbound INVITEs in the isolated P5 lab."""

from collections import Counter
from contextlib import ExitStack
import json
import select
import socket
import subprocess
import sys


def receive_invite(sockets):
    while True:
        ready, _, _ = select.select(sockets, [], [], 2)
        if not ready:
            raise RuntimeError("no outbound INVITE")
        endpoint = ready[0]
        raw, peer = endpoint.recvfrom(8192)
        text = raw.decode("ascii")
        if text.startswith("INVITE "):
            return endpoint, text.split("\r\n"), peer


def main():
    compiler, profile = sys.argv[1:]
    counts = Counter()
    with ExitStack() as stack:
        caller, primary, secondary = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                                      for _ in range(3)]
        for endpoint, octet in zip((caller, primary, secondary), (10, 30, 31)):
            endpoint.bind((f"192.168.56.{octet}", 5060))
            endpoint.settimeout(2)
        caller.connect(("192.168.56.20", 5060))
        for index in range(32):
            call_id = f"weighted-{index}@192.168.56.10"
            selected = json.loads(subprocess.check_output(
                [sys.executable, compiler, profile, "--simulate", "pbx", "7600", "--call-id", call_id]
            ))["selected"]
            target = primary if selected["outbound"] == "operator_a" else secondary
            via = f"Via: SIP/2.0/UDP 192.168.56.10:5060;branch=z9hG4bK-weight-{index}"
            source = f"From: <sip:lab@192.168.56.10>;tag=weight-{index}"
            destination = "To: <sip:7600@192.168.56.20>"
            caller.send((f"INVITE sip:7600@192.168.56.20:5060 SIP/2.0\r\n{via}\r\n{source}\r\n{destination}\r\n"
                         f"Call-ID: {call_id}\r\nCSeq: 1 INVITE\r\nMax-Forwards: 70\r\n"
                         "Contact: <sip:lab@192.168.56.10:5060>\r\nContent-Length: 0\r\n\r\n").encode("ascii"))
            endpoint, egress, peer = receive_invite((primary, secondary))
            if endpoint != target or egress[0] != f"INVITE {selected['uri']} SIP/2.0":
                raise RuntimeError(f"{call_id} expected {selected['uri']}, observed {egress[0]}")
            headers = {line.split(":", 1)[0].lower(): line for line in egress[1:] if ":" in line}
            reply = ["SIP/2.0 486 Busy Here", headers["via"], headers["from"], headers["to"] + ";tag=busy",
                     headers["call-id"], headers["cseq"], "Content-Length: 0", "", ""]
            endpoint.sendto("\r\n".join(reply).encode("ascii"), peer)
            while True:
                response = caller.recv(8192).decode("ascii").split("\r\n")
                if not response[0].startswith("SIP/2.0 1") and f"Call-ID: {call_id}" in response:
                    break
            if not response[0].startswith("SIP/2.0 486 "):
                raise RuntimeError(f"expected 486, received {response[0]}")
            tagged_to = next(line for line in response if line.lower().startswith("to:"))
            caller.send((f"ACK sip:7600@192.168.56.20:5060 SIP/2.0\r\n{via}\r\n{source}\r\n{tagged_to}\r\n"
                         f"Call-ID: {call_id}\r\nCSeq: 1 ACK\r\nMax-Forwards: 70\r\n"
                         "Content-Length: 0\r\n\r\n").encode("ascii"))
            counts[selected["outbound"]] += 1
    if not counts["operator_a"] or counts["operator_b"] <= counts["operator_a"]:
        raise RuntimeError(f"unexpected weighted distribution: {counts}")
    print(f"32 INVITEs matched simulation: {dict(counts)}")


if __name__ == "__main__":
    main()
