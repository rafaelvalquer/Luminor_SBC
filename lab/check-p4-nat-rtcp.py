#!/usr/bin/env python3
"""Prova RTCP bidirecional por um relay SIP já ativo no canário NAT P4."""
import argparse
import json
import socket
import struct
import subprocess
import sys
from pathlib import Path

from rtpengine_ng import exchange


FRAME = struct.Struct("!BBHI")
CLIENT_IP = "10.61.0.2"
TRUNK_IP = "192.168.56.30"
SBC_IP = "192.168.56.20"


def report(ssrc):
    return FRAME.pack(0x80, 201, 1, ssrc)


def check_receive(endpoint, port, ssrc):
    packet, source = endpoint.recvfrom(2048)
    if source != (SBC_IP, port) or packet != report(ssrc):
        raise ValueError(f"RTCP divergente: origem {source}, porta esperada {port}")


def client(relay_port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as endpoint:
        endpoint.settimeout(1)
        endpoint.bind((CLIENT_IP, 21001))
        endpoint.sendto(report(0x4C4E4101), (SBC_IP, relay_port))
        check_receive(endpoint, relay_port, 0x4C4E4102)


def relay_ports(ng_port, call_id):
    response = exchange({"command": "query", "call-id": call_id}, port=ng_port)
    if response.get("result") != "ok":
        raise ValueError("Sessão P4 indisponível para RTCP")
    ports = {}
    for tag in response["tags"].values():
        for media in tag.get("medias", []):
            for stream in media.get("streams", []):
                advertised = stream.get("advertised endpoint", {})
                address = advertised.get("address")
                if "RTCP" not in stream.get("flags", []) or address not in (CLIENT_IP, TRUNK_IP):
                    continue
                if address in ports:
                    raise ValueError(f"Mais de um relay RTCP para {address}")
                ports[address] = stream["local port"]
    minimum = 30000 + 100 * (ng_port - 22230)
    if ports.keys() != {CLIENT_IP, TRUNK_IP} or len(set(ports.values())) != 2 or any(
        not minimum <= port < minimum + 100 or port % 2 != 1 for port in ports.values()
    ):
        raise ValueError(f"Relays RTCP fora da faixa do set: {ports}")
    return ports


def check(client_pid, ng_port, call_id):
    ports = relay_ports(ng_port, call_id)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as endpoint:
        endpoint.settimeout(1)
        endpoint.bind((TRUNK_IP, 22001))
        command = ["nsenter", "--target", str(client_pid), "--net", "--",
                   sys.executable, "-B", str(Path(__file__).resolve()), "client", str(ports[CLIENT_IP])]
        with subprocess.Popen(command) as peer:
            try:
                check_receive(endpoint, ports[TRUNK_IP], 0x4C4E4101)
                endpoint.sendto(report(0x4C4E4102), (SBC_IP, ports[TRUNK_IP]))
                if peer.wait(timeout=2):
                    raise ValueError("PBX atrás de NAT não recebeu o relatório RTCP")
            finally:
                if peer.poll() is None:
                    peer.terminate()
    return {"status": "PASS", "ng_port": ng_port, "relay_ports": ports, "directions": 2}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="role", required=True)
    commands.add_parser("client").add_argument("relay_port", type=int)
    probe = commands.add_parser("check")
    probe.add_argument("client_pid", type=int)
    probe.add_argument("ng_port", type=int, choices=(22230, 22231))
    probe.add_argument("call_id")
    args = parser.parse_args()
    if args.role == "client":
        client(args.relay_port)
    else:
        print(json.dumps(check(args.client_pid, args.ng_port, args.call_id), indent=2))


if __name__ == "__main__":
    main()
