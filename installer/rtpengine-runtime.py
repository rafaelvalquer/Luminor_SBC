"""Select the RTPengine forwarding mode without changing host firewall rules."""

import argparse
from configparser import ConfigParser, Error as ConfigError
from hashlib import file_digest
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import subprocess
import sys


RTPENGINE = "/usr/bin/rtpengine"
LUMINOR_RTPENGINE = Path("/usr/lib/luminor/sbc/rtpengine/rtpengine")
LUMINOR_RTPENGINE_MANIFEST = LUMINOR_RTPENGINE.with_name("SHA256SUMS")
KERNEL_CONTROL = Path("/proc/rtpengine/control")
RTCP_INGRESS = "/run/luminor-rtcp-ingress/hep.sock"
DEFERRED_PAIR_RELEASE = False


def media_binary():
    binary, manifest = LUMINOR_RTPENGINE, LUMINOR_RTPENGINE_MANIFEST
    if not any(path.exists() or path.is_symlink() for path in (binary, manifest)):
        return RTPENGINE
    fields = manifest.read_text(encoding="ascii").split()
    if len(fields) != 2 or fields[1] != binary.name or not re.fullmatch(r"[0-9a-f]{64}", fields[0]):
        raise ValueError("invalid Luminor RTPengine checksum manifest")
    with binary.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != fields[0]:
            raise ValueError("Luminor RTPengine checksum did not match")
    if not os.access(binary, os.X_OK):
        raise ValueError("Luminor RTPengine is not executable")
    return str(binary)


