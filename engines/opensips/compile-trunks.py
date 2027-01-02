"""Compile a private SIP trunk profile into the OpenSIPS B2BUA lab config."""

import argparse
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import md5, sha256
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import re
import stat
import sys
import time


# The agent invokes Python with -I, so the installed sibling modules are outside sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_routing_numbers_v2 import (  # noqa: E402
    CALLER_ID_MAX_DIGITS, render_number_filter, render_number_input_guard, render_number_manipulation,
    render_remove_number_separators,
)
from routing_numbers_v2 import MAX_DIGITS, NumberPolicyError, read_egress_number, read_original_number  # noqa: E402
from routing_plan_v2 import RoutePlanError, RoutingRoute, read_routing_plan  # noqa: E402
from routing_v2_egress_policies import (  # noqa: E402
    EgressCallerIDError, EgressNumberPolicy, evaluate_egress_b, evaluate_egress_numbers, read_egress_number_policies,
)
from simulate_routing_numbers_v2 import (  # noqa: E402
    NumberRepresentations, NumberSimulationUnavailable, project_plan_numbers, select_plan_numbers,
)


TEMPLATE = Path(__file__).resolve().parent / "templates" / "p0.cfg"
PRIVATE_NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
NON_UNICAST_PEER_NETWORKS = tuple(map(IPv4Network, ("0.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "224.0.0.0/3")))
SIP_PORTS = {"udp": 5060, "tcp": 5060, "tls": 5061}
CALLER_ID_NUMBER = re.compile(r"\+?[0-9]{1,15}")
NUMBER_SEPARATORS = "-.()"
FORMATTED_NUMBER_PATTERN = r"[+(0-9][-.()0-9]{0,39}"
BR_AREA_CODE = r"(1[1-9]|2[12478]|3[1-57-8]|4[1-9]|5[1345]|6[1-9]|7[134579]|8[1-9]|9[1-9])"
BR_SUBSCRIBER = r"([2-6][0-9]{7}|9[0-9]{8})"
BR_NON_GEOGRAPHIC = r"(303|[3589]00)[0-9]{7}"
MEDIA_TYPES = {"rtp": "RTP/AVP", "sdes": "RTP/SAVP"}
AUDIO_CODECS = ("PCMA", "PCMU", "G729", "G722", "opus")
RETRYABLE_SIP_RESPONSES = (408, 500, 502, 503, 504)
# Match the management-plane artifact bound for persisted V2 revisions.
MAX_V2_ARTIFACT_BYTES = 512 << 10
RETRY_CALLER_ID_REQUIREMENT = "# luminor-requires: retry-caller-id-v1"
NG_CONTEXT_IDENTITY_REQUIREMENT = "# luminor-requires: b2b-ng-context-identity-v1"
REGISTRANT_UNIX_REQUIREMENT = "# luminor-requires: registrant-unix-v1"
RC2_DRAFT_REQUIREMENT = "# luminor-requires: rc2-media-draft-v1"
CDR_JOURNAL_V2_REQUIREMENT = "# luminor-requires: cdr-journal-frame-v2"
FIXED_TRANSCODE_REQUIREMENT = "# luminor-requires: fixed-transcode-policy-v1"
FIXED_G722_REQUIREMENT = "# luminor-requires: fixed-transcode-g722-v5"

MAPPABLE_REASONS = {500: "Server Internal Error", 502: "Bad Gateway",
                    503: "Service Unavailable", 504: "Server Time-out"}


class InvalidRoutesError(ValueError):
    field = "routes"
    diagnostic_code = "invalid_routes"
    diagnostic_message = "routes must be a non-empty list"

    def __init__(self):
        super().__init__(self.diagnostic_message)


def read_response_code_map(settings):
    if not isinstance(settings, dict):
        raise ValueError("response_code_map must be an object")
    mappings = {}
    for source, target in settings.items():
        if (source not in {str(code) for code in MAPPABLE_REASONS}
                or type(target) is not int or target not in MAPPABLE_REASONS or int(source) == target):
            raise ValueError("response_code_map requires distinct supported 5xx codes")
        mappings[int(source)] = target
    return mappings


@dataclass(frozen=True)
class HeaderRule:
    name: str
    priority: int
    inbound: str
    prefix: str
    header: str
    operation: str
    value: str
    match_value: str | None
    pattern: str | None
    response: bool
    status_codes: tuple[int, ...]


def read_header_rules(rows, trunks):
    if not isinstance(rows, list) or len(rows) > 64:
        raise ValueError("header_rules must contain at most 64 entries")
    rules = []
    names = set()
    for row in rows:
        fields = ("name", "priority", "direction", "message", "method", "inbound",
                  "prefix", "header", "operation", "value", "enabled")
        if isinstance(row, dict):
            fields += tuple(key for key in ("match_value", "pattern", "status_codes") if key in row)
        require_fields(row, fields)
        name, priority, inbound = row["name"], row["priority"], row["inbound"]
        prefix, header, operation, value = row["prefix"], row["header"], row["operation"], row["value"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name) or name in names:
            raise ValueError("invalid or duplicate header rule name")
        names.add(name)
        if type(priority) is not int or not 0 <= priority <= 65535 or type(row["enabled"]) is not bool:
            raise ValueError("invalid header rule priority or status")
        scope = (row["direction"], row["message"], row["method"])
        if scope not in (("outbound", "request", "INVITE"), ("inbound", "response", "INVITE")):
            raise ValueError("header rules support initial INVITE requests and final responses")
        if not isinstance(inbound, str) or inbound not in trunks or trunks[inbound][0] != "inbound":
            raise ValueError("header rule requires a configured inbound trunk")
        if not isinstance(prefix, str) or not re.fullmatch(r"[0-9]{0,20}", prefix):
            raise ValueError("invalid header rule prefix")
        if (not isinstance(header, str) or not re.fullmatch(r"[xX]-[A-Za-z0-9][A-Za-z0-9-]{0,47}", header)
                or header.lower().startswith("x-luminor-")):
            raise ValueError("header rules require an extension header outside the reserved X-Luminor namespace")
        if operation not in ("add", "remove", "replace", "regex_replace"):
            raise ValueError("invalid header operation")
        if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9 ._:/@=+,;-]{0,128}", value)
                or (operation == "remove") != (value == "")):
            raise ValueError("invalid header rule value")
        match_value = row.get("match_value")
        if "match_value" in row and (
                not isinstance(match_value, str) or not re.fullmatch(r"[A-Za-z0-9._:/@=+,;-]{1,128}", match_value)):
            raise ValueError("invalid header rule match value")
        pattern = row.get("pattern")
        if operation == "regex_replace":
            if (not isinstance(pattern, str) or len(pattern) > 64 or pattern.count("+") > 1
                    or not re.fullmatch(r"(?:[A-Za-z0-9_-]|\[(?:0-9|a-z|A-Z)\]\+?)+", pattern)):
                raise ValueError("invalid header rule regex pattern")
        elif "pattern" in row:
            raise ValueError("header rule pattern requires regex_replace")
        statuses = row.get("status_codes", [])
        if "status_codes" in row and (
                scope[1] != "response" or not isinstance(statuses, list) or not 1 <= len(statuses) <= 16
                or any(type(code) is not int or not 101 <= code <= 699 for code in statuses)
                or len(set(statuses)) != len(statuses)):
            raise ValueError("header rule status_codes requires distinct non-100 response codes")
        if row["enabled"]:
            rules.append(HeaderRule(name, priority, inbound, prefix, header.lower(), operation, value, match_value, pattern, scope[1] == "response", tuple(statuses)))
    return sorted(rules, key=lambda rule: (rule.header, rule.priority, rule.name))


def render_header_rules(rules, inbound, number):
    headers = sorted({rule.header for rule in rules})
    lines = []
    for header in headers:
        candidates = [rule for rule in rules if rule.header == header]
        for index, rule in enumerate(candidates):
            keyword = "if" if index == 0 else "else if"
            prefix = f' && {number} =~ "^{rule.prefix}"' if rule.prefix else ""
            match = f' && $hdr({header}) == "{rule.match_value}"' if rule.match_value is not None else ""
            pattern = f' && $hdr({header}) =~ "^{rule.pattern}$"' if rule.pattern is not None else ""
            status = " && $rs >= 200" if rule.response else ""
            if rule.status_codes:
                status = " && (" + " || ".join(f"$rs == {code}" for code in rule.status_codes) + ")"
            lines.append(f'{keyword} ({inbound} == "{rule.inbound}"{prefix}{match}{pattern}{status}) {{')
            if rule.operation != "add":
                lines.append(f'    remove_hf("{header}");')
            if rule.operation == "add":
                lines.extend([f'    if (!is_present_hf("{header}")) {{',
                              f'        append_hf("{header}: {rule.value}\\r\\n");', '    }'])
            elif rule.operation in ("replace", "regex_replace"):
                lines.append(f'    append_hf("{header}: {rule.value}\\r\\n");')
            lines.append("}")
        fallback = "else if ($rs >= 200) {" if candidates[0].response else "else {"
        lines.extend([fallback, f'    remove_hf("{header}");', '}'])
    return lines


def simulate_headers(profile, inbound, raw, response_number=None, *, caller_number=None, instant=None, call_id=None,
                     rc2_affinity=False, negotiated_v3=False, negotiated_v5=False):
    if len(raw) > 65535 or b"\x00" in raw:
        raise ValueError("SIP message must be UTF-8 text of at most 65535 bytes")
    original = raw.decode("utf-8")
    separator = "\r\n" if original.partition("\n")[0].endswith("\r") else "\n"
    section, boundary, body = original.partition(separator * 2)
    if not boundary or "\r" in section.replace(separator, "") or "\n" in section.replace(separator, ""):
        raise ValueError("SIP message requires a consistently terminated header section")
    start, *header_lines = section.split(separator)
    response = response_number is not None
    response_status = None
    if response:
        if not re.fullmatch(FORMATTED_NUMBER_PATTERN, response_number):
            raise ValueError("expected the original numeric SIP user")
        status_line = re.fullmatch(r"SIP/2\.0 (1(?:0[1-9]|[1-9][0-9])|[2-6][0-9]{2})(?: .*)?", start)
        if status_line is None:
            raise ValueError("expected a non-100 response to an initial INVITE")
        response_status = int(status_line[1])
    elif not re.fullmatch(r"INVITE sips?:[^\s<>]+ SIP/2\.0", start):
        raise ValueError("expected an initial INVITE with a SIP Request-URI")

    headers = []
    for line in header_lines:
        if line.startswith((" ", "\t")) and headers:
            headers[-1][1].append(line)
            continue
        field = re.fullmatch(r"([A-Za-z0-9!%*_+`'~.-]+)[ \t]*:.*", line)
        if not field:
            raise ValueError("invalid SIP header line")
        headers.append((field[1].lower(), [line]))

    def values(*names):
        return [" ".join(part.strip() for part in lines).split(":", 1)[1].strip()
                for name, lines in headers if name in names]

    to_fields = values("to", "t")
    cseq = values("cseq")
    lengths = values("content-length", "l")
    to_tag = len(to_fields) == 1 and re.search(r";\s*tag\s*=", to_fields[0].rsplit(">", 1)[-1], re.I)
    invite_cseq = len(cseq) == 1 and re.fullmatch(r"[0-9]+[ \t]+INVITE", cseq[0])
    if len(to_fields) != 1 or bool(to_tag) != response or not invite_cseq:
        raise ValueError("expected a tagged To and INVITE CSeq in the response" if response
                         else "expected an initial INVITE with an untagged To and INVITE CSeq")
    if lengths and (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,5}", lengths[0])
                    or int(lengths[0]) != len(body.encode("utf-8"))):
        raise ValueError("invalid SIP Content-Length")

    number = response_number
    if instant is None:
        instant = int(time.time())
    (_, _, _, _, _, _, routes, _, _, _, _, _, _, plan, _, header_rules, _, _, _) = read_profile(
        profile, rc2_affinity=rc2_affinity, negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5)
    if not response:
        number_from_to = any(row["id"] == inbound and row.get("called_number_source") == "to"
                             for row in profile["trunks"])
        if number_from_to:
            value = to_fields[0]
            if "<" in value:
                display, _, tail = value.rpartition("<")
                uri, closing, parameters = tail.partition(">")
                quoted = r'"(?:[^"\\]|\\.)*"'
                token = r"[A-Za-z0-9.!%*_+`'~\-]+"
                if (not closing or not re.fullmatch(rf"(?:{quoted}|[A-Za-z0-9.!%*_+`'~ \-]*)", display.strip())
                        or not re.fullmatch(rf"(?:[ \t]*;[ \t]*{token}(?:[ \t]*=[ \t]*"
                                            rf"(?:{quoted}|[^ \t,;<>\"\\]+))?)*", parameters)):
                    raise ValueError("expected a single To URI for the called number")
            else:
                uri = value
            match = re.fullmatch(rf"(?:sips?:({FORMATTED_NUMBER_PATTERN})@[^\s<>,]+|"
                                 rf"tel:({FORMATTED_NUMBER_PATTERN})(?:;[^\s<>,]*)?)", uri, re.IGNORECASE)
            number = next((part for part in match.groups() if part), None) if match else None
            if not number or not re.search("[0-9]", number):
                raise ValueError("expected a numeric To user for the called number")
        else:
            request = re.fullmatch(rf"INVITE sips?:({FORMATTED_NUMBER_PATTERN})@[^\s]+ SIP/2\.0", start)
            if request is None:
                raise ValueError("expected an initial INVITE addressed to a numeric SIP user")
            number = request[1]
    v2 = plan is not None and not any(route.inbound == inbound and not route.v2 for route in routes)
    if v2:
        if not response:
            origins = values("from", "f")
            source = origins[0].rsplit("<", 1)[-1] if len(origins) == 1 else ""
            match = re.match(rf"sips?:({FORMATTED_NUMBER_PATTERN})@", source, re.IGNORECASE)
            caller_number = match[1] if match else None
            identifiers = values("call-id", "i")
            if len(identifiers) == 1 and re.fullmatch(r"[!-~]{1,255}", identifiers[0]):
                call_id = identifiers[0]
        if caller_number is None:
            raise ValueError("V2 preview requires the original caller number")
        decision = simulate_v2(profile, inbound, caller_number, number, instant, call_id,
                               rc2_affinity=rc2_affinity, negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5)
    else:
        decision = simulate(profile, inbound, number, instant, call_id,
                            rc2_affinity=rc2_affinity, negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5)
    if decision["selected"] is None:
        raise ValueError("INVITE has no configured destination")
    if v2:
        number = (decision["b"]["normalized"] or "").removeprefix("+")
    else:
        number = decision.get("ingress_normalization", {}).get("number", number)
    rules = [rule for rule in header_rules if rule.response == response]
    managed_headers = {rule.header for rule in (rules if response else header_rules)}
    changes = {"added": [], "removed": [], "changed": []}
    for header in sorted(managed_headers):
        before = values(header)
        rule = next((item for item in rules if item.header == header and item.inbound == inbound
                     and number.startswith(item.prefix)
                     and (response_status in item.status_codes if item.status_codes
                          else response_status is None or response_status >= 200)
                     and (item.match_value is None or before[:1] == [item.match_value])
                     and (item.pattern is None or (before and re.fullmatch(item.pattern, before[0], re.IGNORECASE | re.ASCII)))), None)
        if rule is None and response_status is not None and response_status < 200:
            continue
        if rule is not None and rule.operation == "add" and before:
            continue
        headers = [(name, lines) for name, lines in headers if name != header]
        after = [rule.value] if rule is not None and rule.operation != "remove" else []
        if after:
            headers.append((header, [f"{header}: {after[0]}"]))
        if before != after:
            action = "changed" if before and after else "removed" if before else "added"
            changes[action].append({"header": header, "before": before, "after": after,
                                    "rule": rule.name if rule is not None else None})
    status_mapping = {}
    target = read_response_code_map(profile.get("response_code_map", {})).get(response_status)
    if target is not None:
        start = f"SIP/2.0 {target} {MAPPABLE_REASONS[target]}"
        status_mapping = {"status_mapping": {"before": response_status, "after": target}}
    result = separator.join([start, *(line for _, lines in headers for line in lines)]) + boundary + body
    return {"original": original, "result": result, **changes, **status_mapping, "errors": []}


@dataclass(frozen=True)
class MediaProfile:
    caller: str
    callee: str
    allowed: tuple[str, ...]
    preferred: tuple[str, ...]
    telephone_event: bool
    strict_rtp_payloads: bool
    sip_info_to_rtp: bool
    rtp_to_sip_info: bool
    dtmf_info_leg: str | None
    transcoding_engine: str = "standard"
    transcode_to: str | None = None
    automatic_common: tuple[tuple[str, str], ...] = ()
    automatic_fallbacks: tuple[tuple[str, str], ...] = ()

    @property
    def uses_fixed_opus(self):
        return (self.allowed, self.transcode_to) in ((("PCMA",), "opus"), (("opus",), "PCMA"))

    @property
    def uses_fixed_g722(self):
        return is_fixed_g722_pair(self.allowed, self.transcode_to)

    @property
    def uses_sdes(self):
        return "sdes" in (self.caller, self.callee)


def require_fields(data, required):
    if not isinstance(data, dict) or set(data) != set(required):
        raise ValueError(f"expected exactly these fields: {', '.join(required)}")


def address(value, *, allow_public=False):
    if not isinstance(value, str):
        raise ValueError("expected an IPv4 string" if allow_public else "expected a private IPv4 string")
    ip = IPv4Address(value)
    if allow_public:
        if any(ip in network for network in NON_UNICAST_PEER_NETWORKS):
            raise ValueError(f"{ip} is not a unicast IPv4 SIP peer")
    elif not any(ip in network for network in PRIVATE_NETWORKS):
        raise ValueError(f"{ip} is outside the private laboratory networks")
    return str(ip)


def is_endpoint_hostname(value):
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    return (isinstance(value, str) and len(value) <= 253
            and re.fullmatch(rf"{label}(?:\.{label})+", value) is not None
            and re.search(r"[a-z]", value.rsplit(".", 1)[-1]) is not None)


def valid_nap_from(value):
    if not isinstance(value, str) or len(value) > 255:
        return False
    match = re.fullmatch(r"sips?:[A-Za-z0-9_.+-]{1,64}@([a-z0-9.-]+)(?::([0-9]{1,5}))?", value)
    if not match:
        return False
    host, port = match.groups()
    if port is not None and not 1 <= int(port) <= 65535:
        return False
    if is_endpoint_hostname(host):
        return True
    try:
        IPv4Address(host)
    except ValueError:
        return False
    return True


def nap_user_agent_policy(settings, trunk):
    if (not isinstance(settings, dict) or not settings or
            settings.keys() - {"forward", "received", "sent"} or
            type(settings.get("forward", False)) is not bool):
        raise ValueError(f"{trunk}: invalid user_agent policy")
    values = []
    for key in ("received", "sent"):
        value = settings.get(key, "")
        if not isinstance(value, str) or (value and
                (value != value.strip() or not re.fullmatch(r"[ -~]{1,128}", value))):
            raise ValueError(f"{trunk}: user_agent.{key} requires up to 128 printable ASCII characters")
        values.append(value.encode("ascii").hex())
    if not settings.get("forward") and not any(values):
        return ""
    return f"{int(settings.get('forward', False))}:{':'.join(values)}"


def read_resolved_endpoints(settings, allow_public=False):
    if not isinstance(settings, dict):
        raise ValueError("resolved_endpoints must be an object mapping FQDNs to approved IPv4 addresses")
    endpoints = {}
    for hostname, ip in settings.items():
        if not is_endpoint_hostname(hostname):
            raise ValueError("resolved_endpoints requires lowercase DNS names without a final dot")
        endpoints[hostname] = address(ip, allow_public=allow_public)
    return endpoints


class RegistrantEndpointError(ValueError):
    field = "trunks"
    diagnostic_code = "registered_endpoint_changed"

    def __init__(self, message):
        super().__init__(message)
        self.diagnostic_message = message


def check_registrant_bindings(profile, bindings):
    """Keep the root-managed registration endpoints consistent with published SIP profiles."""
    if not isinstance(bindings, dict) or len(bindings) > 128:
        raise ValueError("invalid local REGISTER endpoint contract")
    trunks = {row["id"]: row for row in profile["trunks"]}
    listeners = profile.get("sip_listeners", {})
    for name, expected in bindings.items():
        trunk = trunks.get(name)
        if not trunk or trunk["direction"] != "outbound" or trunk.get("transport", "udp") != "udp":
            raise RegistrantEndpointError("published profile must preserve registered outbound UDP trunks")
        listener = listeners[trunk["listener"]] if listeners else {
            "bind": profile["listener"], "port": 5060, "transport": "udp"
        }
        if listener["transport"] != "udp":
            raise RegistrantEndpointError("published profile must preserve registered UDP listeners")
        remote = profile.get("resolved_endpoints", {}).get(trunk["address"], trunk["address"])
        advertised_address = listener.get("advertised_ip", profile.get("advertised_ip", listener["bind"]))
        advertised_port = listener.get("advertised_port", listener["port"])
        actual = [f"sip:{remote}:{trunk['port']}", f"{advertised_address}:{advertised_port}",
                  f"{listener['bind']}:{listener['port']}"]
        if actual != expected:
            raise RegistrantEndpointError("published profile must preserve registered SIP endpoints")


