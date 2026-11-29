"""Compile a private SIP trunk profile into the OpenSIPS B2BUA lab config."""

import argparse
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re


TEMPLATE = Path(__file__).resolve().parent / "templates" / "p0.cfg"
PRIVATE_NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
SIP_PORTS = {"udp": 5060, "tcp": 5060, "tls": 5061}
MEDIA_TYPES = {"rtp": "RTP/AVP", "sdes": "RTP/SAVP"}
AUDIO_CODECS = ("PCMA", "PCMU", "G729", "G722", "opus")


@dataclass(frozen=True)
class MediaProfile:
    caller: str
    callee: str
    allowed: tuple[str, ...]
    preferred: tuple[str, ...]
    telephone_event: bool

    @property
    def uses_sdes(self):
        return "sdes" in (self.caller, self.callee)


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
    digest = {}
    for row in rows:
        fields = ("id", "direction", "address", "port")
        if isinstance(row, dict) and "digest" in row:
            fields += ("digest",)
        if isinstance(row, dict) and "transport" in row:
            fields += ("transport",)
        require_fields(row, fields)
        name = row["id"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name) or name in trunks:
            raise ValueError("trunk IDs must be unique lowercase identifiers")
        ip = address(row["address"])
        port = row["port"]
        direction = row["direction"]
        transport = row.get("transport", "udp")
        if not isinstance(transport, str) or transport not in SIP_PORTS:
            raise ValueError(f"{name}: transport must be udp, tcp or tls")
        if "digest" in row:
            if direction != "inbound":
                raise ValueError(f"{name}: Digest is supported only on inbound trunks")
            settings = row["digest"]
            require_fields(settings, ("username", "realm", "secret_env"))
            for field in ("username", "realm"):
                value = settings[field]
                if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value):
                    raise ValueError(f"{name}: invalid Digest {field}")
            secret_env = settings["secret_env"]
            if not isinstance(secret_env, str) or not re.fullmatch(r"LUMINOR_SIP_[A-Z0-9_]{1,64}", secret_env):
                raise ValueError(f"{name}: Digest secret_env requires a LUMINOR_SIP_ variable")
            digest[name] = settings
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError(f"{name}: expected an unprivileged SIP port")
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
        trunks[name] = (direction, ip, port, transport)
    if inbound & outbound:
        raise ValueError("inbound and outbound addresses overlap")
    return trunks, digest


def render_digest_policies(digest):
    lines = []
    for trunk, settings in sorted(digest.items()):
        username, realm, secret_env = (settings[key] for key in ("username", "realm", "secret_env"))
        lines.extend([
            f'if ($var(ingress_trunk) == "{trunk}") {{',
            f'    $var(digest_username) = "{username}";',
            f"    $var(digest_password) = $env({secret_env});",
            '    if ($var(digest_password) == NULL || $var(digest_password) == "") {',
            '        send_reply(503, "Trunk Authentication Unavailable");',
            "        exit;",
            "    }",
            f'    if (!pv_proxy_authorize("{realm}")) {{',
            '        $var(digest_password) = "";',
            f'        proxy_challenge("{realm}", "auth", "SHA-256");',
            "        exit;",
            "    }",
            '    $var(digest_password) = "";',
            '    if ($(auth.alg{s.tolower}) != "sha-256" || $adu != $ru) {',
            '        send_reply(403, "Unsupported Digest Credentials");',
            "        exit;",
            "    }",
            "    consume_credentials();",
            "}",
        ])
    return lines