def unavailable(binary, table, chain, config):
    try:
        KERNEL_CONTROL.stat()
    except FileNotFoundError:
        return "kernel module is unavailable in this environment"
    except PermissionError:
        return "RTPengine kernel control is not accessible to the service"
    if not os.access(KERNEL_CONTROL, os.W_OK):
        return "RTPengine kernel control is not writable by the service"
    try:
        checked = subprocess.run(
            [binary, f"--config-file={config}", f"--table={table}", f"--nftables-chain={chain}",
             "--nftables-base-chain=INPUT", "--nftables-family=ip", "--nftables-status"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
        )
    except subprocess.TimeoutExpired:
        return "nftables status did not respond"
    if checked.returncode:
        return "existing IPv4 RTPengine firewall rule could not be verified"
    if (KERNEL_CONTROL.parent / str(table)).exists():
        return f"kernel table {table} is already in use"
    return None


def validate_media_policy(section):
    for key in ("nftables-start", "nftables-stop", "nftables-status"):
        if section.getboolean(key, fallback=False):
            raise ValueError(f"{key} cannot be set on the media service")
    if section.get("iptables-chain", "").strip():
        raise ValueError("iptables-chain cannot be set on the media service")
    if section.getboolean("no-fallback", fallback=False):
        raise ValueError("select KERNEL with LUMINOR_MEDIA_MODE instead of setting no-fallback")
    codec_quota = section.get("max-codec-transcoding-sessions")
    if codec_quota is not None and (
        not re.fullmatch(r"-1|[0-9]{1,10}", codec_quota) or int(codec_quota) > 2147483647
    ):
        raise ValueError("max-codec-transcoding-sessions must be -1 or a nonnegative signed 32-bit integer")
    return codec_quota


def validate_deferred_media(section):
    if section.get("listen-ng") != "127.0.0.1:2223" or any(
        section.get(key, "").strip()
        for key in ("listen-udp", "listen-tcp", "listen-http", "listen-https", "listen-cli",
                    "listen-ng-tcp", "redis", "redis-write", "redis-subscribe")
    ):
        raise ValueError("RTCP W2 deferred reoffers require exclusive local NG media control")
    limits = section.get("codec-direction-limits", "").split(",")
    if len(limits) != 4:
        raise ValueError("RTCP W2 deferred reoffers require four explicit codec-direction-limits")
    for value in limits:
        if value == "-1":
            continue
        digits = value.lstrip("0") or "0"
        if not re.fullmatch(r"[0-9]+", value) or len(digits) > 20 or int(digits) > (1 << 64) - 1:
            raise ValueError("RTCP W2 deferred reoffers require four explicit codec-direction-limits")


def read_pair_config(path):
    settings = ConfigParser(interpolation=None, delimiters=("=",), comment_prefixes=("#",),
                            empty_lines_in_values=False)
    settings.optionxform = str
    with path.open(encoding="utf-8") as stream:
        settings.read_file(stream)
    if settings.sections() != ["rtpengine"] or settings.defaults():
        raise ValueError("each relay requires one explicit rtpengine section")
    section = settings["rtpengine"]
    if any("\n" in value for value in section.values()):
        raise ValueError("relay config values must fit on one line")
    return section


def pair_rtp_range(section):
    raw = section.get("port-min", ""), section.get("port-max", "")
    if not all(re.fullmatch(r"[1-9][0-9]{0,4}", value) for value in raw):
        raise ValueError("both relays require explicit decimal RTP bounds")
    low, high = map(int, raw)
    if not 1024 <= low <= high <= 65535 or any(low <= port <= high for port in (2223, 2224, 5060, 5061)):
        raise ValueError("RTP bounds must avoid the NG and default SIP ports")
    if low + low % 2 + 3 > high:
        raise ValueError("each relay requires two complete RTP/RTCP port pairs")
    return low, high


def media_interfaces(raw):
    entries = raw.split(";")
    if len(entries) > 16:
        raise ValueError("the relay pair supports at most 16 media interfaces")
    interfaces = []
    for entry in entries:
        name, named, address = entry.strip().partition("/")
        if not named:
            if len(entries) != 1:
                raise ValueError("each media interface must have a name when more than one is configured")
            address, name = name, None
        elif not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise ValueError("invalid logical media interface name")
        bind, separator, advertised = address.partition("!")
        for value in (bind, advertised) if separator else (bind,):
            ip = IPv4Address(value)
            if ip.packed[0] == 0 or ip.is_multicast or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise ValueError("the media interface requires unicast IPv4 outside loopback and link-local")
        interfaces.append({"name": name, "bind": bind, "advertised_ip": advertised if separator else None})
    for key in ("name", "bind"):
        if len({interface[key] for interface in interfaces}) != len(interfaces):
            raise ValueError(f"duplicate media interface {key}")
    if len({interface["advertised_ip"] or interface["bind"] for interface in interfaces}) != len(interfaces):
        raise ValueError("duplicate announced media address")
    return interfaces


def sip_sockets(path, media_binds, rtp_ranges):
    sockets = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if re.match(r"(?:include_file|import_file)\b", line):
            raise ValueError("the compiled SIP socket inventory must be self-contained")
        if not re.match(r"socket\s*=", line):
            continue
        if line == "socket=hep_udp:127.0.0.1:9061":
            continue
        match = re.fullmatch(r"socket=(udp|tcp|tls):([0-9.]+):([0-9]{1,5})(?: as ([0-9.]+):([0-9]{1,5}))?", line)
        if match is None:
            raise ValueError("expected a compiled IPv4 SIP socket directive")
        transport, host, port_text, alias_host, alias_port = match.groups()
        address, port = IPv4Address(host), int(port_text)
        if address.packed[0] == 0 or address.is_multicast or address.is_reserved or not 1 <= port <= 65535:
            raise ValueError("the compiled SIP socket requires a specific IPv4 bind and valid port")
        if alias_host is not None:
            alias = IPv4Address(alias_host)
            if (alias.packed[0] == 0 or alias.is_multicast or alias.is_reserved or alias.is_loopback
                    or alias.is_link_local or not 1024 <= int(alias_port) <= 65535):
                raise ValueError("the compiled SIP socket has an invalid advertised address or port")
        if transport == "udp":
            if port in (2223, 2224):
                raise ValueError("a compiled SIP socket uses an NG control port")
            if host in media_binds and any(low <= port <= high for low, high in rtp_ranges):
                raise ValueError("a compiled SIP socket overlaps an RTP range on the media bind")
        if not address.is_loopback:
            sockets.append(f"{transport}:{address}:{port}")
    if not sockets:
        raise ValueError("the compiled profile requires a non-loopback SIP socket")
    return list(dict.fromkeys(sockets))


def media_pair(primary, standard, signaling_path=None):
    validate_media_policy(primary)
    validate_deferred_media(primary)
    if any(key == "homer" or key.startswith("homer-") for key in primary):
        raise ValueError("RTCP W2 capture owns all Homer options in the media service")
    if set(standard) - {"interface", "listen-ng", "port-min", "port-max", "table", "delete-delay"}:
        raise ValueError("unsupported directive in the Standard relay configuration")
    if standard.get("listen-ng") != "127.0.0.1:2224":
        raise ValueError("the Standard relay requires local NG on port 2224")
    if primary.get("table", "-1") != "-1" or standard.get("table", "-1") != "-1":
        raise ValueError("the relay pair requires USERSPACE")
    if "delete-delay" in standard and not re.fullmatch(r"[0-9]{1,6}", standard["delete-delay"]):
        raise ValueError("invalid Standard relay delete-delay")
    interface = primary.get("interface", "")
    if interface != standard.get("interface"):
        raise ValueError("the relay pair requires one common media interface")
    interfaces = media_interfaces(interface)
    binds = [item["bind"] for item in interfaces]
    w2_low, w2_high = pair_rtp_range(primary)
    standard_low, standard_high = pair_rtp_range(standard)
    if w2_low <= standard_high and standard_low <= w2_high:
        raise ValueError("the W2 and Standard RTP ranges overlap")
    resources = {"media_bind": binds[0], "w2_rtp": f"{w2_low}-{w2_high}",
                 "standard_rtp": f"{standard_low}-{standard_high}"}
    if interfaces[0]["name"] is not None:
        resources["media_interfaces"] = interfaces
    if signaling_path is not None:
        prefix = "# luminor-requires: nap-rtp-interface"
        markers = [line.strip() for line in signaling_path.read_text(encoding="utf-8").splitlines()
                   if line.strip().startswith(prefix)]
        if markers:
            if interfaces[0]["name"] is None:
                raise ValueError("NAP RTP interface selection requires named relay interfaces")
            expected = prefix + "-v1 " + ",".join(item["name"] for item in interfaces)
            if markers != [expected]:
                raise ValueError("NAP RTP interface inventory differs from the provisioned relay pair")
        ranges = ((w2_low, w2_high), (standard_low, standard_high))
        resources["sip_listeners"] = sip_sockets(signaling_path, binds, ranges)
    return resources


def verify_deferred_pair():
    helper = Path(__file__).with_name("verify-w2-deferred-runtime.sh")
    if subprocess.run(["/bin/bash", helper]).returncode:
        raise ValueError("the installed RTCP W2 deferred engine pair did not verify")


def standard_command(config, primary_path, mode):
    if not DEFERRED_PAIR_RELEASE or mode != "USERSPACE":
        raise ValueError("the Standard relay requires a paired W2 release in USERSPACE")
    if os.environ.get("LUMINOR_RTCP_W2_DEFERRED", "0") != "0" or "LUMINOR_RTCP_CAPTURE_ID" in os.environ:
        raise ValueError("the Standard relay cannot use the W2 capture environment")
    primary, standard = map(read_pair_config, (primary_path, config))
    media_pair(primary, standard)
    verify_deferred_pair()
    binary = media_binary()
    if binary != str(LUMINOR_RTPENGINE):
        raise ValueError("the Standard relay requires the packaged Luminor RTPengine")
    launch = [binary, "--config-file=none", "--foreground", "--log-stderr", "--nftables-chain=", "--table=-1"]
    launch.extend(f"--interface={entry.strip()}" for entry in standard["interface"].split(";"))
    launch.extend(f"--{key}={standard[key]}" for key in ("listen-ng", "port-min", "port-max"))
    if "delete-delay" in standard:
        launch.append(f"--delete-delay={int(standard['delete-delay'])}")
    return launch, "Standard relay in userspace"


def command(config, mode, instance=None):
    deferred = os.environ.get("LUMINOR_RTCP_W2_DEFERRED", "0")
    capture_id = os.environ.get("LUMINOR_RTCP_CAPTURE_ID")
    if deferred not in {"0", "1"}:
        raise ValueError("LUMINOR_RTCP_W2_DEFERRED must be 0 or 1")
    if deferred == "1" and (not DEFERRED_PAIR_RELEASE or not capture_id or instance is not None):
        raise ValueError("RTCP W2 deferred reoffers require the paired RTPengine and W2 capture")
    if DEFERRED_PAIR_RELEASE:
        verify_deferred_pair()
    settings = ConfigParser(interpolation=None, strict=instance is not None or deferred == "1")
    with config.open(encoding="utf-8") as stream:
        settings.read_file(stream)
    options = []
    daemon_config = config
    if instance is not None:
        from rtpengine_rc2 import media_options
        options = media_options(settings, instance)
        daemon_config = "none"
    section = settings["rtpengine"]
    codec_quota = validate_media_policy(section)
    if deferred == "1":
        validate_deferred_media(section)
    binary = media_binary()
    launch = [binary, f"--config-file={daemon_config}", "--foreground", "--log-stderr", "--nftables-chain=", *options]
    if capture_id is not None:
        if instance is not None:
            raise ValueError("RTCP W2 capture requires a dedicated ingress for each RC.2 instance")
        if binary != str(LUMINOR_RTPENGINE):
            raise ValueError("RTCP W2 capture requires the packaged Luminor RTPengine")
        if not re.fullmatch(r"[1-9][0-9]{0,9}", capture_id) or int(capture_id) > 2147483647:
            raise ValueError("LUMINOR_RTCP_CAPTURE_ID must be a positive signed 32-bit integer")
        if any(key == "homer" or key.startswith("homer-") for key in section):
            raise ValueError("RTCP W2 capture owns all Homer options in the media service")
        launch.extend((f"--homer-unix={RTCP_INGRESS}", f"--homer-id={capture_id}",
                       "--homer-enable-rtcp-monologues"))
    if codec_quota is not None:
        launch.append(f"--max-codec-transcoding-sessions={codec_quota}")
    if mode == "USERSPACE":
        return launch + ["--table=-1"], "userspace requested"

    raw_table = os.environ.get("LUMINOR_MEDIA_KERNEL_TABLE")
    if raw_table is None:
        if mode == "KERNEL":
            raise ValueError("LUMINOR_MEDIA_KERNEL_TABLE must identify a dedicated table")
        return launch + ["--table=-1"], "userspace fallback: no dedicated kernel table configured"
    if not re.fullmatch(r"[0-9]{1,2}", raw_table) or int(raw_table) > 63:
        raise ValueError("LUMINOR_MEDIA_KERNEL_TABLE must be between 0 and 63")
    table = int(raw_table)
    chain = os.environ.get("LUMINOR_MEDIA_NFT_CHAIN", "luminor_rtpengine")
    if instance is not None and (table != instance.kernel_table or chain != instance.chain):
        raise ValueError("kernel table or nftables chain differs from the assigned RC.2 instance")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,31}", chain):
        raise ValueError("LUMINOR_MEDIA_NFT_CHAIN must be a valid chain name")

    reason = unavailable(binary, table, chain, daemon_config)
    if reason:
        if mode == "KERNEL":
            raise ValueError(reason)
        return launch + ["--table=-1"], f"userspace fallback: {reason}"

    launch.append(f"--table={table}")
    if mode == "KERNEL":
        launch.append("--no-fallback")
    return launch, f"requesting kernel table {table}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--rc2", choices=("reference", "optimized"))
    selection.add_argument("--check-standard-pair", type=Path, metavar="STANDARD_CONF",
                           help="validate both relay files and print their RTP resources")
    selection.add_argument("--standard-for", type=Path, metavar="W2_CONF",
                           help="launch the Standard relay paired with this W2 configuration")
    parser.add_argument("--signaling-config", type=Path, metavar="OPENSIPS_CFG",
                        help="check compiled SIP sockets with the relay pair")
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    if args.signaling_config is not None and args.check_standard_pair is None:
        parser.error("--signaling-config requires --check-standard-pair")
    if args.check_standard_pair is not None:
        try:
            primary, standard = map(read_pair_config, (args.config, args.check_standard_pair))
            print(json.dumps(media_pair(primary, standard, args.signaling_config)))
        except (ConfigError, OSError, ValueError) as error:
            parser.exit(1, f"RTPengine pair: {error}\n")
        return
    mode = os.environ.get("LUMINOR_MEDIA_MODE", "USERSPACE")
    if mode not in {"AUTO", "KERNEL", "USERSPACE"}:
        parser.error("LUMINOR_MEDIA_MODE must be AUTO, KERNEL or USERSPACE")
    try:
        instance = None
        if args.rc2:
            from rtpengine_rc2 import INSTANCES, library_identity
            instance = INSTANCES[args.rc2]
            library_identity(instance)
        if args.standard_for is not None:
            launch, decision = standard_command(args.config, args.standard_for, mode)
        else:
            launch, decision = command(args.config, mode, instance)
        if instance is not None:
            # Supply only the verified ELF, without changing dependency search paths.
            launch = ["/usr/bin/env", f"LD_PRELOAD={instance.library}", *launch]
            environment = {key: value for key, value in os.environ.items() if not key.startswith("LD_")}
        else:
            environment = os.environ
        print(f"RTPengine {mode}: {decision}", file=sys.stderr, flush=True)
        # The nftables check can need CAP_NET_ADMIN. Do not pass it to the
        # unprivileged daemon as an ambient or inheritable capability.
        os.execve("/usr/bin/setpriv", ["setpriv", "--ambient-caps=-all", "--inh-caps=-all",
                                      "--no-new-privs", "--", *launch], environment)
    except (ConfigError, KeyError, OSError, ValueError) as error:
        parser.exit(1, f"RTPengine {mode}: {error}\n")


if __name__ == "__main__":
    main()