def read_registrant_bindings(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as source:
        metadata = os.fstat(source.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_gid != 0
                or metadata.st_nlink != 1 or stat.S_IMODE(metadata.st_mode) not in (0o600, 0o644)):
            raise ValueError("invalid local REGISTER endpoint contract file")
        content = source.read(32769)
    if len(content) > 32768:
        raise ValueError("local REGISTER endpoint contract exceeds its size limit")
    return json.loads(content)


def read_network_groups(settings, endpoints, referenced_endpoints, allow_public):
    if not isinstance(settings, dict):
        raise ValueError("network_groups must be an object")
    groups = {}
    for name, members in settings.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("network_groups names must be lowercase identifiers")
        if not isinstance(members, list) or not members:
            raise ValueError(f"{name}: network group needs a non-empty list of IPv4, CIDR or approved FQDN entries")
        networks = []
        for value in members:
            if not isinstance(value, str):
                raise ValueError(f"{name}: expected IPv4, CIDR or approved FQDN")
            if is_endpoint_hostname(value):
                if value not in endpoints:
                    raise ValueError(f"{name}: FQDN requires an approved IPv4 address in resolved_endpoints")
                referenced_endpoints.add(value)
                network = IPv4Network(endpoints[value])
            elif "/" in value:
                network = IPv4Network(value)
                if str(network) != value:
                    raise ValueError(f"{name}: CIDR must use a canonical IPv4 prefix")
                if any(network.overlaps(block) for block in NON_UNICAST_PEER_NETWORKS):
                    raise ValueError(f"{name}: CIDR must contain only unicast IPv4 peers")
                if not allow_public and not any(network.subnet_of(block) for block in PRIVATE_NETWORKS):
                    raise ValueError(f"{name}: CIDR is outside the private laboratory networks")
            else:
                network = IPv4Network(address(value, allow_public=allow_public))
            if any(network.overlaps(existing) for existing in networks):
                raise ValueError(f"{name}: network group entries overlap")
            networks.append(network)
        groups[name] = tuple(sorted(networks))
    return groups


def validate_advertised_address(value):
    if not isinstance(value, str):
        raise ValueError("advertised_ip requires an IPv4 address")
    ip = IPv4Address(value)
    if ip.packed[0] == 0 or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
        raise ValueError("advertised_ip requires an IPv4 unicast address outside loopback and link-local")


@dataclass(frozen=True)
class SIPListener:
    bind: str
    transport: str
    port: int
    advertised_ip: str | None
    advertised_port: int | None

    @property
    def socket(self):
        return f"{self.transport}:{self.bind}:{self.port}"

    def declaration(self):
        alias = f" as {self.advertised_ip}:{self.advertised_port}" if self.advertised_ip else ""
        return f"socket={self.socket}{alias}"

    def ingress_match(self):
        return f'$socket_in(ip) == "{self.bind}" && $socket_in(port) == {self.port}'

    def destination_match(self):
        local = f'($rd == "{self.bind}" && $rp == {self.port})'
        if self.advertised_ip:
            return f'{local} || ($rd == "{self.advertised_ip}" && $rp == {self.advertised_port})'
        return local

    def force(self):
        return f'force_send_socket("{self.socket}");'


def read_sip_listeners(profile, primary):
    if "sip_listeners" not in profile:
        return {}
    if "advertised_ip" in profile:
        raise ValueError("sip_listeners and top-level advertised_ip are mutually exclusive")
    rows = profile["sip_listeners"]
    if not isinstance(rows, dict) or not 1 <= len(rows) <= 32:
        raise ValueError("sip_listeners requires 1 to 32 named listeners")
    listeners = {}
    endpoints = set()
    for name, row in rows.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("SIP listener names must be lowercase identifiers")
        aliased = isinstance(row, dict) and ("advertised_ip" in row or "advertised_port" in row)
        fields = ("bind", "transport", "port")
        require_fields(row, fields + ("advertised_ip", "advertised_port") if aliased else fields)
        for field in ("bind", "advertised_ip") if aliased else ("bind",):
            try:
                validate_advertised_address(row[field])
            except ValueError as error:
                raise ValueError(f"{name}: {field} requires an IPv4 unicast address outside loopback and link-local") from error
        transport = row["transport"]
        if not isinstance(transport, str) or transport not in SIP_PORTS:
            raise ValueError(f"{name}: transport must be udp, tcp or tls")
        for field in ("port", "advertised_port") if aliased else ("port",):
            if type(row[field]) is not int or not 1024 <= row[field] <= 65535:
                raise ValueError(f"{name}: {field} requires an unprivileged SIP port")
        listener = SIPListener(row["bind"], transport, row["port"], row.get("advertised_ip"),
                               row.get("advertised_port"))
        identities = {(transport, listener.bind, listener.port)}
        if aliased:
            identities.add((transport, listener.advertised_ip, listener.advertised_port))
        if identities & endpoints:
            raise ValueError(f"{name}: SIP listener bind or advertised endpoint overlaps another listener")
        endpoints.update(identities)
        listeners[name] = listener
    if not any(listener.bind == primary for listener in listeners.values()):
        raise ValueError("listener must be the bind address of a named SIP listener")
    return listeners


@dataclass(frozen=True)
class CallerIDPolicy:
    allowed: tuple[str, ...]
    replacement: str | None


def read_caller_id_policy(name, settings):
    fields = ("allowed",)
    if isinstance(settings, dict) and "replacement" in settings:
        fields += ("replacement",)
    require_fields(settings, fields)
    allowed = settings["allowed"]
    if (not isinstance(allowed, list) or not 1 <= len(allowed) <= 64
            or any(not isinstance(number, str) or not CALLER_ID_NUMBER.fullmatch(number) for number in allowed)
            or len(set(allowed)) != len(allowed)):
        raise ValueError(f"{name}: caller_id.allowed requires 1 to 64 distinct numeric caller IDs")
    replacement = settings.get("replacement")
    if "replacement" in settings and replacement not in allowed:
        raise ValueError(f"{name}: caller_id.replacement must belong to caller_id.allowed")
    return CallerIDPolicy(tuple(sorted(allowed)), replacement)


def read_trunk_pairs(settings):
    if not isinstance(settings, dict):
        raise ValueError("trunk_pairs must be an object")
    pairs = {}
    used = set()
    for name, pair in settings.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("trunk pair IDs must be lowercase identifiers")
        require_fields(pair, ("ingress", "egress"))
        ingress, egress = pair["ingress"], pair["egress"]
        if (not isinstance(ingress, str) or not isinstance(egress, str)
                or ingress == egress or ingress in used or egress in used):
            raise ValueError(f"{name}: a trunk pair requires two distinct, unshared trunk IDs")
        if name not in (ingress, egress):
            raise ValueError(f"{name}: use a member trunk ID as the trunk pair ID")
        pairs[ingress] = egress
        used.update((ingress, egress))
    return pairs


def validate_trunk_pair_endpoints(pairs, trunks, configured, outbound):
    addresses = set()
    for ingress, egress in pairs.items():
        source = trunks.get(ingress)
        target = trunks.get(egress)
        if source is None or target is None or source[0] != "inbound" or target[0] != "outbound":
            raise ValueError(f"{ingress}: trunk pair requires existing inbound and outbound trunks")
        if source[3] == "tls" or target[3] == "tls":
            raise ValueError(f"{ingress}: trunk pairs require UDP or TCP; TLS uses separate trust configurations")
        if source[1:] != target[1:] or configured[ingress] != configured[egress]:
            raise ValueError(f"{ingress}: paired trunks must use the same endpoint, port, transport and listener")
        if outbound[source[1]] != {egress}:
            raise ValueError(f"{ingress}: paired endpoint overlaps another outbound trunk")
        addresses.add(source[1])
    return addresses


def validate_trunk_pair_routes(pairs, routes):
    for route in routes:
        paired_egress = pairs.get(route.inbound)
        if paired_egress is not None and (route.outbound == paired_egress or
                route.group is not None and any(member.trunk == paired_egress for member in route.group.members)):
            raise ValueError(f"{route.inbound}: a route cannot send calls back through its paired outbound trunk")


SOURCE_USER_FIELDS = {
    "always": (),
    "from": ("$fU",),
    "to": ("$tU",),
    "request_uri": ("$rU",),
    "from_or_to": ("$fU", "$tU"),
}


def read_trunks(rows, listener, sip_listeners=None, endpoints=None, *, groups=None,
                referenced_endpoints=None, allow_public=False, trunk_pairs=None):
    if not isinstance(rows, list) or not rows:
        raise ValueError("trunks must be a non-empty list")
    sip_listeners = sip_listeners or {}
    endpoints = endpoints or {}
    groups = groups or {}
    referenced_endpoints = set() if referenced_endpoints is None else referenced_endpoints
    trunks = {}
    inbound = set()
    outbound = {}
    configured = {}
    digest = {}
    caller_id = {}
    tls_flows = set()
    caps = {}
    session_limits = {}
    listener_addresses = {listener}
    for socket in sip_listeners.values():
        listener_addresses.add(socket.bind)
        if socket.advertised_ip:
            listener_addresses.add(socket.advertised_ip)
    for row in rows:
        fields = ("id", "direction", "address", "port")
        if sip_listeners:
            fields += ("listener",)
        if isinstance(row, dict) and "digest" in row:
            fields += ("digest",)
        if isinstance(row, dict) and "transport" in row:
            fields += ("transport",)
        if isinstance(row, dict) and "reuse_tls_flow" in row:
            fields += ("reuse_tls_flow",)
        if isinstance(row, dict):
            fields += tuple(field for field in ("max_caps", "max_sessions", "caller_id", "source_group", "source_user_match",
                                                "ignore_source_port", "hold_forwarding", "rtcp_mux", "egress_from",
                                                "user_agent", "trust_asserted_identity", "fallback_timeout_ms",
                                                "max_session_duration_seconds", "sip_idle_timeout_seconds", "called_number_source",
                                                "additional_ingress_listener", "route_requests_to_source",
                                                "force_ingress_proxy", "include_proxy_route", "voip_profile", "media_interface") if field in row)
        require_fields(row, fields)
        name = row["id"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name) or name in trunks:
            raise ValueError("trunk IDs must be unique lowercase identifiers")
        if "media_interface" in row and (not isinstance(row["media_interface"], str) or
                                         not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", row["media_interface"])):
            raise ValueError(f"{name}: media_interface requires a lowercase logical interface name")
        port = row["port"]
        direction = row["direction"]
        transport = row.get("transport", "udp")
        if not isinstance(transport, str) or transport not in SIP_PORTS:
            raise ValueError(f"{name}: transport must be udp, tcp or tls")
        host = row["address"]
        if is_endpoint_hostname(host):
            if host not in endpoints:
                raise ValueError(f"{name}: FQDN requires an approved IPv4 address in resolved_endpoints")
            if transport == "tls":
                raise ValueError(f"{name}: resolved FQDN is supported only on UDP and TCP trunks")
            ip = endpoints[host]
            referenced_endpoints.add(host)
        else:
            ip = address(host, allow_public=allow_public)
        if sip_listeners:
            reference = row["listener"]
            if not isinstance(reference, str) or reference not in sip_listeners:
                raise ValueError(f"{name}: trunk requires a configured SIP listener")
            if sip_listeners[reference].transport != transport:
                raise ValueError(f"{name}: trunk transport must match its SIP listener")
        additional_ingress = None
        if "additional_ingress_listener" in row:
            additional = row["additional_ingress_listener"]
            if (direction != "inbound" or transport not in ("udp", "tcp") or not isinstance(additional, str) or
                    additional not in sip_listeners or sip_listeners[additional].transport not in ("udp", "tcp") or
                    sip_listeners[additional].transport == transport):
                raise ValueError(f"{name}: additional_ingress_listener requires a named UDP/TCP listener of the other ingress transport")
            additional_ingress = sip_listeners[additional]
        if "reuse_tls_flow" in row:
            if direction != "inbound" or transport != "tls" or type(row["reuse_tls_flow"]) is not bool:
                raise ValueError(f"{name}: reuse_tls_flow requires an inbound TLS trunk and a Boolean value")
            if row["reuse_tls_flow"]:
                tls_flows.add(name)
        if "source_group" in row:
            group = row["source_group"]
            if direction != "inbound" or not isinstance(group, str) or group not in groups:
                raise ValueError(f"{name}: source_group requires an inbound trunk and a configured network group")
            if transport == "tls" and name not in tls_flows:
                raise ValueError(f"{name}: TLS source_group requires reuse_tls_flow")
        if "force_ingress_proxy" in row:
            enabled = row["force_ingress_proxy"]
            if direction != "inbound" or type(enabled) is not bool:
                raise ValueError(f"{name}: force_ingress_proxy requires an inbound trunk and a Boolean value")
            if enabled:
                proxy_group = groups.get(row.get("source_group"), ())
                if len(proxy_group) != 1 or proxy_group[0].prefixlen != 32 or IPv4Address(ip) in proxy_group[0]:
                    raise ValueError(f"{name}: force_ingress_proxy requires one proxy IPv4 distinct from the direct peer")
        if "include_proxy_route" in row and (
                direction != "outbound" or transport not in ("udp", "tcp") or
                type(row["include_proxy_route"]) is not bool):
            raise ValueError(f"{name}: include_proxy_route requires an outbound UDP/TCP trunk and a Boolean value")
        for field, limits in (("max_caps", caps), ("max_sessions", session_limits)):
            if field in row:
                limit = row[field]
                if direction != "inbound" or type(limit) is not int or not 1 <= limit <= 2147483647:
                    raise ValueError(f"{name}: {field} requires an inbound trunk and a positive signed 32-bit integer")
                limits[name] = limit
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
        if "source_user_match" in row:
            mode = row["source_user_match"]
            if direction != "inbound" or not isinstance(mode, str) or mode not in SOURCE_USER_FIELDS:
                raise ValueError(f"{name}: source_user_match requires a supported inbound user check")
        udp_ingress = transport == "udp" or (additional_ingress is not None and additional_ingress.transport == "udp")
        for option in ("ignore_source_port", "route_requests_to_source"):
            if option in row and (direction != "inbound" or not udp_ingress or type(row[option]) is not bool):
                raise ValueError(f"{name}: {option} requires an inbound UDP listener and a Boolean value")
        if "hold_forwarding" in row and type(row["hold_forwarding"]) is not bool:
            raise ValueError(f"{name}: hold_forwarding requires a Boolean value")
        if "rtcp_mux" in row and (direction != "outbound" or type(row["rtcp_mux"]) is not bool):
            raise ValueError(f"{name}: rtcp_mux requires an outbound trunk and a Boolean value")
        if "egress_from" in row and (direction != "outbound" or
                                     (row["egress_from"] != "" and not valid_nap_from(row["egress_from"]))):
            raise ValueError(f"{name}: egress_from requires an outbound trunk and a SIP or SIPS identity URI")
        if "user_agent" in row:
            nap_user_agent_policy(row["user_agent"], name)
        if "caller_id" in row:
            if direction != "inbound":
                raise ValueError(f"{name}: caller_id is supported only on inbound trunks")
            caller_id[name] = read_caller_id_policy(name, row["caller_id"])
        if "trust_asserted_identity" in row:
            trust = row["trust_asserted_identity"]
            if direction != "inbound" or type(trust) is not bool:
                raise ValueError(f"{name}: trust_asserted_identity requires an inbound trunk and a Boolean value")
            if trust and (name not in caller_id or (name not in digest and transport != "tls")):
                raise ValueError(f"{name}: trust_asserted_identity requires a Caller ID allowlist and Digest or mutual TLS")
        if "fallback_timeout_ms" in row:
            timeout_ms = row["fallback_timeout_ms"]
            if (direction != "inbound" or type(timeout_ms) is not int or
                    not 1000 <= timeout_ms <= 120000 or timeout_ms % 1000 != 0):
                raise ValueError(f"{name}: fallback_timeout_ms requires ingress and whole seconds from 1000 to 120000 ms")
        for field in ("max_session_duration_seconds", "sip_idle_timeout_seconds"):
            if field in row:
                seconds = row[field]
                if direction != "inbound" or type(seconds) is not int or not 1 <= seconds <= 43200:
                    raise ValueError(f"{name}: {field} requires ingress and an integer from 1 to 43200")
        if "called_number_source" in row:
            if direction != "inbound" or row["called_number_source"] not in ("request_uri", "to"):
                raise ValueError(f"{name}: called_number_source requires ingress and request_uri or to")
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError(f"{name}: expected an unprivileged SIP port")
        if ip in listener_addresses:
            raise ValueError(f"{name}: trunk address overlaps the SBC listener")
        if direction == "inbound":
            if ip in inbound:
                raise ValueError(f"{name}: duplicate inbound source address")
            inbound.add(ip)
        elif direction == "outbound":
            outbound.setdefault(ip, set()).add(name)
        else:
            raise ValueError(f"{name}: direction must be inbound or outbound")
        trunks[name] = (direction, ip, port, transport)
        configured[name] = (host, row.get("listener"))
    paired_addresses = validate_trunk_pair_endpoints(trunk_pairs or {}, trunks, configured, outbound)
    if inbound.intersection(outbound) - paired_addresses:
        raise ValueError("inbound and outbound addresses overlap")
    if endpoints.keys() - referenced_endpoints:
        raise ValueError("every resolved endpoint must be referenced by a trunk")
    return trunks, digest, tls_flows, caps, session_limits, caller_id


def read_source_networks(rows, trunks, sip_listeners, groups):
    referenced_groups = {row["source_group"] for row in rows if "source_group" in row}
    if groups.keys() - referenced_groups:
        raise ValueError("every network group must be referenced by an inbound trunk")
    sources = {row["id"]: groups[row["source_group"]] for row in rows if "source_group" in row}
    if not sources:
        return sources
    reserved = {IPv4Address(ip) for direction, ip, _, _ in trunks.values() if direction == "outbound"}
    for socket in sip_listeners.values():
        reserved.add(IPv4Address(socket.bind))
        if socket.advertised_ip:
            reserved.add(IPv4Address(socket.advertised_ip))
    ingress_addresses = {name: IPv4Network(ip) for name, (direction, ip, _, _) in trunks.items()
                         if direction == "inbound"}
    for name, networks in sources.items():
        for network in networks:
            if any(ip in network for ip in reserved):
                raise ValueError(f"{name}: source_group overlaps a listener, advertised address or outbound SIP peer")
            for other, primary in ingress_addresses.items():
                if other != name and any(network.overlaps(peer) for peer in (primary, *sources.get(other, ()))):
                    raise ValueError(f"{name}: source_group overlaps the inbound source of {other}")
    return sources


def read_ip_group_limits(settings, trunks):
    if not isinstance(settings, dict):
        raise ValueError("ip_groups must be an object")
    membership = {}
    for name, group in settings.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("IP Group names must be lowercase identifiers")
        require_fields(group, ("members", "max_sessions"))
        limit = group["max_sessions"]
        if type(limit) is not int or not 1 <= limit <= 2147483647:
            raise ValueError(f"{name}: IP Group max_sessions requires a positive signed 32-bit integer")
        members = group["members"]
        if not isinstance(members, list) or not members:
            raise ValueError(f"{name}: IP Group members must be a non-empty list of ingress trunks")
        for trunk in members:
            if not isinstance(trunk, str) or trunk not in trunks or trunks[trunk][0] != "inbound":
                raise ValueError(f"{name}: each IP Group member must name an ingress trunk")
            if trunk in membership:
                raise ValueError(f"{trunk}: ingress trunk appears more than once in IP Groups")
            membership[trunk] = (name, limit)
    return membership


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


def from_identity_checks():
    return [
        'if (list_hdr_has_option("Proxy-Require", "privacy") || list_hdr_has_option("Require", "privacy")) {',
        r'    append_to_reply("Unsupported: privacy\r\n");',
        '    send_reply(420, "Bad Extension");',
        '    exit;',
        '}',
        'if (is_present_hf("Privacy") && ($hdrcnt(Privacy) != 1 ||',
        '    $(hdr(Privacy){s.trim}{s.tolower}) != "none")) {',
        '    send_reply(500, "Privacy Service Unavailable");',
        '    exit;',
        '}',
        'if ($hdrcnt(From) != 1 || $fU == NULL) {',
        '    send_reply(400, "Invalid Caller ID");',
        '    exit;',
        '}',
    ]


def render_asserted_caller_id(policy, listener, v2, transport):
    lines = ['if (is_present_hf("P-Asserted-Identity")) {']
    if transport == "tls":
        lines.extend([
            '    if (!is_peer_verified()) {',
            '        send_reply(403, "Unverified TLS Peer");',
            '        exit;',
            '    }',
        ])
    lines.extend([
        '    if ($hdrcnt(P-Asserted-Identity) != 1 || $(hdr(P-Asserted-Identity){s.len}) > 512 ||',
        '        $hdr(P-Asserted-Identity) =~ ",") {',
        '        send_reply(400, "Ambiguous Asserted Identity");',
        '        exit;',
        '    }',
        '    $var(nap_pai_uri) = $ai;',
        '    if ($var(nap_pai_uri) == NULL || !($(var(nap_pai_uri){s.tolower}) =~ "^(sip|sips|tel):")) {',
        '        send_reply(400, "Invalid Asserted Identity");',
        '        exit;',
        '    }',
        '    $var(nap_pai_number) = $(var(nap_pai_uri){uri.user});',
        '    if ($var(nap_pai_number) == NULL || !($var(nap_pai_number) =~ "^[+]?[0-9]{1,15}$")) {',
        '        send_reply(400, "Invalid Asserted Number");',
        '        exit;',
        '    }',
        '    switch ($var(nap_pai_number)) {',
        *(f'    case "{number}":' for number in policy.allowed),
    ])
    if v2:
        lines.append('        $var(routing_v2_a_original) = $var(nap_pai_number);')
    elif policy.replacement is None:
        lines.append(f'        $var(caller_id_from) = "<sip:" + $var(nap_pai_number) + "@{listener}>";')
    lines.extend([
        '        break;',
        '    default:',
        '        send_reply(403, "Asserted Caller ID Not Allowed");',
        '        exit;',
        '    }',
        '    remove_hf("P-Asserted-Identity");',
        '}',
    ])
    return lines


def render_caller_id_policies(policies, listener, v2_ingresses=(), asserted_identity=None):
    lines = []
    for trunk, policy in sorted(policies.items()):
        if trunk in v2_ingresses:
            from_line = '        $var(routing_v2_a_original) = $fU;'
        elif policy.replacement is None:
            from_line = f'        $var(caller_id_from) = "<sip:" + $fU + "@{listener}>";'
        else:
            from_line = f'        $var(caller_id_from) = "<sip:{policy.replacement}@{listener}>";'
        lines.extend([
            f'if ($var(ingress_trunk) == "{trunk}") {{',
            *(f"    {line}" for line in from_identity_checks()),
            '    switch ($fU) {',
            *(f'    case "{number}":' for number in policy.allowed),
            from_line,
            '        break;',
            '    default:',
            '        send_reply(403, "Caller ID Not Allowed");',
            '        exit;',
            '    }',
        ])
        if asserted_identity and trunk in asserted_identity:
            lines.extend(f"    {line}" for line in render_asserted_caller_id(
                policy, listener, trunk in v2_ingresses, asserted_identity[trunk]))
        lines.append("}")
    return lines


@dataclass(frozen=True)
class NumberRegexReplacement:
    pattern: str
    replacement: str

    def apply(self, number):
        match = re.fullmatch(self.pattern, number)
        if match is None:
            return number
        return re.sub(r"\$([1-9])", lambda reference: match[int(reference[1])], self.replacement)

    def engine_replacement(self):
        return self.replacement.replace("$", "\\")


NUMBER_REGEX_ATOM = r"[0-9]+|\[0-9\](?:\{[1-9][0-9]?(?:,[1-9][0-9]?)?\})?"
NUMBER_REGEX_TOKEN = re.compile(rf"\(({NUMBER_REGEX_ATOM})\)|({NUMBER_REGEX_ATOM})")


def read_number_regex_replacement(row):
    require_fields(row, ("pattern", "replacement"))
    pattern, replacement = row["pattern"], row["replacement"]
    if not isinstance(pattern, str) or not 3 <= len(pattern) <= 160 or pattern[0] != "^" or pattern[-1] != "$":
        raise ValueError("regex_replace.pattern requires an anchored digit expression")
    body = pattern[1:-1]
    tokens = list(NUMBER_REGEX_TOKEN.finditer(body))
    if "".join(token[0] for token in tokens) != body:
        raise ValueError("regex_replace.pattern supports digits, digit classes and unnested capture groups")
    captures = []
    input_maximum = variable_widths = 0
    for token in tokens:
        atom = token[1] or token[2]
        if atom.startswith("["):
            lower, _, upper = atom.removeprefix("[0-9]").strip("{}").partition(",")
            minimum = int(lower or "1")
            maximum = int(upper or lower or "1")
        else:
            minimum = maximum = len(atom)
        if minimum > maximum:
            raise ValueError("regex_replace.pattern has an inverted range")
        variable_widths += minimum != maximum
        input_maximum += maximum
        if token[1]:
            captures.append(maximum)
    if input_maximum > 20 or variable_widths > 1 or len(captures) > 9:
        raise ValueError("regex_replace.pattern exceeds 20 digits, one variable-width atom or nine captures")
    if not isinstance(replacement, str) or not re.fullmatch(r"(?:[0-9]|\$[1-9]){1,20}", replacement):
        raise ValueError("regex_replace.replacement requires digits and references $1 through $9")
    parts = re.findall(r"\$[1-9]|[0-9]", replacement)
    references = [int(part[1]) for part in parts if part.startswith("$")]
    if any(index > len(captures) for index in references):
        raise ValueError("regex_replace.replacement references an undefined capture")
    if len(parts) - len(references) + sum(captures[index - 1] for index in references) > 20:
        raise ValueError("regex_replace.replacement may exceed 20 digits")
    return NumberRegexReplacement(pattern, replacement)


@dataclass(frozen=True)
class NumberProfile:
    strip: int
    prepend: str
    match_prefix: str = ""
    regex_replacement: NumberRegexReplacement | None = None

    def apply(self, number):
        if self.regex_replacement:
            return self.regex_replacement.apply(number)
        if self.match_prefix and not number.startswith(self.match_prefix):
            return number
        return self.prepend + number[self.strip:]

    def describe(self, number):
        if self.regex_replacement:
            rule = self.regex_replacement
            return {"regex_replace": {"pattern": rule.pattern, "replacement": rule.replacement},
                    "applied": re.fullmatch(rule.pattern, number) is not None}
        if not self.match_prefix:
            return {"strip": self.strip, "prepend": self.prepend}
        return {"replace_prefix": {"from": self.match_prefix, "to": self.prepend},
                "applied": number.startswith(self.match_prefix)}


def read_number_profiles(rows):
    if not isinstance(rows, dict):
        raise ValueError("number_profiles must be an object")
    profiles = {}
    for name, row in rows.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("invalid number profile ID")
        if isinstance(row, dict) and "regex_replace" in row:
            require_fields(row, ("regex_replace",))
            profiles[name] = NumberProfile(0, "", regex_replacement=read_number_regex_replacement(row["regex_replace"]))
            continue
        if isinstance(row, dict) and "replace_prefix" in row:
            require_fields(row, ("replace_prefix",))
            replacement = row["replace_prefix"]
            require_fields(replacement, ("from", "to"))
            source, destination = replacement["from"], replacement["to"]
            if not isinstance(source, str) or not re.fullmatch(r"[0-9]{1,20}", source):
                raise ValueError(f"{name}: replace_prefix.from must contain 1–20 ASCII digits")
            if not isinstance(destination, str) or not re.fullmatch(r"[0-9]{1,12}", destination):
                raise ValueError(f"{name}: replace_prefix.to must contain 1–12 ASCII digits")
            profiles[name] = NumberProfile(len(source), destination, source)
            continue
        require_fields(row, ("strip", "prepend"))
        strip, prepend = row["strip"], row["prepend"]
        if type(strip) is not int or not 0 <= strip <= 20:
            raise ValueError(f"{name}: strip must be between 0 and 20")
        if not isinstance(prepend, str) or not re.fullmatch(r"[0-9]{0,12}", prepend):
            raise ValueError(f"{name}: prepend must contain at most twelve digits")
        profiles[name] = NumberProfile(strip, prepend)
    return profiles


@dataclass(frozen=True)
class Tariff:
    prefix: str
    start: int
    end: int
    cost: int


def tariff_time(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        raise ValueError("tariff timestamp must use YYYY-MM-DDTHH:MM:SSZ")
    return int(datetime.fromisoformat(value).timestamp())


def read_tariffs(rows):
    if not isinstance(rows, list) or len(rows) > 64:
        raise ValueError("tariffs must contain at most 64 entries per member")
    tariffs = []
    for row in rows:
        require_fields(row, ("prefix", "valid_from", "valid_until", "cost_micros_per_minute"))
        prefix, cost = row["prefix"], row["cost_micros_per_minute"]
        if not isinstance(prefix, str) or not re.fullmatch(r"[0-9]{1,20}", prefix):
            raise ValueError("tariff prefix must contain 1–20 ASCII digits")
        if type(cost) is not int or not 0 <= cost <= 10**12:
            raise ValueError("tariff cost must be a nonnegative integer in currency millionths")
        start, end = tariff_time(row["valid_from"]), tariff_time(row["valid_until"])
        if not 0 <= start < end:
            raise ValueError("tariff validity window must be increasing and start after the Unix epoch")
        tariffs.append(Tariff(prefix, start, end, cost))
    ordered = sorted(tariffs, key=lambda tariff: (-len(tariff.prefix), tariff.prefix, tariff.start))
    for previous, current in zip(ordered, ordered[1:]):
        if previous.prefix == current.prefix and current.start < previous.end:
            raise ValueError("overlapping tariff windows for the same member and prefix")
    return tuple(ordered)


@dataclass(frozen=True)
class GroupMember:
    trunk: str
    priority: int
    cost_micros_per_minute: int
    target: str
    tariffs: tuple[Tariff, ...]
    weight: int
    media_profile: str | None

    def eligible_tariff(self, number, instant):
        return next((tariff for tariff in self.tariffs
                     if number.startswith(tariff.prefix) and tariff.start <= instant < tariff.end), None)


@dataclass(frozen=True)
class RouteGroup:
    strategy: str
    currency: str
    members: tuple[GroupMember, ...]
    failover_retries: int
    failover_responses: tuple[int, ...]
    disabled_members: tuple[str, ...]
    availability: str
    max_caps: int | None
    max_sessions: int | None

    @property
    def runtime_selection(self):
        return (self.availability == "probe" or self.strategy == "weighted"
                or any(member.tariffs for member in self.members))


def read_route_groups(rows, trunks, profiles):
    if not isinstance(rows, dict):
        raise ValueError("route_groups must be an object")
    groups = {}
    for name, row in rows.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("invalid route group ID")
        fields = ("strategy", "currency", "members")
        if isinstance(row, dict) and "failover" in row:
            fields += ("failover",)
        if isinstance(row, dict) and "availability" in row:
            fields += ("availability",)
        if isinstance(row, dict) and "max_caps" in row:
            fields += ("max_caps",)
        if isinstance(row, dict) and "max_sessions" in row:
            fields += ("max_sessions",)
        require_fields(row, fields)
        max_caps = row.get("max_caps")
        max_sessions = row.get("max_sessions")
        for setting, limit in (("max_caps", max_caps), ("max_sessions", max_sessions)):
            if setting in row and (type(limit) is not int or not 1 <= limit <= 2147483647):
                raise ValueError(f"{name}: {setting} requires a positive signed 32-bit integer")
        availability = row.get("availability", "static")
        if availability not in ("static", "probe"):
            raise ValueError(f"{name}: invalid route group availability policy")
        strategy, currency, members = row["strategy"], row["currency"], row["members"]
        if strategy not in ("priority", "least_cost", "weighted"):
            raise ValueError(f"{name}: invalid route group strategy")
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError(f"{name}: currency must be a three-letter uppercase code")
        if not isinstance(members, list) or not 1 <= len(members) <= 32:
            raise ValueError(f"{name}: route group must have one to 32 members")
        seen = set()
        endpoints = set()
        ordered = []
        disabled = []
        for entry in members:
            fields = ("trunk", "priority", "cost_micros_per_minute")
            if isinstance(entry, dict) and "tariffs" in entry:
                fields += ("tariffs",)
            if isinstance(entry, dict) and "weight" in entry:
                fields += ("weight",)
            if isinstance(entry, dict) and "enabled" in entry:
                fields += ("enabled",)
            if isinstance(entry, dict) and "media_profile" in entry:
                fields += ("media_profile",)
            require_fields(entry, fields)
            enabled = entry.get("enabled", True)
            if type(enabled) is not bool:
                raise ValueError(f"{name}: group member enabled must be boolean")
            trunk, priority, cost = entry["trunk"], entry["priority"], entry["cost_micros_per_minute"]
            if not isinstance(trunk, str) or trunk not in trunks or trunks[trunk][0] != "outbound":
                raise ValueError(f"{name}: group member must reference an outbound trunk")
            endpoint = trunks[trunk][1:]
            if trunk in seen or endpoint in endpoints:
                raise ValueError(f"{name}: duplicate group member or endpoint")
            if type(priority) is not int or not 0 <= priority <= 65535:
                raise ValueError(f"{name}: priority must be between 0 and 65535")
            if type(cost) is not int or not 0 <= cost <= 10**12:
                raise ValueError(f"{name}: cost must be a nonnegative integer in currency millionths")
            seen.add(trunk)
            endpoints.add(endpoint)
            ip, port, transport = endpoint
            suffix = ";transport=tcp" if transport == "tcp" else ""
            tariffs = read_tariffs(entry.get("tariffs", []))
            if tariffs and strategy != "least_cost":
                raise ValueError(f"{name}: tariffs require the least_cost strategy")
            weight = entry.get("weight", 1)
            if "weight" in entry and strategy != "weighted":
                raise ValueError(f"{name}: weight requires the weighted strategy")
            if type(weight) is not int or not 1 <= weight <= 1000:
                raise ValueError(f"{name}: weight must be between 1 and 1000")
            media = entry.get("media_profile")
            if "media_profile" in entry and (not isinstance(media, str) or media not in profiles):
                raise ValueError(f"{name}: member {trunk} references an unknown media profile")
            if enabled:
                ordered.append(GroupMember(trunk, priority, cost, f"@{ip}:{port}{suffix}", tariffs, weight, media))
            else:
                disabled.append(trunk)
        if not ordered:
            raise ValueError(f"{name}: route group must have an enabled member")
        if strategy == "least_cost":
            ordered.sort(key=lambda member: (member.cost_micros_per_minute, member.priority, member.trunk))
        elif strategy == "priority":
            ordered.sort(key=lambda member: (member.priority, member.trunk))
        else:
            ordered.sort(key=lambda member: member.trunk)
        retries, responses = 0, ()
        if "failover" in row:
            failover = row["failover"]
            require_fields(failover, ("retries", "responses"))
            retries, configured_responses = failover["retries"], failover["responses"]
            if type(retries) is not int or not 1 <= retries < len(members):
                raise ValueError(f"{name}: failover retries must fit the number of alternate trunks")
            if (not isinstance(configured_responses, list) or not configured_responses
                    or any(type(code) is not int or code not in RETRYABLE_SIP_RESPONSES for code in configured_responses)
                    or len(set(configured_responses)) != len(configured_responses)):
                raise ValueError(f"{name}: invalid or duplicate failover SIP responses")
            if strategy == "weighted" or any(member.tariffs for member in ordered):
                raise ValueError(f"{name}: failover requires static priority or cost ordering")
            responses = tuple(sorted(configured_responses))
        groups[name] = RouteGroup(strategy, currency, tuple(ordered), min(retries, len(ordered) - 1),
                                  responses, tuple(sorted(disabled)), availability, max_caps, max_sessions)
    return groups


def group_media_profile(group, route_media, profiles):
    overrides = [member for member in group.members if member.media_profile is not None] if group else []
    if not overrides:
        return route_media
    if group.failover_retries:
        raise ValueError("member media profiles require a route without retries")
    if not route_media:
        raise ValueError("member media profiles require an explicit route media profile")
    base = profiles[route_media]
    for member in overrides:
        override = profiles[member.media_profile]
        if (replace(override, allowed=base.allowed, preferred=base.preferred) != base
                or (base.allowed and (not override.allowed or not set(override.allowed).issubset(base.allowed)))):
            raise ValueError(f"member {member.trunk} media profile must preserve transport and media policy "
                             "and stay within the route codec list")
    if group.runtime_selection:
        return route_media
    return group.members[0].media_profile or route_media


@dataclass(frozen=True)
class Route:
    inbound: str
    outbound: str
    number: str
    selector: str
    number_length: int | None
    min_number_length: int | None
    max_number_length: int | None
    scheme: str
    target: str
    media: str
    number_profile: str
    manipulation: NumberProfile
    group_id: str
    group: RouteGroup | None
    uri_parameters: str
    request_domain: str | None
    call_direction: str | None
    v2 = None

    @property
    def length_bounds(self):
        if self.selector == "number":
            return len(self.number), len(self.number)
        if self.number_length is not None:
            return self.number_length, self.number_length
        return self.min_number_length or len(self.number), self.max_number_length or 20

    @property
    def has_explicit_length(self):
        return self.number_length is not None or self.min_number_length is not None or self.max_number_length is not None

    @property
    def pattern(self):
        if self.selector == "number":
            return f"^{self.number}$"
        if not self.has_explicit_length:
            return f"^{self.number}[0-9]{{0,{20 - len(self.number)}}}$"
        minimum, maximum = self.length_bounds
        min_suffix, max_suffix = minimum - len(self.number), maximum - len(self.number)
        if max_suffix == 0:
            return f"^{self.number}$"
        quantifier = str(min_suffix) if min_suffix == max_suffix else f"{min_suffix},{max_suffix}"
        return f"^{self.number}[0-9]{{{quantifier}}}$"

    def precedence(self):
        minimum, maximum = self.length_bounds
        width = maximum - minimum
        # Keep the compiled order of existing fixed-length selectors, which never overlap.
        length_order = minimum if width == 0 else -minimum
        return (self.selector != "number", -len(self.number) if self.selector != "number" else 0,
                not self.has_explicit_length, self.inbound, self.number, width, length_order)

    def domain_target(self, target):
        return f"@{self.request_domain}:{target.split(':', 1)[1]}"


@dataclass(frozen=True)
class V2Route:
    v2: RoutingRoute
    outbound: str
    scheme: str
    target: str
    group_id: str
    group: RouteGroup | None
    media: str
    egress_policy: EgressNumberPolicy | None = None
    group_egress_policies: tuple[EgressNumberPolicy | None, ...] = ()
    dynamic_egress_policies: tuple[EgressNumberPolicy, ...] = ()

    request_domain = None
    uri_parameters = ""

    @property
    def inbound(self):
        return self.v2.inbound

    @property
    def call_direction(self):
        return self.v2.direction

    @property
    def uses_retry_caller_id(self):
        if self.group is None or not self.group.failover_retries:
            return False
        policies = self.dynamic_egress_policies or self.group_egress_policies
        return any(nap is not None and nap.a.mode != "inherit" for nap in policies)

    @property
    def uses_regex(self):
        policies = (self.egress_policy, *self.group_egress_policies, *self.dynamic_egress_policies)
        return (self.v2.a.manipulation.regex is not None or self.v2.b.manipulation.regex is not None
                or any(policy.uses_regex for policy in policies if policy is not None))


def read_uri_parameters(settings):
    if not isinstance(settings, dict) or len(settings) > 8:
        raise ValueError("uri_parameters must be an object with at most eight entries")
    suffix = []
    for name, value in sorted(settings.items()):
        if name == "user":
            if value not in ("phone", "ip"):
                raise ValueError("URI user parameter must be phone or ip")
        elif not re.fullmatch(r"x-[a-z0-9][a-z0-9-]{0,30}", name):
            raise ValueError("URI parameter names must be user or a lowercase x- extension")
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._~-]{1,64}", value)):
            raise ValueError("invalid URI parameter value")
        suffix.append(f";{name}" if value is None else f";{name}={value}")
    return "".join(suffix)


def read_direction_limits(settings):
    if not isinstance(settings, dict) or settings.keys() - {"inbound", "outbound"}:
        raise ValueError("direction_limits must be an object keyed by inbound or outbound")
    for direction, limits in settings.items():
        if not isinstance(limits, dict) or not limits or limits.keys() - {"max_caps", "max_sessions"}:
            raise ValueError(f"{direction}: direction limits require max_caps or max_sessions")
        for setting, limit in limits.items():
            if type(limit) is not int or not 1 <= limit <= 2147483647:
                raise ValueError(f"{direction}: {setting} requires a positive signed 32-bit integer")
    return settings


def read_route_selector(row, selector):
    value = row[selector]
    if selector == "number_regex":
        match = (re.fullmatch(r"\^([0-9]{0,19})\[0-9\]\{([1-9][0-9]?)\}\$", value)
                 if isinstance(value, str) else None)
        if match:
            prefix, suffix_length = match.groups()
            length = len(prefix) + int(suffix_length)
            if length <= 20:
                return prefix, length, None, None
        raise ValueError("number_regex requires an anchored [0-9]{n} suffix with an optional literal digit prefix (1–20 digits)")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,20}", value):
        raise ValueError(f"route {selector} must contain 1–20 ASCII digits")
    for field in ("number_length", "min_number_length", "max_number_length"):
        if field in row and (type(row[field]) is not int or not len(value) <= row[field] <= 20):
            raise ValueError(f"{field} must be an integer between the prefix length and 20")
    length = row.get("number_length")
    minimum = row.get("min_number_length")
    maximum = row.get("max_number_length")
    if length is not None and (minimum is not None or maximum is not None):
        raise ValueError("number_length cannot be combined with min_number_length or max_number_length")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("min_number_length cannot exceed max_number_length")
    return value, length, minimum, maximum


def read_routes(rows, trunks, profiles, number_profiles, groups, direction_limits):
    if not isinstance(rows, list) or not rows:
        raise InvalidRoutesError()
    routes, seen = [], set()
    for row in rows:
        selector = next((key for key in ("prefix", "number_regex") if isinstance(row, dict) and key in row), "number")
        group_field = isinstance(row, dict) and "route_group" in row
        fields = ("inbound", "route_group" if group_field else "outbound", selector)
        if selector == "prefix":
            fields += tuple(field for field in ("number_length", "min_number_length", "max_number_length")
                            if field in row)
        if isinstance(row, dict) and "media_profile" in row:
            fields += ("media_profile",)
        if isinstance(row, dict) and "number_profile" in row:
            fields += ("number_profile",)
        if isinstance(row, dict) and "uri_parameters" in row:
            fields += ("uri_parameters",)
        if isinstance(row, dict) and "request_domain" in row:
            fields += ("request_domain",)
        if isinstance(row, dict) and "call_direction" in row:
            fields += ("call_direction",)
        require_fields(row, fields)
        direction = row.get("call_direction")
        if ("call_direction" in row or direction_limits) and direction not in ("inbound", "outbound"):
            raise ValueError("routes require call_direction inbound or outbound when directional limits are configured")
        domain = row.get("request_domain")
        if "request_domain" in row:
            label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
            if (not isinstance(domain, str) or len(domain) > 253
                    or not re.fullmatch(rf"(?:{label}\.)+[a-z](?:[a-z0-9-]{{0,61}}[a-z0-9])?", domain)):
                raise ValueError("request_domain must be a lowercase DNS hostname")
        uri_parameters = read_uri_parameters(row.get("uri_parameters", {}))
        source = row["inbound"]
        if not isinstance(source, str) or source not in trunks or trunks[source][0] != "inbound":
            raise ValueError("route must reference a configured inbound trunk")
        group_id, group = "", None
        if group_field:
            group_id = row["route_group"]
            if not isinstance(group_id, str) or group_id not in groups:
                raise ValueError("route must reference a configured route group")
            group = groups[group_id]
            if any(trunks[member.trunk][3] != trunks[source][3] for member in group.members):
                raise ValueError("all group members must keep the inbound SIP transport")
            destination = group.members[0].trunk
        else:
            destination = row["outbound"]
            if not isinstance(destination, str) or destination not in trunks or trunks[destination][0] != "outbound":
                raise ValueError("route must reference a configured outbound trunk")
        number, number_length, minimum, maximum = read_route_selector(row, selector)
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
        media = group_media_profile(group, media, profiles)
        number_profile = row.get("number_profile", "")
        if "number_profile" in row and (not isinstance(number_profile, str) or number_profile not in number_profiles):
            raise ValueError(f"route for {source} and {number} references an unknown number profile")
        manipulation = number_profiles[number_profile] if number_profile else NumberProfile(0, "")
        route = Route(source, destination, number, selector, number_length, minimum, maximum, scheme,
                      f"@{ip}:{port}{suffix}", media, number_profile, manipulation, group_id, group,
                      uri_parameters, domain, direction)
        minimum_length, maximum_length = route.length_bounds
        # A legacy bare 20-digit prefix may coexist with an explicit fixed length.
        bare_at_limit = len(number) == 20 and not route.has_explicit_length
        key = (source, selector == "number", number, minimum_length, maximum_length, bare_at_limit)
        if key in seen:
            raise ValueError(f"duplicate route for {source} and {row[selector]}")
        seen.add(key)
        if not manipulation.match_prefix and (
                manipulation.strip > minimum_length or (selector != "number" and manipulation.strip == minimum_length)):
            raise ValueError(f"route for {source} and {number} strips too many digits")
        if selector == "number" and not manipulation.apply(number):
            raise ValueError(f"route for {source} and {number} produces an empty number")
        routes.append(route)
    return sorted(routes, key=Route.precedence)


def append_evaluation(variable, entries, indent=""):
    # A dash denotes an observed empty set. Tokens come only from validated IDs
    # and compiler-owned labels, never from SIP headers or numbers.
    return [f'{indent}if ($var({variable}) == "-") {{',
            f'{indent}    $var({variable}) = "{entries}";',
            f'{indent}}} else {{',
            f'{indent}    $var({variable}) = $var({variable}) + " {entries}";',
            f'{indent}}}']


def close_probe_selection(lines, trunk, trace_evaluation):
    if trace_evaluation:
        lines.append("} else {")
        lines.extend(append_evaluation("trace_exclusions", f"{trunk}:probe_ineligible", "    "))
    lines.append("}")


def nap_identity_assignments(trunk, nap_from, nap_ua, nap_proxy_route, nap_rtp):
    if nap_from:
        yield f'$var(nap_egress_from) = "{nap_from.get(trunk, "")}";'
    if nap_ua:
        yield f'$var(nap_ua_egress) = "{nap_ua.get(trunk, "")}";'
    if nap_rtp:
        yield f'$var(nap_rtp_egress) = "{nap_rtp[trunk]}";'
    if nap_proxy_route:
        yield f'$var(nap_proxy_route) = "{nap_proxy_route.get(trunk, "")}";'


def render_tariff_selection(group, called_number="$rU", *, international=False, member_var=None, availability_trace=None,
                            trace_provenance=False, trace_evaluation=False, trunk_listeners=None, rtcp_mux=None,
                            nap_from=None, nap_ua=None, nap_proxy_route=None, nap_rtp=None):
    # Compare compact ranks in OpenSIPS while preserving exact integer prices.
    ranks = {key: rank for rank, key in enumerate(sorted({
        (cost, member.priority, member.trunk)
        for member in group.members
        for cost in (member.cost_micros_per_minute, *(tariff.cost for tariff in member.tariffs))
    }))}
    lines = ['$var(tariff_time) = $Ts;', '$var(best_tariff) = -1;']
    prefix_anchor = "^[+]?" if international else "^"
    probed = group.availability == "probe"
    for member in group.members:
        candidate = []
        base = ranks[(member.cost_micros_per_minute, member.priority, member.trunk)]
        candidate.append(f'$var(tariff_rank) = {base};')
        for i, tariff in enumerate(member.tariffs):
            rank = ranks[(tariff.cost, member.priority, member.trunk)]
            qualifier = "if" if i == 0 else "else if"
            candidate.append(f'{qualifier} ({called_number} =~ "{prefix_anchor}{tariff.prefix}" && $var(tariff_time) >= {tariff.start} && '
                         f'$var(tariff_time) < {tariff.end}) {{ $var(tariff_rank) = {rank}; }}')
        candidate.extend(['if ($var(best_tariff) < 0 || $var(tariff_rank) < $var(best_tariff)) {',
                          '    $var(best_tariff) = $var(tariff_rank);',
                          f'    $var(tariff_target) = "{member.target}";'])
        if member_var is not None:
            candidate.append(f'    $var({member_var}) = "{member.trunk}";')
        if rtcp_mux is not None:
            candidate.append(f'    $var(nap_rtcp_mux) = {int(member.trunk in rtcp_mux)};')
        candidate.extend(f"    {line}" for line in nap_identity_assignments(member.trunk, nap_from, nap_ua, nap_proxy_route, nap_rtp))
        if trace_provenance:
            candidate.append(f'    $var(trace_selected_trunk) = "{member.trunk}";')
        if trunk_listeners:
            candidate.append(f'    {trunk_listeners[member.trunk][1].force()}')
        candidate.append("}")
        if probed:
            lines.append(f"if ($shv(probe_state_{member.trunk}) == 1) {{")
            lines.extend(f"    {line}" for line in candidate)
            close_probe_selection(lines, member.trunk, trace_evaluation)
        else:
            lines.extend(candidate)
    if probed:
        lines.extend(reject_no_healthy_trunk("$var(best_tariff) < 0", availability_trace))
    return lines


def reject_no_healthy_trunk(condition, availability_trace):
    lines = [f"if ({condition}) {{", '    send_reply(503, "No Healthy Trunk");']
    if availability_trace:
        lines.append(f"    {availability_trace}")
    return lines + ["    exit;", "}"]


def render_weighted_selection(group, *, member_var=None, availability_trace=None, trace_provenance=False, trace_evaluation=False,
                              trunk_listeners=None, rtcp_mux=None, nap_from=None, nap_ua=None, nap_proxy_route=None, nap_rtp=None):
    if group.availability == "probe":
        lines = ["$var(weight_total) = 0;"]
        # Keep the same eligible weights when computing the slot and boundaries.
        for index, member in enumerate(group.members):
            lines.extend([
                f"$var(weight_member_{index}) = 0;",
                f"if ($shv(probe_state_{member.trunk}) == 1) {{",
                f"    $var(weight_member_{index}) = {member.weight};",
                f"    $var(weight_total) = $var(weight_total) + {member.weight};",
            ])
            close_probe_selection(lines, member.trunk, trace_evaluation)
        lines.extend(reject_no_healthy_trunk("$var(weight_total) == 0", availability_trace))
        lines.extend(['$var(weighted_target) = "";',
                      '$var(weight_slot) = $(ci{s.md5}{s.substr,0,7}{s.hex2dec}) % $var(weight_total);'])
        for index, member in enumerate(group.members):
            lines.extend([
                f"$var(weight_slot) = $var(weight_slot) - $var(weight_member_{index});",
                'if ($var(weighted_target) == "" && $var(weight_slot) < 0) {',
                f'    $var(weighted_target) = "{member.target}";',
            ])
            if member_var is not None:
                lines.append(f'    $var({member_var}) = "{member.trunk}";')
            if rtcp_mux is not None:
                lines.append(f'    $var(nap_rtcp_mux) = {int(member.trunk in rtcp_mux)};')
            lines.extend(f"    {line}" for line in nap_identity_assignments(member.trunk, nap_from, nap_ua, nap_proxy_route, nap_rtp))
            if trace_provenance:
                lines.append(f'    $var(trace_selected_trunk) = "{member.trunk}";')
            if trunk_listeners:
                lines.append(f'    {trunk_listeners[member.trunk][1].force()}')
            lines.append("}")
        return lines

    total = sum(member.weight for member in group.members)
    # Seven hex digits fit in OpenSIPS's signed script integer.
    lines = [f'$var(weight_slot) = $(ci{{s.md5}}{{s.substr,0,7}}{{s.hex2dec}}) % {total};']
    boundary = 0
    for index, member in enumerate(group.members):
        boundary += member.weight
        qualifier = 'if' if index == 0 else 'else if'
        selection = f'$var(weighted_target) = "{member.target}";'
        if member_var is not None:
            selection += f' $var({member_var}) = "{member.trunk}";'
        if rtcp_mux is not None:
            selection += f' $var(nap_rtcp_mux) = {int(member.trunk in rtcp_mux)};'
        selection += "".join(f" {line}" for line in nap_identity_assignments(member.trunk, nap_from, nap_ua, nap_proxy_route, nap_rtp))
        if trace_provenance:
            selection += f' $var(trace_selected_trunk) = "{member.trunk}";'
        if trunk_listeners:
            selection += f' {trunk_listeners[member.trunk][1].force()}'
        lines.append(f'{qualifier} ($var(weight_slot) < {boundary}) {{ {selection} }}')
    return lines


def render_probe_selection(route, number_uri, domain_proxy, *, member_var=None, availability_trace=None,
                           trace_provenance=False, trace_evaluation=False, trunk_listeners=None, rtcp_mux=None,
                           nap_from=None, nap_ua=None, nap_proxy_route=None, nap_rtp=None, proxy_pools=None):
    proxy_pools = proxy_pools or {}
    lines = ['$var(healthy_target) = "";']
    if member_var is None:
        lines.append('$var(healthy_queue) = "";')
    retries = route.group.failover_retries
    if trace_provenance and retries and member_var is None:
        lines.append('$var(healthy_trace_queue) = "";')
    if retries or member_var is None:
        lines.append('$var(healthy_retries) = 0;')
    for index, member in enumerate(route.group.members):
        target = route.domain_target(member.target) if route.request_domain else member.target
        retry_slot = f"$var(routing_v2_probe_retry_{index})"
        # The first member can be the primary or be skipped, but cannot be an alternate.
        reserve_alternate = retries and (member_var is None or index > 0)
        if reserve_alternate and member_var is not None:
            lines.append(f"{retry_slot} = 0;")
        eligible = f"$shv(probe_state_{member.trunk}) == 1"
        pool = proxy_pools.get(member.trunk)
        hop = group_proxy_hop(member.trunk)
        if pool:
            eligible += f' && {hop} != ""'
        lines.extend([
            f"if ({eligible}) {{",
            '    if ($var(healthy_target) == "") {',
            f'        $var(healthy_target) = "{target}";',
        ])
        if member_var is not None:
            lines.append(f'        $var({member_var}) = "{member.trunk}";')
        if rtcp_mux is not None:
            lines.append(f'        $var(nap_rtcp_mux) = {int(member.trunk in rtcp_mux)};')
        lines.extend(f"        {line}" for line in nap_identity_assignments(member.trunk, nap_from, nap_ua, nap_proxy_route, nap_rtp))
        if trace_provenance:
            lines.append(f'        $var(trace_selected_trunk) = "{member.trunk}";')
        if trunk_listeners:
            lines.append(f'        {trunk_listeners[member.trunk][1].force()}')
        if pool:
            lines.append(f"        $du = {hop};")
            if pool.include_route:
                lines.append('        $b2b_logic.ctx(nap_proxy_route) = $du + ";lr";')
        elif route.request_domain:
            lines.append(f'        $du = "{route.scheme}:{member.target[1:]}";')
        lines.append("    }")
        if reserve_alternate:
            if member_var is None:
                suffix = render_retry_end(route, member, domain_proxy, pool)
                entry = render_retry_start(member.trunk, number_uri, trunk_listeners, rtcp_mux, nap_from, nap_ua, nap_proxy_route, nap_rtp, pool)
                assignment = f'$var(healthy_queue) = $var(healthy_queue) + {entry} + {suffix};'
            else:
                # Capture the same live health decision for later number processing.
                assignment = f"{retry_slot} = 1;"
            lines.extend([
                f"    else if ($var(healthy_retries) < {retries}) {{",
                f"        {assignment}",
                *([f'        $var(healthy_trace_queue) = $var(healthy_trace_queue) + "{member.trunk}|";']
                  if trace_provenance and member_var is None else []),
                "        $var(healthy_retries) = $var(healthy_retries) + 1;",
                "    }",
            ])
        close_probe_selection(lines, member.trunk, trace_evaluation)
    lines.extend(reject_no_healthy_trunk('$var(healthy_target) == ""', availability_trace))
    if retries and member_var is None:
        lines.extend(['if ($var(healthy_retries) > 0) {',
                      '    $b2b_logic.ctx(failover_uris) = $var(healthy_queue);',
                      *(['    $b2b_logic.ctx(trace_retry_trunks) = $var(healthy_trace_queue);']
                        if trace_provenance else []), '}'])
    return lines


@dataclass(frozen=True)
class DialingRule:
    pattern: str
    strip: int = 0
    prepend: str = ""
    international: bool = True


@dataclass(frozen=True)
class IngressNumberPolicy:
    separators: str
    rules: tuple[DialingRule, ...] = ()

    def normalize(self, number):
        if not re.fullmatch(FORMATTED_NUMBER_PATTERN, number):
            raise ValueError("invalid formatted SIP user")
        digits = number.translate(str.maketrans("", "", self.separators))
        if not self.rules:
            if not re.fullmatch(r"[0-9]{1,20}", digits):
                raise ValueError("simulation number must contain 1–20 ASCII digits")
            return digits, ""
        for rule in self.rules:
            if re.fullmatch(rule.pattern, digits):
                return rule.prepend + digits[rule.strip:], "+" if rule.international else ""
        raise ValueError("invalid called number for the Brazilian E.164 policy")


def render_number_normalization(policies, capture_hmr):
    lines = []
    for trunk, policy in sorted(policies.items()):
        separators = policy.separators
        if policy.rules:
            lines.extend(render_e164_normalization(trunk, policy, capture_hmr))
            continue
        lines.extend([
            f'if ($var(ingress_trunk) == "{trunk}") {{',
            f'    if (!($rU =~ "^[{separators}0-9]{{1,40}}$") || !($rU =~ "^[(0-9]") || !($rU =~ "[0-9]")) {{',
            '        send_reply(400, "Invalid Called Number");', '        exit;', '    }',
            f'    $var(ingress_number_substitution) = "/[{separators}]//g";',
            '    $var(ingress_digits) = $(rU{re.subst,$var(ingress_number_substitution)});',
            '    if (!($var(ingress_digits) =~ "^[0-9]{1,20}$")) {',
            '        send_reply(400, "Invalid Called Number");', '        exit;', '    }',
            '    $rU = $var(ingress_digits);',
        ])
        if capture_hmr:
            lines.append('    $var(hmr_number) = $rU;')
        lines.append('}')
    return lines


def render_e164_normalization(trunk, policy, capture_hmr):
    lines = [f'if ($var(ingress_trunk) == "{trunk}") {{',
             f'    if (!($rU =~ "^[+(0-9][{policy.separators}0-9]{{0,39}}$") || !($rU =~ "[0-9]")) {{',
             '        send_reply(400, "Invalid Called Number");', '        exit;', '    }']
    if policy.separators:
        lines.extend([f'    $var(ingress_number_substitution) = "/[{policy.separators}]//g";',
                      '    $var(ingress_digits) = $(rU{re.subst,$var(ingress_number_substitution)});'])
    else:
        lines.append('    $var(ingress_digits) = $rU;')
    for index, rule in enumerate(policy.rules):
        keyword = "if" if index == 0 else "else if"
        digits = f'$(var(ingress_digits){{s.substr,{rule.strip},0}})' if rule.strip else '$var(ingress_digits)'
        prefix = "+" if rule.international else ""
        lines.extend([f'    {keyword} ($var(ingress_digits) =~ "^{rule.pattern}$") {{',
                      f'        $rU = "{rule.prepend}" + {digits};',
                      f'        $var(e164_prefix) = "{prefix}";', '    }'])
    lines.extend(['    else {', '        send_reply(400, "Invalid Called Number");', '        exit;', '    }'])
    if capture_hmr:
        lines.append('    $var(hmr_number) = $rU;')
    lines.append('}')
    return lines


def render_v2_normalization(leg, policy):
    original_name, normalized_name = f"routing_v2_{leg}_original", f"routing_v2_{leg}_normalized"
    original, normalized = f"$var({original_name})", f"$var({normalized_name})"
    lines = [f"{normalized} = {original};"]
    if policy and policy.separators:
        lines.extend(render_remove_number_separators(policy.separators, original_name, normalized_name))
    if policy and policy.rules:
        for index, rule in enumerate(policy.rules):
            qualifier = "if" if index == 0 else "else if"
            digits = f'$(var(routing_v2_{leg}_normalized){{s.substr,{rule.strip},0}})' if rule.strip else normalized
            lines.extend([
                f'{qualifier} ({normalized} =~ "^{rule.pattern}$") {{',
                f'    {normalized} = "{"+" if rule.international else ""}{rule.prepend}" + {digits};',
                '}',
            ])
        lines.extend(['else {', f'    {normalized} = NULL;', '}'])
    lines.extend([
        f'if (!{render_number_input_guard(normalized_name, original=False)}) {{',
        f'    {normalized} = NULL;', '}',
    ])
    return lines


def render_v2_ingress(ingresses, normalization, capture_hmr):
    lines = []
    for trunk in sorted(ingresses):
        lines.extend([
            f'if ($var(ingress_trunk) == "{trunk}") {{',
            '    $var(routing_v2_b_original) = $rU;',
            f'    if (!{render_number_input_guard("routing_v2_b_original", original=True)}) {{',
            '        send_reply(400, "Invalid Called Number");',
            '        exit;', '    }',
        ])
        for leg in ("a", "b"):
            lines.extend(f"    {line}" for line in render_v2_normalization(leg, normalization.get(trunk)))
        if capture_hmr:
            lines.extend([
                '    if ($var(routing_v2_b_normalized) =~ "^[+]") {',
                '        $var(hmr_number) = $(var(routing_v2_b_normalized){s.substr,1,0});',
                '    } else if ($var(routing_v2_b_normalized) != NULL) {',
                '        $var(hmr_number) = $var(routing_v2_b_normalized);', '    }',
            ])
        lines.append("}")
    return lines


def render_v2_condition(route):
    conditions = [
        render_number_filter(number.filter, f"routing_v2_{leg}_{number.filter.source}")
        for leg, number in (("a", route.a), ("b", route.b))
    ]
    if route.period.start is not None:
        conditions.insert(0, f"$Ts >= {route.period.start}")
    if route.period.end is not None:
        conditions.insert(0, f"$Ts < {route.period.end}")
    return " && ".join(conditions)


def render_v2_number(number, leg, limit, nap, output):
    lines = []
    operation = number.manipulation
    if nap is not None and nap.mode == "replace":
        operation = nap.manipulation
    source = f"routing_v2_{leg}_{operation.source}"
    if nap is not None and nap.mode == "compose":
        base = f"routing_v2_{leg}_route_base"
        lines.extend(render_number_manipulation(operation, source, base, max_digits=limit))
        operation, source = nap.manipulation, base
    lines.extend(render_number_manipulation(operation, source, output, max_digits=limit))
    return lines


def render_v2_dynamic_number(route, number, leg, limit):
    policies = [(nap.trunk, policy) for nap in route.dynamic_egress_policies
                if (policy := getattr(nap, leg)).mode != "inherit"]
    output_name = f"routing_v2_{leg}_egress"
    if not policies:
        return render_v2_number(number, leg, limit, None, output_name)

    # Inherited and composed policies share one compiled route operation.
    # A replacing policy reads ingress directly, even if the route base is invalid.
    member = "$var(routing_v2_selected_nap)"
    output = f"$var({output_name})"
    base_name = f"routing_v2_{leg}_route_base"
    replacements = [trunk for trunk, policy in policies if policy.mode == "replace"]
    lines = [f"{output} = NULL;"]
    if len(replacements) < len(route.group.members):
        base_lines = render_v2_number(number, leg, limit, None, base_name)
        base_lines.append(f"{output} = $var({base_name});")
        if replacements:
            guard = " && ".join(f'{member} != "{trunk}"' for trunk in replacements)
            lines.extend([f"if ({guard}) {{", *(f"    {line}" for line in base_lines), "}"])
        else:
            lines.extend(base_lines)
    lines.append(f"switch ({member}) {{")
    for trunk, policy in policies:
        operation = policy.manipulation
        source = base_name if policy.mode == "compose" else f"routing_v2_{leg}_{operation.source}"
        lines.append(f'case "{trunk}":')
        lines.extend(f"    {line}" for line in render_number_manipulation(
            operation, source, output_name, max_digits=limit))
        lines.append("    break;")
    lines.extend(["default:", "    break;", "}"])
    return lines


def render_v2_egress(route, policy, listener):
    lines = []
    for leg, number, limit in (("a", route.v2.a, CALLER_ID_MAX_DIGITS), ("b", route.v2.b, MAX_DIGITS)):
        nap = getattr(route.egress_policy, leg) if route.egress_policy is not None else None
        if route.dynamic_egress_policies:
            lines.extend(render_v2_dynamic_number(route, number, leg, limit))
        else:
            lines.extend(render_v2_number(number, leg, limit, nap, f"routing_v2_{leg}_egress"))
    lines.extend([
        'if ($var(routing_v2_a_egress) == NULL || $var(routing_v2_b_egress) == NULL) {',
        '    send_reply(484, "Invalid Egress Number");',
        '    exit;', '}',
        'switch ($var(routing_v2_a_egress)) {',
        *(f'case "{number}":' for number in policy.allowed),
        f'    $var(caller_id_from) = "<sip:" + $var(routing_v2_a_egress) + "@{listener}>";',
        '    break;',
        'default:',
        '    send_reply(403, "Caller ID Not Allowed");', '    exit;', '}',
    ])
    return lines


def render_retry_suffix(route, member, domain_proxy):
    target = route.domain_target(member.target) if route.request_domain else member.target
    proxy = f"^{route.scheme}:{member.target[1:]}" if domain_proxy else ""
    return f"{target}{route.uri_parameters}{proxy}|"


def render_retry_end(route, member, domain_proxy, pool, *, delimiter="|"):
    if not pool:
        suffix = render_retry_suffix(route, member, domain_proxy)
        return f'"{suffix.removesuffix("|")}{delimiter}"'
    target = route.domain_target(member.target) if route.request_domain else member.target
    return f'"{target}{route.uri_parameters}^" + {group_proxy_hop(member.trunk)} + "{delimiter}"'


def render_retry_start(trunk, uri, trunk_listeners, rtcp_mux=None, nap_from=None, nap_ua=None, nap_proxy_route=None, nap_rtp=None, pool=None):
    proxy_prefix = ""
    prefix = str(int(trunk in rtcp_mux)) if rtcp_mux is not None else ""
    if nap_from:
        prefix += nap_from.get(trunk, "") + "&"
    if nap_ua:
        prefix += nap_ua.get(trunk, "") + "&"
    if pool and pool.include_route:
        proxy_prefix = (f'"{prefix}" + ' if prefix else "") + f'{group_proxy_hop(trunk)} + ";lr" + '
        prefix = "&"
    elif nap_proxy_route:
        prefix += nap_proxy_route.get(trunk, "") + "&"
    if nap_rtp:
        prefix += nap_rtp[trunk] + "&"
    if trunk_listeners:
        prefix += trunk_listeners[trunk][0] + "#"
    return proxy_prefix + (f'"{prefix}" + {uri}' if prefix else uri)


def render_v2_retry_queue(route, domain_proxy, caller_id, listener, *, trace_provenance=False, trace_evaluation=False,
                          trunk_listeners=None, rtcp_mux=None, nap_from=None, nap_ua=None, nap_proxy_route=None, nap_rtp=None,
                          proxy_pools=None):
    proxy_pools = proxy_pools or {}
    # Only the contiguous valid prefix can be tried. Exhausting it leaves the last
    # SIP final reply to the existing B2BUA handler.
    lines = ['$var(routing_v2_retry_queue) = "";', '$var(routing_v2_retry_open) = 1;']
    if trace_provenance:
        lines.append('$var(routing_v2_trace_queue) = "";')
    probed = route.group.availability == "probe"
    if probed:
        alternatives = route.group.members[1:]
        by_trunk = {nap.trunk: nap for nap in route.dynamic_egress_policies}
        policies = (by_trunk.get(member.trunk) for member in alternatives)
    else:
        alternatives = route.group.members[1:1 + route.group.failover_retries]
        policies = route.group_egress_policies[1:]
    for index, (member, policy) in enumerate(zip(alternatives, policies, strict=True), start=1):
        nap = policy.b if policy is not None else None
        pool = proxy_pools.get(member.trunk)
        suffix = render_retry_end(route, member, domain_proxy, pool,
                                  delimiter="" if route.uses_retry_caller_id else "|")
        condition = "$var(routing_v2_retry_open) == 1"
        if probed:
            condition += f" && $var(routing_v2_probe_retry_{index}) == 1"
        lines.append(f"if ({condition}) {{")
        lines.extend(f"    {line}" for line in render_v2_number(
            route.v2.b, "b", MAX_DIGITS, nap, "routing_v2_b_alternate"))
        invalid = "$var(routing_v2_b_alternate) == NULL"
        number_uri = f'"{route.scheme}:" + $var(routing_v2_b_alternate)'
        append_uri = ('        $var(routing_v2_retry_queue) = $var(routing_v2_retry_queue) + '
                      + render_retry_start(member.trunk, number_uri, trunk_listeners, rtcp_mux, nap_from, nap_ua, nap_proxy_route, nap_rtp, pool))
        if route.uses_retry_caller_id:
            source_a = policy.a if policy is not None else None
            lines.extend(f"    {line}" for line in render_v2_number(
                route.v2.a, "a", CALLER_ID_MAX_DIGITS, source_a, "routing_v2_a_alternate"))
            allowed = " || ".join(f'$var(routing_v2_a_alternate) == "{number}"' for number in caller_id.allowed)
            invalid += f" || $var(routing_v2_a_alternate) == NULL || !({allowed})"
            append_entry = [
                f'{append_uri} + {suffix};',
                '        if ($var(routing_v2_a_alternate) != $var(routing_v2_a_egress)) {',
                '            $var(routing_v2_retry_queue) = $var(routing_v2_retry_queue) + "!sip:"'
                f' + $var(routing_v2_a_alternate) + "@{listener}";',
                '        }',
                '        $var(routing_v2_retry_queue) = $var(routing_v2_retry_queue) + "|";',
            ]
        else:
            append_entry = [f'{append_uri} + {suffix};']
        lines.extend([
            f'    if ({invalid}) {{',
            '        $var(routing_v2_retry_open) = 0;',
            *(append_evaluation("trace_exclusions", f"{member.trunk}:number_policy", "        ") if trace_evaluation else []),
            '    } else {',
            *append_entry,
            *([f'        $var(routing_v2_trace_queue) = $var(routing_v2_trace_queue) + "{member.trunk}|";']
              if trace_provenance else []),
            '    }',
            '}',
        ])
    lines.extend([
        'if ($var(routing_v2_retry_queue) != "") {',
        '    $b2b_logic.ctx(failover_uris) = $var(routing_v2_retry_queue);',
        *(['    $b2b_logic.ctx(trace_retry_trunks) = $var(routing_v2_trace_queue);'] if trace_provenance else []),
        '}',
    ])
    return lines


def selected_route_id(route, index):
    return route.v2.id if route.v2 else f"legacy-{index + 1}"


def render_source_user_checks(source_user_matches):
    lines = []
    for name, mode in sorted(source_user_matches.items()):
        fields = SOURCE_USER_FIELDS[mode]
        if not fields:
            continue
        missing = " && ".join(f'({field} == NULL || {field} == "")' for field in fields)
        lines.extend([
            f'if ($var(ingress_trunk) == "{name}" && {missing}) {{',
            '    send_reply(403, "SIP Source User Required");',
            "    exit;", "}",
        ])
    return lines


def nap_hold_policy(route, blocked):
    inbound = route.inbound in blocked
    if route.group:
        policies = {member.trunk in blocked for member in route.group.members}
        if len(policies) != 1:
            raise NumberPolicyError("trunks.hold_forwarding",
                                    "route group members must share the same HOLD forwarding policy")
        outbound = policies.pop()
    else:
        outbound = route.outbound in blocked
    return inbound, outbound


def render_routes(routes, listener, digest, caller_id, b2b_profiles, domain_proxy, session_policies, direction_caps,
                  number_normalization, capture_hmr, *, source_user_matches=None, sip_inventory=False, routing_trace=False, routing_unmatched=False, routing_availability=False,
                  trace_provenance=False, trace_evaluation=False, advertised_ip=None, setup_timeout=None,
                  trunk_listeners=None, hold_blocked=None, rtcp_mux=None, nap_from=None, nap_ua=None, nap_proxy_route=None,
                  nap_rtp=None, asserted_identity=None, fallback_timeouts=None, max_session_durations=None, called_number_from_to=(),
                  route_requests_to_source=(), sip_idle_timeouts=None, egress_proxy_pools=None):
    destination_check = f'$rd != "{listener}"'
    if advertised_ip is not None:
        destination_check += f' && $rd != "{advertised_ip}"'
    if trunk_listeners:
        destination_check = '$var(local_sip_destination) == 0'
    lines = [f'if ({destination_check}) {{',
             '    send_reply(404, "Unknown Trunk Destination");', "    exit;", "}",
             "t_check_trans();",
             "if (is_maxfwd_lt(1)) {",
             '    send_reply(483, "Too Many Hops");', "    exit;", "}",
             "if ($retcode == -3) {",
             '    send_reply(400, "Invalid Max-Forwards");', "    exit;", "}"]
    lines.extend(render_digest_policies(digest))
    lines.extend(render_source_user_checks(source_user_matches or {}))
    v2_ingresses = {route.inbound for route in routes if route.v2}
    lines.extend(render_caller_id_policies(caller_id, listener, v2_ingresses, asserted_identity))
    if route_requests_to_source:
        ingress = " || ".join(f'$var(ingress_trunk) == "{name}"' for name in sorted(route_requests_to_source))
        lines.extend([
            f'if ($socket_in(proto) == "UDP" && ({ingress}) && !b2b_pin_udp_source()) {{',
            '    send_reply(400, "Invalid UDP Dialog Source");',
            '    exit;',
            '}',
        ])
    if called_number_from_to:
        ingress = " || ".join(f'$var(ingress_trunk) == "{name}"' for name in sorted(called_number_from_to))
        lines.extend([
            f'if ({ingress}) {{',
            '    if ($hdrcnt(To) != 1 || $tu == NULL || $tu =~ "," || !($(tu{s.tolower}) =~ "^(sip|sips|tel):")) {',
            '        send_reply(400, "Invalid Called Party");',
            '        exit;',
            '    }',
            '    $var(nap_called_number) = $(tu{uri.user});',
            f'    if ($var(nap_called_number) == NULL || !($var(nap_called_number) =~ "^{FORMATTED_NUMBER_PATTERN}$") ||',
            '        !($var(nap_called_number) =~ "[0-9]")) {',
            '        send_reply(400, "Invalid Called Number");',
            '        exit;',
            '    }',
            '    $rU = $var(nap_called_number);',
        ])
        if capture_hmr:
            lines.append('    $var(hmr_number) = $rU;')
        lines.append("}")
    for key, values in (("nap_max_duration", max_session_durations), ("nap_idle_timeout", sip_idle_timeouts)):
        for name, seconds in sorted((values or {}).items()):
            lines.extend([
                f'if ($var(ingress_trunk) == "{name}") {{',
                f'    $b2b_logic.ctx({key}) = "{seconds}";',
                f'    if ($b2b_logic.ctx({key}) != "{seconds}") {{',
                '        send_reply(503, "Call Setup Unavailable");',
                '        exit;',
                '    }',
                '}',
            ])
    lines.extend(render_number_normalization(
        {name: policy for name, policy in number_normalization.items() if name not in v2_ingresses}, capture_hmr))
    lines.extend(render_v2_ingress(v2_ingresses, number_normalization, capture_hmr))
    if any(route.group and route.group.max_caps for route in routes):
        lines.append('$var(route_group_max_caps) = 0;')
    if direction_caps:
        lines.append('$var(admission_direction) = "";')
    if session_policies:
        lines.append('$var(session_policy) = 0;')
    if trace_evaluation:
        lines.extend(['$var(trace_exclusions) = "-";', '$var(trace_admissions) = "-";'])
    for index, route in enumerate(routes):
        qualifier = "if" if index == 0 else "else if"
        weighted = route.group is not None and route.group.strategy == "weighted"
        tariffed = route.group is not None and any(member.tariffs for member in route.group.members)
        member_selected_early = route.v2 and route.dynamic_egress_policies
        dynamic_media = ([member for member in route.group.members if member.media_profile is not None]
                         if route.group and route.group.runtime_selection else [])
        member_var = "routing_v2_selected_nap" if member_selected_early or dynamic_media else None
        target = f'"{route.target}"'
        if weighted:
            target = '$var(weighted_target)'
        elif tariffed:
            target = '$var(tariff_target)'
        if route.v2:
            condition = render_v2_condition(route.v2)
            number_uri = f'"{route.scheme}:" + $var(routing_v2_b_egress)'
            uri = f"{number_uri} + {target}"
        elif route.selector != "number":
            condition = f'$rU =~ "{route.pattern}"'
            if route.manipulation.match_prefix or route.manipulation.regex_replacement:
                number_uri = f'"{route.scheme}:" + $var(normalized_number)'
            else:
                user = f'$(rU{{s.substr,{route.manipulation.strip},0}})' if route.manipulation.strip else "$rU"
                number_uri = f'"{route.scheme}:{route.manipulation.prepend}" + {user}'
            uri = f'{number_uri} + {target}'
        else:
            condition = f'$rU == "{route.number}"'
            number = route.manipulation.apply(route.number)
            number_uri = f'"{route.scheme}:{number}"'
            uri = f'"{route.scheme}:{number}" + {target}' if (weighted or tariffed) else f'"{route.scheme}:{number}{route.target}"'
        if (not route.v2 and route.inbound in number_normalization and number_normalization[route.inbound].rules
                and not route.number_profile):
            number_uri = f'"{route.scheme}:" + $var(e164_prefix) + $rU'
            uri = f'{number_uri} + {target}'
        lines.append(f'{qualifier} ($var(ingress_trunk) == "{route.inbound}" && {condition}) {{')
        probed = route.group is not None and route.group.availability == "probe"
        group_pools = {member.trunk: egress_proxy_pools[member.trunk] for member in route.group.members
                       if member.trunk in egress_proxy_pools} if route.group and egress_proxy_pools else {}
        for trunk, pool in group_pools.items():
            lines.extend("    " + statement for statement in render_egress_proxy_selection(
                trunk, pool, target=group_proxy_hop(trunk)))
        if nap_from:
            possible_targets = (route.group.members if weighted or tariffed or probed else
                                route.group.members[:1 + route.group.failover_retries] if route.group else ())
            overrides = {trunk for trunk in (route.outbound, *(member.trunk for member in possible_targets))
                         if trunk in nap_from}
            policy = caller_id.get(route.inbound)
            if policy is not None:
                for trunk in sorted(overrides):
                    user = nap_from[trunk].split(":", 1)[1].split("@", 1)[0]
                    if user not in policy.allowed:
                        raise ValueError(f"{trunk}: From override is not authorized by the inbound caller ID policy on {route.inbound}")
            elif overrides:
                lines.extend(f"    {line}" for line in from_identity_checks())
        if trace_provenance:
            initial = 'NULL' if weighted or tariffed or probed else f'"{route.outbound}"'
            lines.extend([f'    $var(trace_selected_trunk) = {initial};',
                          '    $b2b_logic.ctx(trace_retry_trunks) = NULL;'])
        route_id = selected_route_id(route, index)
        availability_trace = None
        if routing_availability and route.group and route.group.availability == "probe":
            availability_trace = f'route(luminor_routing_unavailable, "{route_id}", "{route.group_id}");'
        regex_rule = None if route.v2 else route.manipulation.regex_replacement
        if route.v2:
            if member_selected_early:
                if weighted:
                    selection = render_weighted_selection(route.group, member_var=member_var,
                                                          availability_trace=availability_trace, trace_provenance=trace_provenance,
                                                          trace_evaluation=trace_evaluation, trunk_listeners=trunk_listeners,
                                                          rtcp_mux=rtcp_mux, nap_from=nap_from, nap_ua=nap_ua, nap_proxy_route=nap_proxy_route, nap_rtp=nap_rtp)
                elif tariffed:
                    selection = render_tariff_selection(route.group, "$var(routing_v2_b_normalized)",
                                                        international=True, member_var=member_var,
                                                        availability_trace=availability_trace, trace_provenance=trace_provenance,
                                                        trace_evaluation=trace_evaluation, trunk_listeners=trunk_listeners,
                                                        rtcp_mux=rtcp_mux, nap_from=nap_from, nap_ua=nap_ua, nap_proxy_route=nap_proxy_route, nap_rtp=nap_rtp)
                else:
                    selection = render_probe_selection(route, number_uri, domain_proxy, member_var=member_var,
                                                       availability_trace=availability_trace, trace_provenance=trace_provenance,
                                                       trace_evaluation=trace_evaluation, trunk_listeners=trunk_listeners,
                                                       rtcp_mux=rtcp_mux, nap_from=nap_from, nap_ua=nap_ua, nap_proxy_route=nap_proxy_route,
                                                       nap_rtp=nap_rtp, proxy_pools=group_pools)
                lines.extend(f"    {line}" for line in selection)
            lines.extend(f"    {line}" for line in render_v2_egress(route, caller_id[route.inbound], listener))
        elif route.selector != "number" and regex_rule:
            expression = json.dumps(f"/{regex_rule.pattern}/{regex_rule.engine_replacement()}/")
            lines.extend([
                '    $var(normalized_number) = $rU;',
                f'    if ($rU =~ "{regex_rule.pattern}") {{',
                f'        $var(number_substitution) = {expression};',
                '        $var(normalized_number) = $(rU{re.subst,$var(number_substitution)});',
                '    }',
            ])
        elif route.selector != "number" and route.manipulation.match_prefix:
            source = route.manipulation.match_prefix
            destination = route.manipulation.prepend
            lines.extend([
                '    $var(normalized_number) = $rU;',
                f'    if ($rU == "{source}") {{',
                f'        $var(normalized_number) = "{destination}";',
                f'    }} else if ($rU =~ "^{source}") {{',
                f'        $var(normalized_number) = "{destination}" + $(rU{{s.substr,{len(source)},0}});',
                '    }',
            ])
        if route.group and route.group.max_caps:
            lines.extend([f'    $var(route_group_max_caps) = {route.group.max_caps};',
                          f'    $var(route_group_pipe) = "luminor_route_group_{route.group_id}";'])
        if route.call_direction in direction_caps:
            lines.append(f'    $var(admission_direction) = "{route.call_direction}";')
        if index in session_policies:
            lines.append(f'    $var(session_policy) = {session_policies[index]};')
        if probed and not (weighted or tariffed or member_selected_early):
            lines.extend(f"    {line}" for line in render_probe_selection(
                route, number_uri, domain_proxy, member_var=member_var, availability_trace=availability_trace,
                trace_provenance=trace_provenance, trace_evaluation=trace_evaluation,
                trunk_listeners=trunk_listeners, rtcp_mux=rtcp_mux, nap_from=nap_from, nap_ua=nap_ua,
                nap_proxy_route=nap_proxy_route, nap_rtp=nap_rtp, proxy_pools=group_pools))
        elif weighted and not member_selected_early:
            lines.extend(f'    {line}' for line in render_weighted_selection(
                route.group, member_var=member_var, availability_trace=availability_trace, trace_provenance=trace_provenance,
                trace_evaluation=trace_evaluation, trunk_listeners=trunk_listeners, rtcp_mux=rtcp_mux,
                nap_from=nap_from, nap_ua=nap_ua, nap_proxy_route=nap_proxy_route, nap_rtp=nap_rtp))
        elif tariffed and not member_selected_early:
            called_number = "$var(routing_v2_b_normalized)" if route.v2 else "$rU"
            lines.extend(f'    {line}' for line in render_tariff_selection(
                route.group, called_number, international=route.v2 is not None, member_var=member_var,
                availability_trace=availability_trace, trace_provenance=trace_provenance,
                trace_evaluation=trace_evaluation, trunk_listeners=trunk_listeners, rtcp_mux=rtcp_mux,
                nap_from=nap_from, nap_ua=nap_ua, nap_proxy_route=nap_proxy_route, nap_rtp=nap_rtp))
        elif trunk_listeners and not (weighted or tariffed or probed):
            lines.append(f'    {trunk_listeners[route.outbound][1].force()}')
        failover = route.group and route.group.failover_retries
        # Member profiles keep the route's transport and DTMF requirements.
        if failover or route.media in b2b_profiles:
            lines.append('    $var(b2b_policy) = 1;')
        if failover:
            if setup_timeout is not None:
                lines.append('    $var(b2b_setup_limited) = 1;')
            if fallback_timeouts and route.inbound in fallback_timeouts and 408 in route.group.failover_responses:
                seconds = fallback_timeouts[route.inbound]
                lines.append(f'    $b2b_logic.ctx(failover_timeout_seconds) = "{seconds}";')
            alternatives = route.group.members[1:1 + route.group.failover_retries]
            if route.v2 and (route.group_egress_policies or route.dynamic_egress_policies):
                lines.extend(f"    {line}" for line in render_v2_retry_queue(
                    route, domain_proxy, caller_id[route.inbound], listener, trace_provenance=trace_provenance,
                    trace_evaluation=trace_evaluation, trunk_listeners=trunk_listeners, rtcp_mux=rtcp_mux,
                    nap_from=nap_from, nap_ua=nap_ua, nap_proxy_route=nap_proxy_route, nap_rtp=nap_rtp,
                    proxy_pools=group_pools))
            elif not probed:
                queue = ' + '.join(f'{render_retry_start(member.trunk, number_uri, trunk_listeners, rtcp_mux, nap_from, nap_ua, nap_proxy_route, nap_rtp)} + '
                                   f'"{render_retry_suffix(route, member, domain_proxy)}"'
                                   for member in alternatives)
                lines.append(f'    $b2b_logic.ctx(failover_uris) = {queue};')
                if trace_provenance:
                    trunk_queue = "".join(f"{member.trunk}|" for member in alternatives)
                    lines.append(f'    $b2b_logic.ctx(trace_retry_trunks) = "{trunk_queue}";')
            for code in route.group.failover_responses:
                lines.append(f'    $b2b_logic.ctx(failover_{code}) = "1";')
        if route.uri_parameters:
            uri += f' + "{route.uri_parameters}"'
        if route.request_domain and (not probed or weighted or tariffed):
            if weighted or tariffed:
                target_var = "weighted_target" if weighted else "tariff_target"
                lines.append(f'    $du = "{route.scheme}:" + $(var({target_var}){{s.substr,1,0}});')
                domain_target = f'"@{route.request_domain}:" + $(var({target_var}){{s.select,1,:}})'
            else:
                lines.append(f'    $du = "{route.scheme}:{route.target[1:]}";')
                domain_target = f'"{route.domain_target(route.target)}"'
            uri = f'{number_uri} + {domain_target} + "{route.uri_parameters}"'
        if probed and not (weighted or tariffed):
            uri = f'{number_uri} + $var(healthy_target) + "{route.uri_parameters}"'
        lines.extend([f'    $ru = {uri};', f'    $var(media_profile) = "{route.media}";'])
        if not route.group and egress_proxy_pools and (proxy_pool := egress_proxy_pools.get(route.outbound)):
            lines.extend("    " + statement for statement in render_egress_proxy_selection(route.outbound, proxy_pool))
        if rtcp_mux is not None:
            if weighted or tariffed or probed:
                lines.append('    $rtp_relay_ctx(nap_rtcp_mux) = $var(nap_rtcp_mux);')
            elif route.outbound in rtcp_mux:
                lines.append('    $rtp_relay_ctx(nap_rtcp_mux) = 1;')
        if nap_from:
            if weighted or tariffed or probed:
                lines.extend([
                    '    if ($var(nap_egress_from) != "") {',
                    '        $b2b_logic.ctx(nap_egress_from) = $var(nap_egress_from);',
                    '    }',
                ])
            elif route.outbound in nap_from:
                lines.append(f'    $b2b_logic.ctx(nap_egress_from) = "{nap_from[route.outbound]}";')
        if nap_ua:
            if route.inbound in nap_ua:
                lines.append(f'    $b2b_logic.ctx(nap_ua_ingress) = "{nap_ua[route.inbound]}";')
            if weighted or tariffed or probed:
                lines.extend([
                    '    if ($var(nap_ua_egress) != "") {',
                    '        $b2b_logic.ctx(nap_ua_egress) = $var(nap_ua_egress);',
                    '    }',
                ])
            elif route.outbound in nap_ua:
                lines.append(f'    $b2b_logic.ctx(nap_ua_egress) = "{nap_ua[route.outbound]}";')
        if nap_proxy_route:
            if weighted or tariffed or probed:
                lines.extend([
                    '    if ($var(nap_proxy_route) != "") {',
                    '        $b2b_logic.ctx(nap_proxy_route) = $var(nap_proxy_route);',
                    '    }',
                ])
            elif nap_proxy_route.get(route.outbound):
                lines.append(f'    $b2b_logic.ctx(nap_proxy_route) = "{nap_proxy_route[route.outbound]}";')
        if nap_rtp:
            lines.append(f'    $rtp_relay(iface) = "{nap_rtp[route.inbound]}";')
            egress = '$var(nap_rtp_egress)' if weighted or tariffed or probed else f'"{nap_rtp[route.outbound]}"'
            lines.append(f'    $b2b_logic.ctx(nap_rtp_egress) = {egress};')
        if hold_blocked:
            block_ingress, block_egress = nap_hold_policy(route, hold_blocked)
            if block_ingress:
                lines.append('    $b2b_logic.ctx(nap_hold_in) = "1";')
            if block_egress:
                lines.append('    $b2b_logic.ctx(nap_hold_out) = "1";')
        for member in dynamic_media:
            lines.append(f'    if ($var({member_var}) == "{member.trunk}") {{ '
                         f'$var(media_profile) = "{member.media_profile}"; }}')
        route_context = f'    $b2b_logic.ctx(trace_route) = "{route_id}";'
        if routing_trace:
            group_id = route.group_id if route.group else "-"
            strategy = route.group.strategy if route.group else "direct"
            lines.extend([
                f'    $b2b_logic.ctx(trace_ingress) = "{route.inbound}";',
                route_context,
                f'    $b2b_logic.ctx(trace_group) = "{group_id}";',
                f'    $b2b_logic.ctx(trace_strategy) = "{strategy}";',
                '    $b2b_logic.ctx(trace_media_profile) = $var(media_profile);',
            ])
            if trace_provenance:
                lines.append('    $b2b_logic.ctx(trace_egress_trunk) = $var(trace_selected_trunk);')
        elif sip_inventory:
            lines.append(route_context)
        lines.append("}")
    unmatched = ['send_reply(404, "Unknown Trunk Destination");']
    if routing_unmatched:
        unmatched.append("route(luminor_routing_unmatched);")
    unmatched.append("exit;")
    if routes:
        lines.extend(["else {", *(f"    {line}" for line in unmatched), "}"])
    else:
        lines.extend(unmatched)
    return lines


def render_primary_b2b_client(config, domain_proxy, pool_proxy, *, indent):
    if not (domain_proxy or pool_proxy):
        return config
    server = f'{indent}if (!b2b_server_new("inbound") || '
    plain_client = '!b2b_client_new("primary", $ru) ||'
    if domain_proxy:
        replacement = (f'{indent}if ($du == NULL) {{ $du = $ru; }}\n'
                       + server + '!b2b_client_new("primary", $ru, $du) ||')
    else:
        replacement = server + ('\n' + indent + '    ($du != NULL && !b2b_client_new("primary", $ru, $du)) ||\n'
                                + indent + '    ($du == NULL && !b2b_client_new("primary", $ru)) ||')
    return config.replace(server + plain_client, replacement, 1)


def render_b2b_policy(config, profiles, domain_proxy=False, *, retry_caller_id=False, setup_timeout=None,
                      retry_listeners=None, rtcp_mux=False, nap_from=False, nap_ua=False, nap_proxy_route=False,
                      nap_rtp=False, fallback_timeout=False, nap_codec_guards=(), primary_proxy=False,
                      retry_pool_proxy=False):
    start = '    if (!b2b_init_request("top hiding")) {'
    if config.count(start) != 1:
        raise ValueError("missing B2BUA setup in the template")
    transcode_profiles = {name: profile for name, profile in profiles.items() if profile.transcode_to}
    save_transcode = '''            if ($b2b_logic.ctx(transcode_source) != NULL) {
                $b2b_logic.ctx(transcode_caller_flags) = $rtp_relay;
                $b2b_logic.ctx(transcode_callee_flags) = $rtp_relay_peer;
            }
''' if transcode_profiles else ""
    setup_gate = ""
    init_args = '"luminor_failover", %s, "luminor_failover_request", "luminor_failover_reply"'
    init_failure = f'!b2b_init_request({init_args % ""})'
    if setup_timeout is not None:
        setup_gate = '''        if ($var(b2b_setup_limited) == 1 && (!has_body("application/sdp") || $rb == NULL)) {
            $var(b2b_setup_limited) = 0;
        }
'''
        timed_args = init_args % f'"setup-timeout={setup_timeout}"'
        init_failure = (f'($var(b2b_setup_limited) == 1 && !b2b_init_request({timed_args})) ||\n'
                        f'            ($var(b2b_setup_limited) == 0 && {init_failure})')
    config = config.replace(start, '''    if ($var(b2b_policy) == 1) {
''' + setup_gate + '''        if ($var(media_profile) != "") {
            $b2b_logic.ctx(media_profile) = $var(media_profile);
            $b2b_logic.ctx(failover_rtp_type) = $rtp_relay(type);
            $b2b_logic.ctx(failover_peer_rtp_type) = $rtp_relay_peer(type);
            $b2b_logic.ctx(failover_rtp_flags) = $rtp_relay_ctx(flags);
''' + save_transcode + '''            $b2b_logic.ctx(failover_anchor) = "1";
        }
        if (!b2b_server_new("inbound") || !b2b_client_new("primary", $ru) ||
            ''' + init_failure + ''') {
            send_reply(503, "Call Setup Unavailable");
        }
        exit;
    }
''' + start, 1)
    codes = ' || '.join(f'($rs == {code} && $b2b_logic.ctx(failover_{code}) == "1")' for code in RETRYABLE_SIP_RESPONSES)
    secure_media = any(profile.uses_sdes for profile in profiles.values())
    mixed_dtmf = any(profile.dtmf_info_leg for profile in profiles.values())
    info_profiles = " || ".join(
        f'$b2b_logic.ctx(media_profile) == "{name}"'
        for name, profile in sorted(profiles.items()) if profile.sip_info_to_rtp
    )
    info_requests = f'''    if ({info_profiles}) {{
        if ((is_method("UPDATE") && $rb != NULL) ||
            (is_method("INVITE") && !route(luminor_dtmf_sdp))) {{
            b2b_send_reply(488, "Incompatible DTMF Offer");
            exit;
        }}
        if (is_method("INFO") && is_present_hf("Content-Type") &&
            $(hdr(Content-Type){{s.select,0,;}}{{s.trim}}{{s.tolower}}) == "application/dtmf-relay") {{
            route(luminor_info_to_rtp);
            exit;
        }}
    }}
''' if info_profiles else ""
    info_replies = f'''    if ($rm == "INVITE" && $rs >= 200 && $rs < 300 && ({info_profiles})) {{
        if (route(luminor_dtmf_sdp)) {{
            $b2b_logic.ctx(dtmf_ready) = "1";
        }} else {{
            $b2b_logic.ctx(dtmf_ready) = NULL;
        }}
    }}
''' if info_profiles else ""
    if mixed_dtmf:
        info_requests += '''    if ($b2b_logic.ctx(dtmf_info_leg) != NULL) {
        route(luminor_dtmf_dialog_leg);
        if ((is_method("UPDATE") && $rb != NULL) ||
            (is_method("INVITE") && !route(luminor_dtmf_leg_sdp))) {
            b2b_send_reply(488, "Incompatible DTMF Offer");
            exit;
        }
        if (is_method("INVITE") && $b2b_logic.ctx(dtmf_codec_policy) == "1") {
            $rtp_relay_ctx(flags) = $b2b_logic.ctx(failover_rtp_flags);
        }
        if (is_method("INFO") && is_present_hf("Content-Type") &&
            $(hdr(Content-Type){s.select,0,;}{s.trim}{s.tolower}) == "application/dtmf-relay") {
            if ($var(dtmf_leg) != $b2b_logic.ctx(dtmf_info_leg)) {
                b2b_send_reply(488, "RFC 4733 Required");
                exit;
            }
            route(luminor_info_to_rtp);
            exit;
        }
    }
'''
        info_replies += '''    if ($rm == "INVITE" && $rs >= 200 && $rs < 300 &&
        $b2b_logic.ctx(dtmf_info_leg) != NULL) {
        route(luminor_dtmf_dialog_leg);
        $b2b_logic.ctx(dtmf_ready) = NULL;
        if (route(luminor_dtmf_leg_sdp)) {
            if ($var(dtmf_leg) != $b2b_logic.ctx(dtmf_info_leg) &&
                $b2b_logic.ctx(dtmf_codec_policy) == "1") {
                # Keep the RFC leg's negotiated receive payload when filtering its answer.
                $rtp_relay_ctx(flags) = $b2b_logic.ctx(failover_rtp_flags) + " codec-except-telephone-event";
            }
            if ($b2b_logic.ctx(dtmf_info_leg) == "caller") {
                $b2b_logic.ctx(dtmf_ready) = "1";
            } else {
                # The original caller's first NG offer creates the streams after setting the block mode.
                $var(dtmf_policy) = "call-id=" + $b2b_logic.key + " label=" +
                    $b2b_logic.ctx(rtp_dtmf_label) + " DTMF-security=silence delay-buffer=40";
                if (rtpengine_block_dtmf($var(dtmf_policy))) { $b2b_logic.ctx(dtmf_ready) = "1"; }
            }
        }
    }
'''
        config += '''
route[luminor_dtmf_dialog_leg] {
    $var(dtmf_leg) = "caller";
    if ($b2b_logic.entity(key) == $(b2b_logic.entity(key)[1])) {
        $var(dtmf_leg) = "callee";
    }
}

route[luminor_dtmf_leg_sdp] {
    if (!route(luminor_dtmf_audio)) { return(-1); }
    if ($var(dtmf_leg) == $b2b_logic.ctx(dtmf_info_leg)) {
        if (codec_exists("telephone-event")) { return(-1); }
    } else if (!codec_exists("telephone-event")) { return(-1); }
    return(1);
}
'''
    if info_profiles or mixed_dtmf:
        config += '''
route[luminor_dtmf_audio] {
    # RTPengine applies play DTMF to the call leg, including each media stream.
    if (!has_body("application/sdp") ||
        !($(rb{sdp.line,m,0}) =~ "^m=audio[[:blank:]]+[1-9][0-9]*[[:blank:]]") ||
        $(rb{sdp.line,m,1}) != NULL) {
        return(-1);
    }
    return(1);
}

route[luminor_dtmf_sdp] {
    if (!route(luminor_dtmf_audio) || !codec_exists("telephone-event")) { return(-1); }
    return(1);
}

route[luminor_info_to_rtp] {
    if ($rb == NULL || !($rb =~ "^[[:space:]]*Signal[[:blank:]]*=[[:blank:]]*[0-9*#A-D][[:space:]]+Duration[[:blank:]]*=[[:blank:]]*[0-9]{3,4}[[:space:]]*$")) {
        b2b_send_reply(400, "Invalid DTMF Body");
        exit;
    }
    $var(dtmf_duration) = $(rb{s.select,2,=}{s.trim}{s.int});
    if ($var(dtmf_duration) < 100 || $var(dtmf_duration) > 5000) {
        b2b_send_reply(400, "Invalid DTMF Duration");
        exit;
    }
    if ($b2b_logic.ctx(dtmf_ready) != "1") {
        b2b_send_reply(488, "Telephone Event Not Negotiated");
        exit;
    }
    $var(dtmf_source) = "from_tag";
    if ($b2b_logic.entity(key) == $(b2b_logic.entity(key)[1])) {
        $var(dtmf_source) = "to_tag";
    }
    $var(dtmf_digit) = $(rb{s.select,1,=}{s.trim}{s.substr,0,1});
    $var(dtmf_flags) = "call-id=" + $b2b_logic.key + " from-tag=" + $var(dtmf_source) +
        " duration=" + $var(dtmf_duration);
    if (!rtpengine_play_dtmf($var(dtmf_digit), $var(dtmf_flags))) {
        b2b_send_reply(503, "DTMF Media Unavailable");
        exit;
    }
    b2b_send_reply(200, "OK");
}
'''
    codec_checks = "".join(
        f'''            if ($b2b_logic.ctx(media_profile) == "{name}" &&
                !({" || ".join(f'codec_exists("{codec}")' for codec in profile.allowed)})) {{
                b2b_send_reply(488, "No Supported Audio Codec");
                exit;
            }}
'''
        for name, profile in sorted(profiles.items()) if profile.uses_sdes and profile.allowed
    )
    request_checks = '''    route(luminor_secure_media_leg);
    if ($var(leg_media) != NULL) {
        if (is_method("UPDATE") && $rb != NULL) {
            b2b_send_reply(488, "Secure Media Renegotiation Unavailable");
            exit;
        }
        if (is_method("INVITE")) {
            if (($var(leg_media) == "RTP/SAVP" && !b2b_has_valid_sdes()) ||
                ($var(leg_media) == "RTP/AVP" && !b2b_has_valid_rtp())) {
                b2b_send_reply(488, "Incompatible Media Offer");
                exit;
            }
''' + codec_checks + '''        }
    }
''' if secure_media else ""
    reply_checks = '''    route(luminor_secure_media_leg);
    if ($rm == "INVITE" && $var(leg_media) != NULL) {
        if ($rs > 100 && $rs < 200 && $rb != NULL) { exit; }
        if ($rs >= 200 && $rs < 300) {
            if ($var(leg_media) == "RTP/SAVP") {
                b2b_handle_reply("require-sdes-answer");
            } else {
                b2b_handle_reply("require-rtp-answer");
            }
            exit;
        }
    }
''' if secure_media else ""
    for name in sorted(nap_codec_guards):
        allowed = " || ".join(f'codec_exists("{codec}")' for codec in profiles[name].allowed)
        context = f'$b2b_logic.ctx(media_profile) == "{name}"'
        invalid = f'(!has_body("application/sdp") || !stream_exists("^audio$") || !({allowed}))'
        request_checks += f'''    if (is_method("INVITE") && {context} && {invalid}) {{
        b2b_send_reply(488, "No Supported Audio Codec");
        exit;
    }}
'''
        reply_checks = f'''    if ($rm == "INVITE" && {context} &&
        $rs > 100 && $rs < 300 && ($rb != NULL || $rs >= 200) && {invalid}) {{
        if ($rs >= 200) {{
            b2b_reject_policy_answer();
        }}
        exit;
    }}
''' + reply_checks
    if secure_media:
        config += '''
route[luminor_secure_media_leg] {
    $var(leg_media) = NULL;
    if ($b2b_logic.ctx(failover_rtp_type) == "RTP/SAVP" ||
        $b2b_logic.ctx(failover_peer_rtp_type) == "RTP/SAVP") {
        if ($b2b_logic.entity(key) == $(b2b_logic.entity(key)[0])) {
            $var(leg_media) = $b2b_logic.ctx(failover_rtp_type);
        } else if ($b2b_logic.entity(key) == $(b2b_logic.entity(key)[1])) {
            $var(leg_media) = $b2b_logic.ctx(failover_peer_rtp_type);
        }
    }
}
'''
    if transcode_profiles:
        fixed_g722 = any(profile.uses_fixed_g722 for profile in transcode_profiles.values())
        extended_fixed = fixed_g722 or any(profile.uses_fixed_opus for profile in transcode_profiles.values())
        callee_codec = '$b2b_logic.ctx(transcode_target)' if extended_fixed else '"G729"'
        fixed_selector = (
            '$b2b_logic.ctx(transcode_target) != NULL && $b2b_logic.ctx(transcode_target) != "G729"'
            if fixed_g722 else
            '$b2b_logic.ctx(transcode_target) == "PCMA" || $b2b_logic.ctx(transcode_target) == "opus"'
        )
        request_checks += '''    if ($b2b_logic.ctx(transcode_source) != NULL) {
        if (is_method("UPDATE|PRACK") && $rb != NULL) {
            b2b_send_reply(488, "Unsupported Transcoding Offer");
            exit;
        }
        if (is_method("INVITE")) {
            $var(transcode_offer_codec) = $b2b_logic.ctx(transcode_source);
            if ($b2b_logic.entity(key) == $(b2b_logic.entity(key)[1])) {
                $var(transcode_offer_codec) = ''' + callee_codec + ''';
            }
            if (!route(luminor_transcode_offer)) {
                b2b_send_reply(488, "Unsupported Transcoding Offer");
                exit;
            }
        }
    }
'''
        reply_checks += '''    if ($rm == "INVITE" && $b2b_logic.ctx(transcode_source) != NULL &&
        $rs > 100 && $rs < 300 && ($rb != NULL || $rs >= 200)) {
        $var(transcode_offer_codec) = $b2b_logic.ctx(transcode_source);
        if ($b2b_logic.entity(key) == $(b2b_logic.entity(key)[1])) {
            $var(transcode_offer_codec) = ''' + callee_codec + ''';
        }
        if (!route(luminor_transcode_offer)) {
            if ($rs >= 200) {
                b2b_reject_policy_answer();
            }
            exit;
        }
    }
'''
        config += '''
route[luminor_transcode_offer] {
''' + ('''    if (''' + fixed_selector + ''') {
        if (route(luminor_fixed_opus_offer)) { return(1); }
        return(-1);
    }
''' if extended_fixed else "") + '''    if (!has_body("application/sdp") || !b2b_has_valid_rtp() || $(rb{sdp.line,m,1}) != NULL ||
        !codec_exists($var(transcode_offer_codec), "8000")) {
        return(-1);
    }
    return(1);
}
'''
        if extended_fixed:
            config += '''
route[luminor_fixed_opus_offer] {
    if (!has_body("application/sdp") || !b2b_has_fixed_audio_codec($var(transcode_offer_codec))) {
        return(-1);
    }
    return(1);
}
'''
    restore_transcode = '''        if ($b2b_logic.ctx(transcode_source) != NULL) {
            # The local retry route is relative to the new callee.
            $rtp_relay = $b2b_logic.ctx(transcode_callee_flags);
            $rtp_relay_peer = $b2b_logic.ctx(transcode_caller_flags);
        }
''' if transcode_profiles else ""
    restore_rtcp_mux = '''        if ($b2b_logic.ctx(failover_rtcp_mux) == "1") {
            $rtp_relay_ctx(nap_rtcp_mux) = 1;
        } else {
            $rtp_relay_ctx(nap_rtcp_mux) = 0;
        }
''' if rtcp_mux else ""
    config += '''
route[luminor_failover_request] {
''' + info_requests + request_checks + '''    b2b_pass_request();
}

route[luminor_failover_reply] {
''' + info_replies + reply_checks + '''    if ($rm == "INVITE" && $b2b_logic.ctx(failover_uris) != NULL &&
        $b2b_logic.entity(key) == $(b2b_logic.entity(key)[1])) {
        if (''' + codes + ''') {
            $var(retry_uri) = $(b2b_logic.ctx(failover_uris){s.select,0,|});
            $var(retry_offset) = $(var(retry_uri){s.len}) + 1;
            if ($var(retry_offset) < $(b2b_logic.ctx(failover_uris){s.len})) {
                $b2b_logic.ctx(failover_uris) = $(b2b_logic.ctx(failover_uris){s.substr,$var(retry_offset),0});
            } else {
                $b2b_logic.ctx(failover_uris) = NULL;
            }
            $b2b_logic.ctx(failover_anchor) = "1";
            if (b2b_client_new("alternate", $var(retry_uri)) && b2b_bridge_retry("alternate")) {
                exit;
            }
            $b2b_logic.ctx(failover_anchor) = NULL;
        }
        if ($rs > 100) {
            $b2b_logic.ctx(failover_uris) = NULL;
        }
    }
    b2b_handle_reply();
}

local_route {
    if (is_method("INVITE") && !has_totag() && $b2b_logic.ctx(failover_anchor) == "1") {
        $b2b_logic.ctx(failover_anchor) = NULL;
        if ($b2b_logic.ctx(failover_rtp_type) != NULL) {
            $rtp_relay(type) = $b2b_logic.ctx(failover_peer_rtp_type);
            $rtp_relay_peer(type) = $b2b_logic.ctx(failover_rtp_type);
            $rtp_relay_ctx(flags) = $b2b_logic.ctx(failover_rtp_flags);
        }
''' + restore_transcode + restore_rtcp_mux + '''        rtp_relay_engage("rtpengine");
    }
}
'''

    config = render_primary_b2b_client(config, domain_proxy, primary_proxy, indent="        ")
    if (domain_proxy or retry_pool_proxy or retry_caller_id or retry_listeners or rtcp_mux
            or nap_from or nap_ua or nap_proxy_route or nap_rtp):
        parse_entry = ['$var(retry_entry) = $(b2b_logic.ctx(failover_uris){s.select,0,|});']
        destination = "retry_entry"
        if rtcp_mux:
            # The compiler prefixes every alternative with its transport policy bit.
            parse_entry.extend([
                '$b2b_logic.ctx(failover_rtcp_mux) = $(var(retry_entry){s.substr,0,1});',
                '$var(retry_mux_target) = $(var(retry_entry){s.substr,1,0});',
            ])
            destination = "retry_mux_target"
        identity_fields = [field for enabled, field in (
            (nap_from, "nap_egress_from"), (nap_ua, "nap_ua_egress"), (nap_proxy_route, "nap_proxy_route"),
            (nap_rtp, "nap_rtp_egress"),
        ) if enabled]
        for index, field in enumerate(identity_fields):
            parse_entry.extend([
                f'$b2b_logic.ctx({field}) = NULL;',
                f'$var(retry_nap_identity) = $(var({destination}){{s.select,{index},&}});',
                'if ($var(retry_nap_identity) != NULL && $var(retry_nap_identity) != "") {',
                f'    $b2b_logic.ctx({field}) = $var(retry_nap_identity);',
                '}',
            ])
        if identity_fields:
            # Generated From, encoded User-Agent and proxy URIs exclude '&'.
            parse_entry.append(f'$var(retry_nap_endpoint) = $(var({destination}){{s.select,{len(identity_fields)},&}});')
            destination = "retry_nap_endpoint"
        if retry_listeners:
            # Listener names and generated SIP URI components exclude '#'.
            parse_entry.extend([
                f'$var(retry_listener) = $(var({destination}){{s.select,0,#}});',
                f'$var(retry_endpoint) = $(var({destination}){{s.select,1,#}});',
            ])
            destination = "retry_endpoint"
        if retry_caller_id:
            # The number and destination grammars exclude these queue delimiters.
            parse_entry.extend([
                f'$var(retry_destination) = $(var({destination}){{s.select,0,!}});',
                f'$var(retry_from) = $(var({destination}){{s.select,1,!}});',
            ])
            destination = "retry_destination"
        if domain_proxy or retry_pool_proxy:
            parse_entry.extend([
                f'$var(retry_uri) = $(var({destination}){{s.select,0,^}});',
                f'$var(retry_proxy) = $(var({destination}){{s.select,1,^}});',
            ])
        else:
            parse_entry.append(f'$var(retry_uri) = $var({destination});')
        config = config.replace('$var(retry_uri) = $(b2b_logic.ctx(failover_uris){s.select,0,|});',
                                "\n            ".join(parse_entry), 1)
        config = config.replace('$(var(retry_uri){s.len})', '$(var(retry_entry){s.len})', 1)
    plain_client = 'b2b_client_new("alternate", $var(retry_uri))'
    client = plain_client
    if domain_proxy or retry_pool_proxy:
        proxied = 'b2b_client_new("alternate", $var(retry_uri), $var(retry_proxy))'
        has_proxy = '$var(retry_proxy) != NULL && $var(retry_proxy) != ""'
        client = (f'((({has_proxy}) && {proxied}) || (!({has_proxy}) && {plain_client}))'
                  if retry_pool_proxy and not domain_proxy else proxied)
    retry = 'b2b_bridge_retry("alternate")'
    if retry_caller_id:
        retry = ('(\n'
                 '                ($var(retry_entry) =~ "!" && $var(retry_from) != NULL && $var(retry_from) != "" &&\n'
                 '                 b2b_bridge_retry("alternate", $var(retry_from))) ||\n'
                 '                (!($var(retry_entry) =~ "!") && b2b_bridge_retry("alternate")))')
    if client != plain_client or retry_caller_id:
        config = config.replace(f'if ({plain_client} && b2b_bridge_retry("alternate")) {{',
                                f'if ({client} && {retry}) {{', 1)
    if retry_listeners:
        anchor = ('            $b2b_logic.ctx(failover_anchor) = "1";\n'
                  f'            if ({client} && {retry}) {{')
        force_retry = ['switch ($var(retry_listener)) {']
        for name, listener in sorted(retry_listeners.items()):
            force_retry.extend([f'case "{name}":', f'    {listener.force()}', '    break;'])
        force_retry.extend([
            'default:',
            '    $b2b_logic.ctx(failover_uris) = NULL;',
            '    b2b_handle_reply();',
            '    exit;',
            '}',
        ])
        config = config.replace(anchor, "\n".join(
            f'            {line}' for line in force_retry) + "\n" + anchor, 1)
    if fallback_timeout:
        config = config.replace("local_route {\n", """local_route {
    if (is_method("INVITE") && !has_totag() && $b2b_logic.ctx(failover_timeout_seconds) != NULL &&
        $b2b_logic.ctx(failover_uris) != NULL && $b2b_logic.ctx(failover_uris) != "") {
        $T_fr_timeout = $(b2b_logic.ctx(failover_timeout_seconds){s.int});
    }
""", 1)
    return config


def render_response_hmr(config, rules, mappings):
    start = '    if (!b2b_init_request("top hiding")) {'
    context = '''    $b2b_logic.ctx(hmr_inbound) = $var(ingress_trunk);
    $b2b_logic.ctx(hmr_number) = $var(hmr_number);
'''
    policy_route = '    if ($var(b2b_policy) == 1) {'
    if policy_route in config:
        config = config.replace(policy_route, context + policy_route, 1)
    else:
        config = config.replace(start, context + start, 1)
    config = config.replace(start, '''    if (!b2b_server_new("inbound") || !b2b_client_new("primary", $ru) ||
        !b2b_init_request("luminor_hmr", , , "luminor_hmr_reply")) {''', 1)
    anchor = "route[luminor_failover_reply] {\n"
    rules = render_header_rules(rules, "$b2b_logic.ctx(hmr_inbound)", "$b2b_logic.ctx(hmr_number)")
    policy = """    if ($rm == "INVITE" && $rs > 100 && $rs < 700 && is_present_hf("CSeq") &&
        $b2b_logic.ctx(hmr_inbound) != NULL &&
        ($b2b_logic.ctx(hmr_cseq) == NULL || $b2b_logic.ctx(hmr_cseq) == $cs) &&
        $b2b_logic.entity(key) == $(b2b_logic.entity(key)[1])) {
""" + "".join(f"        {line}\n" for line in rules) + """        $b2b_logic.ctx(hmr_cseq) = $cs;
    }
"""

    send = "    b2b_handle_reply();\n"
    if mappings:
        send = """    if ($rm == "INVITE" && is_present_hf("CSeq") &&
        $b2b_logic.ctx(hmr_cseq) == $cs &&
        $b2b_logic.entity(key) == $(b2b_logic.entity(key)[1])) {
"""
        for source, target in sorted(mappings.items()):
            send += f'''        if ($rs == {source}) {{
            b2b_handle_reply("map-{target}");
            exit;
        }}
'''
        send += "    }\n    b2b_handle_reply();\n"
    if anchor in config:
        start = config.index(anchor) + len(anchor)
        end = config.index("\nlocal_route {", start)
        callback = config[start:end]
        # Keep the final negative response untouched until the retry decision is made.
        callback = '    if ($rs < 300) { route(luminor_hmr_response); }\n' + callback
        callback = callback.replace("    b2b_handle_reply();\n",
                                    "    if ($rs >= 300) { route(luminor_hmr_response); }\n" + send, 1)
        config = config[:start] + callback + config[end:]
    return config + """
route[luminor_hmr_reply] {
    route(luminor_hmr_response);
""" + send + """}
route[luminor_hmr_response] {
""" + policy + "}\n"


def replace_policy(config, label, lines):
    start = f"    # BEGIN {label} policy\n"
    end = f"    # END {label} policy\n"
    before, marker, remaining = config.partition(start)
    _, closing, after = remaining.partition(end)
    if not marker or not closing:
        raise ValueError(f"missing {label} policy markers in B2BUA template")
    return before + start + "".join(f"    {line}\n" for line in lines) + end + after


def tls_parameters(settings, listener, trunks, sip_listeners=None):
    require_fields(settings, ("certificate", "private_key", "ingress_ca", "egress_ca"))
    for path in settings.values():
        if not isinstance(path, str) or not re.fullmatch(r"/[A-Za-z0-9_/.-]+\.pem", path):
            raise ValueError("TLS files must be absolute PEM paths without shell or script characters")
    destinations = sorted({f"{ip}:{port}" for direction, ip, port, transport in trunks.values()
                           if direction == "outbound" and transport == "tls"})
    return_peers = sorted({f"{ip}:{port}" for direction, ip, port, transport in trunks.values()
                           if direction == "inbound" and transport == "tls"})
    if not destinations:
        raise ValueError("TLS profile requires an outbound TLS trunk")
    lines = []
    server_sockets = (", ".join(sorted(f"{socket.bind}:{socket.port}" for socket in sip_listeners.values()
                                      if socket.transport == "tls")) if sip_listeners else f"{listener}:5061")
    domains = [
        ("server", "p1_ingress", server_sockets, settings["ingress_ca"]),
        ("client", "p1_egress", ", ".join(destinations), settings["egress_ca"]),
    ]
    if return_peers:
        domains.append(("client", "p1_ingress_return", ", ".join(return_peers), settings["ingress_ca"]))
    for side, name, sockets, ca in domains:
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


def is_fixed_g722_pair(allowed, target):
    return (allowed, target) in ((("PCMA",), "G722"), (("PCMU",), "G722"),
                                 (("G722",), "PCMA"), (("G722",), "PCMU"))


def is_standard_fixed_g722(entry, negotiated_v5):
    if not negotiated_v5 or not isinstance(entry, dict) or entry.get("transcoding_engine") != "standard":
        return False
    allowed = entry.get("allowed_codecs")
    return isinstance(allowed, list) and is_fixed_g722_pair(tuple(allowed), entry.get("transcode_to"))


def read_media_profiles(settings, *, rc2_affinity=False, negotiated_v3=False, negotiated_v5=False):
    if not isinstance(settings, dict):
        raise ValueError("media_profiles must be an object keyed by profile name")
    profiles = {}
    for name, entry in settings.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("media profile names must be lowercase identifiers")
        optional = ("allowed_codecs", "preferred_codecs", "telephone_event", "strict_rtp_payloads", "sip_info_to_rtp",
                    "rtp_to_sip_info", "dtmf_info_leg", "transcode_to")
        if rc2_affinity or is_standard_fixed_g722(entry, negotiated_v5):
            optional += ("transcoding_engine",)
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
        strict_rtp_payloads = entry.get("strict_rtp_payloads", not telephone_event)
        if type(strict_rtp_payloads) is not bool:
            raise ValueError(f"{name}: strict_rtp_payloads must be true or false")
        sip_info_to_rtp = entry.get("sip_info_to_rtp", False)
        if type(sip_info_to_rtp) is not bool:
            raise ValueError(f"{name}: sip_info_to_rtp must be true or false")
        if sip_info_to_rtp and not telephone_event:
            raise ValueError(f"{name}: sip_info_to_rtp requires telephone_event")
        rtp_to_sip_info = entry.get("rtp_to_sip_info", False)
        if type(rtp_to_sip_info) is not bool:
            raise ValueError(f"{name}: rtp_to_sip_info must be true or false")
        if rtp_to_sip_info and (not telephone_event or sip_info_to_rtp):
            raise ValueError(f"{name}: rtp_to_sip_info requires telephone_event and excludes sip_info_to_rtp")
        dtmf_info_leg = entry.get("dtmf_info_leg")
        if "dtmf_info_leg" in entry and dtmf_info_leg not in ("caller", "callee"):
            raise ValueError(f"{name}: dtmf_info_leg must be caller or callee")
        if dtmf_info_leg and (not telephone_event or sip_info_to_rtp or rtp_to_sip_info):
            raise ValueError(f"{name}: dtmf_info_leg requires telephone_event and is a standalone conversion policy")
        engine = entry.get("transcoding_engine", "standard")
        if engine not in ("standard", "luminor_optimized"):
            raise ValueError(f"{name}: transcoding_engine must be standard or luminor_optimized")
        transcode_to = entry.get("transcode_to")
        if "transcode_to" in entry:
            if is_fixed_g722_pair(allowed, transcode_to):
                if not negotiated_v5:
                    raise ValueError(f"{name}: fixed G.711/G.722 requires negotiated-v5")
                if legs != ("rtp", "rtp") or telephone_event or not strict_rtp_payloads or engine != "standard":
                    raise ValueError(f"{name}: fixed G.711/G.722 requires RTP/RTP, strict RTP payloads, "
                                     "the standard engine and telephone_event false")
            elif (negotiated_v3 or negotiated_v5) and (allowed, transcode_to) in ((("PCMA",), "opus"), (("opus",), "PCMA")):
                if legs != ("rtp", "rtp") or telephone_event or not strict_rtp_payloads:
                    raise ValueError(f"{name}: fixed PCMA/Opus requires RTP/RTP, strict RTP payloads and telephone_event false")
            elif transcode_to != "G729":
                if not (negotiated_v3 or negotiated_v5):
                    raise ValueError(f"{name}: transcode_to must be G729")
                raise ValueError(f"{name}: unsupported fixed codec pair")
            elif legs != ("rtp", "rtp") or allowed not in (("PCMA",), ("PCMU",)) or telephone_event:
                raise ValueError(f"{name}: transcode_to requires RTP/RTP, one G.711 codec and telephone_event false")
        profiles[name] = MediaProfile(*legs, allowed, preferred, telephone_event, strict_rtp_payloads,
                                      sip_info_to_rtp, rtp_to_sip_info, dtmf_info_leg, engine, transcode_to)
    return profiles


def render_automatic_codec_selection(profiles, *, routing_trace=False):
    lines = []
    for name, media in sorted(profiles.items()):
        if not (media.automatic_common or media.automatic_fallbacks):
            continue
        lines.extend([
            f'    if ($var(media_profile) == "{name}") {{',
            '        if (!has_body("application/sdp") || !b2b_has_valid_rtp() || $(rb{sdp.line,m,1}) != NULL) {',
            '            send_reply(488, "Unsupported Automatic Media Offer");',
            '            exit;',
            '        }',
        ])
        choices = (*media.automatic_common, *media.automatic_fallbacks)
        for index, (codec, selected) in enumerate(choices):
            keyword = "if" if index == 0 else "else if"
            rate = ', "8000"' if index >= len(media.automatic_common) else ""
            lines.extend([
                f'        {keyword} (codec_exists("{codec}"{rate})) {{',
                f'            $var(media_profile) = "{selected}";',
                '            $var(b2b_policy) = 1;',
                '        }',
            ])
        lines.extend(['        else {', '            send_reply(488, "No Supported Audio Codec");',
                      '            exit;', '        }'])
        if routing_trace:
            lines.append('        $b2b_logic.ctx(trace_media_profile) = $var(media_profile);')
        lines.append('    }')
    return lines


def render_media_profiles(profiles, nap_codec_guards=(), *, routing_trace=False):
    lines = render_automatic_codec_selection(profiles, routing_trace=routing_trace)
    extended_fixed = any(profile.uses_fixed_opus or profile.uses_fixed_g722 for profile in profiles.values())
    for name, profile in sorted(profiles.items()):
        lines.extend([
            f'    if ($var(media_profile) == "{name}") {{',
            f'        $rtp_relay(type) = "{MEDIA_TYPES[profile.caller]}";',
            f'        $rtp_relay_peer(type) = "{MEDIA_TYPES[profile.callee]}";',
        ])
        if name in nap_codec_guards:
            lines.append('        $var(b2b_policy) = 1;')
        if profile.caller == "sdes" and profile.callee == "rtp":
            lines.extend([
                '        $rtp_relay = "replace-origin replace-session-connection RTP/AVP";',
                '        $rtp_relay_peer = "replace-origin replace-session-connection RTP/SAVP";',
            ])
        if profile.caller == "sdes":
            lines.extend([
                '        if (!b2b_has_valid_sdes()) {',
                '            send_reply(488, "SDES Required");',
                '            exit;',
                '        }',
            ])
        flags = ["DTLS=off", "port-latching"] if profile.uses_sdes else []
        if profile.transcode_to:
            source, = profile.allowed
            target = profile.transcode_to
            offer_route = ("luminor_fixed_opus_offer" if profile.uses_fixed_opus or profile.uses_fixed_g722
                           else "luminor_transcode_offer")
            source_spec = "opus/48000/2" if source == "opus" else source
            target_spec = "opus/48000/2" if target == "opus" else target
            flags_for_leg = "replace-origin replace-session-connection codec-strip-full"
            lines.extend([
                f'        $var(transcode_offer_codec) = "{source}";',
                f'        if (!route({offer_route})) {{',
                '            send_reply(488, "Unsupported Transcoding Offer");',
                '            exit;',
                '        }',
                f'        $b2b_logic.ctx(transcode_source) = "{source}";',
                f'        $rtp_relay = "{flags_for_leg} codec-except-{source} codec-mask-{source} codec-transcode-{target_spec}";',
                f'        $rtp_relay_peer = "{flags_for_leg} codec-except-{target} codec-mask-{target} codec-transcode-{source_spec}";',
            ])
            if extended_fixed:
                lines.append(f'        $b2b_logic.ctx(transcode_target) = "{target}";')
        elif profile.allowed:
            checks = " || ".join(f'codec_exists("{codec}")' for codec in profile.allowed)
            lines.extend([
                f'        if (!stream_exists("^audio$") || !({checks})) {{',
                '            send_reply(488, "No Supported Audio Codec");',
                "            exit;",
                "        }",
            ])
            flags.append("codec-strip-all")
            if profile.preferred:
                # RTPengine 12.5 keeps the original order for codecs also listed under except.
                ordered = list(profile.preferred)
                ordered.extend(codec for codec in profile.allowed if codec not in profile.preferred)
                flags.extend(f"codec-offer-{codec}" for codec in ordered)
            else:
                flags.extend(f"codec-except-{codec}" for codec in profile.allowed)
            if profile.telephone_event and not profile.dtmf_info_leg:
                flags.append("codec-except-telephone-event")
        elif not profile.telephone_event:
            flags.append("codec-strip-telephone-event")
        if profile.strict_rtp_payloads:
            flags.append("strict-payloads")
        if profile.sip_info_to_rtp:
            lines.extend([
                '        if (!route(luminor_dtmf_sdp)) {',
                '            send_reply(488, "Telephone Event Offer Required");',
                '            exit;',
                '        }',
            ])
            flags.append("inject-DTMF")
        if profile.dtmf_info_leg:
            info_leg = "$rtp_relay" if profile.dtmf_info_leg == "caller" else "$rtp_relay(peer)"
            rtp_leg = "$rtp_relay(peer)" if profile.dtmf_info_leg == "caller" else "$rtp_relay"
            caller_flags = "$rtp_relay"
            callee_flags = '"replace-origin replace-session-connection"'
            info_flags, rtp_flags = ((caller_flags, callee_flags) if profile.dtmf_info_leg == "caller"
                                     else (callee_flags, caller_flags))
            flags.extend(["inject-DTMF", "dtmf-log-dest=127.0.0.1:41999"])
            if profile.allowed:
                lines.append('        $b2b_logic.ctx(dtmf_codec_policy) = "1";')
            lines.extend([
                '        $var(dtmf_leg) = "caller";',
                f'        $b2b_logic.ctx(dtmf_info_leg) = "{profile.dtmf_info_leg}";',
                '        if (!route(luminor_dtmf_leg_sdp)) {',
                '            send_reply(488, "Incompatible DTMF Offer");',
                '            exit;',
                '        }',
                '        if (!b2b_new_rtp_dtmf_label($var(rtp_dtmf_label))) {',
                '            send_reply(503, "DTMF Media Unavailable");',
                '            exit;',
                '        }',
                '        $b2b_logic.ctx(rtp_dtmf_label) = $var(rtp_dtmf_label);',
                f'        $rtp_relay_ctx(flags) = "{" ".join(flags)}";',
                f'        {info_leg} = {info_flags} + " codec-transcode-telephone-event";',
                f'        {rtp_leg} = {rtp_flags} + " codec-consume-telephone-event '
                'block-DTMF DTMF-security=silence delay-buffer=40 label=" + $var(rtp_dtmf_label);',
            ])
        elif profile.rtp_to_sip_info:
            flags.extend(['block-DTMF', 'dtmf-log-dest=127.0.0.1:41999', 'label='])
            lines.extend([
                '        if (!b2b_new_rtp_dtmf_label($var(rtp_dtmf_label))) {',
                '            send_reply(503, "DTMF Media Unavailable");',
                '            exit;',
                '        }',
                '        $b2b_logic.ctx(rtp_dtmf_label) = $var(rtp_dtmf_label);',
                f'        $rtp_relay_ctx(flags) = "{" ".join(flags)}" + $var(rtp_dtmf_label);',
            ])
        elif flags:
            lines.append(f'        $rtp_relay_ctx(flags) = "{" ".join(flags)}";')
        lines.append("    }")
    return "".join(f"{line}\n" for line in lines)


@dataclass(frozen=True)
class EgressProxyPool:
    interval: int
    endpoints: tuple[tuple[str, int], ...]
    transport: str
    include_route: bool


def read_egress_proxy_pools(profile, trunks, sip_listeners, routes, allow_public):
    configured = profile.get("egress_proxy_pools", {})
    if not isinstance(configured, dict):
        raise ValueError("egress_proxy_pools requires a map keyed by outbound trunk")
    local_addresses = {profile["listener"], profile.get("advertised_ip")}
    for listener in sip_listeners.values():
        local_addresses.update((listener.bind, listener.advertised_ip))
    direct_trunks = {row["id"]: row for row in profile["trunks"]}
    unsupported_groups = {
        member.trunk for route in routes if route.group and (
            route.group.strategy != "priority" or route.group.availability != "probe"
            or any(candidate.tariffs for candidate in route.group.members))
        for member in route.group.members
    }
    pools = {}
    for trunk, settings in sorted(configured.items()):
        if trunk not in trunks or trunks[trunk][0] != "outbound" or trunks[trunk][3] not in ("udp", "tcp"):
            raise ValueError(f"{trunk}: egress_proxy_pools requires an outbound UDP/TCP trunk")
        if trunk in unsupported_groups:
            raise ValueError(f"{trunk}: egress proxy pools require a direct route or a probe-based priority group without tariffs")
        require_fields(settings, ("interval", "endpoints"))
        interval, entries = settings["interval"], settings["endpoints"]
        if type(interval) is not int or not 1 <= interval <= 60:
            raise ValueError(f"{trunk}: egress proxy probe interval must be 1 to 60 seconds")
        if not isinstance(entries, list) or not 2 <= len(entries) <= 8:
            raise ValueError(f"{trunk}: egress proxy pool requires 2 to 8 endpoints")
        endpoints = []
        for entry in entries:
            require_fields(entry, ("address", "port"))
            ip = address(entry["address"], allow_public=allow_public)
            port = entry["port"]
            if ip in local_addresses or ip == trunks[trunk][1]:
                raise ValueError(f"{trunk}: egress proxy address must differ from local addresses and the trunk peer")
            if type(port) is not int or not 1024 <= port <= 65535:
                raise ValueError(f"{trunk}: egress proxy port must be between 1024 and 65535")
            endpoints.append((ip, port))
        if len(set(endpoints)) != len(endpoints):
            raise ValueError(f"{trunk}: egress proxy endpoints must be distinct")
        pools[trunk] = EgressProxyPool(interval, tuple(endpoints), trunks[trunk][3],
                                       direct_trunks[trunk].get("include_proxy_route", False))
    if sum(len(pool.endpoints) for pool in pools.values()) > 32:
        raise ValueError("egress proxy pools support at most 32 endpoints in total")
    return pools


def proxy_probe_name(trunk, index):
    return f"nap_proxy_{trunk}_{index}"


def proxy_uri(ip, port, transport):
    return f"sip:{ip}:{port}" + (";transport=tcp" if transport == "tcp" else "")


def group_proxy_hop(trunk):
    return f"$var(nap_proxy_hop_{trunk})"


def render_egress_proxy_selection(trunk, pool, *, target="$du"):
    direct = target == "$du"
    lines = ["$var(nap_proxy_count) = 0;"]
    if not direct:
        lines.append(f'{target} = "";')
    for index in range(len(pool.endpoints)):
        eligible = f"$var(nap_proxy_up_{index})"
        lines.extend([
            f"{eligible} = $shv({proxy_probe_name(trunk, index)}_state);",
            f"if ({eligible} == 1) {{ $var(nap_proxy_count) = $var(nap_proxy_count) + 1; }}",
        ])
    if direct:
        lines.extend([
            "if ($var(nap_proxy_count) == 0) {",
            '    send_reply(503, "No Active Proxy");',
            "    exit;",
            "}",
        ])
    selection = ["$var(nap_proxy_slot) = $(ci{s.md5}{s.substr,0,7}{s.hex2dec}) % $var(nap_proxy_count);"]
    for index, (ip, port) in enumerate(pool.endpoints):
        selection.extend([
            f"if ($var(nap_proxy_up_{index}) == 1) {{",
            f'    if ($var(nap_proxy_slot) == 0) {{ {target} = "{proxy_uri(ip, port, pool.transport)}"; }}',
            "    $var(nap_proxy_slot) = $var(nap_proxy_slot) - 1;",
            "}",
        ])
    if direct:
        lines.extend(selection)
        if pool.include_route:
            lines.append('$b2b_logic.ctx(nap_proxy_route) = $du + ";lr";')
    else:
        lines.extend(["if ($var(nap_proxy_count) > 0) {", *(f"    {line}" for line in selection), "}"])
    return lines


def render_trunk_probes(config, settings, listener, trunks, trunk_listeners, trunk_pairs, ingress_proxies, proxy_pools=None):
    only_proxy_probes = settings is None
    if only_proxy_probes:
        settings = {"interval": 5, "trunks": []}
    fields = ("interval", "trunks")
    if isinstance(settings, dict):
        fields += tuple(field for field in ("intervals", "report_state") if field in settings)
    require_fields(settings, fields)
    report_state = settings.get("report_state", False)
    if type(report_state) is not bool:
        raise ValueError("trunk probe report_state must be Boolean")
    interval, names = settings["interval"], settings["trunks"]
    if type(interval) is not int or not 5 <= interval <= 300:
        raise ValueError("trunk probe interval must be between 5 and 300 seconds")
    if (not isinstance(names, list) or not (0 if only_proxy_probes else 1) <= len(names) <= 32
            or any(not isinstance(name, str) or name not in trunks for name in names)
            or len(set(names)) != len(names)):
        raise ValueError("trunk probes require distinct configured trunks")
    for name in names:
        if name in trunk_pairs:
            raise ValueError(f"{name}: configure the SIP OPTIONS probe on the paired outbound trunk")
        if trunks[name][0] == "inbound" and trunks[name][3] == "tls":
            raise ValueError(f"{name}: inbound SIP OPTIONS probes require UDP or TCP")
    intervals = settings.get("intervals", {})
    if (not isinstance(intervals, dict)
            or any(name not in names or type(seconds) is not int or not 1 <= seconds <= 60
                   for name, seconds in intervals.items())):
        raise ValueError("trunk probe intervals must be 1 to 60 seconds for enabled trunks")
    if 'loadmodule "cfgutils.so"' not in config:
        config = config.replace('loadmodule "maxfwd.so"', 'loadmodule "maxfwd.so"\nloadmodule "cfgutils.so"', 1)
    anchor = 'modparam("b2b_entities", "db_mode", 0)'
    params = []
    timers, captures, replies, exported, proxy_exported = {}, [], [], [], []
    entries = []
    for name in sorted(names):
        _, ip, port, transport = trunks[name]
        entries.append((name, f"probe:{name}", ingress_proxies.get(name, ip), port,
                        transport, intervals.get(name, interval), False, 0))
    for trunk, pool in (proxy_pools or {}).items():
        for index, (ip, port) in enumerate(pool.endpoints):
            entries.append((trunk, f"nap-proxy:{trunk}:{index}", ip, port, pool.transport, pool.interval, True, index))
    for name, probe_context, ip, port, transport, seconds, is_proxy, index in entries:
        scheme = "sips" if transport == "tls" else "sip"
        suffix = ";transport=tcp" if transport == "tcp" else ""
        target = f"{scheme}:{ip}:{port}{suffix}"
        origin = listener
        probe_force, probe_socket_match = "", ""
        if trunk_listeners:
            socket = trunk_listeners[name][1]
            origin = socket.advertised_ip or socket.bind
            probe_force = f" {socket.force()}"
            probe_socket_match = f" && {socket.ingress_match()}"
        # IDs may contain hyphens. The shared-variable name is quoted in shvset.
        if is_proxy:
            key = proxy_probe_name(name, index)
            state_key, last_key, call_key = f"{key}_state", f"{key}_last", f"{key}_call"
        else:
            state_key, last_key, call_key = f"probe_state_{name}", f"probe_last_{name}", f"probe_call_{name}"
        state, last, call_id = f"$shv({state_key})", f"$shv({last_key})", f"$shv({call_key})"
        if is_proxy:
            for value, status in ((1, "up"), (-1, "down"), (0, "pending")):
                proxy_exported.extend([
                    f"                if ({state} == {value}) {{",
                    f'                    append_to_reply("X-Luminor-Nap-Proxy: {name} {ip}:{port} {status}\\r\\n");',
                    "                }",
                ])
        elif report_state:
            exported.extend([
                f"                if ({state} == 1) {{",
                f'                    append_to_reply("X-Luminor-Trunk-Probe: {name} up\\r\\n");',
                f"                }} else if ({state} == -1) {{",
                f'                    append_to_reply("X-Luminor-Trunk-Probe: {name} down\\r\\n");',
                "                } else {",
                f'                    append_to_reply("X-Luminor-Trunk-Probe: {name} pending\\r\\n");',
                "                }",
            ])
        params.extend([f'modparam("cfgutils", "shvset", "{call_key}=s:unset")',
                       f'modparam("cfgutils", "shvset", "{state_key}=i:0")',
                       f'modparam("cfgutils", "shvset", "{last_key}=i:0")'])
        log_peer = f"proxy probe {name} {ip}:{port}" if is_proxy else f"trunk probe {name}"
        request = f't_new_request("OPTIONS", "{target}", "{scheme}:health@{origin}", "{target}", , "{probe_context}");'
        expired = [
            f"    if ({state} != -1 && $var(probe_age) >= {2 * seconds}) {{",
            f"        {state} = -1;",
            f'        xlog("L_WARN", "Luminor {log_peer} down (timeout)\\n");',
            "    }",
        ]
        timer = timers.setdefault(seconds, [])
        if is_proxy:
            # Do not replace an outstanding transaction before its deadline.
            timer.extend([
                f'    if ({call_id} != "unset") {{',
                f"        $var(probe_age) = $Ts - {last};",
                f"        if ($var(probe_age) >= {2 * seconds}) {{",
                f'            {call_id} = "unset";',
                "        }",
                *["    " + line for line in expired],
                "    }",
                f'    if ({call_id} == "unset") {{',
                f"        {last} = $Ts;",
                "        " + request,
                "    }",
            ])
        else:
            timer.extend([
                f"    if ({last} == 0) {{ {last} = $Ts; }}",
                f"    $var(probe_age) = $Ts - {last};",
                *expired, "    " + request,
            ])
        captures.append(f'    if ($avp(uac_ctx) == "{probe_context}") {{{probe_force} {call_id} = $ci; }}')
        replies.extend([
            f'    if ($rm == "OPTIONS" && $ci == {call_id} && $si == "{ip}" && $sp == {port} &&'
            f' $socket_in(proto) == "{transport.upper()}"{probe_socket_match}) {{',
            *([f'        if ($rs >= 200) {{ {call_id} = "unset"; }}'] if is_proxy else []),
            '        if ($rs >= 200 && $rs < 300) {',
            *([] if is_proxy else [f'            {last} = $Ts;']),
            f'            if ({state} != 1) {{',
            f"                {state} = 1;",
            f'                xlog("L_NOTICE", "Luminor {log_peer} up ($rs)\\n");',
            '            }',
            f'        }} else if ($rs >= 300 && {state} != -1) {{',
            f'            {state} = -1;',
            f'            xlog("L_WARN", "Luminor {log_peer} down ($rs)\\n");',
            '        }',
            '    }',
        ])
    config = config.replace(anchor, "\n".join(params) + "\n" + anchor, 1)
    for request_name, report in (("luminor-trunk-probes", exported), ("luminor-nap-proxy-probes", proxy_exported)):
        if not report:
            continue
        readiness = '        if ($si == "127.0.0.1" && is_method("OPTIONS") && !has_totag()) {\n'
        if config.count(readiness) != 1:
            raise ValueError("missing local SIP readiness route")
        config = config.replace(readiness, readiness +
                                f'            if ($rU == "{request_name}") {{\n' +
                                "\n".join(report) + "\n            }\n", 1)
    local = "local_route {\n"
    capture = "\n".join(captures) + "\n"
    if local in config:
        config = config.replace(local, local + capture, 1)
    else:
        config += "\n" + local + capture + "}\n"
    for seconds, statements in sorted(timers.items()):
        route_name = "luminor_probe" if seconds == interval else f"luminor_probe_{seconds}"
        config += f"\ntimer_route[{route_name}, {seconds}] {{\n" + "\n".join(statements) + "\n}\n"
    return config + "\nonreply_route {\n" + "\n".join(replies) + "\n}\n"

def read_number_normalization(policies, trunks):
    if not isinstance(policies, dict):
        raise ValueError("ingress_number_normalization must be an object")
    result = {}
    for trunk, policy in policies.items():
        if trunk not in trunks or trunks[trunk][0] != "inbound":
            raise ValueError("ingress_number_normalization requires a configured inbound trunk")
        if not isinstance(policy, dict) or not policy or set(policy) - {"remove_characters", "e164"}:
            raise ValueError("ingress number policy requires remove_characters, e164, or both")
        separators = policy.get("remove_characters", "")
        if "remove_characters" in policy:
            if (not isinstance(separators, str) or not re.fullmatch(r"[-.()]{1,4}", separators)
                    or len(separators) != len(set(separators))):
                raise ValueError("remove_characters requires distinct visual separators from -.()")
            separators = "".join(character for character in NUMBER_SEPARATORS if character in separators)
        rules = read_br_e164(policy["e164"]) if "e164" in policy else ()
        result[trunk] = IngressNumberPolicy(separators, rules)
    return result


def read_br_e164(settings):
    optional = {"local_area_code", "national_prefix", "international_prefix"}
    if not isinstance(settings, dict) or settings.get("country") != "BR" or set(settings) - (optional | {"country"}):
        raise ValueError("e164 requires country BR and accepts local_area_code, national_prefix, international_prefix")
    for field, pattern in (("local_area_code", BR_AREA_CODE), ("national_prefix", r"0([1-9][0-9])?"),
                           ("international_prefix", r"00([1-9][0-9])?")):
        if field in settings and (not isinstance(settings[field], str) or not re.fullmatch(pattern, settings[field])):
            raise ValueError(f"invalid Brazilian e164 {field}")
    national = BR_AREA_CODE + BR_SUBSCRIBER
    brazil = f"55({national}|{BR_NON_GEOGRAPHIC})"
    international = f"([1-46-9][0-9]{{1,14}}|5[0-46-9][0-9]{{0,13}}|{brazil})"
    rules = [DialingRule(f"([1-9][0-9]{{0,6}}|0{BR_NON_GEOGRAPHIC})", international=False),
             DialingRule("[+]" + international, 1), DialingRule(brazil), DialingRule(national, prepend="55")]
    if prefix := settings.get("international_prefix"):
        rules.append(DialingRule(prefix + international, len(prefix)))
    if prefix := settings.get("national_prefix"):
        rules.append(DialingRule(prefix + national, len(prefix), "55"))
    if area_code := settings.get("local_area_code"):
        rules.append(DialingRule(BR_SUBSCRIBER, prepend="55" + area_code))
    return tuple(rules)


def lower_routing_plan(plan, trunk_policies, trunks, groups, profiles, legacy_routes, rows, egress_policies):
    legacy_ingresses = {route.inbound for route in legacy_routes}
    route_fields = {row["id"]: f"routing_v2.routes[{index}]" for index, row in enumerate(rows)}
    routes = []
    for route in plan.routes:
        if not route.enabled:
            continue
        field = route_fields[route.id]
        if route.inbound in legacy_ingresses:
            raise RoutePlanError(f"{field}.inbound", "remove legacy routes for this ingress before enabling V2")
        policy = trunk_policies.get(route.inbound)
        if policy is None or policy.replacement is not None:
            raise RoutePlanError(f"{field}.inbound",
                                 "V2 requires caller_id.allowed and uses the route's A manipulation for replacement")
        group_id = route.target.name if route.target.kind == "group" else ""
        group = groups.get(group_id)
        destination = route.target.name
        group_policies = ()
        dynamic_policies = ()
        if group is not None:
            group = replace(group, failover_retries=route.failover.retries, failover_responses=route.failover.responses)
            policies = tuple(egress_policies.get(member.trunk) for member in group.members)
            if any(policies):
                for nap in policies:
                    if (group.failover_retries and nap is not None and nap.a.mode != "inherit"
                            and os.environ.get("LUMINOR_LAB_RETRY_CALLER_ID") != "1"):
                        raise NumberPolicyError(f"egress_number_policies.{nap.trunk}.a",
                                                "group Caller ID policies require a route without retries")
                weighted_or_tariffed = group.strategy == "weighted" or any(
                    member.tariffs for member in group.members)
                if weighted_or_tariffed and group.failover_retries:
                    raise NumberPolicyError(f"{field}.failover", "weighted or tariffed egress policies do not support retries")
                if weighted_or_tariffed or group.availability == "probe":
                    dynamic_policies = tuple(nap for nap in policies if nap is not None)
                else:
                    active_policies = policies[:1 + group.failover_retries]
                    if any(active_policies):
                        group_policies = active_policies
            destination = group.members[0].trunk
        _, ip, port, transport = trunks[destination]
        try:
            media = group_media_profile(group, route.media_profile, profiles)
        except ValueError as error:
            raise RoutePlanError(f"{field}.media_profile", str(error)) from error
        scheme = "sips" if transport == "tls" else "sip"
        suffix = ";transport=tcp" if transport == "tcp" else ""
        primary_nap = None if dynamic_policies else egress_policies.get(destination)
        routes.append(V2Route(route, destination, scheme, f"@{ip}:{port}{suffix}", group_id, group, media,
                              primary_nap, group_policies, dynamic_policies))
    return routes


def read_nap_voip_profiles(trunks, profiles):
    selected = {}
    for trunk in trunks:
        if "voip_profile" not in trunk:
            continue
        name = trunk["voip_profile"]
        if not isinstance(name, str) or name not in profiles:
            raise ValueError(f'{trunk["id"]}: voip_profile must reference a configured media profile')
        media = profiles[name]
        if (not media.allowed or media.uses_sdes or media.transcode_to or not media.telephone_event
                or media.strict_rtp_payloads or media.dtmf_info_leg or media.sip_info_to_rtp
                or media.rtp_to_sip_info or media.transcoding_engine != "standard"):
            raise ValueError(f'{trunk["id"]}: voip_profile requires RTP/RTP, explicit codecs and default DTMF without transcoding')
        selected[trunk["id"]] = media
    return selected


def merge_nap_codecs(base, source, target, explanation, *, allow_disjoint=False):
    if base.transcode_to:
        if ((source is not None and source.allowed and base.allowed[0] not in source.allowed)
                or (target is not None and target.allowed and base.transcode_to not in target.allowed)):
            raise ValueError(f"{explanation}: fixed codec pair conflicts with a NAP profile")
        return base

    policies = [policy for policy in (base, target, source) if policy is not None and policy.allowed]
    if not policies:
        return base
    common = set(policies[0].allowed).intersection(*(policy.allowed for policy in policies[1:]))
    if not common and not allow_disjoint:
        raise ValueError(f"{explanation}: no common audio codec between route and NAP profiles")
    allowed = tuple(codec for codec in policies[0].allowed if codec in common)
    preferences = (tuple(codec for codec in policy.preferred if codec in common) for policy in policies)
    preferred = next((preference for preference in preferences if preference), ())
    return replace(base, allowed=allowed, preferred=preferred)


def automatic_g729_sources(base, source, target):
    if (source is None or target is None or base.uses_sdes or base.telephone_event
            or base.transcoding_engine != "standard" or "G729" not in target.allowed
            or (base.allowed and "G729" not in base.allowed)):
        return ()
    ordered = dict.fromkeys((*base.preferred, *source.preferred, *source.allowed))
    return tuple(codec for codec in ordered if codec in source.allowed and codec in ("PCMA", "PCMU")
                 and (not base.allowed or codec in base.allowed))


def resolve_voip_media(profile, routes, profiles, *, automatic_available=False):
    mode = profile.get("voip_mode")
    if "voip_mode" in profile and mode not in ("bridge", "pass_through", "transcoding"):
        raise ValueError("voip_mode must be bridge, pass_through or transcoding")
    if mode == "transcoding" and not automatic_available:
        raise ValueError("voip_mode transcoding requires W2 negotiated-v5")
    selected = read_nap_voip_profiles(profile["trunks"], profiles)
    if not (selected or mode):
        return routes
    default = MediaProfile("rtp", "rtp", (), (), True, False, False, False, None)
    generated = {}

    def store(media):
        if media not in generated:
            index = len(generated) + 1
            while f"nap-effective-{index}" in profiles:
                index += 1
            name = f"nap-effective-{index}"
            profiles[name] = media
            generated[media] = name
        return generated[media]

    def effective(base_name, inbound, outbound):
        source, target = selected.get(inbound), selected.get(outbound)
        if not (mode or source or target):
            return base_name
        where = f"route {inbound} -> {outbound}"
        base = profiles[base_name] if base_name else default
        if mode == "transcoding" and base.transcode_to:
            raise ValueError(f"{where}: voip_mode transcoding requires NAP codecs instead of a fixed conversion profile")
        if mode and base.transcode_to:
            raise ValueError(f"{where}: voip_mode {mode} forbids transcoding")
        sources = automatic_g729_sources(base, source, target) if mode == "transcoding" else ()
        merged = merge_nap_codecs(base, source, target, where, allow_disjoint=bool(sources))
        if mode == "transcoding" and source is not None and target is not None and not base.uses_sdes:
            ordered_common = dict.fromkeys((*merged.preferred, *merged.allowed))
            common = tuple((codec, store(replace(merged, allowed=(codec,), preferred=())))
                           for codec in ordered_common)
            fallbacks = tuple((codec, store(replace(base, allowed=(codec,), preferred=(), transcode_to="G729")))
                              for codec in sources)
            merged = replace(merged, automatic_common=common, automatic_fallbacks=fallbacks)
        # An explicit NAP association also enforces the answer check when its
        # permitted codecs are identical to those of the route.
        if merged == base and (base.transcode_to or not (source or target)):
            return base_name
        return store(merged)

    result = []
    for route in routes:
        if route.group is None:
            result.append(replace(route, media=effective(route.media, route.inbound, route.outbound)))
            continue
        group = route.group
        candidates = group.members if group.runtime_selection else group.members[:1 + group.failover_retries]
        media = [effective(member.media_profile or route.media, route.inbound, member.trunk)
                 for member in candidates]
        if group.failover_retries and len({profiles.get(name, default) for name in media}) > 1:
            raise ValueError(f"{route.inbound}: failover retries require the same effective NAP media profile")
        if group.runtime_selection and not group.failover_retries:
            # Keep the route baseline so a member without its own filter cannot
            # inherit the effective filter of another member.
            members = tuple(replace(member, media_profile=(name or None) if name != route.media else member.media_profile)
                            for member, name in zip(candidates, media, strict=True))
            result.append(replace(route, group=replace(group, members=members)))
        else:
            result.append(replace(route, media=media[0]))
    return result


def read_profile(profile, *, rc2_affinity=False, negotiated_v3=False, negotiated_v5=False):
    fields = ("listener", "trunks", "routes")
    if isinstance(profile, dict) and "routing_v2" in profile:
        fields += ("routing_v2",)
        if "routes" not in profile:
            fields = ("listener", "trunks", "routing_v2")
    if isinstance(profile, dict) and "tls" in profile:
        fields += ("tls",)
    if isinstance(profile, dict) and "media_profiles" in profile:
        fields += ("media_profiles",)
    if isinstance(profile, dict) and "number_profiles" in profile:
        fields += ("number_profiles",)
    if isinstance(profile, dict) and "ingress_number_normalization" in profile:
        fields += ("ingress_number_normalization",)
    if isinstance(profile, dict) and "egress_number_policies" in profile:
        fields += ("egress_number_policies",)
    if isinstance(profile, dict) and "route_groups" in profile:
        fields += ("route_groups",)
    if isinstance(profile, dict) and "header_rules" in profile:
        fields += ("header_rules",)
    if isinstance(profile, dict) and "response_code_map" in profile:
        fields += ("response_code_map",)
    if isinstance(profile, dict) and "trunk_probes" in profile:
        fields += ("trunk_probes",)
    if isinstance(profile, dict) and "ip_groups" in profile:
        fields += ("ip_groups",)
    if isinstance(profile, dict) and "global_max_caps" in profile:
        fields += ("global_max_caps",)
    if isinstance(profile, dict) and "direction_limits" in profile:
        fields += ("direction_limits",)
    if isinstance(profile, dict) and "advertised_ip" in profile:
        fields += ("advertised_ip",)
    if isinstance(profile, dict) and "setup_timeout_seconds" in profile:
        fields += ("setup_timeout_seconds",)
    if isinstance(profile, dict) and "sip_listeners" in profile:
        fields += ("sip_listeners",)
    if isinstance(profile, dict) and "resolved_endpoints" in profile:
        fields += ("resolved_endpoints",)
    if isinstance(profile, dict):
        fields += tuple(field for field in ("allow_public_sip_peers", "network_groups", "trunk_pairs", "voip_mode", "egress_proxy_pools") if field in profile)
    require_fields(profile, fields)
    global_caps = profile.get("global_max_caps")
    if "global_max_caps" in profile and (type(global_caps) is not int or not 1 <= global_caps <= 2147483647):
        raise ValueError("global_max_caps requires a positive signed 32-bit integer")
    listener = profile["listener"] if "sip_listeners" in profile else address(profile["listener"])
    sip_listeners = read_sip_listeners(profile, listener)
    allow_public = profile.get("allow_public_sip_peers", False)
    if type(allow_public) is not bool or (allow_public and not sip_listeners):
        raise ValueError("allow_public_sip_peers requires a Boolean and named listeners when enabled")
    if "network_groups" in profile and not sip_listeners:
        raise ValueError("network_groups requires named SIP listeners")
    if "advertised_ip" in profile:
        validate_advertised_address(profile["advertised_ip"])
    endpoints = read_resolved_endpoints(profile.get("resolved_endpoints", {}), allow_public)
    referenced_endpoints = set()
    network_groups = read_network_groups(profile.get("network_groups", {}), endpoints, referenced_endpoints, allow_public)
    trunk_pairs = read_trunk_pairs(profile.get("trunk_pairs", {}))
    trunks, digest, tls_flows, caps, session_limits, caller_id = read_trunks(
        profile["trunks"], listener, sip_listeners, endpoints, groups=network_groups,
        referenced_endpoints=referenced_endpoints, allow_public=allow_public, trunk_pairs=trunk_pairs)
    source_networks = read_source_networks(profile["trunks"], trunks, sip_listeners, network_groups)
    if any(ip == profile.get("advertised_ip") for _, ip, _, _ in trunks.values()):
        raise ValueError("advertised_ip must be distinct from the trunk addresses")
    group_limits = read_ip_group_limits(profile.get("ip_groups", {}), trunks)
    profiles = read_media_profiles(profile.get("media_profiles", {}), rc2_affinity=rc2_affinity, negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5)
    transports = sorted({transport for _, _, _, transport in trunks.values()} |
                        {socket.transport for socket in sip_listeners.values()})
    if ("tls" in transports) != ("tls" in profile):
        raise ValueError("TLS trunks and the top-level TLS settings must be configured together")
    number_profiles = read_number_profiles(profile.get("number_profiles", {}))
    number_normalization = read_number_normalization(profile.get("ingress_number_normalization", {}), trunks)
    groups = read_route_groups(profile.get("route_groups", {}), trunks, profiles)
    probe_settings = profile.get("trunk_probes", {})
    probe_names = probe_settings.get("trunks", []) if isinstance(probe_settings, dict) else []
    for name, group in groups.items():
        if group.availability == "probe" and (not isinstance(probe_names, list)
                or any(member.trunk not in probe_names for member in group.members)):
            raise ValueError(f"{name}: probe-based availability requires probes for all enabled members")
    direction_limits = read_direction_limits(profile.get("direction_limits", {}))
    routing_plan = None
    legacy_rows = profile.get("routes", [])
    if "routing_v2" in profile:
        routing_plan = read_routing_plan(profile["routing_v2"], trunks, groups, profiles, RETRYABLE_SIP_RESPONSES)
    if "egress_number_policies" in profile and routing_plan is None:
        raise NumberPolicyError("egress_number_policies", "egress number policies require routing_v2")
    egress_policies = read_egress_number_policies(profile.get("egress_number_policies", {}), trunks)
    egress_policies = {name: nap for name, nap in egress_policies.items()
                       if nap.a.manipulation is not None or nap.b.manipulation is not None}
    v2_enabled = routing_plan is not None and any(route.enabled for route in routing_plan.routes)
    routes = (read_routes(legacy_rows, trunks, profiles, number_profiles, groups, direction_limits)
              if legacy_rows != [] or routing_plan is None else [])
    if v2_enabled:
        routes.extend(lower_routing_plan(routing_plan, caller_id, trunks, groups, profiles, routes,
                                         profile["routing_v2"]["routes"], egress_policies))
    validate_trunk_pair_routes(trunk_pairs, routes)
    routes = resolve_voip_media(profile, routes, profiles, automatic_available=negotiated_v5 and not rc2_affinity)
    timeout_ingresses = {route.inbound for route in routes
                         if route.group and route.group.failover_retries and 408 in route.group.failover_responses}
    for row in profile["trunks"]:
        if "fallback_timeout_ms" in row and row["id"] not in timeout_ingresses:
            raise ValueError(f'{row["id"]}: fallback_timeout_ms requires a failover route that accepts SIP 408')
    if "setup_timeout_seconds" in profile:
        timeout = profile["setup_timeout_seconds"]
        if type(timeout) is not int or not 1 <= timeout <= 2147483647:
            raise NumberPolicyError("setup_timeout_seconds", "expected a positive signed 32-bit integer")
        retry_routes = [route for route in routes if route.group and route.group.failover_retries]
        if not retry_routes:
            raise NumberPolicyError("setup_timeout_seconds", "requires an enabled route with failover retries")
        multi_transport = {row["id"] for row in profile["trunks"] if "additional_ingress_listener" in row}
        for route in retry_routes:
            route_trunks = [route.inbound, route.outbound, *(member.trunk for member in route.group.members)]
            if (route.request_domain or route.inbound in multi_transport or
                    any(trunks[trunk][3] != "udp" for trunk in route_trunks)):
                raise NumberPolicyError("setup_timeout_seconds", "requires static UDP trunks on each failover route")
        for row in profile["trunks"]:
            if row.get("fallback_timeout_ms", 0) >= timeout * 1000:
                raise ValueError(f'{row["id"]}: fallback_timeout_ms must be shorter than setup_timeout_seconds')
    header_rules = read_header_rules(profile.get("header_rules", []), trunks)
    egress_proxy_pools = read_egress_proxy_pools(profile, trunks, sip_listeners, routes, allow_public)
    return (listener, trunks, digest, caller_id, profiles, transports, routes, tls_flows, caps,
            session_limits, group_limits, global_caps, direction_limits, routing_plan, number_normalization, header_rules,
            sip_listeners, source_networks, egress_proxy_pools)


def admission_refusal(reason, policy, scope, cause, observe, indent):
    lines = [f'{indent}t_reply(503, "{reason}");']
    if observe:
        lines.append(f'{indent}route(luminor_routing_admission, "{policy}", "{scope}", "{cause}");')
    return lines + [f'{indent}exit;']


def render_session_reservation(quotas, indent, observe=False, trace_evaluation=False):
    if len(quotas) > 4:
        vector = ",".join(f"{bucket}:{limit}" for bucket, limit, _ in quotas)
        reserve = f'b2b_reserve_session_vector("{vector}")'
    else:
        arguments = ", ".join(str(value) for bucket, limit, _ in quotas for value in (bucket, limit))
        reserve = f'b2b_reserve_session({arguments})'
    lines = [f'if (!{reserve}) {{']
    if len(quotas) > 1:
        lines.append('    $var(session_reserve_result) = $retcode;')
    for index, (_, _, category) in enumerate(quotas[1:], start=2):
        lines.append(f'    if ($var(session_reserve_result) == -{index}) {{')
        lines.extend(admission_refusal(f"{category} Session Capacity Unavailable", "session",
                                      category.lower().replace(" ", "_"), "quota_exhausted", observe, "        "))
        lines.append('    }')
    category = quotas[0][2]
    lines.extend(admission_refusal(f"{category} Session Capacity Unavailable", "session",
                                  category.lower().replace(" ", "_"), "reservation_denied", observe, "    "))
    lines.append('}')
    if trace_evaluation:
        entries = " ".join("session:" + category.lower().replace(" ", "_") for _, _, category in quotas)
        lines.extend(append_evaluation("trace_admissions", entries))
    return [indent + line for line in lines]


def session_admission_policies(routes, session_limits, group_limits, direction_limits, profiles, engine_limits):
    buckets = {trunk: index for index, trunk in enumerate(sorted(session_limits))}
    group_buckets = {name: index for index, name in enumerate(
        sorted({name for name, _ in group_limits.values()}), start=len(buckets))}
    route_buckets = {name: index for index, name in enumerate(
        sorted({route.group_id for route in routes if route.group and route.group.max_sessions}),
        start=len(buckets) + len(group_buckets))}
    used_directions = {route.call_direction for route in routes}
    direction_buckets = {name: index for index, name in enumerate(
        sorted(name for name, limits in direction_limits.items()
               if name in used_directions and "max_sessions" in limits),
        start=len(buckets) + len(group_buckets) + len(route_buckets))}
    count = len(buckets) + len(group_buckets) + len(route_buckets) + len(direction_buckets)
    engine_buckets = {name: index for index, name in enumerate(sorted(engine_limits), start=count)}
    policy_numbers, route_policies = {}, {}
    for index, route in enumerate(routes):
        quotas = []
        if route.inbound in buckets:
            quotas.append((buckets[route.inbound], session_limits[route.inbound], 'Trunk'))
        if route.inbound in group_limits:
            name, limit = group_limits[route.inbound]
            quotas.append((group_buckets[name], limit, 'IP Group'))
        if route.group_id in route_buckets:
            quotas.append((route_buckets[route.group_id], route.group.max_sessions, 'Route Group'))
        if route.call_direction in direction_buckets:
            direction = route.call_direction
            quotas.append((direction_buckets[direction], direction_limits[direction]["max_sessions"], 'Direction'))
        # Group member overrides must preserve the route's engine.
        media = profiles.get(route.media)
        engine = media.transcoding_engine if media else "standard"
        if engine in engine_buckets:
            label = "Standard Engine" if engine == "standard" else "Luminor Optimized Engine"
            quotas.append((engine_buckets[engine], engine_limits[engine], label))
        if quotas:
            route_policies[index] = policy_numbers.setdefault(tuple(quotas), len(policy_numbers) + 1)
    return count + len(engine_buckets), route_policies, policy_numbers


def check_v2_artifact_size(profile, config):
    if "routing_v2" in profile and len(config.encode("utf-8")) > MAX_V2_ARTIFACT_BYTES:
        raise RoutePlanError("routing_v2", "compiled configuration exceeds 512 KiB")


def render_w2_standard_affinity(config, profiles):
    socket = 'modparam("rtpengine", "rtpengine_sock", "udp:127.0.0.1:2223")'
    engage = '    if (!rtp_relay_engage("rtpengine")) {'
    if config.count(socket) != 1 or config.count(engage) != 1:
        raise ValueError("missing unique RTPengine anchors in the compiled template")
    secure = []
    for name, media in sorted(profiles.items()):
        if media.uses_sdes:
            if (not media.allowed or media.transcode_to or media.sip_info_to_rtp or media.rtp_to_sip_info
                    or media.dtmf_info_leg):
                raise ValueError(f"{name}: Standard media requires an explicit codec list and pass-through audio and DTMF")
            secure.append(name)
    config = config.replace(socket, socket + '\n'
                            'modparam("rtpengine", "rtpengine_sock", "43 == udp:127.0.0.1:2224")\n'
                            'modparam("rtp_relay", "codec_standard_set", 43)', 1)
    policy = '    $b2b_logic.ctx(media_relay_mode) = "w2";\n'
    guard = engage
    if secure:
        selection = " || ".join(f'$var(media_profile) == "{name}"' for name in secure)
        policy += f'    if ({selection}) {{ $b2b_logic.ctx(media_relay_mode) = "standard"; }}\n'
        guard = ('    if (($b2b_logic.ctx(media_relay_mode) == "standard" && !rtp_relay_select_b2b_standard()) ||\n'
                 '        !rtp_relay_engage("rtpengine")) {')
    # The B2B relay context pins the set at setup and reuses it for local retries.
    return '# luminor-requires: w2-standard-affinity-v1\n' + config.replace(engage, policy + guard, 1)


def render_rc2_affinity(config, profiles):
    """Bind the initial and retry relay commands to one immutable B2B choice."""
    original = 'modparam("rtpengine", "rtpengine_sock", "udp:127.0.0.1:2223")'
    engage = '    if (!rtp_relay_engage("rtpengine")) {'
    if config.count(original) != 1 or config.count(engage) != 1:
        raise ValueError("missing unique RTPengine anchors in the compiled template")
    # No set zero or DB-driven reload. An unknown set must not select another daemon.
    config = config.replace(original, '\n'.join(
        f'modparam("rtpengine", "rtpengine_sock", "{set_id} == udp:127.0.0.1:{port}")'
        for set_id, port in ((43, 22230), (44, 22231))
    ), 1)
    optimized = [name for name, media in sorted(profiles.items()) if media.transcoding_engine == "luminor_optimized"]
    selection = '    $var(rc2_set) = "43";\n'
    for name in optimized:
        selection += f'    if ($var(media_profile) == "{name}") {{ $var(rc2_set) = "44"; }}\n'
    selection += '''    $b2b_logic.ctx(rc2_set) = $var(rc2_set);
    if (!(($var(rc2_set) == "43" && rtp_relay_engage("rtpengine", 43)) ||
          ($var(rc2_set) == "44" && rtp_relay_engage("rtpengine", 44)))) {'''
    config = config.replace(engage, selection, 1)
    if '        rtp_relay_engage("rtpengine");' in config:
        config = config.replace('        rtp_relay_engage("rtpengine");', '''        if ($b2b_logic.ctx(rc2_set) == "43") {
            rtp_relay_engage("rtpengine", 43);
        } else if ($b2b_logic.ctx(rc2_set) == "44") {
            rtp_relay_engage("rtpengine", 44);
        }''', 1)
        retry = '    if ($rm == "INVITE" && $b2b_logic.ctx(failover_uris) != NULL &&'
        if config.count(retry) != 1:
            raise ValueError("missing unique B2BUA retry guard for RC.2")
        config = config.replace(retry, retry + '''
        ($b2b_logic.ctx(rc2_set) == "43" || $b2b_logic.ctx(rc2_set) == "44") &&''', 1)
    if 'rtp_relay_engage("rtpengine")' in config:
        raise ValueError("unbound RTPengine engagement in RC.2 configuration")
    dtmf_rules = (
        ("rtpengine_play_dtmf(", "if (!", "!route(luminor_rc2_set) || !"),
        ("rtpengine_block_dtmf(", "if (", "route(luminor_rc2_set) && "),
    )
    if any(command in config for command, _, _ in dtmf_rules):
        for command, anchor, guard in dtmf_rules:
            if config.count(command) != config.count(anchor + command):
                raise ValueError(f"unguarded {command[:-1]} in RC.2 configuration")
            config = config.replace(anchor + command, "if (" + guard + command)
        config += '''
route[luminor_rc2_set] {
    if ($b2b_logic.ctx(rc2_set) == "43" && rtpengine_use_set(43)) { return(1); }
    if ($b2b_logic.ctx(rc2_set) == "44" && rtpengine_use_set(44)) { return(1); }
    return(-1);
}
'''
    return config


def enable_cdr_number_capture(config):
    marker = "# luminor-cdr-search-numbers-v1"
    if marker in config.splitlines():
        return config
    anchors = (
        "    # END ingress policy\n",
        "    $b2b_logic.ctx(cdr_origin) = $(ci{s.sha256});\n",
        "            $var(cdr_status) = 0;\n            route(luminor_cdr_event);\n",
    )
    if any(config.count(anchor) != 1 for anchor in anchors):
        raise ValueError("the generated CDR profile has no unique number capture points")
    capture = '''    if (is_method("INVITE") && !has_totag()) {
        $var(cdr_number_origin) = "-";
        $var(cdr_number_destination) = "-";
        $var(cdr_number_strip) = "/[ ()-]//g";
        if ($hdrcnt(From) == 1 && $fU != NULL && $(fU{s.len}) <= 80 &&
                (!is_present_hf("Privacy") || ($hdrcnt(Privacy) == 1 &&
                    $(hdr(Privacy){s.trim}{s.tolower}) == "none"))) {
            $var(cdr_number_clean) = $(fU{re.subst,$var(cdr_number_strip)});
            if ($var(cdr_number_clean) =~ "^[+]?[0-9]{1,20}$") {
                $var(cdr_number_origin) = $var(cdr_number_clean);
            }
        }
        if ($rU != NULL && $(rU{s.len}) <= 80) {
            $var(cdr_number_clean) = $(rU{re.subst,$var(cdr_number_strip)});
            if ($var(cdr_number_clean) =~ "^[+]?[0-9]{1,20}$") {
                $var(cdr_number_destination) = $var(cdr_number_clean);
            }
        }
    }
'''
    bind = '''    if ($var(cdr_number_origin) != "-" || $var(cdr_number_destination) != "-") {
        pv_printf($var(cdr_number_pair), "numbers-v1:$var(cdr_number_origin):$var(cdr_number_destination)");
        $b2b_logic.ctx(cdr_numbers) = $var(cdr_number_pair);
    }
'''
    emit = '''            $var(cdr_status) = 0;
            if ($b2b_logic.ctx(cdr_numbers) != NULL) {
                $var(cdr_rx) = $b2b_logic.ctx(cdr_numbers);
            }
            route(luminor_cdr_event);
            $var(cdr_rx) = "-";
'''
    config = config.replace(anchors[0], anchors[0] + capture, 1)
    config = config.replace(anchors[1], anchors[1] + bind, 1)
    config = config.replace(anchors[2], emit, 1)
    return marker + "\n" + config


def enable_cdr_events(config, socket, node, generation, journal=None, ladder_trunks=(), *, journal_format="v1",
                      media_attempt_binding=False, named_sip_listeners=False):
    if (not re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+", socket)
            or any(part in (".", "..") for part in socket.split("/")) or len(socket) > 107):
        raise ValueError("CDR socket requires an absolute local Unix socket path of at most 107 bytes")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", node):
        raise ValueError("CDR node requires a stable ASCII identifier of at most 64 bytes")
    if not re.fullmatch(r"[0-9a-f]{32}", generation):
        raise ValueError("CDR generation seed requires 32 lowercase hexadecimal characters")
    modules = [f'loadmodule "{name}.so"' for name in ("cfgutils", "cachedb_local", "event_datagram")]
    additions = [line for line in modules if line not in config.splitlines()]
    additions.append('modparam("cachedb_local", "cachedb_url", "local://")')
    additions.append('modparam("cfgutils", "shvset", "cdr_generation=s:unset")')
    journal_subscribe = journal_emit = ""
    if journal is not None:
        if (not re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+", journal)
                or any(part in (".", "..") or len(part) > 255 for part in journal.split("/"))
                or len(journal) >= 4096 or journal == socket):
            raise ValueError("CDR journal requires a separate absolute local file path")
        additions.extend(['loadmodule "event_flatstore.so"',
                          'modparam("event_flatstore", "file_permissions", "640")',
                          'modparam("event_flatstore", "suppress_event_name", 1)'])
        journal_subscribe = f'    subscribe_event("E_LUMINOR_CDR_JOURNAL", "flatstore:{journal}");\n'
        # Node, hashes, numbers, kind and local listener have no untrusted SIP text.
        # The entire delimited row is one EVI string; the newline belongs to flatstore.
        journal_emit = (
            '    pv_printf($avp(cdr_row), "@NODE@|$shv(cdr_generation)|$var(cdr_call)|$var(cdr_origin)|'
            '$pp|$var(cdr_stage)|$var(cdr_sequence)|$var(cdr_sec)|$var(cdr_usec)|'
            '$var(cdr_status)|$var(cdr_rx)|$var(cdr_attempt)");\n'
        )
        if journal_format == "v2":
            journal_emit += (
                '    $var(cdr_frame_sum) = $(avp(cdr_row){s.sha256});\n'
                '    pv_printf($avp(cdr_frame), "@LUMINOR-CDR/2@|$var(cdr_frame_sum)|$avp(cdr_row)|@END!");\n'
                '    raise_event("E_LUMINOR_CDR_JOURNAL", , $avp(cdr_frame));\n'
                '    $avp(cdr_frame) := NULL;\n'
            )
        else:
            journal_emit += '    raise_event("E_LUMINOR_CDR_JOURNAL", , $avp(cdr_row));\n'
        journal_emit += '    $avp(cdr_row) := NULL;\n'
    config = config.replace('modparam("b2b_entities", "db_mode", 0)', "\n".join(additions)
                            + '\nmodparam("b2b_entities", "db_mode", 0)', 1)
    marker = "    # END destination policy\n"
    ingress = "    $b2b_logic.ctx(cdr_origin) = $(ci{s.sha256});\n"
    ladder_cdr_call = ""
    if ladder_trunks:
        if config.count(marker) != 1 or not all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", trunk) for trunk in ladder_trunks):
            raise ValueError("invalid SIP Ladder configuration or missing destination policy")
        additions_marker = 'loadmodule "b2b_logic.so"\n'
        if config.count(additions_marker) != 1:
            raise ValueError("SIP Ladder requires a unique B2B logic module")
        if 'loadmodule "sipcapture.so"' in config:
            raise ValueError("SIP Ladder does not permit incoming HEP capture on OpenSIPS")
        config = 'socket=hep_udp:127.0.0.1:9061\n' + config
        if named_sip_listeners:
            config = '# luminor-requires: ladder-bind-context-b2\n' + config
        config = config.replace(additions_marker, additions_marker + '''loadmodule "proto_hep.so"
loadmodule "tracer.so"
modparam("proto_hep", "hep_id", "[luminor_ladder] 127.0.0.1:9060; transport=udp; version=3")
modparam("tracer", "trace_id", "[luminor_ladder]uri=hep:luminor_ladder")
''', 1)
        allowed = " || ".join(f'$var(ingress_trunk) == "{trunk}"' for trunk in sorted(set(ladder_trunks)))
        ingress += f'''    if ({allowed}) {{
        get_accurate_time($var(ladder_sec), $var(ladder_usec));
        pv_printf($var(ladder_seed), "$shv(cdr_generation):$pp:$var(ladder_sec):$var(ladder_usec):$b2b_logic.ctx(cdr_origin):$cs:$hdr(Via)");
        $var(ladder_call) = $(var(ladder_seed){{s.sha256}});
        $b2b_logic.ctx(ladder_call) = $var(ladder_call);
        pv_printf($var(ladder_correlation), "{node}:$shv(cdr_generation):$var(ladder_call)");
        trace("luminor_ladder", "b", "sip", , , $var(ladder_correlation));
    }}
'''
        ladder_cdr_call = '''        if ($b2b_logic.ctx(ladder_call) != NULL) {
            $var(cdr_call) = $b2b_logic.ctx(ladder_call);
        }
'''
    config = config.replace(marker, marker + ingress, 1)
    # Top hiding has no retry or response mapping. Custom scenarios choose
    # the terminal response only after their retry and mapping policies run.
    top_hiding = '    if (!b2b_init_request("top hiding")) {'
    config = config.replace(top_hiding, '    $b2b_logic.ctx(cdr_direct) = "1";\n' + top_hiding, 1)
    def observe_policy(match):
        indent, flag = match.groups()
        rendered = match.group()
        if flag in ('"require-sdes-answer"', '"require-rtp-answer"'):
            validator = "b2b_has_valid_sdes" if flag == '"require-sdes-answer"' else "b2b_has_valid_rtp"
            # Use the same SDP parser as the native initial-answer guard.
            return (f"{indent}if ({validator}()) {{ route(luminor_cdr_policy_final, $rs); }}\n"
                    f"{indent}else {{ route(luminor_cdr_policy_final, 488); }}\n{rendered}")
        status = flag[5:-1] if flag else "$rs"
        return f"{indent}route(luminor_cdr_policy_final, {status});\n{rendered}"

    config = re.sub(r'(?m)^( +)b2b_handle_reply\(("(?:map-[0-9]{3}|require-(?:sdes|rtp)-answer)")?\);$',
                    observe_policy, config)
    config = re.sub(r'(?m)^( +)b2b_reject_policy_answer\(\);$',
                    r'\1route(luminor_cdr_policy_final, 488);\n\g<0>', config)
    local = "local_route {\n"
    observe = "    route(luminor_cdr_local);\n"
    if local in config:
        config = config.replace(local, local + observe, 1)
    else:
        config += "\n" + local + observe + "}\n"
    routes = TEMPLATE.with_name("cdr-events.cfg").read_text(encoding="utf-8")
    routes = routes.replace("@JOURNAL_SUBSCRIBE@", journal_subscribe).replace("@JOURNAL_EMIT@", journal_emit)
    routes = routes.replace("@LADDER_CDR_CALL@\n", ladder_cdr_call)
    media_attempt = ""
    if media_attempt_binding:
        media_attempt = (
            '        if (!rtp_relay_media_attempt("@NODE@", $shv(cdr_generation), '
            '$var(cdr_call), $var(cdr_attempt))) {\n'
            '            xlog("L_DBG", "CDR media attempt binding unavailable\\n");\n'
            '        }\n'
        )
    routes = routes.replace("@MEDIA_ATTEMPT_BIND@", media_attempt)
    return enable_cdr_number_capture(config + routes.replace("@SOCKET@", socket).replace("@NODE@", node).replace("@SEED@", generation))


def enable_routing_attempts(config, node, journal, trace_journal, *, admission=False, unmatched=False, availability=False,
                            profile_sha256=None, trace_evaluation=False):
    retry = '            $b2b_logic.ctx(failover_anchor) = "1";\n'
    before, callback, after = config.partition("\nroute[luminor_failover_reply] {\n")
    if callback:
        if after.count(retry) != 1:
            raise ValueError("routing trace requires one native retry dispatch")
        retry_trace = '            $b2b_logic.ctx(trace_retry) = $rs;\n'
        if profile_sha256 is not None:
            # Consume provenance beside the existing URI queue. Missing or
            # inconsistent metadata must never prevent an otherwise valid retry.
            retry_trace += '''            $var(trace_retry_trunk) = NULL;
            if ($b2b_logic.ctx(trace_retry_trunks) != NULL) {
                $var(trace_retry_trunk) = $(b2b_logic.ctx(trace_retry_trunks){s.select,0,|});
                if ($var(trace_retry_trunk) != NULL && $var(trace_retry_trunk) =~ "^[a-z][a-z0-9_-]{0,31}$") {
                    $var(trace_retry_offset) = $(var(trace_retry_trunk){s.len}) + 1;
                    if ($var(trace_retry_offset) < $(b2b_logic.ctx(trace_retry_trunks){s.len})) {
                        $b2b_logic.ctx(trace_retry_trunks) = $(b2b_logic.ctx(trace_retry_trunks){s.substr,$var(trace_retry_offset),0});
                    } else {
                        $b2b_logic.ctx(trace_retry_trunks) = NULL;
                    }
                } else {
                    $var(trace_retry_trunk) = NULL;
                    $b2b_logic.ctx(trace_retry_trunks) = NULL;
                }
            }
            $b2b_logic.ctx(trace_egress_trunk) = NULL;
            if ($var(trace_retry_trunk) != NULL &&
                (($b2b_logic.ctx(failover_uris) == NULL && $b2b_logic.ctx(trace_retry_trunks) == NULL) ||
                 ($b2b_logic.ctx(failover_uris) != NULL && $b2b_logic.ctx(trace_retry_trunks) != NULL))) {
                $b2b_logic.ctx(trace_egress_trunk) = $var(trace_retry_trunk);
            } else {
                $b2b_logic.ctx(trace_retry_trunks) = NULL;
            }
'''
            clear = '        if ($rs > 100) {\n            $b2b_logic.ctx(failover_uris) = NULL;\n'
            if after.count(clear) != 1:
                raise ValueError("routing provenance requires one native retry queue cleanup")
            after = after.replace(clear, clear + '            $b2b_logic.ctx(trace_retry_trunks) = NULL;\n', 1)
        config = before + callback + after.replace(retry, retry_trace + retry, 1)
    startup = f'    subscribe_event("E_LUMINOR_CDR_JOURNAL", "flatstore:{journal}");\n'
    attempt = '        route(luminor_cdr_event);\n    }\n\n    $var(cdr_direct) = 0;'
    if config.count(startup) != 1 or config.count(attempt) != 1:
        raise ValueError("routing trace requires the CDR journal and outgoing attempt hook")
    config = config.replace(startup, startup +
                            f'    subscribe_event("E_LUMINOR_ROUTING_ATTEMPT", "flatstore:{trace_journal}");\n', 1)
    if admission:
        config = config.replace(startup, startup +
                                f'    subscribe_event("E_LUMINOR_ROUTING_ADMISSION", "flatstore:{trace_journal}");\n', 1)
        config += TEMPLATE.with_name("routing-admission.cfg").read_text(encoding="utf-8").replace("@NODE@", node)
    if unmatched or availability:
        stateless = TEMPLATE.with_name("routing-stateless.cfg").read_text(encoding="utf-8").replace("@NODE@", node)
        if unmatched:
            config += (stateless.replace("@COMMENT@", "Observe only the authorized destination selector's stateless reply.")
                       .replace("@ROUTE@", "luminor_routing_unmatched").replace("@SEED@", "unmatched-v1")
                       .replace("@VERSION@", "a2").replace("@FACTS@", "-|-|routing|destination|no_matching_route|404"))
        if availability:
            config += (stateless.replace("unmatched_", "unavailable_")
                       .replace("@COMMENT@", "Observe the authorized selector's refusal when no probed member is eligible.")
                       .replace("@ROUTE@", "luminor_routing_unavailable").replace("@SEED@", "unavailable-v1:$param(1):$param(2)")
                       .replace("@VERSION@", "a3").replace("@FACTS@", "$param(1)|$param(2)|routing|route_group|no_healthy_trunk|503"))
    config = config.replace(attempt, attempt.replace('        route(luminor_cdr_event);',
                            '        route(luminor_cdr_event);\n        route(luminor_routing_attempt);'), 1)
    template = TEMPLATE.with_name("routing-attempt.cfg").read_text(encoding="utf-8")
    if profile_sha256 is not None:
        if not re.fullmatch(r"[a-f0-9]{64}", profile_sha256):
            raise ValueError("routing provenance requires a profile SHA-256")
        row = '    pv_printf($avp(trace_attempt_row), "r1|'
        tail = '$var(trace_retry_code)");'
        if template.count(row) != 1 or template.count(tail) != 1:
            raise ValueError("missing routing attempt provenance hook")
        template = template.replace(row, '''    $var(trace_egress) = $b2b_logic.ctx(trace_egress_trunk);
    if ($var(trace_egress) == NULL || !($var(trace_egress) =~ "^[a-z][a-z0-9_-]{0,31}$")) {
        $var(trace_egress) = "-";
    }
    pv_printf($avp(trace_attempt_row), "r2|''', 1)
        template = template.replace(tail, f'$var(trace_retry_code)|$var(trace_egress)|{profile_sha256}");', 1)
        config = '# luminor-requires: routing-provenance-v2\n' + config
        if trace_evaluation:
            r2_row, = [line for line in template.splitlines() if line.startswith('    pv_printf($avp(trace_attempt_row), "r2|')]
            r3_row = r2_row.replace('"r2|', '"r3|', 1).removesuffix('");') + (
                '|$b2b_logic.ctx(trace_exclusions)|$b2b_logic.ctx(trace_admissions)");')
            template = template.replace(r2_row, "\n".join([
                '    if ($var(cdr_attempt) == 1 && $var(trace_egress) != "-" &&',
                '        $b2b_logic.ctx(trace_exclusions) != NULL && $b2b_logic.ctx(trace_exclusions) != "" &&',
                '        $b2b_logic.ctx(trace_admissions) != NULL && $b2b_logic.ctx(trace_admissions) != "" &&',
                '        (!($b2b_logic.ctx(trace_admissions) =~ ":standard_engine") || $var(trace_engine) == "standard") &&',
                '        (!($b2b_logic.ctx(trace_admissions) =~ ":luminor_optimized_engine") || $var(trace_engine) == "luminor_optimized")) {',
                "    " + r3_row, "    } else {", "    " + r2_row, "    }",
            ]), 1)
            config = '# luminor-requires: routing-evaluation-v3\n' + config
    if '# luminor-requires: w2-standard-affinity-v1' in config.splitlines():
        raise_attempt = '    raise_event("E_LUMINOR_ROUTING_ATTEMPT", , $avp(trace_attempt_row));'
        if template.count(raise_attempt) != 1:
            raise ValueError("missing routing relay affinity hook")
        affinity = '''    if ($b2b_logic.ctx(media_relay_mode) == "standard" || $b2b_logic.ctx(media_relay_mode) == "w2") {
        pv_printf($var(trace_affinity_row), "r4|$avp(trace_attempt_row)|$b2b_logic.ctx(media_relay_mode)");
        $avp(trace_attempt_row) := $var(trace_affinity_row);
    }
'''
        template = template.replace(raise_attempt, affinity + raise_attempt, 1)
        config = '# luminor-requires: routing-relay-affinity-v1\n' + config
    return config + template.replace("@NODE@", node)


def compile_profile(profile, config, *, ng_context_identity=False, rc2_affinity=False, negotiated_v3=False, negotiated_v5=False,
                    w2_standard_draft=False, sip_inventory=False, rtp_interfaces=(),
                    engine_session_limits=None, routing_trace=False, routing_admission=False, routing_unmatched=False,
                    routing_availability=False, trace_provenance=False, trace_evaluation=False):
    if engine_session_limits is None:
        engine_session_limits = {}
    if engine_session_limits and not rc2_affinity:
        raise ValueError("engine session limits require --rc2-affinity")
    if w2_standard_draft and (rc2_affinity or not ng_context_identity or not negotiated_v5):
        raise ValueError("a Standard/W2 draft requires negotiated-v5, B2B NG identity and no RC.2 affinity")
    if isinstance(profile, dict) and profile.get("voip_mode") == "transcoding" and not w2_standard_draft:
        raise ValueError("voip_mode transcoding requires the paired Standard/W2 configuration")
    for engine, limit in engine_session_limits.items():
        if engine not in ("standard", "luminor_optimized") or type(limit) is not int or not 1 <= limit <= 2147483647:
            raise ValueError("engine session limits require a supported RC.2 engine and a positive signed 32-bit integer")
    (listener, trunks, digest, caller_id, profiles, transports, routes, tls_flows,
     caps, session_limits, group_limits, global_caps, direction_limits, routing_plan, number_normalization,
     header_rules, sip_listeners, source_networks, egress_proxy_pools) = read_profile(
         profile, rc2_affinity=rc2_affinity, negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5)
    trunk_listeners = ({trunk["id"]: (trunk["listener"], sip_listeners[trunk["listener"]])
                        for trunk in profile["trunks"]} if sip_listeners else {})
    nap_rtp = {}
    if any("media_interface" in row for row in profile["trunks"]):
        if not w2_standard_draft or not rtp_interfaces:
            raise ValueError("NAP media_interface requires a provisioned named Standard/W2 relay pair")
        if (len(rtp_interfaces) > 16 or len(set(rtp_interfaces)) != len(rtp_interfaces)
                or any(not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name) for name in rtp_interfaces)):
            raise ValueError("invalid provisioned RTP interface inventory")
        for row in profile["trunks"]:
            interface = row.get("media_interface", rtp_interfaces[0])
            if interface not in rtp_interfaces:
                raise ValueError(f'{row["id"]}: RTP interface {interface} is not provisioned')
            nap_rtp[row["id"]] = interface
        config = "# luminor-requires: nap-rtp-interface-v1 " + ",".join(rtp_interfaces) + "\n" + config
        relay_module = 'loadmodule "rtp_relay.so"\n'
        config = config.replace(relay_module, relay_module + 'modparam("rtp_relay", "nap_deferred_ifaces", 1)\n', 1)
    advertised_ip = profile.get("advertised_ip")
    setup_timeout = profile.get("setup_timeout_seconds")
    max_session_durations = {row["id"]: row["max_session_duration_seconds"]
                             for row in profile["trunks"] if "max_session_duration_seconds" in row}
    sip_idle_timeouts = {row["id"]: row["sip_idle_timeout_seconds"]
                         for row in profile["trunks"] if "sip_idle_timeout_seconds" in row}
    if setup_timeout is not None or max_session_durations or sip_idle_timeouts:
        anchor = 'modparam("b2b_logic", "db_mode", 0)\n'
        if config.count(anchor) != 1:
            raise ValueError("missing B2BUA logic parameters in the template")
        parameters = 'modparam("b2b_logic", "cleanup_period", 1)\n'
        if setup_timeout is not None:
            parameters = 'modparam("b2b_logic", "setup_retention", 1)\n' + parameters
            config = '# luminor-requires: b2b-setup-retention-v1\n' + config
        if max_session_durations:
            parameters += 'modparam("b2b_logic", "luminor_nap_duration_policy", 1)\n'
        if sip_idle_timeouts:
            parameters += 'modparam("b2b_logic", "luminor_nap_idle_policy", 1)\n'
        config = config.replace(anchor, anchor + parameters, 1)
    if routing_plan is not None:
        routed_ingresses = {route.inbound for route in routes}
        number_normalization = {name: policy for name, policy in number_normalization.items()
                                if name in routed_ingresses}
    domain_proxy = any(route.request_domain for route in routes)
    reachable_media = {route.media for route in routes}
    reachable_media.update(member.media_profile for route in routes if route.group and route.group.runtime_selection
                           for member in route.group.members if member.media_profile)
    reachable_media.update(selected for name in tuple(reachable_media) if name in profiles
                           for _, selected in profiles[name].automatic_common)
    stored_media = profile.get("media_profiles", {})
    nap_codec_guards = {name for name in reachable_media & profiles.keys()
                        if (profile.get("voip_mode") or name not in stored_media)
                        and profiles[name].allowed and not profiles[name].transcode_to}
    b2b_profiles = {name for name, media in profiles.items()
                    if media.uses_sdes or media.sip_info_to_rtp or media.rtp_to_sip_info or
                    media.dtmf_info_leg or media.transcode_to}
    direction_caps = {name: limits["max_caps"] for name, limits in direction_limits.items() if "max_caps" in limits}
    bucket_count, route_policies, policies = session_admission_policies(
        routes, session_limits, group_limits, direction_limits, profiles, engine_session_limits)
    response_rules = [rule for rule in header_rules if rule.response]
    mappings = read_response_code_map(profile.get("response_code_map", {}))
    hold_blocked = {row["id"] for row in profile["trunks"] if row.get("hold_forwarding") is False}
    rtcp_mux = {row["id"] for row in profile["trunks"] if row.get("rtcp_mux") is True} or None
    nap_from = {row["id"]: row["egress_from"] for row in profile["trunks"] if row.get("egress_from")}
    nap_ua = {row["id"]: policy for row in profile["trunks"] if "user_agent" in row
              if (policy := nap_user_agent_policy(row["user_agent"], row["id"]))}
    nap_proxy_route = {}
    for row in profile["trunks"]:
        if row.get("include_proxy_route") is True and row["id"] not in egress_proxy_pools:
            _, ip, port, transport = trunks[row["id"]]
            transport_parameter = ";transport=tcp" if transport == "tcp" else ""
            nap_proxy_route[row["id"]] = f"sip:{ip}:{port}{transport_parameter};lr"
    group_pool_members = {member.trunk for route in routes if route.group for member in route.group.members
                          if member.trunk in egress_proxy_pools}
    for trunk in group_pool_members:
        if egress_proxy_pools[trunk].include_route:
            # Reserve the Route slot for every retry entry in this configuration.
            nap_proxy_route[trunk] = ""
    asserted_identity = {row["id"]: trunks[row["id"]][3] for row in profile["trunks"]
                         if row.get("trust_asserted_identity") is True}
    fallback_timeouts = {row["id"]: row["fallback_timeout_ms"] // 1000
                         for row in profile["trunks"] if "fallback_timeout_ms" in row}
    source_user_matches = {row["id"]: row["source_user_match"] for row in profile["trunks"]
                           if "source_user_match" in row}
    ignore_source_ports = {row["id"] for row in profile["trunks"] if row.get("ignore_source_port")}
    destinations = render_routes(routes, listener, digest, caller_id, b2b_profiles, domain_proxy, route_policies, direction_caps,
                                 number_normalization, bool(header_rules or mappings), source_user_matches=source_user_matches, sip_inventory=sip_inventory,
                                 routing_trace=routing_trace,
                                 routing_unmatched=routing_unmatched, routing_availability=routing_availability,
                                 trace_provenance=trace_provenance, trace_evaluation=trace_evaluation, advertised_ip=advertised_ip,
                                 setup_timeout=setup_timeout, trunk_listeners=trunk_listeners,
                                 hold_blocked=hold_blocked, rtcp_mux=rtcp_mux, nap_from=nap_from, nap_ua=nap_ua,
                                 nap_proxy_route=nap_proxy_route, nap_rtp=nap_rtp,
                                 asserted_identity=asserted_identity, fallback_timeouts=fallback_timeouts,
                                 max_session_durations=max_session_durations, sip_idle_timeouts=sip_idle_timeouts,
                                 egress_proxy_pools=egress_proxy_pools,
                                 called_number_from_to={row["id"] for row in profile["trunks"]
                                                        if row.get("called_number_source") == "to"},
                                 route_requests_to_source={row["id"] for row in profile["trunks"]
                                                           if row.get("route_requests_to_source") is True})
    retry_caller_id = any(route.v2 and route.uses_retry_caller_id for route in routes)
    failover_trunks = {member.trunk for route in routes if route.group and route.group.failover_retries
                       for member in route.group.members[1:]}
    retry_listeners = dict(trunk_listeners[name] for name in failover_trunks) if trunk_listeners else {}
    if b2b_profiles or nap_codec_guards or any(route.group and route.group.failover_retries for route in routes):
        destinations.insert(0, '$var(b2b_policy) = 0;')
        if setup_timeout is not None:
            destinations.insert(0, '$var(b2b_setup_limited) = 0;')
        config = render_b2b_policy(
            config, {name: profiles[name] for name in b2b_profiles | nap_codec_guards}, domain_proxy,
            retry_caller_id=retry_caller_id, setup_timeout=setup_timeout, retry_listeners=retry_listeners,
            rtcp_mux=rtcp_mux is not None, nap_from=bool(nap_from), nap_ua=bool(nap_ua),
            nap_proxy_route=bool(nap_proxy_route), nap_rtp=bool(nap_rtp),
            fallback_timeout=bool(fallback_timeouts), nap_codec_guards=nap_codec_guards,
            primary_proxy=bool(egress_proxy_pools),
            retry_pool_proxy=bool(group_pool_members & failover_trunks),
        )
    if any(media.rtp_to_sip_info or media.dtmf_info_leg for media in profiles.values()):
        config = config.replace('loadmodule "rtpengine.so"\n',
                                'loadmodule "rtpengine.so"\n'
                                'modparam("rtpengine", "notification_sock", "127.0.0.1:41999")\n', 1)
        config += '''
event_route[E_RTPENGINE_NOTIFICATION] {
    if ($param(type) == "DTMF" && $param(callid) != NULL &&
        $param(source_tag) != NULL && $param(source_label) != NULL &&
        $param(event) != NULL && $param(duration) != NULL) {
        b2b_send_rtp_dtmf($param(callid), $param(source_tag), $param(source_label),
            $param(event), $param(duration));
    }
}
'''
    if response_rules or mappings:
        config = render_response_hmr(config, response_rules, mappings)
        if not header_rules:
            destinations.insert(0, '$var(hmr_number) = $rU;')
    if tls_flows:
        condition = " || ".join(f'$var(ingress_trunk) == "{name}"' for name in sorted(tls_flows))
        destinations.extend([
            f'if (({condition}) && !b2b_pin_tls_flow()) {{',
            '    send_reply(403, "Direct TLS Flow Required");',
            '    exit;',
            '}',
        ])
    if header_rules:
        headers = sorted({rule.header for rule in header_rules})
        destinations.insert(0, '$var(hmr_number) = $rU;')
        destinations.extend(render_header_rules([rule for rule in header_rules if not rule.response],
                                               "$var(ingress_trunk)", "$var(hmr_number)"))
        request_headers = {rule.header for rule in header_rules if not rule.response}
        destinations.extend(f'remove_hf("{header}");' for header in headers if header not in request_headers)
        anchor = 'modparam("b2b_logic", "db_mode", 0)\n'
        config = config.replace(anchor, anchor + f'modparam("b2b_logic", "custom_headers", "{";".join(headers)}")\n', 1)
    if response_rules or mappings:
        config = render_primary_b2b_client(config, domain_proxy, bool(egress_proxy_pools), indent="    ")
    additional_ingress_listeners = {row["id"]: sip_listeners[row["additional_ingress_listener"]]
                                    for row in profile["trunks"] if "additional_ingress_listener" in row}
    ingress_proxies = {row["id"]: str(source_networks[row["id"]][0].network_address)
                       for row in profile["trunks"] if row.get("force_ingress_proxy") is True}
    ingress = ['$var(ingress_trunk) = "";']
    if sip_listeners:
        ingress.append('$var(local_sip_destination) = 0;')
    for name, (direction, ip, port, transport) in sorted(trunks.items()):
        if direction != "inbound":
            continue
        source_match = f'$si == "{ingress_proxies.get(name, ip)}"'
        if name in source_networks and name not in ingress_proxies:
            ranges = [f'$si == {network}' for network in source_networks[name]]
            source_match = f'({" || ".join([source_match, *ranges])})'
        bindings = [(transport, trunk_listeners[name][1] if sip_listeners else None)]
        if extra := additional_ingress_listeners.get(name):
            bindings.append((extra.transport, extra))
        for protocol, socket in bindings:
            source_port = f" && $sp == {port}" if protocol == "udp" and name not in ignore_source_ports else ""
            socket_match, destination_match = "", []
            if socket:
                socket_match = f" && {socket.ingress_match()}"
                destination_match = [f'    if ({socket.destination_match()}) {{ $var(local_sip_destination) = 1; }}']
            ingress.extend([
                f'if ({source_match} && $socket_in(proto) == "{protocol.upper()}"{source_port}{socket_match}) {{',
                f'    $var(ingress_trunk) = "{name}";', *destination_match, "}"])
    options_domain = f'$rd == "{listener}"'
    if advertised_ip is not None:
        options_domain += f' || $rd == "{advertised_ip}"'
    if sip_listeners:
        options_domain = "$var(local_sip_destination) == 1"
    ingress.extend(['if ($var(ingress_trunk) == "") {',
                    '    send_reply(403, "Forbidden");', "    exit;", "}",
                    'if (is_method("OPTIONS") && !has_totag()) {',
                    f'    if ({options_domain}) {{',
                    '        send_reply(200, "OK");',
                    "    } else {",
                    '        send_reply(404, "Unknown Trunk Destination");',
                    "    }",
                    "    exit;", "}"])
    sockets = [f"socket={transport}:{listener}:{SIP_PORTS[transport]}" for transport in transports]
    if advertised_ip is not None:
        sockets = [f"{socket} as {advertised_ip}:{SIP_PORTS[transport]}" for socket, transport in zip(sockets, transports)]
    if sip_listeners:
        sockets = [socket.declaration() for _, socket in sorted(sip_listeners.items())]
    config = config.replace("socket=udp:192.168.56.20:5060", "\n".join(sockets + ["socket=udp:127.0.0.1:15060"]), 1)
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
                                tls_parameters(profile["tls"], listener, trunks, sip_listeners)
                                + 'modparam("b2b_entities", "db_mode", 0)\n', 1)
    config = config.replace('loadmodule "sipmsgops.so"\n',
                            'loadmodule "sipmsgops.so"\nloadmodule "maxfwd.so"\n', 1)
    if any(route.v2 and (route.uses_regex
                         or (route.inbound in number_normalization and number_normalization[route.inbound].separators))
           for route in routes):
        config = config.replace('loadmodule "sipmsgops.so"\n',
                                'loadmodule "sipmsgops.so"\nloadmodule "textops.so"\n', 1)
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
    if caller_id:
        destinations.insert(0, '$var(caller_id_from) = 0;')
        anchor = 'modparam("b2b_logic", "db_mode", 0)\n'
        config = config.replace(anchor, anchor +
                                'modparam("b2b_logic", "b2bl_from_spec_param", "$var(caller_id_from)")\n', 1)
    config = replace_policy(config, "ingress", ingress)
    config = replace_policy(config, "destination", destinations)
    if "trunk_probes" in profile or egress_proxy_pools:
        trunk_pairs = read_trunk_pairs(profile.get("trunk_pairs", {}))
        settings = profile["trunk_probes"] if "trunk_probes" in profile else None
        if settings is None and "trunk_probes" in profile:
            raise ValueError("trunk_probes requires a probe configuration")
        config = render_trunk_probes(config, settings, listener, trunks, trunk_listeners, trunk_pairs,
                                     ingress_proxies, proxy_pools=egress_proxy_pools)
    if nap_proxy_route or any(pool.include_route for pool in egress_proxy_pools.values()):
        config = config.replace('loadmodule "tm.so"\n',
                                'loadmodule "tm.so"\nmodparam("tm", "luminor_local_route_ack", 1)\n', 1)
        local = "local_route {\n"
        # TM runs the local hook for both initial sends and UAC Digest replay.
        # In-dialog requests retain the Route Set learned from Record-Route.
        include_proxy = (
            '    if (is_method("INVITE") && !has_totag() && $b2b_logic.ctx(nap_proxy_route) != NULL && $hdrcnt(Route) == 0) {\n'
            '        append_hf("Route: <$b2b_logic.ctx(nap_proxy_route)>\\r\\n");\n'
            '    }\n'
        )
        if local in config:
            config = config.replace(local, local + include_proxy, 1)
        else:
            config += "\n" + local + include_proxy + "}\n"
    if nap_rtp:
        local = "local_route {\n"
        select_interface = (
            '    if (is_method("INVITE") && !has_totag() && $b2b_logic.ctx(nap_rtp_egress) != NULL) {\n'
            '        $rtp_relay(iface) = $b2b_logic.ctx(nap_rtp_egress);\n'
            '    }\n'
        )
        if local in config:
            config = config.replace(local, local + select_interface, 1)
        else:
            config += "\n" + local + select_interface + "}\n"
    if hold_blocked:
        anchor = 'modparam("b2b_logic", "db_mode", 0)\n'
        if config.count(anchor) != 1:
            raise ValueError("missing B2BUA module parameters for the HOLD filter")
        config = config.replace(anchor, anchor + 'modparam("b2b_logic", "luminor_hold_policy", 1)\n', 1)
    if nap_from:
        anchor = 'modparam("b2b_logic", "db_mode", 0)\n'
        if config.count(anchor) != 1:
            raise ValueError("missing B2BUA module parameters for the SIP Trunk From policy")
        config = config.replace(anchor, anchor + 'modparam("b2b_logic", "luminor_nap_from_policy", 1)\n', 1)
    if nap_ua:
        anchor = 'modparam("b2b_logic", "db_mode", 0)\n'
        if config.count(anchor) != 1:
            raise ValueError("missing B2BUA module parameters for the SIP Trunk User-Agent policy")
        config = config.replace(anchor, anchor + 'modparam("b2b_logic", "luminor_nap_ua_policy", 1)\n', 1)
    engage = '    if (!rtp_relay_engage("rtpengine")) {'
    admission = []
    route_group_caps = any(route.group and route.group.max_caps for route in routes)
    if caps or global_caps or route_group_caps or direction_caps:
        config = config.replace('loadmodule "maxfwd.so"\n',
                                'loadmodule "maxfwd.so"\nloadmodule "ratelimit.so"\n', 1)
        config = config.replace('modparam("b2b_entities", "db_mode", 0)\n',
                                'modparam("ratelimit", "window_size", 1)\n'
                                'modparam("ratelimit", "slot_period", 100)\n'
                                'modparam("b2b_entities", "db_mode", 0)\n', 1)
    if policies:
        config = config.replace('modparam("b2b_logic", "db_mode", 0)\n',
                                'modparam("b2b_logic", "db_mode", 0)\n'
                                f'modparam("b2b_logic", "local_session_buckets", {bucket_count})\n', 1)
        config = re.sub(r'(?m)^( +)(send_reply\(503, "(?:Media Relay|Call Setup) Unavailable"\);)',
                        r'\1b2b_abort_session();\n\1\2', config)
    config = re.sub(r'(?m)^( +)(send_reply\(503, "Call Setup Unavailable"\);)$',
                    r'\1if ($T_reply_code < 200) {\n\1    \2\n\1}', config)
    limited_conditions = [f'$var(ingress_trunk) == "{name}"' for name in sorted(caps)]
    if route_group_caps:
        limited_conditions.append('$var(route_group_max_caps) > 0')
    if direction_caps:
        limited_conditions.append('$var(admission_direction) != ""')
    if policies:
        limited_conditions.append('$var(session_policy) > 0')
    if global_caps or limited_conditions:
        match_admission = '' if global_caps else f'({" || ".join(limited_conditions)}) && '
        admission.extend([
            f'    if ({match_admission}!t_newtran()) {{',
            '        send_reply(500, "Transaction Setup Unavailable");',
            '        exit;',
            '    }',
        ])
    def add_rate_check(guard, check, reason, scope):
        # Keep each stateful rate check single-shot. For r3 the same branch
        # records success after the denial path has replied and exited.
        indent = "    "
        condition = " && ".join(filter(None, (guard, check)))
        if trace_evaluation and guard:
            admission.append(f'{indent}if ({guard}) {{')
            indent += "    "
            condition = check
        admission.append(f'{indent}if ({condition}) {{')
        admission.extend(admission_refusal(reason, "rate", scope, "check_denied", routing_admission, indent + "    "))
        admission.append(indent + "}")
        if trace_evaluation:
            admission.extend(append_evaluation("trace_admissions", f"rate:{scope}", indent))
            if guard:
                admission.append("    }")

    for trunk, limit in sorted(caps.items()):
        add_rate_check(f'$var(ingress_trunk) == "{trunk}"', f'!rl_check("luminor_ingress_{trunk}", {limit}, "SBT")',
                       "Trunk Call Rate Exceeded", "trunk")
    if route_group_caps:
        add_rate_check('$var(route_group_max_caps) > 0', '!rl_check($var(route_group_pipe), $var(route_group_max_caps), "SBT")',
                       "Route Group Call Rate Exceeded", "route_group")
    for direction, limit in sorted(direction_caps.items()):
        add_rate_check(f'$var(admission_direction) == "{direction}"', f'!rl_check("luminor_direction_{direction}", {limit}, "SBT")',
                       "Direction Call Rate Exceeded", "direction")
    if global_caps:
        add_rate_check(None, f'!rl_check("luminor_global_ingress", {global_caps}, "SBT")', "Global Call Rate Exceeded", "global")
    for quotas, policy in policies.items():
        qualifier = 'if' if policy == 1 else 'else if'
        admission.append(f'    {qualifier} ($var(session_policy) == {policy}) {{')
        admission.extend(render_session_reservation(quotas, '        ', routing_admission, trace_evaluation))
        admission.append('    }')
    if global_caps or limited_conditions:
        admission.append(f'    if ({match_admission}t_was_cancelled()) {{')
        if policies:
            admission.append('        b2b_abort_session();')
        admission.extend(['        t_reply(487, "Request Terminated");', '        exit;', '    }'])
    if trace_evaluation:
        admission.extend(['    $b2b_logic.ctx(trace_exclusions) = $var(trace_exclusions);',
                          '    $b2b_logic.ctx(trace_admissions) = $var(trace_admissions);'])
    config = config.replace(engage, render_media_profiles(profiles, nap_codec_guards, routing_trace=routing_trace) +
                            "".join(line + "\n" for line in admission) + engage, 1)
    if rc2_affinity:
        config = render_rc2_affinity(config, profiles)
    if w2_standard_draft:
        config = render_w2_standard_affinity(config, profiles)
    if ng_context_identity:
        relay = 'loadmodule "rtp_relay.so"\n'
        if config.count(relay) != 1:
            raise ValueError("B2B NG identity requires exactly one RTP relay module")
        config = config.replace(relay, relay + 'modparam("rtp_relay", "b2b_ng_context_identity", 1)\n')
        config = config.replace('"call-id=" + $b2b_logic.key', '"call-id=" + $b2b_logic.media_id')
        config = f"{NG_CONTEXT_IDENTITY_REQUIREMENT}\n{config}"
    if retry_caller_id:
        config = f"{RETRY_CALLER_ID_REQUIREMENT}\n{config}"
    if any(profile.transcode_to for profile in profiles.values()):
        config = f"{FIXED_TRANSCODE_REQUIREMENT}\n{config}"
    if any(profile.uses_fixed_opus for profile in profiles.values()):
        config = f"# luminor-requires: fixed-transcode-opus-v3\n{config}"
    if any(profile.uses_fixed_g722 for profile in profiles.values()):
        config = f"{FIXED_G722_REQUIREMENT}\n{config}"
    check_v2_artifact_size(profile, config)
    return config


