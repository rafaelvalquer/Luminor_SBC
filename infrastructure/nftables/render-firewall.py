"""Render an IPv4 signaling and media policy for the standalone SBC."""

import argparse
from ipaddress import IPv4Address, IPv4Network, collapse_addresses
from pathlib import Path


def peer_set(networks):
    merged = list(collapse_addresses(networks))
    if any(network.prefixlen == 0 for network in merged):
        raise ValueError("peer networks cannot authorize every IPv4 address")
    return ", ".join(str(network) for network in merged)


def media_bounds(raw):
    start, dash, end = raw.partition("-")
    low, high = int(start), int(end if dash else start)
    if not 1024 <= low <= high <= 65535 or any(low <= port <= high for port in (2223, 5060, 5061)):
        raise ValueError("media range must avoid the signaling and NG control ports")
    return low, high


def media_range(raw):
    if "-" not in raw:
        raise argparse.ArgumentTypeError("expected a media port range LOW-HIGH")
    try:
        low, high = media_bounds(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    return f"{low}-{high}" if low != high else str(low)


def sip_listener(raw):
    try:
        transport, address, raw_port = raw.split(":")
        ip, port = IPv4Address(address), int(raw_port)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected TRANSPORT:IPv4:PORT") from exc
    if transport not in ("udp", "tcp", "tls") or not 1 <= port <= 65535 or (
        transport == "udp" and port == 2223
    ):
        raise argparse.ArgumentTypeError("invalid SIP listener transport or port")
    return ("tcp" if transport == "tls" else transport), ip, port


def render(bind, sip_peers, media_peers, ports, *, media_bind=None, additional_media_binds=(), sip_listeners=(),
           standard_ports=None):
    media_bind = bind if media_bind is None else media_bind
    media_binds = tuple(dict.fromkeys((media_bind, *additional_media_binds)))
    sip_addresses = {address for _, address, _ in sip_listeners}
    for address in (bind, *media_binds, *sip_addresses):
        if address.is_multicast or address.is_unspecified or address.is_loopback or int(address) == 0xffffffff:
            raise ValueError("bind address must be a non-loopback unicast IPv4 address")
    if sip_listeners and bind not in sip_addresses:
        raise ValueError("the primary bind must have an explicit SIP listener")
    sip = peer_set(sip_peers)
    media = peer_set(media_peers)
    control = ", ".join(str(address) for address in dict.fromkeys(
        (bind, *media_binds, *sorted(sip_addresses), IPv4Address("127.0.0.1"))))
    media_targets = str(media_binds[0])
    if len(media_binds) > 1:
        media_targets = "{ " + ", ".join(map(str, media_binds)) + " }"
    media_ports = ports
    ng_ports = "2223"
    ranges = [media_bounds(ports)]
    if standard_ports is not None:
        primary_low, primary_high = ranges[0]
        standard_low, standard_high = media_bounds(standard_ports)
        if primary_low <= standard_high and standard_low <= primary_high:
            raise ValueError("the primary and Standard RTP ranges overlap")
        ranges.append((standard_low, standard_high))
        if any(low <= 2224 <= high for low, high in ranges):
            raise ValueError("RTP ranges must avoid the Standard NG control port")
        media_ports = f"{{ {ports}, {standard_ports} }}"
        ng_ports = "{ 2223, 2224 }"
    if sip_listeners:
        sip_rules = []
        for transport, address, port in sorted(set(sip_listeners)):
            if transport == "udp":
                if standard_ports is not None and port == 2224:
                    raise ValueError("a SIP listener conflicts with the Standard NG control port")
                if address in media_binds and any(low <= port <= high for low, high in ranges):
                    raise ValueError("a SIP listener conflicts with the UDP media range")
            sip_rules.append(f"        ip daddr {address} {transport} dport {port} ip saddr != @sip_peers counter drop")
        signaling = "\n".join(sip_rules)
    else:
        signaling = (
            f"        ip daddr {bind} udp dport 5060 ip saddr != @sip_peers counter drop\n"
            f"        ip daddr {bind} tcp dport {{ 5060, 5061 }} ip saddr != @sip_peers counter drop"
        )
    return f"""# Managed Luminor SBC policy. Replace this table in a single transaction.
destroy table inet luminor_sbc
table inet luminor_sbc {{
    set sip_peers {{
        type ipv4_addr
        flags interval
        elements = {{ {sip} }}
    }}
    set media_peers {{
        type ipv4_addr
        flags interval
        elements = {{ {media} }}
    }}
    chain input {{
        type filter hook input priority filter; policy accept;
{signaling}
        ip daddr {media_targets} udp dport {media_ports} ip saddr != @media_peers counter drop
        iifname != "lo" ip daddr {{ {control} }} udp dport {ng_ports} counter drop
    }}
}}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", type=IPv4Address, required=True)
    parser.add_argument("--media-bind", type=IPv4Address)
    parser.add_argument("--additional-media-bind", type=IPv4Address, action="append", default=[])
    parser.add_argument("--sip-listener", type=sip_listener, action="append", default=[])
    parser.add_argument("--sip-peer", type=IPv4Network, action="append", required=True)
    parser.add_argument("--media-peer", type=IPv4Network, action="append", required=True)
    parser.add_argument("--media-ports", type=media_range, default="10000-39999")
    parser.add_argument("--standard-media-ports", type=media_range, help="RTP range of the additional Standard relay")
    parser.add_argument("--out", type=Path, required=True, help="new nftables file")
    args = parser.parse_args()
    try:
        rules = render(args.bind, args.sip_peer, args.media_peer, args.media_ports,
                       media_bind=args.media_bind, additional_media_binds=args.additional_media_bind,
                       sip_listeners=args.sip_listener,
                       standard_ports=args.standard_media_ports)
        with args.out.open("x", encoding="utf-8", newline="\n") as output:
            output.write(rules)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")


if __name__ == "__main__":
    main()
