"""Validação da topologia local do canário Bridge P5."""

import json
import os
from pathlib import Path
import socket
import struct
import subprocess


def ip(prefix, *args):
    result = subprocess.run([*prefix, "ip", "-j", *args], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def inspect(prefix, device, expected_addresses):
    links = {row["ifname"]: row for row in ip(prefix, "-d", "addr", "show")}
    if links.keys() != {"lo", device} or "UP" not in links["lo"]["flags"]:
        raise ValueError(f"esperado apenas loopback ativo e {device}")
    link = links[device]
    if link.get("linkinfo", {}).get("info_kind") != "veth" or "UP" not in link["flags"]:
        raise ValueError(f"{device} deve ser veth ativo")
    addresses = {row["local"] for row in link["addr_info"] if row["family"] == "inet"}
    if addresses != expected_addresses:
        raise ValueError(f"endereços inesperados em {device}: {addresses}")
    for family in ("-4", "-6"):
        if ip(prefix, family, "route", "show", "table", "all", "default"):
            raise ValueError(f"rota padrão inesperada em {device}")
    return link


def namespace_id(fd):
    # Linux UAPI rtnetlink RTM_GETNSID, NLM_F_REQUEST e NETNSA_FD.
    header = struct.Struct("=IHHII")
    message = bytes(4) + struct.pack("=HHi", 8, 3, fd)
    request = header.pack(header.size + len(message), 90, 1, 1, 0)
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE) as netlink:
        netlink.settimeout(2)
        netlink.bind((0, 0))
        netlink.sendto(request + message, (0, 0))
        reply, sender = netlink.recvfrom(4096)
    if len(reply) < header.size:
        raise ValueError("resposta RTM_GETNSID incompleta")
    length, response_type, _, sequence, _ = header.unpack_from(reply)
    if (sender != (0, 0) or response_type != 88 or sequence != 1
            or length > len(reply) or length < header.size + 4):
        raise ValueError("kernel sem identificação verificável do namespace veth")
    offset = header.size + 4
    while offset + 4 <= length:
        size, kind = struct.unpack_from("=HH", reply, offset)
        if size < 4 or offset + size > length:
            break
        if kind == 1 and size == 8:  # NETNSA_NSID
            nsid, = struct.unpack_from("=i", reply, offset + 4)
            if nsid >= 0:
                return nsid
        offset += (size + 3) & ~3
    raise ValueError("namespace do gerador sem NSID atribuído no SBC")


def validate(namespace, shards):
    fd = namespace.fileno()
    pin = Path(f"/proc/{os.getpid()}/fd/{fd}")
    if pin.samefile("/proc/self/ns/net"):
        raise ValueError("o gerador deve estar em outro namespace de rede")
    prefix = ["nsenter", f"--net={pin}", "--"]
    local = inspect([], "sbcv", {"192.168.56.20"})
    remote = inspect(prefix, "genv", {address for shard in shards for address in (shard.uac_ip, shard.uas_ip)})
    if (local.get("link_index") != remote["ifindex"] or remote.get("link_index") != local["ifindex"]
            or local.get("link_netnsid") != namespace_id(fd)):
        raise ValueError("sbcv e genv devem formar um par veth entre namespaces")
    return prefix