def evaluate_group_members(group, number, instant, key):
    members = group.members
    if group.strategy == "weighted":
        total = sum(member.weight for member in members)
        slot = int(md5(key.encode("ascii"), usedforsecurity=False).hexdigest()[:7], 16) % total
        boundary = 0
        for member in members:
            boundary += member.weight
            if slot < boundary:
                break
        return (member, *(other for other in members if other != member)), member.cost_micros_per_minute, {
            "slot": slot, "total_weight": total, "selected_weight": member.weight,
        }, None
    if any(member.tariffs for member in members):
        eligible = [(member, member.eligible_tariff(number, instant)) for member in members]
        pricing = [(tariff.cost if tariff else member.cost_micros_per_minute, member.priority, member.trunk,
                    member, tariff) for member, tariff in eligible]
        ordered = sorted(pricing, key=lambda row: row[:3])
        cost, _, _, _, tariff = ordered[0]
        return tuple(row[3] for row in ordered), cost, None, tariff
    return members, members[0].cost_micros_per_minute, None, None


def normalize_v2_number(original, policy):
    number = original
    if policy is not None:
        number = number.translate(str.maketrans("", "", policy.separators))
        if policy.rules:
            for rule in policy.rules:
                if re.fullmatch(rule.pattern, number):
                    number = ("+" if rule.international else "") + rule.prepend + number[rule.strip:]
                    break
            else:
                return None
    try:
        return read_egress_number(number, "normalized")
    except NumberPolicyError:
        return None


