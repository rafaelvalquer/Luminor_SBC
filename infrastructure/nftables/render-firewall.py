"""Render an IPv4 signaling and media policy for the standalone SBC."""

import argparse
from ipaddress import IPv4Address, IPv4Network, collapse_addresses
from pathlib import Path


def peer_set(networks):
    merged = list(collapse_addresses(networks))
    if any(network.prefixlen == 0 for network in merged):
        raise ValueError("peer networks cannot authorize every IPv4 address")
    return ", ".join(str(network) for network in merged)


def media_range(raw):
    try:
        low, high = map(int, raw.split("-"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a media port range LOW-HIGH") from exc
    if not 1024 <= low <= high <= 65535 or any(low <= port <= high for port in (2223, 5060, 5061)):
        raise argparse.ArgumentTypeError("media range must avoid the signaling and NG control ports")
    return f"{low}-{high}" if low != high else str(low)


def render(bind, sip_peers, media_peers, ports):
    if bind.is_multicast or bind.is_unspecified or bind.is_loopback or int(bind) == 0xffffffff:
        raise ValueError("bind address must be a non-loopback unicast IPv4 address")
    sip = peer_set(sip_peers)
    media = peer_set(media_peers)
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
        ip daddr {bind} udp dport 5060 ip saddr != @sip_peers counter drop
        ip daddr {bind} tcp dport {{ 5060, 5061 }} ip saddr != @sip_peers counter drop
        ip daddr {bind} udp dport {ports} ip saddr != @media_peers counter drop
        iifname != "lo" ip daddr {{ {bind}, 127.0.0.1 }} udp dport 2223 counter drop
    }}
}}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", type=IPv4Address, required=True)
    parser.add_argument("--sip-peer", type=IPv4Network, action="append", required=True)
    parser.add_argument("--media-peer", type=IPv4Network, action="append", required=True)
    parser.add_argument("--media-ports", type=media_range, default="10000-39999")
    parser.add_argument("--out", type=Path, required=True, help="new nftables file")
    args = parser.parse_args()
    try:
        rules = render(args.bind, args.sip_peer, args.media_peer, args.media_ports)
        with args.out.open("x", encoding="utf-8", newline="\n") as output:
            output.write(rules)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")


if __name__ == "__main__":
    main()