def render_routes(rows, trunks, listener, digest, profiles):
    if not isinstance(rows, list) or not rows:
        raise ValueError("routes must be a non-empty list")
    routes = {}
    for row in rows:
        prefix = isinstance(row, dict) and "prefix" in row
        match_field = "prefix" if prefix else "number"
        fields = ("inbound", "outbound", match_field)
        if isinstance(row, dict) and "media_profile" in row:
            fields += ("media_profile",)
        require_fields(row, fields)
        source, destination, number = (row[key] for key in ("inbound", "outbound", match_field))
        if not isinstance(source, str) or source not in trunks or trunks[source][0] != "inbound":
            raise ValueError("route must reference a configured inbound trunk")
        if not isinstance(destination, str) or destination not in trunks or trunks[destination][0] != "outbound":
            raise ValueError("route must reference a configured outbound trunk")
        if not isinstance(number, str) or not re.fullmatch(r"[0-9]{1,20}", number):
            raise ValueError(f"route {match_field} must contain 1–20 ASCII digits")
        key = (source, prefix, number)
        if key in routes:
            raise ValueError(f"duplicate route for {source} and {number}")
        _, ip, port, transport = trunks[destination]
        if transport != trunks[source][3]:
            raise ValueError(f"route for {source} and {number} must keep the same SIP transport")
        scheme = "sips" if transport == "tls" else "sip"
        suffix = ";transport=tcp" if transport == "tcp" else ""
        media = row.get("media_profile", "")
        if "media_profile" in row and (not isinstance(media, str) or media not in profiles):
            raise ValueError(f"route for {source} and {number} references an unknown media profile")
        if media and profiles[media].uses_sdes and transport != "tls":
            raise ValueError(f"route for {source} and {number} requires TLS to protect SDES keys")
        target = f"@{ip}:{port}{suffix}"
        uri = f'"{scheme}:" + $rU + "{target}"' if prefix else f'"{scheme}:{number}{target}"'
        routes[key] = (uri, media)

    lines = [f'if ($rd != "{listener}") {{',
             '    send_reply(404, "Unknown Trunk Destination");', "    exit;", "}",
             "t_check_trans();",
             "if (is_maxfwd_lt(1)) {",
             '    send_reply(483, "Too Many Hops");', "    exit;", "}",
             "if ($retcode == -3) {",
             '    send_reply(400, "Invalid Max-Forwards");', "    exit;", "}"]
    lines.extend(render_digest_policies(digest))
    ordered = sorted(routes, key=lambda key: (key[1], -len(key[2]) if key[1] else 0, key[0], key[2]))
    for index, key in enumerate(ordered):
        source, prefix, number = key
        uri, media = routes[key]
        qualifier = "if" if index == 0 else "else if"
        condition = (f'$rU =~ "^{number}[0-9]{{0,{20 - len(number)}}}$"'
                     if prefix else f'$rU == "{number}"')
        lines.extend(
            [f'{qualifier} ($var(ingress_trunk) == "{source}" && {condition}) {{',
             f'    $ru = {uri};', f'    $var(media_profile) = "{media}";', "}"]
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


def tls_parameters(settings, listener, trunks):
    require_fields(settings, ("certificate", "private_key", "ingress_ca", "egress_ca"))
    for path in settings.values():
        if not isinstance(path, str) or not re.fullmatch(r"/[A-Za-z0-9_/.-]+\.pem", path):
            raise ValueError("TLS files must be absolute PEM paths without shell or script characters")
    destinations = sorted({f"{ip}:{port}" for direction, ip, port, transport in trunks.values()
                           if direction == "outbound" and transport == "tls"})
    if not destinations:
        raise ValueError("TLS profile requires an outbound TLS trunk")
    lines = []
    for side, name, sockets, ca in (
        ("server", "p1_ingress", f"{listener}:5061", settings["ingress_ca"]),
        ("client", "p1_egress", ", ".join(destinations), settings["egress_ca"]),
    ):
        values = {
            f"{side}_domain": name,
            "match_ip_address": f"[{name}]{sockets}",
            "certificate": f"[{name}]{settings['certificate']}",
            "private_key": f"[{name}]{settings['private_key']}",
            "ca_list": f"[{name}]{ca}",
            "tls_method": f"[{name}]TLSv1_2-TLSv1_3",
            "verify_cert": f"[{name}]1",
        }
        if side == "server":
            values["require_cert"] = f"[{name}]1"
        lines.extend(f'modparam("tls_mgm", "{key}", "{value}")' for key, value in values.items())
    return "\n".join(lines) + "\n"


def read_codec_list(profile, field, values):
    if (not isinstance(values, list)
            or any(not isinstance(codec, str) or codec not in AUDIO_CODECS for codec in values)
            or len(values) != len(set(values))):
        raise ValueError(f"{profile}: {field} must list distinct supported audio codec names")
    return tuple(values)


def read_media_profiles(settings):
    if not isinstance(settings, dict):
        raise ValueError("media_profiles must be an object keyed by profile name")
    profiles = {}
    for name, entry in settings.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("media profile names must be lowercase identifiers")
        optional = ("allowed_codecs", "preferred_codecs", "telephone_event")
        fields = ("caller", "callee")
        if isinstance(entry, dict):
            fields += tuple(field for field in optional if field in entry)
        require_fields(entry, fields)
        legs = (entry["caller"], entry["callee"])
        if any(not isinstance(mode, str) or mode not in MEDIA_TYPES for mode in legs):
            raise ValueError(f"{name}: media transport must be rtp or sdes")
        allowed = read_codec_list(name, "allowed_codecs", entry.get("allowed_codecs", []))
        preferred = read_codec_list(name, "preferred_codecs", entry.get("preferred_codecs", []))
        if "allowed_codecs" in entry and not allowed:
            raise ValueError(f"{name}: allowed_codecs must be non-empty when supplied")
        if not set(preferred).issubset(allowed):
            raise ValueError(f"{name}: preferred_codecs must be included in allowed_codecs")
        telephone_event = entry.get("telephone_event", True)
        if type(telephone_event) is not bool:
            raise ValueError(f"{name}: telephone_event must be true or false")
        profiles[name] = MediaProfile(*legs, allowed, preferred, telephone_event)
    return profiles


def render_media_profiles(profiles):
    lines = []
    for name, profile in sorted(profiles.items()):
        lines.extend([
            f'    if ($var(media_profile) == "{name}") {{',
            f'        $rtp_relay(type) = "{MEDIA_TYPES[profile.caller]}";',
            f'        $rtp_relay_peer(type) = "{MEDIA_TYPES[profile.callee]}";',
        ])
        flags = ["DTLS=off"] if profile.uses_sdes else []
        if profile.allowed:
            checks = " || ".join(f'codec_exists("{codec}")' for codec in profile.allowed)
            lines.extend([
                f'        if (!stream_exists("^audio$") || !({checks})) {{',
                '            send_reply(488, "No Supported Audio Codec");',
                "            exit;",
                "        }",
            ])
            flags.append("codec-strip-all")
            flags.extend(f"codec-except-{codec}" for codec in profile.allowed)
            if profile.telephone_event:
                flags.append("codec-except-telephone-event")
            flags.extend(f"codec-offer-{codec}" for codec in profile.preferred)
        elif not profile.telephone_event:
            flags.append("codec-strip-telephone-event")
        if flags:
            lines.append(f'        $rtp_relay_ctx(flags) = "{" ".join(flags)}";')
        lines.append("    }")
    return "".join(f"{line}\n" for line in lines)


def compile_profile(profile, config):
    fields = ("listener", "trunks", "routes")
    if isinstance(profile, dict) and "tls" in profile:
        fields += ("tls",)
    if isinstance(profile, dict) and "media_profiles" in profile:
        fields += ("media_profiles",)
    require_fields(profile, fields)
    listener = address(profile["listener"])
    trunks, digest = read_trunks(profile["trunks"], listener)
    profiles = read_media_profiles(profile.get("media_profiles", {}))
    destinations = render_routes(profile["routes"], trunks, listener, digest, profiles)
    ingress = ['$var(ingress_trunk) = "";']
    for name, (direction, ip, port, transport) in sorted(trunks.items()):
        if direction == "inbound":
            source_port = f" && $sp == {port}" if transport == "udp" else ""
            ingress.extend([f'if ($si == "{ip}" && $socket_in(proto) == "{transport.upper()}"{source_port}) {{',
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
    transports = sorted({transport for _, _, _, transport in trunks.values()})
    if ("tls" in transports) != ("tls" in profile):
        raise ValueError("TLS trunks and the top-level TLS settings must be configured together")
    config = config.replace("socket=udp:192.168.56.20:5060",
                            "\n".join(f"socket={transport}:{listener}:{SIP_PORTS[transport]}"
                                      for transport in transports) + "\nsocket=udp:127.0.0.1:15060", 1)
    config = config.replace("route {\n", """route {
    if ($socket_in(ip) == "127.0.0.1" && $socket_in(port) == 15060) {
        if ($si == "127.0.0.1" && is_method("OPTIONS") && !has_totag()) {
            send_reply(200, "OK");
        } else {
            send_reply(403, "Forbidden");
        }
        exit;
    }
""", 1)
    modules = ["tls_openssl", "tls_mgm"] if "tls" in transports else []
    modules.extend(f"proto_{transport}" for transport in sorted(set(transports) | {"udp"}))
    config = config.replace('loadmodule "proto_udp.so"',
                            "\n".join(f'loadmodule "{name}.so"' for name in modules), 1)
    if "tls" in transports:
        config = config.replace('modparam("b2b_entities", "db_mode", 0)\n',
                                tls_parameters(profile["tls"], listener, trunks)
                                + 'modparam("b2b_entities", "db_mode", 0)\n', 1)
    config = config.replace('loadmodule "sipmsgops.so"\n',
                            'loadmodule "sipmsgops.so"\nloadmodule "maxfwd.so"\n', 1)
    config = config.replace('modparam("b2b_logic", "db_mode", 0)\n',
                            'modparam("b2b_logic", "db_mode", 0)\n'
                            'modparam("b2b_logic", "init_callid_hdr", "X-Luminor-Inbound-Call-ID")\n', 1)
    if digest:
        config = config.replace('loadmodule "maxfwd.so"\n',
                                'loadmodule "maxfwd.so"\nloadmodule "cfgutils.so"\nloadmodule "auth.so"\n', 1)
        config = config.replace('modparam("b2b_entities", "db_mode", 0)\n',
                                'modparam("auth", "username_spec", "$var(digest_username)")\n'
                                'modparam("auth", "password_spec", "$var(digest_password)")\n'
                                'modparam("auth", "calculate_ha1", 1)\n'
                                'modparam("b2b_entities", "db_mode", 0)\n', 1)
    config = replace_policy(config, "ingress", ingress)
    config = replace_policy(config, "destination", destinations)
    engage = '    if (!rtp_relay_engage("rtpengine")) {'
    return config.replace(engage, render_media_profiles(profiles) + engage, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--out", required=True, type=Path, help="new OpenSIPS configuration file")
    parser.add_argument("--register", action="store_true", help="enable the local P1 registrant database")
    args = parser.parse_args()
    try:
        profile = json.loads(args.profile.read_text(encoding="utf-8"))
        config = compile_profile(profile, TEMPLATE.read_text(encoding="utf-8"))
        if args.register:
            if not any(line.startswith("socket=udp:") and line != "socket=udp:127.0.0.1:15060"
                       for line in config.splitlines()):
                raise ValueError("the P1 registrant profile requires UDP")
            config = config.replace(
                'loadmodule "b2b_entities.so"\n',
                'loadmodule "db_postgres.so"\nloadmodule "uac_auth.so"\n'
                'loadmodule "uac_registrant.so"\nloadmodule "b2b_entities.so"\n',
                1,
            )
            config = config.replace(
                'modparam("b2b_entities", "db_mode", 0)\n',
                'modparam("uac_registrant", "db_url", '
                '"postgres://luminor_registrant@127.0.0.1/luminor_registrant")\n'
                'modparam("b2b_entities", "db_mode", 0)\n',
                1,
            )
        with args.out.open("x", encoding="utf-8", newline="\n") as output:
            output.write(config)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")


if __name__ == "__main__":
    main()
