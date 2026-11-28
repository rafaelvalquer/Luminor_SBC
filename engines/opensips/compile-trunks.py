"""Compile a private UDP trunk profile into the OpenSIPS B2BUA lab config."""

import argparse
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re


TEMPLATE = Path(__file__).resolve().parent / "templates" / "p0.cfg"
PRIVATE_NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def require_fields(data, required):
    if not isinstance(data, dict) or set(data) != set(required):
        raise ValueError(f"expected exactly these fields: {', '.join(required)}")


def address(value):
    if not isinstance(value, str):
        raise ValueError("expected a private IPv4 string")
    ip = IPv4Address(value)
    if not any(ip in network for network in PRIVATE_NETWORKS):
        raise ValueError(f"{ip} is outside the private laboratory networks")
    return str(ip)


def read_trunks(rows, listener):
    if not isinstance(rows, list) or not rows:
        raise ValueError("trunks must be a non-empty list")
    trunks = {}
    inbound = set()
    outbound = set()
    for row in rows:
        require_fields(row, ("id", "direction", "address", "port"))
        name = row["id"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name) or name in trunks:
            raise ValueError("trunk IDs must be unique lowercase identifiers")
        ip = address(row["address"])
        port = row["port"]
        direction = row["direction"]
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError(f"{name}: expected an unprivileged UDP port")
        if ip == listener:
            raise ValueError(f"{name}: trunk address overlaps the SBC listener")
        if direction == "inbound":
            if ip in inbound:
                raise ValueError(f"{name}: duplicate inbound source address")
            inbound.add(ip)
        elif direction == "outbound":
            outbound.add(ip)
        else:
            raise ValueError(f"{name}: direction must be inbound or outbound")
        trunks[name] = (direction, ip, port)
    if inbound & outbound:
        raise ValueError("inbound and outbound addresses overlap")
    return trunks


def render_routes(rows, trunks, listener):
    if not isinstance(rows, list) or not rows:
        raise ValueError("routes must be a non-empty list")
    routes = {}
    for row in rows:
        require_fields(row, ("inbound", "outbound", "number"))
        source, destination, number = (row[key] for key in ("inbound", "outbound", "number"))
        if not isinstance(source, str) or source not in trunks or trunks[source][0] != "inbound":
            raise ValueError("route must reference a configured inbound trunk")
        if not isinstance(destination, str) or destination not in trunks or trunks[destination][0] != "outbound":
            raise ValueError("route must reference a configured outbound trunk")
        if not isinstance(number, str) or not re.fullmatch(r"[0-9]{1,20}", number):
            raise ValueError("route number must contain 1–20 ASCII digits")
        key = (source, number)
        if key in routes:
            raise ValueError(f"duplicate route for {source} and {number}")
        _, ip, port = trunks[destination]
        routes[key] = f"sip:{number}@{ip}:{port}"

    lines = [f'if ($rd != "{listener}") {{',
             '    send_reply(404, "Unknown Trunk Destination");', "    exit;", "}",
             "t_check_trans();",
             "if (is_maxfwd_lt(1)) {",
             '    send_reply(483, "Too Many Hops");', "    exit;", "}",
             "if ($retcode == -3) {",
             '    send_reply(400, "Invalid Max-Forwards");', "    exit;", "}"]
    for index, ((source, number), uri) in enumerate(sorted(routes.items())):
        qualifier = "if" if index == 0 else "else if"
        lines.extend(
            [f'{qualifier} ($var(ingress_trunk) == "{source}" && $rU == "{number}") {{',
             f'    $ru = "{uri}";', "}"]
        )
    lines.extend(["else {", '    send_reply(404, "Unknown Trunk Destination");', "    exit;", "}"])
    return lines


def replace_policy(config, label, lines):
    start = f"    # BEGIN {label} policy\n"
    end = f"    # END {label} policy\n"
    before, marker, remaining = config.partition(start)
    _, closing, after = remaining.partition(end)
    if not marker or not closing:
        raise ValueError(f"missing {label} policy markers in B2BUA template")
    return before + start + "".join(f"    {line}\n" for line in lines) + end + after


def compile_profile(profile, config):
    require_fields(profile, ("listener", "trunks", "routes"))
    listener = address(profile["listener"])
    trunks = read_trunks(profile["trunks"], listener)
    destinations = render_routes(profile["routes"], trunks, listener)
    ingress = ['$var(ingress_trunk) = "";']
    for name, (direction, ip, port) in sorted(trunks.items()):
        if direction == "inbound":
            ingress.extend([f'if ($si == "{ip}" && $sp == {port}) {{',
                            f'    $var(ingress_trunk) = "{name}";', "}"])
    ingress.extend(['if ($var(ingress_trunk) == "") {',
                    '    send_reply(403, "Forbidden");', "    exit;", "}",
                    'if (is_method("OPTIONS") && !has_totag()) {',
                    f'    if ($rd == "{listener}") {{',
                    '        send_reply(200, "OK");',
                    "    } else {",
                    '        send_reply(404, "Unknown Trunk Destination");',
                    "    }",
                    "    exit;", "}"])
    config = config.replace("socket=udp:192.168.56.20:5060", f"socket=udp:{listener}:5060", 1)
    config = config.replace('loadmodule "sipmsgops.so"\n',
                            'loadmodule "sipmsgops.so"\nloadmodule "maxfwd.so"\n', 1)
    config = config.replace('modparam("b2b_logic", "db_mode", 0)\n',
                            'modparam("b2b_logic", "db_mode", 0)\n'
                            'modparam("b2b_logic", "init_callid_hdr", "X-Luminor-Inbound-Call-ID")\n', 1)
    config = replace_policy(config, "ingress", ingress)
    return replace_policy(config, "destination", destinations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--out", required=True, type=Path, help="new OpenSIPS configuration file")
    args = parser.parse_args()
    try:
        profile = json.loads(args.profile.read_text(encoding="utf-8"))
        config = compile_profile(profile, TEMPLATE.read_text(encoding="utf-8"))
        with args.out.open("x", encoding="utf-8", newline="\n") as output:
            output.write(config)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")


if __name__ == "__main__":
    main()
