#!/usr/bin/env python3
"""Receive the primary trunk's initial INVITE, then close before a SIP reply."""

import argparse
import socket


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("port", nargs="?", type=int, choices=(5060, 5071), default=5060)
args = parser.parse_args()

with socket.create_server(("192.168.56.30", args.port)) as server:
    server.settimeout(15)
    with server.accept()[0] as connection:
        connection.settimeout(5)
        with connection.makefile("rb") as stream:
            request = stream.readline()
            assert request.startswith(b"INVITE "), request
            length = None
            while (line := stream.readline()) != b"\r\n":
                assert line, "incomplete SIP headers"
                name, _, value = line.partition(b":")
                if name.lower() in (b"content-length", b"l"):
                    length = int(value.strip())
            assert length is not None and len(stream.read(length)) == length, "incomplete SIP body"
        connection.shutdown(socket.SHUT_WR)
        print("Received the complete INVITE and closed TCP before sending SIP")
