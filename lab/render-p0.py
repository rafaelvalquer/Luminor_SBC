"""Render the P0 engine configuration for three private IPv4 addresses."""

import argparse
import re
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PRIVATE_NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
DEFAULT_ADDRESSES = {
    "192.168.56.10": "uac",
    "192.168.56.20": "sbc",
    "192.168.56.30": "uas",
}
ADDRESS_PATTERN = re.compile(r"(?<![\d.])(?:192\.168\.56\.(?:10|20|30))(?![\d.])")
ENGINE_TEMPLATES = {
    "opensips.cfg": ROOT / "engines/opensips/templates/p0.cfg",
    "rtpengine.conf": ROOT / "engines/rtpengine/templates/p0.conf",
}
PCMA_RELAY = '$rtp_relay = "replace-origin replace-session-connection";'
G729_RELAY = '$rtp_relay = "replace-origin replace-session-connection codec-mask-PCMA codec-transcode-G729";'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for role in DEFAULT_ADDRESSES.values():
        parser.add_argument(f"--{role}", required=True, type=IPv4Address)
    parser.add_argument("--out", required=True, type=Path, help="new directory for generated files")
    parser.add_argument("--media", choices=("pcma", "g729"), default="pcma")
    parser.add_argument("--max-media-sessions", type=int, help="RTPengine concurrent-session limit")
    parser.add_argument("--rtp-timeout", type=int, help="RTPengine active stream timeout in seconds")
    parser.add_argument("--silent-timeout", type=int, help="RTPengine inactive stream timeout in seconds")
    parser.add_argument("--offer-timeout", type=int, help="RTPengine unanswered offer timeout in seconds")
    args = parser.parse_args()
    addresses = {role: getattr(args, role) for role in DEFAULT_ADDRESSES.values()}
    if len(set(addresses.values())) != len(addresses):
        parser.error("UAC, SBC and UAS addresses must be distinct")
    for role, address in addresses.items():
        if not any(address in network for network in PRIVATE_NETWORKS):
            parser.error(f"{role.upper()} address must be in an RFC 1918 private network")
    media_settings = {
        "max-sessions": args.max_media_sessions,
        "timeout": args.rtp_timeout,
        "silent-timeout": args.silent_timeout,
        "offer-timeout": args.offer_timeout,
    }
    for option, value in media_settings.items():
        if value is not None and not 1 <= value <= 86400:
            parser.error(f"{option} must be between 1 and 86400")

    def substitute(match):
        return str(addresses[DEFAULT_ADDRESSES[match.group()]])

    try:
        files = {
            name: ADDRESS_PATTERN.sub(substitute, template.read_text(encoding="utf-8"))
            for name, template in ENGINE_TEMPLATES.items()
        }
        if args.media == "g729":
            opensips = files["opensips.cfg"]
            if opensips.count(PCMA_RELAY) != 1:
                raise ValueError("could not identify the caller media policy in the OpenSIPS template")
            files["opensips.cfg"] = opensips.replace(PCMA_RELAY, G729_RELAY, 1)
        for option, value in media_settings.items():
            if value is not None:
                files["rtpengine.conf"] += f"\n{option} = {value}\n"
        files["topology.env"] = "".join(f"P0_{role.upper()}={address}\n" for role, address in addresses.items())
        files["topology.env"] += f"P0_MEDIA={args.media}\n"
        args.out.mkdir()
        for name, content in files.items():
            with (args.out / name).open("x", encoding="utf-8", newline="\n") as output:
                output.write(content)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")
    print(f"Generated opensips.cfg, rtpengine.conf and topology.env in {args.out}")


if __name__ == "__main__":
    main()
