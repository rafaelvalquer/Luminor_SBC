"""Select the RTPengine forwarding mode without changing host firewall rules."""

import argparse
from configparser import ConfigParser, Error as ConfigError
from hashlib import file_digest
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


def command(config, mode, instance=None):
    deferred = os.environ.get("LUMINOR_RTCP_W2_DEFERRED", "0")
    capture_id = os.environ.get("LUMINOR_RTCP_CAPTURE_ID")
    if deferred not in {"0", "1"}:
        raise ValueError("LUMINOR_RTCP_W2_DEFERRED must be 0 or 1")
    if deferred == "1" and (not DEFERRED_PAIR_RELEASE or not capture_id or instance is not None):
        raise ValueError("RTCP W2 deferred reoffers require the paired RTPengine and W2 capture")
    if DEFERRED_PAIR_RELEASE:
        helper = Path(__file__).with_name("verify-w2-deferred-runtime.sh")
        if subprocess.run(["/bin/bash", helper]).returncode:
            raise ValueError("the installed RTCP W2 deferred engine pair did not verify")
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
    parser.add_argument("--rc2", choices=("reference", "optimized"))
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    mode = os.environ.get("LUMINOR_MEDIA_MODE", "USERSPACE")
    if mode not in {"AUTO", "KERNEL", "USERSPACE"}:
        parser.error("LUMINOR_MEDIA_MODE must be AUTO, KERNEL or USERSPACE")
    try:
        instance = None
        if args.rc2:
            from rtpengine_rc2 import INSTANCES, library_identity
            instance = INSTANCES[args.rc2]
            library_identity(instance)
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