def project_v2_numbers(decision, selected, nap, a, b, allowed_a, *, expressions):
    if selected is None or nap is None:
        return project_plan_numbers(decision, selected, a, b, expressions=expressions)
    route, evaluation = selected
    try:
        egress = evaluate_egress_numbers(route, nap, a, b, allowed_a, expressions=expressions)
    except NumberPolicyError as error:
        unauthorized = isinstance(error, EgressCallerIDError)
        reason = "egress_caller_id_not_allowed" if unauthorized else "invalid_egress_number"
        evaluation["reason"] = reason
        decision["rejection"] = {
            "code": 403 if unauthorized else 484, "reason": reason, "route_id": route.id,
            "field": error.field, "message": error.diagnostic_message,
        }
    else:
        decision["selected"] = route.id
        decision["a"]["egress"] = egress.a
        decision["b"]["egress"] = egress.b
    return decision


def evaluate_v2_group(group, b, instant, call_id):
    if group.strategy == "weighted" and call_id is None:
        raise ValueError("weighted V2 simulation requires the inbound Call-ID")
    tariff_number = (b.normalized or "").removeprefix("+")
    return evaluate_group_members(group, tariff_number, instant, call_id)


def describe_effective_voip(profile, profiles, media_name):
    if "voip_mode" not in profile and not any("voip_profile" in row for row in profile["trunks"]):
        return {}
    media = profiles.get(media_name)
    result = {"mode": profile.get("voip_mode", "legacy"),
              "allowed_codecs": media.allowed if media else (),
              "preferred_codecs": media.preferred if media else (),
              "transcode_to": media.transcode_to if media else None,
              "transcoding_engine": media.transcoding_engine if media else "standard"}
    if media and (media.automatic_common or media.automatic_fallbacks):
        result["automatic_fallbacks"] = [
            {"source": codec, "target": profiles[name].transcode_to}
            for codec, name in media.automatic_fallbacks
        ]
        result["automatic_relay"] = "w2"
    return result


