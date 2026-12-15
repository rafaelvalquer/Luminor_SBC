"""Relay the fixed mixed CDR fixture over SSH stdio in a private namespace."""

import argparse
import base64
import binascii
from contextlib import ExitStack
import json
import os
import resource
import selectors
import signal
import socket
import subprocess
import sys


SBC_IP = "192.168.57.20"
GENERATOR_PORTS = {
    "192.168.57.10": 31000,
    "192.168.57.30": 32000,
    "192.168.57.11": 33000,
    "192.168.57.31": 34000,
}
SIP_PORT = 5060
MAX_DATAGRAM = 4096
MAX_FRAME = 5600


def validate_namespace():
    if [name for _, name in socket.if_nameindex()] != ["lo"]:
        raise RuntimeError("SSH fixture requires a namespace with only the loopback interface")
    for family in ("-4", "-6"):
        command = ["ip", family, "route", "show", "table", "all", "default"]
        if subprocess.check_output(command, text=True, timeout=5).strip():
            raise RuntimeError("SSH fixture requires a namespace without default routes")
    result = subprocess.check_output(["ip", "-j", "address", "show", "dev", "lo"], text=True, timeout=5)
    interface, = json.loads(result)
    addresses = {(address["local"], address["prefixlen"]) for address in interface["addr_info"]}
    required = {(address, 32) for address in (SBC_IP, *GENERATOR_PORTS)}
    if "UP" not in interface["flags"] or not required <= addresses:
        raise RuntimeError("SSH fixture requires all five lab aliases as /32 addresses on an active loopback")
    if addresses - required - {("127.0.0.1", 8), ("::1", 128)}:
        raise RuntimeError("SSH fixture requires a loopback dedicated to the lab aliases")


def socket_sets(role, seconds):
    sbc = {(SBC_IP, port) for port in (SIP_PORT, *range(20000, 24000))}
    # SIPp advances by two ports per call. Keep room for RTP/RTCP and bind retries.
    port_count = 8 * seconds + 64
    generator = {
        (address, port)
        for address, start in GENERATOR_PORTS.items()
        for port in (SIP_PORT, *range(start, start + port_count))
    }
    return (sbc, generator) if role == "sbc" else (generator, sbc)


def reserve_descriptors(socket_count):
    needed = socket_count + 16
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard < needed:
        raise RuntimeError(f"SSH fixture needs at least {needed} file descriptors")
    if soft != resource.RLIM_INFINITY and soft < needed:
        resource.setrlimit(resource.RLIMIT_NOFILE, (needed, hard))


def frame_endpoint(value):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("invalid frame endpoint")
    address, port = value
    if not isinstance(address, str) or type(port) is not int:
        raise ValueError("invalid frame endpoint")
    return address, port


def forward_frame(raw, local, sockets):
    if len(raw) > MAX_FRAME:
        raise ValueError("SSH frame exceeds the size limit")
    frame = json.loads(raw)
    if not isinstance(frame, list) or len(frame) != 3:
        raise ValueError("invalid SSH frame")
    source, target = map(frame_endpoint, frame[:2])
    if source not in sockets or target not in local or not isinstance(frame[2], str):
        raise ValueError("SSH frame is outside the fixture tuples")
    try:
        data = base64.b64decode(frame[2], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("invalid SSH frame payload") from exc
    if not 0 < len(data) <= MAX_DATAGRAM:
        raise ValueError("invalid SSH datagram size")
    sockets[source].sendto(data, target)


def relay(role, local, remote):
    outgoing = incoming = 0
    input_fd = sys.stdin.fileno()
    output = sys.stdout.buffer
    buffer = b""
    with ExitStack() as stack:
        monitor = stack.enter_context(selectors.DefaultSelector())
        sockets = {}
        for endpoint in sorted(remote):
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            sock.bind(endpoint)
            sockets[endpoint] = sock
            monitor.register(sock, selectors.EVENT_READ, endpoint)
        monitor.register(input_fd, selectors.EVENT_READ)
        print(f"READY {role}", file=sys.stderr, flush=True)
        while True:
            for key, _ in monitor.select():
                if key.fd != input_fd:
                    data, source = key.fileobj.recvfrom(MAX_DATAGRAM + 1)
                    if source in local and 0 < len(data) <= MAX_DATAGRAM:
                        encoded = base64.b64encode(data).decode("ascii")
                        frame = json.dumps([source, key.data, encoded], separators=(",", ":"))
                        output.write(frame.encode("ascii") + b"\n")
                        output.flush()
                        outgoing += 1
                    continue

                chunk = os.read(input_fd, 65536)
                if not chunk:
                    if buffer:
                        raise ValueError("incomplete SSH frame at EOF")
                    print(f"PACKETS {role} {outgoing} {incoming}", file=sys.stderr, flush=True)
                    return
                *frames, buffer = (buffer + chunk).split(b"\n")
                for raw in frames:
                    forward_frame(raw, local, sockets)
                    incoming += 1
                if len(buffer) > MAX_FRAME:
                    raise ValueError("SSH frame exceeds the size limit")


def deadline_reached(_signal, _frame):
    raise TimeoutError("SSH fixture exceeded its deadline")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("sbc", "generator"))
    parser.add_argument("seconds", type=int)
    args = parser.parse_args()
    if not 10 <= args.seconds <= 60:
        parser.error("seconds must be between 10 and 60")
    try:
        signal.signal(signal.SIGALRM, deadline_reached)
        signal.alarm(args.seconds + 90)
        validate_namespace()
        local, remote = socket_sets(args.role, args.seconds)
        reserve_descriptors(len(remote))
        relay(args.role, local, remote)
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"ERROR {args.role}: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        signal.alarm(0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
