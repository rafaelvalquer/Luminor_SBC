"""IPv4 endpoints shared by the lab launchers and capture readers."""

from ipaddress import IPv4Address
import os
import re


DEFAULTS = {
    "SOAK_SBC_IP": "192.168.56.20",
    "SOAK_UAC_IP": "192.168.56.10",
    "SOAK_BRIDGE_UAS_IP": "192.168.56.30",
    "SOAK_TRANSCODE_UAS_IP": "192.168.56.31",
}
CONFIG_IPS = re.compile(r"(?<![\d.])(?:" + "|".join(map(re.escape, DEFAULTS.values())) + r")(?![\d.])")


def endpoints():
    addresses = {key: str(IPv4Address(os.environ.get(key, fallback)))
                 for key, fallback in DEFAULTS.items()}
    if len(set(addresses.values())) != len(addresses):
        raise ValueError("soak endpoints must have distinct IPv4 addresses")
    return addresses


def render_config(config):
    replacements = dict(zip(DEFAULTS.values(), endpoints().values()))
    return CONFIG_IPS.sub(lambda match: replacements[match[0]], config)


def capture_filter():
    return f"ip.src == {endpoints()['SOAK_SBC_IP']} && udp.dstport >= 31000 && udp.dstport <= 34999"


if __name__ == "__main__":
    print(*endpoints().values())