def simulate_v2(profile, inbound, original_a, original_b, instant, call_id=None, *, rc2_affinity=False, negotiated_v3=False, negotiated_v5=False):
    (listener, trunks, _, caller_id, profiles, _, routes, _, _, _, _, _, _, plan, normalization, _, _, _, proxy_pools) = read_profile(
        profile, rc2_affinity=rc2_affinity, negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5)
    if plan is None or inbound not in trunks or trunks[inbound][0] != "inbound":
        raise ValueError("V2 simulation requires a V2 profile and a configured ingress")
    if any(not route.v2 and route.inbound == inbound for route in routes):
        raise ValueError("ingress uses legacy routing")
    by_id = {route.v2.id: route for route in routes if route.v2 and route.inbound == inbound}
    policy = caller_id.get(inbound)
    decision = {
        "evaluated_at_unix": instant, "call_id": call_id,
        "a": {"original": original_a, "normalized": None, "egress": None},
        "b": {"original": original_b, "normalized": None, "egress": None},
        "evaluations": [], "selected": None, "attempts": [],
        "runtime_admission_applied": False, "runtime_health_applied": False,
        "digest_simulated": False,
    }
    if policy is not None and original_a not in policy.allowed:
        decision["rejection"] = {"code": 403, "reason": "ingress_caller_id_not_allowed"}
        return decision
    if not by_id:
        decision["evaluations"] = [
            {"route_id": route.id, "reason": "disabled" if route.inbound == inbound else "inbound_mismatch"}
            for route in plan.routes
        ]
        decision["rejection"] = {"code": 404, "reason": "no_matching_route"}
        return decision
    try:
        read_original_number(original_b, "b.original")
    except NumberPolicyError:
        decision["rejection"] = {"code": 400, "reason": "invalid_called_number"}
        return decision
    a, b = (NumberRepresentations(original, normalize_v2_number(original, normalization.get(inbound)))
            for original in (original_a, original_b))
    numbers, selected = select_plan_numbers(plan, inbound, instant, a, b)
    route = by_id[selected[0].id] if selected is not None else None
    nap = route.egress_policy if route is not None else None
    group_selection = None
    dynamic_policies = {} if route is None else {item.trunk: item for item in route.dynamic_egress_policies}
    if dynamic_policies:
        group_selection = evaluate_v2_group(route.group, b, instant, call_id)
        winner = group_selection[0][0].trunk
        nap = dynamic_policies.get(winner)
    primary_expressions = []
    decision.update(project_v2_numbers(numbers, selected, nap, a, b, policy.allowed, expressions=primary_expressions))
    if decision["selected"] is None:
        if "rejection" in decision:
            decision["rejection"].setdefault("code", 484)
            decision["rejection"].setdefault("reason", "invalid_egress_number")
            if group_selection is not None:
                decision["rejection"]["outbound"] = group_selection[0][0].trunk
        else:
            decision["rejection"] = {"code": 404, "reason": "no_matching_route"}
        return decision
    egress_a, egress_b = (decision[leg]["egress"] for leg in ("a", "b"))
    if egress_a not in policy.allowed:
        decision["rejection"] = {"code": 403, "reason": "egress_caller_id_not_allowed", "route_id": route.v2.id}
        next(item for item in decision["evaluations"] if item["route_id"] == route.v2.id)["reason"] = (
            "egress_caller_id_not_allowed")
        decision["selected"] = None
        return decision
    destinations = [(route.outbound, route.target)]
    decision["direction"] = route.call_direction
    decision["media_profile"] = route.media
    decision["failover"] = {
        "mode": route.v2.failover.mode, "retries": route.v2.failover.retries, "responses": route.v2.failover.responses,
    }
    if route.group:
        if group_selection is None:
            group_selection = evaluate_v2_group(route.group, b, instant, call_id)
        members, cost, balance, tariff = group_selection
        decision["media_profile"] = members[0].media_profile or route.media
        decision["group"] = {
            "id": route.group_id, "strategy": route.group.strategy, "availability": route.group.availability,
            "currency": route.group.currency, "cost_micros_per_minute": cost,
            "members": [member.trunk for member in members], "disabled_members": route.group.disabled_members,
        }
        if balance is not None:
            decision["group"]["balance"] = balance
        if tariff is not None:
            decision["group"]["tariff"] = {"prefix": tariff.prefix, "valid_from_unix": tariff.start,
                                           "valid_until_unix": tariff.end}
        destinations = [(member.trunk, member.target) for member in members[:1 + route.group.failover_retries]]
    effective_voip = describe_effective_voip(profile, profiles, decision["media_profile"])
    if effective_voip:
        decision["effective_voip"] = effective_voip
    filters = selected[1].get("expressions", [])
    for index, (trunk, target) in enumerate(destinations, start=1):
        attempt_a, attempt_b = egress_a, egress_b
        expressions = primary_expressions
        if index > 1 and (route.group_egress_policies or dynamic_policies):
            alternate_nap = dynamic_policies.get(trunk) if dynamic_policies else route.group_egress_policies[index - 1]
            try:
                if route.uses_retry_caller_id:
                    expressions = []
                    alternate = evaluate_egress_numbers(
                        route.v2, alternate_nap, a, b, policy.allowed, expressions=expressions,
                    )
                    attempt_a, attempt_b = alternate.a, alternate.b
                else:
                    expressions = [entry for entry in primary_expressions if entry["side"] == "a"]
                    attempt_b = evaluate_egress_b(route.v2, alternate_nap, b, expressions=expressions)
            except NumberPolicyError as error:
                reason = ("egress_caller_id_not_allowed" if isinstance(error, EgressCallerIDError)
                          else "invalid_egress_number")
                decision["blocked_attempt"] = {
                    "attempt": index, "outbound": trunk, "reason": reason,
                    "field": error.field, "message": error.diagnostic_message, "outcome": "forward_previous_final",
                }
                break
        attempt = {
            "attempt": index, "outbound": trunk, "uri": f"{route.scheme}:{attempt_b}{target}",
            "from": f"<sip:{attempt_a}@{listener}>", "a": attempt_a, "b": attempt_b,
        }
        if trunk in proxy_pools:
            attempt["next_hop_policy"] = "active_egress_proxy_pool"
        if filters or expressions:
            attempt["expressions"] = filters + expressions
        decision["attempts"].append(attempt)
    return decision


def simulate(profile, inbound, number, instant, call_id=None, *, rc2_affinity=False, negotiated_v3=False, negotiated_v5=False,
             sip_inventory=False):
    listener, trunks, _, _, profiles, transports, routes, *_, number_normalization, _, sip_listeners, _, _ = read_profile(
        profile, rc2_affinity=rc2_affinity, negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5)
    if "tls" in transports:
        tls_parameters(profile["tls"], listener, trunks, sip_listeners)
    if inbound not in trunks or trunks[inbound][0] != "inbound":
        raise ValueError("simulation requires a configured inbound trunk")
    if any(route.v2 and route.inbound == inbound for route in routes):
        raise ValueError("V2 ingress requires --simulate-v2 with both numbers")
    original_number = number
    normalization = number_normalization.get(inbound)
    global_prefix = ""
    if normalization:
        number, global_prefix = normalization.normalize(number)
    elif not re.fullmatch(r"[0-9]{1,20}", number):
        raise ValueError("simulation number must contain 1–20 ASCII digits")
    selected = None
    normalized = number
    discarded = []
    for index, route in enumerate(routes):
        if route.v2:
            continue
        regex_selector = route.selector == "number_regex"
        candidate = {"inbound": route.inbound, "outbound": route.outbound,
                     "selector": route.selector, "value": route.pattern if regex_selector else route.number}
        if route.number_length is not None:
            candidate["number_length"] = route.number_length
        if route.min_number_length is not None:
            candidate["min_number_length"] = route.min_number_length
        if route.max_number_length is not None:
            candidate["max_number_length"] = route.max_number_length
        if regex_selector:
            candidate["prefix"] = route.number
        if route.inbound != inbound:
            reason = "inbound_mismatch"
        elif not re.fullmatch(route.pattern, number):
            reason = ("number_length_mismatch" if route.has_explicit_length and number.startswith(route.number)
                      else "number_mismatch")
        elif selected is not None:
            reason = "lower_precedence"
        else:
            normalized = route.manipulation.apply(number) if route.number_profile else global_prefix + number
            selected = {**candidate, "uri": f"{route.scheme}:{normalized}{route.target}{route.uri_parameters}",
                        "media_profile": route.media or None,
                        "number_profile": route.number_profile or None,
                        "manipulation": route.manipulation.describe(number)}
            if sip_inventory:
                selected["route_id"] = selected_route_id(route, index)
            if route.call_direction:
                selected["call_direction"] = route.call_direction
            if route.request_domain:
                selected["next_hop"] = f"{route.scheme}:{route.target[1:]}"
                domain_target = route.domain_target(route.target)
                selected["uri"] = f"{route.scheme}:{normalized}{domain_target}{route.uri_parameters}"
            if route.group:
                key = call_id if call_id is not None else f"{inbound}:{number}"
                members, cost, balance, tariff = evaluate_group_members(route.group, number, instant, key)
                member = members[0]
                selected["media_profile"] = member.media_profile or route.media or None
                if route.group.strategy == "weighted":
                    selected.update(outbound=member.trunk, uri=f"{route.scheme}:{normalized}{member.target}{route.uri_parameters}",
                                    balance={**balance,
                                             "key_source": "call_id" if call_id is not None else "inbound_and_number"})
                elif any(member.tariffs for member in members):
                    selected.update(outbound=member.trunk, uri=f"{route.scheme}:{normalized}{member.target}{route.uri_parameters}")
                    selected["tariff"] = {"prefix": tariff.prefix, "valid_from_unix": tariff.start,
                                          "valid_until_unix": tariff.end} if tariff else None
                    selected["evaluated_at_unix"] = instant
                if route.request_domain:
                    target = members[0].target
                    selected["next_hop"] = f"{route.scheme}:{target[1:]}"
                    selected["uri"] = f"{route.scheme}:{normalized}{route.domain_target(target)}{route.uri_parameters}"
                selected["group"] = {"id": route.group_id, "strategy": route.group.strategy,
                                     "currency": route.group.currency,
                                     "cost_micros_per_minute": cost,
                                     "alternatives": [member.trunk for member in members[1:]]}
                if route.group.max_caps:
                    selected["group"]["max_caps"] = route.group.max_caps
                if route.group.max_sessions:
                    selected["group"]["max_sessions"] = route.group.max_sessions
                if route.group.availability == "probe":
                    selected["group"]["availability"] = "probe"
                    selected["group"]["runtime_health_applied"] = False
                if route.group.disabled_members:
                    selected["group"]["disabled_members"] = route.group.disabled_members
                if route.group.failover_retries:
                    selected["group"]["failover"] = {"responses": route.group.failover_responses,
                                                     "retries": route.group.failover_retries,
                                                     "trunks": [member.trunk for member in
                                                                members[1:1 + route.group.failover_retries]]}
            effective_voip = describe_effective_voip(profile, profiles, selected["media_profile"])
            if effective_voip:
                selected["effective_voip"] = effective_voip
            continue
        discarded.append({**candidate, "reason": reason})
    result = {"original_number": original_number, "normalized_number": normalized,
              "selected": selected, "discarded": discarded}
    if normalization:
        result["ingress_normalization"] = {"remove_characters": normalization.separators, "number": number}
        if normalization.rules:
            result["ingress_normalization"]["e164"] = global_prefix + number if global_prefix else None
    return result


class ObservabilityPolicyError(NumberPolicyError):
    diagnostic_code = "invalid_observability_policy"


class ObservabilityRuntimeUnavailable(RuntimeError):
    pass


def read_observability(policy):
    allowed = {"level", "sip_ladder_trunks", "cdr_journal_format", "routing_journal_format", "routing_admission",
               "media_codec_history", "media_offer_refusal_history"}
    if not isinstance(policy, dict) or not {"level"} <= policy.keys() <= allowed:
        raise ObservabilityPolicyError("observability", "expected level and supported observability options")
    level = policy["level"]
    if level not in ("essential", "standard"):
        raise ObservabilityPolicyError("observability.level", "expected essential or standard")
    trunks = policy.get("sip_ladder_trunks", [])
    if (not isinstance(trunks, list) or any(not isinstance(trunk, str) for trunk in trunks)
            or len(trunks) != len(set(trunks))):
        raise ObservabilityPolicyError("observability.sip_ladder_trunks", "expected distinct inbound trunk identifiers")
    if trunks and level == "essential":
        raise ObservabilityPolicyError("observability.sip_ladder_trunks", "SIP Ladder requires standard")
    journal_format = policy.get("cdr_journal_format", "v1")
    if journal_format not in ("v1", "v2"):
        raise ObservabilityPolicyError("observability.cdr_journal_format", "expected v1 or v2")
    routing_format = policy.get("routing_journal_format", "r1")
    if routing_format not in ("r1", "r2", "r3"):
        raise ObservabilityPolicyError("observability.routing_journal_format", "expected r1, r2 or r3")
    if routing_format in ("r2", "r3") and level != "standard":
        raise ObservabilityPolicyError("observability.routing_journal_format", f"{routing_format} requires standard")
    routing_admission = policy.get("routing_admission", False)
    if not isinstance(routing_admission, bool):
        raise ObservabilityPolicyError("observability.routing_admission", "expected a boolean")
    if routing_admission and (level != "standard" or routing_format not in ("r2", "r3")):
        raise ObservabilityPolicyError("observability.routing_admission", "requires standard observability and routing journal r2 or r3")
    media_history = (policy.get("media_codec_history", False), policy.get("media_offer_refusal_history", False))
    for key, enabled in zip(("media_codec_history", "media_offer_refusal_history"), media_history):
        if not isinstance(enabled, bool):
            raise ObservabilityPolicyError(f"observability.{key}", "expected a boolean")
        if enabled and level != "standard":
            raise ObservabilityPolicyError(f"observability.{key}", "requires standard observability")
    return level, trunks, journal_format, routing_format, routing_admission, *media_history


def validate_routing_journal(path, socket, cdr_journal):
    if (not re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+", path)
            or any(part in (".", "..") or len(part) > 255 for part in path.split("/"))
            or len(path) + len(".sealed") >= 4096
            or len(path.rsplit("/", 1)[-1]) + len(".sealed") > 255
            or path in (socket, cdr_journal, cdr_journal + ".sealed")
            or path + ".sealed" in (cdr_journal, socket)):
        raise ValueError("Routing Trace requires a distinct local journal path supporting the .sealed suffix")


def observability_journal_paths(path):
    if (not re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+", path)
            or any(part in (".", "..") or len(part) > 255 for part in path.split("/"))
            or len(path) + len(".pending") >= 4096
            or len(path.rsplit("/", 1)[-1]) + len(".pending") > 255):
        raise ObservabilityRuntimeUnavailable("invalid node observability journal path")
    return {path, path + ".pending", path + ".sealed"}


def apply_observability(config, profile, level, ladder_trunks, journal_format, routing_format, routing_admission,
                        media_codec_history=False, media_offer_refusal_history=False, *, profile_sha256=None,
                        media_attempt_binding=False, media_observations=False):
    media_history = media_codec_history or media_offer_refusal_history
    keys = ("CDR_SOCKET", "NODE", "GENERATION", "CDR_JOURNAL")
    if level == "standard":
        keys += ("ROUTING_JOURNAL",)
    settings = {key: os.environ.get("LUMINOR_OBSERVABILITY_" + key) for key in keys}
    if not all(settings.values()):
        raise ObservabilityRuntimeUnavailable("node observability runtime is not configured")
    socket, node, seed, journal = (settings[key] for key in keys[:4])
    inbound = {trunk["id"] for trunk in profile["trunks"] if trunk["direction"] == "inbound"}
    if not set(ladder_trunks) <= inbound:
        raise ObservabilityPolicyError("observability.sip_ladder_trunks", "SIP Ladder requires a configured inbound trunk")
    paths = observability_journal_paths(journal)
    trace_journal = settings.get("ROUTING_JOURNAL")
    if trace_journal is not None:
        if media_history and (not re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)*routing/events\.log", trace_journal)
                              or {".", ".."} & set(trace_journal.split("/"))):
            raise ObservabilityRuntimeUnavailable("media history requires the canonical routing journal")
        trace_paths = observability_journal_paths(trace_journal)
        if paths & trace_paths:
            raise ObservabilityRuntimeUnavailable("node observability journals overlap")
        paths |= trace_paths
    if socket in paths:
        raise ObservabilityRuntimeUnavailable("node observability socket overlaps a journal")
    try:
        config = enable_cdr_events(config, socket, node, seed, journal=journal, ladder_trunks=ladder_trunks,
                                   journal_format=journal_format, media_attempt_binding=media_attempt_binding or media_history,
                                   named_sip_listeners=bool(profile.get("sip_listeners")))
        if journal_format == "v2":
            config = f"{CDR_JOURNAL_V2_REQUIREMENT}\n{config}"
        if trace_journal is not None:
            if routing_format in ("r2", "r3") and profile_sha256 is None:
                raise ValueError("routing provenance requires a profile SHA-256")
            config = enable_routing_attempts(config, node, journal, trace_journal, admission=routing_admission,
                                             profile_sha256=profile_sha256 if routing_format in ("r2", "r3") else None,
                                             trace_evaluation=routing_format == "r3")
        if routing_admission:
            config = "# luminor-requires: routing-admission-a1\n" + config
        if media_observations or media_history:
            relay = 'loadmodule "rtp_relay.so"\n'
            routing = f'    subscribe_event("E_LUMINOR_ROUTING_ATTEMPT", "flatstore:{trace_journal}");\n'
            if config.count(relay) != 1 or config.count(routing) != 1:
                raise ValueError("media observations require one RTP relay and one routing subscription")
            parameters = 'modparam("rtp_relay", "media_observations", 1)\n'
            if media_codec_history:
                parameters += 'modparam("rtp_relay", "media_audio_codec", 1)\n'
                config = "# luminor-requires: media-observation-m3\n" + config
            if media_offer_refusal_history:
                parameters += 'modparam("rtp_relay", "media_offer_refusal", 1)\n'
                config = "# luminor-requires: media-offer-refusal-mf1\n" + config
            config = config.replace(relay, relay + parameters, 1)
            config = config.replace(routing, routing +
                                    f'    subscribe_event("E_LUMINOR_MEDIA_OBSERVATION", "flatstore:{trace_journal}");\n', 1)
    except ValueError as error:
        raise ObservabilityRuntimeUnavailable("invalid node observability runtime") from error
    check_v2_artifact_size(profile, config)
    return config

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="new OpenSIPS configuration file")
    mode.add_argument("--simulate", nargs=2, metavar=("INBOUND", "NUMBER"), help="explain a local routing decision")
    mode.add_argument("--simulate-v2", nargs=3, metavar=("INBOUND", "A", "B"), help="explain a V2 routing decision")
    mode.add_argument("--simulate-headers", nargs=2, metavar=("INBOUND", "SIP_FILE"), help="preview initial INVITE header rules")
    mode.add_argument("--simulate-response-headers", nargs=3, metavar=("INBOUND", "NUMBER", "SIP_FILE"),
                      help="preview header rules on an initial INVITE response")
    parser.add_argument("--cdr-socket", help="emit CDR milestones to this private Unix datagram socket")
    parser.add_argument("--cdr-journal", help="append replayable CDR records to this private local file")
    parser.add_argument("--routing-trace", action="store_true", help="append bounded outgoing attempt facts to the adjacent routing journal")
    parser.add_argument("--routing-trace-provenance", action="store_true",
                        help="emit r2 outgoing attempt facts with explicit trunk and source profile SHA-256 in lab output")
    parser.add_argument("--routing-trace-journal", help="optional separate absolute journal path for --routing-trace")
    parser.add_argument("--routing-trace-admission", action="store_true",
                        help="also record local admission refusals in an explicitly configured routing journal")
    parser.add_argument("--routing-trace-unmatched", action="store_true",
                        help="also record unmatched destinations from authorized trunks in the routing journal")
    parser.add_argument("--routing-trace-availability", action="store_true",
                        help="also record refusals when a probed route group has no eligible members")
    parser.add_argument("--ng-context-identity", action="store_true",
                        help="use per-call NG identity with paired local B2B modules (no database or replication)")
    parser.add_argument("--sip-inventory", action="store_true", help="include the selected route ID in the private SIP inventory")
    parser.add_argument("--media-attempt-binding", action="store_true",
                        help="bind initial CDR attempts to the native media relay in lab output")
    parser.add_argument("--media-observations", action="store_true",
                        help="write native final media observations with a declared Standard lab profile")
    parser.add_argument("--cdr-node", help="stable node identifier for the local CDR receiver")
    parser.add_argument("--cdr-generation", help="128-bit hexadecimal seed for the per-start CDR generation")
    parser.add_argument("--sip-ladder-trunk", action="append", default=[],
                        help="trace SIP metadata for this authorized inbound trunk via local HEP")
    parser.add_argument("--negotiated-v3", action="store_true", help="enable fixed PCMA/Opus profiles on a negotiated-v3 runtime")
    parser.add_argument("--negotiated-v5", action="store_true", help="enable fixed G.711/G.722 and PCMA/Opus profiles on a negotiated-v5 runtime")
    registration = parser.add_mutually_exclusive_group()
    registration.add_argument("--register", action="store_true", help="enable the P1 TCP database fixture")
    registration.add_argument("--register-unix", action="store_true",
                              help="enable the local registrant database through PostgreSQL's Unix socket")
    parser.add_argument("--registrant-bindings", type=Path, help="local REGISTER endpoint contract")
    rc2_mode = parser.add_mutually_exclusive_group()
    rc2_mode.add_argument("--rc2-affinity", action="store_true", help="enable fixed local RC.2 RTPengine sets for lab output")
    rc2_mode.add_argument("--rc2-draft", action="store_true", help="compile explicit RC.2 media choices as draft artifacts")
    rc2_mode.add_argument("--w2-standard-affinity", "--w2-standard-draft", dest="w2_standard_draft",
                          action="store_true", help="compile the Standard/W2 dialog selection")
    parser.add_argument("--rc2-standard-max-sessions", type=int, help="cap Standard sessions in RC.2 lab output")
    parser.add_argument("--rc2-optimized-max-sessions", type=int, help="cap Luminor Optimized sessions in RC.2 lab output")
    parser.add_argument("--at", help="simulation time in UTC (YYYY-MM-DDTHH:MM:SSZ)")
    parser.add_argument("--call-id", help="inbound SIP Call-ID for weighted simulations")
    parser.add_argument("--rtp-interface", action="append", default=[],
                        help="logical interface of the installed relay pair; repeat in default-first order")
    parser.add_argument("--caller-number", help="original caller for V2 response header preview")
    args = parser.parse_args()
    cdr = (args.cdr_socket, args.cdr_node, args.cdr_generation)
    if args.media_attempt_binding and args.out is None:
        parser.error("--media-attempt-binding requires --out")
    if args.cdr_journal is not None and not all(cdr):
        parser.error("--cdr-journal requires the CDR socket, node and generation")
    trace_journal = args.routing_trace_journal
    if args.routing_trace_provenance and not (args.routing_trace and args.cdr_journal and args.out is not None):
        parser.error("--routing-trace-provenance requires --routing-trace, --cdr-journal and --out")
    if args.routing_trace_unmatched and not args.routing_trace_admission:
        parser.error("--routing-trace-unmatched requires --routing-trace-admission")
    if args.routing_trace_availability and not args.routing_trace_admission:
        parser.error("--routing-trace-availability requires --routing-trace-admission")
    if args.routing_trace_admission and not (args.routing_trace and trace_journal):
        parser.error("--routing-trace-admission requires --routing-trace and an explicit --routing-trace-journal")
    if trace_journal is not None and not args.routing_trace:
        parser.error("--routing-trace-journal requires --routing-trace")
    if args.routing_trace:
        if args.cdr_journal is None:
            parser.error("--routing-trace requires --cdr-journal")
        trace_journal = trace_journal if trace_journal is not None else args.cdr_journal + ".routing"
        try:
            validate_routing_journal(trace_journal, args.cdr_socket, args.cdr_journal)
        except ValueError:
            parser.error("--routing-trace requires a distinct local journal path supporting the .sealed suffix")
    if args.sip_ladder_trunk and not all(cdr):
        parser.error("--sip-ladder-trunk requires the CDR socket, node and generation")
    if any(value is not None for value in cdr) and (not all(cdr) or args.out is None):
        parser.error("--cdr-socket, --cdr-node and --cdr-generation require one another and --out")
    simulation = args.simulate or args.simulate_v2
    preview = args.simulate_headers or args.simulate_response_headers
    if args.at is not None and not (simulation or preview):
        parser.error("--at requires a simulation")
    if args.call_id is not None and (not (simulation or args.simulate_response_headers)
                                    or not re.fullmatch(r"[!-~]{1,255}", args.call_id)):
        parser.error("--call-id requires a routing simulation or response preview and 1–255 non-space ASCII characters")
    if args.caller_number is not None and (not args.simulate_response_headers
                                          or not re.fullmatch(FORMATTED_NUMBER_PATTERN, args.caller_number)):
        parser.error("--caller-number requires a response preview and a numeric SIP user")
    if args.register and args.out is None:
        parser.error("--register requires --out")
    if args.rc2_affinity and args.out is None:
        parser.error("--rc2-affinity requires --out")
    engine_session_limits = {
        engine: limit for engine, limit in (
            ("standard", args.rc2_standard_max_sessions),
            ("luminor_optimized", args.rc2_optimized_max_sessions),
        ) if limit is not None
    }
    if engine_session_limits and not args.rc2_affinity:
        parser.error("engine session limits require --rc2-affinity")
    if args.registrant_bindings and not args.register_unix:
        parser.error("--registrant-bindings requires --register-unix")
    try:
        raw_profile = args.profile.read_bytes()
        profile = json.loads(raw_profile.decode("utf-8"))
        observability = None
        if isinstance(profile, dict) and "observability" in profile:
            profile = profile.copy()
            observability = read_observability(profile.pop("observability"))
            if any(cdr) or args.routing_trace or args.sip_ladder_trunk or args.register:
                raise ObservabilityPolicyError("observability", "cannot combine a declared profile with instrumentation options")
        if args.media_observations and (observability is None or observability[0] != "standard"):
            parser.error("--media-observations requires a declared Standard profile")
        if args.media_attempt_binding and observability is None and not all(cdr):
            parser.error("--media-attempt-binding requires CDR instrumentation")
        media = profile.get("media_profiles", {}) if isinstance(profile, dict) else {}
        rc2_draft = (
            args.rc2_draft and isinstance(media, dict)
            and any(isinstance(entry, dict) and "transcoding_engine" in entry
                    and not is_standard_fixed_g722(entry, args.negotiated_v5) for entry in media.values())
        )
        rc2_affinity = args.rc2_affinity or rc2_draft
        negotiated_v3 = args.negotiated_v3
        negotiated_v5 = args.negotiated_v5
        config = compile_profile(profile, TEMPLATE.read_text(encoding="utf-8"), rc2_affinity=rc2_affinity,
                                 negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5,
                                 w2_standard_draft=args.w2_standard_draft,
                                 ng_context_identity=args.ng_context_identity,
                                 sip_inventory=args.sip_inventory, rtp_interfaces=args.rtp_interface,
                                 engine_session_limits=engine_session_limits,
                                 routing_trace=args.routing_trace or (observability is not None and observability[0] == "standard"),
                                 routing_admission=args.routing_trace_admission or (observability is not None and observability[4]),
                                 routing_unmatched=args.routing_trace_unmatched,
                                 routing_availability=args.routing_trace_availability,
                                 trace_provenance=args.routing_trace_provenance or (observability is not None and observability[3] in ("r2", "r3")),
                                 trace_evaluation=observability is not None and observability[3] == "r3")
        if rc2_draft:
            config = RC2_DRAFT_REQUIREMENT + "\n" + config
            check_v2_artifact_size(profile, config)
        if observability is not None:
            config = apply_observability(config, profile, *observability,
                                         profile_sha256=sha256(raw_profile).hexdigest() if observability[3] in ("r2", "r3") else None,
                                         media_attempt_binding=args.media_attempt_binding or args.media_observations,
                                         media_observations=args.media_observations)
        if args.register or args.register_unix:
            if args.registrant_bindings:
                check_registrant_bindings(profile, read_registrant_bindings(args.registrant_bindings))
            if not any(line.startswith("socket=udp:") and line != "socket=udp:127.0.0.1:15060"
                       for line in config.splitlines()):
                raise ValueError("the P1 registrant profile requires UDP")
            pg_host = "%2Fvar%2Frun%2Fpostgresql" if args.register_unix else "127.0.0.1"
            config = config.replace(
                'loadmodule "b2b_entities.so"\n',
                'loadmodule "db_postgres.so"\nloadmodule "uac_auth.so"\n'
                'loadmodule "uac_registrant.so"\nloadmodule "b2b_entities.so"\n',
                1,
            )
            config = config.replace(
                'modparam("b2b_entities", "db_mode", 0)\n',
                'modparam("uac_registrant", "db_url", '
                f'"postgres://luminor_registrant@{pg_host}/luminor_registrant")\n'
                'modparam("uac_registrant", "timer_interval", 10)\n'
                'modparam("b2b_entities", "db_mode", 0)\n',
                1,
            )
            if args.register_unix:
                config = f"{REGISTRANT_UNIX_REQUIREMENT}\n{config}"
            check_v2_artifact_size(profile, config)
        if simulation:
            instant = tariff_time(args.at) if args.at is not None else int(time.time())
            options = dict(rc2_affinity=rc2_affinity, negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5)
            if args.simulate_v2:
                result = simulate_v2(profile, *simulation, instant, args.call_id, **options)
            else:
                result = simulate(profile, *simulation, instant, args.call_id, sip_inventory=args.sip_inventory, **options)
            if rc2_draft and result["selected"] is not None:
                media_name = result.get("media_profile") if args.simulate_v2 else result["selected"].get("media_profile")
                effective = (result if args.simulate_v2 else result["selected"]).get("effective_voip")
                result["requested_transcoding_engine"] = (effective["transcoding_engine"] if effective
                                                          else media.get(media_name, {}).get("transcoding_engine", "standard"))
            result["profile_sha256"] = sha256(raw_profile).hexdigest()
            result["artifact_sha256"] = sha256(config.encode("utf-8")).hexdigest()
            print(json.dumps(result))
            return
        if preview:
            if args.simulate_response_headers:
                inbound, number, source = args.simulate_response_headers
            else:
                inbound, source = args.simulate_headers
                number = None
            with Path(source).open("rb") as message:
                instant = tariff_time(args.at) if args.at is not None else None
                result = simulate_headers(profile, inbound, message.read(65536), number,
                                          caller_number=args.caller_number, instant=instant, call_id=args.call_id,
                                          rc2_affinity=rc2_affinity, negotiated_v3=negotiated_v3, negotiated_v5=negotiated_v5)
            result["profile_sha256"] = sha256(raw_profile).hexdigest()
            result["artifact_sha256"] = sha256(config.encode("utf-8")).hexdigest()
            print(json.dumps(result))
            return
        if args.cdr_socket:
            if args.sip_ladder_trunk:
                inbound = {entry["id"] for entry in profile["trunks"] if entry["direction"] == "inbound"}
                if not set(args.sip_ladder_trunk) <= inbound:
                    raise ValueError("SIP Ladder requires a configured inbound trunk")
            config = enable_cdr_events(config, *cdr, journal=args.cdr_journal, ladder_trunks=args.sip_ladder_trunk,
                                       media_attempt_binding=args.media_attempt_binding,
                                       named_sip_listeners=bool(profile.get("sip_listeners")))
            if args.routing_trace:
                config = enable_routing_attempts(config, args.cdr_node, args.cdr_journal, trace_journal,
                                                 admission=args.routing_trace_admission,
                                                 unmatched=args.routing_trace_unmatched,
                                                 availability=args.routing_trace_availability,
                                                 profile_sha256=sha256(raw_profile).hexdigest() if args.routing_trace_provenance else None)
            check_v2_artifact_size(profile, config)
        with args.out.open("x", encoding="utf-8", newline="\n") as output:
            output.write(config)
    except NumberSimulationUnavailable:
        parser.exit(69, "FAIL: POSIX number simulation unavailable\n")
    except ObservabilityRuntimeUnavailable as exc:
        parser.exit(69, f"FAIL: {exc}\n")
    except (OSError, ValueError) as exc:
        if args.simulate_headers or args.simulate_response_headers:
            print(json.dumps({"errors": [str(exc)]}))
            raise SystemExit(1)
        if args.out is not None and os.environ.get("LUMINOR_COMPILER_DIAGNOSTICS") == "1":
            # Validation errors may opt in with authored metadata. Never serialize str(exc).
            field = getattr(exc, "field", None)
            code = getattr(exc, "diagnostic_code", None)
            message = getattr(exc, "diagnostic_message", None)
            if all(isinstance(value, str) for value in (field, code, message)):
                print(json.dumps({
                    "error": "profile rejected by compiler",
                    "diagnostics": [{"field": field, "code": code, "message": message}],
                }))
        parser.exit(1, f"FAIL: {exc}\n")


if __name__ == "__main__":
    main()
