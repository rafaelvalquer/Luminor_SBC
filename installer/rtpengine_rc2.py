"""Process-local resources and startup verification for the optional RC.2 instances."""

import argparse
from dataclasses import dataclass
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import stat
import time

from rtpengine_ng import exchange


RELEASE = Path("/opt/luminor/transcoding-engine/1.0.0-rc.2")


class ProcessGenerationChanged(ValueError):
    pass


@dataclass(frozen=True)
class Instance:
    name: str
    ng_port: int
    rtp_min: int
    kernel_table: int
    digest: str

    @property
    def library(self):
        return RELEASE / self.name / "lib/libbcg729.so.0"

    @property
    def chain(self):
        return f"luminor_rc2_{self.name}"


INSTANCES = {
    "reference": Instance("reference", 22230, 30000, 43,
                          "d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d"),
    "optimized": Instance("optimized", 22231, 30100, 44,
                          "0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b"),
}


def media_options(settings, instance):
    return _media_options(settings, instance, instance.rtp_min, instance.rtp_min + 99)


def _media_options(settings, instance, port_min, port_max):
    fixed = {"listen-ng": f"127.0.0.1:{instance.ng_port}",
             "port-min": str(port_min), "port-max": str(port_max)}
    optional = {"interface", "table", "delete-delay", "max-codec-transcoding-sessions"}
    if settings.sections() != ["rtpengine"] or settings.defaults():
        raise ValueError("RC.2 requires one explicit rtpengine configuration section")
    section = settings["rtpengine"]
    if set(section) - fixed.keys() - optional:
        raise ValueError("unsupported directive in RC.2 instance configuration")
    if any(section.get(key) != value for key, value in fixed.items()):
        raise ValueError("NG or RTP resources differ from the assigned RC.2 instance")
    if not section.get("interface") or section.get("table", "-1") != "-1":
        raise ValueError("RC.2 requires a media interface and table selection by the launcher")
    interface = section["interface"]
    delay = section.get("delete-delay", "0")
    if not interface.isprintable() or not delay.isascii() or not delay.isdecimal() or len(delay) > 6:
        raise ValueError("invalid interface or delete delay for RC.2")
    # The daemon receives validated options only. Its parser does not reopen the input.
    return [f"--{key}={value}" for key, value in fixed.items()] + [
        f"--interface={interface}", f"--delete-delay={delay}",
    ]


def library_identity(instance):
    path = instance.library
    for parent in path.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError(f"unsafe RC.2 library directory: {parent}")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if info.st_mode != stat.S_IFREG | 0o444 or info.st_uid != 0 or info.st_gid != 0:
            raise ValueError(f"{instance.name} library is not a read-only root-owned ELF")
        if file_digest(stream, "sha256").hexdigest() != instance.digest:
            raise ValueError(f"{instance.name} library SHA-256 does not match")
        return os.major(info.st_dev), os.minor(info.st_dev), info.st_ino


def verify_mapping(proc, instance, identity):
    rows = [line.split(maxsplit=5) for line in (proc / "maps").read_text().splitlines()]
    mapped = {tuple(row[3:]) for row in rows if len(row) == 6 and "libbcg729.so" in row[5]}
    if len(mapped) != 1:
        raise ValueError("expected exactly one mapped G.729 library")
    device, inode, path = mapped.pop()
    major, minor = (int(part, 16) for part in device.split(":"))
    if (major, minor, int(inode)) != identity or path != str(instance.library):
        raise ValueError(f"mapped G.729 library differs from RC.2 {instance.name}")


def ng_socket_inode(proc, port):
    inodes = set()
    for fd in (proc / "fd").iterdir():
        try:
            target = os.readlink(fd)
        except FileNotFoundError:
            continue  # A short-lived unrelated descriptor closed during the scan.
        if target.startswith("socket:["):
            inodes.add(target[8:-1])
    endpoint = f"0100007F:{port:04X}"
    rows = [line.split() for line in (proc / "net/udp").read_text().splitlines()[1:]]
    matches = [row[9] for row in rows if len(row) > 9 and row[1] == endpoint]
    return matches[0] if len(matches) == 1 and matches[0] in inodes else None


def owns_ng_socket(proc, port):
    return ng_socket_inode(proc, port) is not None


def start_ticks(proc):
    pid, sep, fields = (proc / "stat").read_bytes().rpartition(b") ")
    values = fields.split()
    if (not sep or not pid.startswith(f"{proc.name} (".encode()) or len(values) <= 19
            or not re.fullmatch(rb"[1-9][0-9]{0,19}", values[19])):
        raise ValueError("invalid RTPengine process start time")
    ticks = int(values[19])
    if ticks > (1 << 64) - 1:
        raise ValueError("invalid RTPengine process start time")
    return ticks


def effective_arguments(proc, instance, mode):
    raw = (proc / "cmdline").read_bytes()
    if not raw or not raw.endswith(b"\0"):
        raise ValueError("RTPengine process command line is unavailable")
    argv = tuple(os.fsdecode(value) for value in raw[:-1].split(b"\0"))
    fixed = {"--config-file": "none", "--nftables-chain": "",
             "--listen-ng": f"127.0.0.1:{instance.ng_port}",
             "--port-min": str(instance.rtp_min), "--port-max": str(instance.rtp_min + 99)}
    flags = {"--foreground", "--log-stderr", "--no-fallback"}
    options = fixed.keys() | {"--interface", "--delete-delay", "--table", "--max-codec-transcoding-sessions"}
    values = {}
    for argument in argv[1:]:
        key, separator, value = argument.partition("=")
        recognized = options if separator else flags
        if key in values or key not in recognized:
            raise ValueError("unexpected or duplicate RTPengine launcher option")
        values[key] = value
    if any(values.get(key) != value for key, value in fixed.items()) or not {"--foreground", "--log-stderr"} <= values.keys():
        raise ValueError("effective RTPengine arguments differ from the assigned RC.2 resources")
    if not values.get("--interface") or not re.fullmatch(r"[0-9]{1,6}", values.get("--delete-delay", "")):
        raise ValueError("invalid effective media interface or delete delay")
    table = values.get("--table")
    fallback_disabled = "--no-fallback" in values
    kernel_table = str(instance.kernel_table)
    allowed = {"USERSPACE": {"-1"}, "AUTO": {"-1", kernel_table}, "KERNEL": {kernel_table},
               None: {"-1", kernel_table}}
    if (table not in allowed.get(mode, set()) or (fallback_disabled and table == "-1")
            or (mode is not None and fallback_disabled != (mode == "KERNEL"))):
        raise ValueError("effective RTPengine table or fallback differs from the requested RC.2 mode")
    return argv, int(table)


def wait_ready(pid, instance, timeout, *, mode=None):
    if pid < 2:
        raise ValueError("invalid RTPengine PID")
    proc = Path(f"/proc/{pid}")
    ticks = start_ticks(proc)
    namespace = os.readlink("/proc/self/ns/net")
    identity = library_identity(instance)
    deadline = time.monotonic() + timeout

    def verify_generation():
        if start_ticks(proc) != ticks:
            raise ProcessGenerationChanged("RTPengine PID changed generation during readiness")

    def observe():
        verify_generation()
        if os.readlink(proc / "ns/net") != namespace:
            raise ValueError("RTPengine is outside the readiness probe's network namespace")
        argv, table = effective_arguments(proc, instance, mode)
        verify_mapping(proc, instance, identity)
        inode = ng_socket_inode(proc, instance.ng_port)
        if inode is None:
            raise ValueError("the selected process does not own its NG socket")
        verify_generation()
        return argv, table, inode

    while True:
        try:
            before = observe()
            remaining = deadline - time.monotonic() if timeout else 1.0
            if remaining <= 0:
                raise TimeoutError("RTPengine readiness timed out before NG ping")
            if exchange({"command": "ping"}, port=instance.ng_port, timeout=min(remaining, 1.0)).get("result") != "pong":
                raise ValueError("NG endpoint did not respond with pong")
            if observe() != before:
                raise ValueError("RTPengine arguments or NG socket changed during readiness")
            return {"start_ticks": ticks, "network_namespace": namespace, "table": before[1],
                    "port_min": instance.rtp_min, "port_max": instance.rtp_min + 99}
        except ProcessGenerationChanged:
            raise
        except FileNotFoundError:
            raise ValueError("RTPengine exited while waiting for readiness") from None
        except (OSError, ValueError):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(remaining, 0.2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance", choices=INSTANCES)
    parser.add_argument("pid", type=int)
    parser.add_argument("--wait", type=int, choices=range(16), default=0)
    parser.add_argument("--notify", action="store_true", help="record verified startup in the systemd invocation")
    args = parser.parse_args()
    instance = INSTANCES[args.instance]
    try:
        mode = os.environ.get("LUMINOR_MEDIA_MODE", "USERSPACE") if args.notify else None
        startup = wait_ready(args.pid, instance, args.wait, mode=mode)
        evidence = {"instance": instance.name, "pid": args.pid, "ng_port": instance.ng_port,
                    "path": str(instance.library), "sha256": instance.digest, "version": RELEASE.name, **startup}
        if args.notify:
            invocation = os.environ.get("INVOCATION_ID", "")
            if not re.fullmatch(r"[0-9a-f]{32}", invocation):
                raise ValueError("missing systemd invocation identity")
            evidence["invocation_id"] = invocation
            payload = json.dumps(evidence, separators=(",", ":"))
            if len(payload.encode()) > 512:
                raise ValueError("RC.2 startup evidence exceeds the agent status limit")
            print(json.dumps(evidence), flush=True)
            # Retain the systemd-tracked ExecStartPost PID for NotifyAccess=exec.
            binary = "/usr/bin/systemd-notify"
            os.execv(binary, [binary, "--status=" + payload])
    except (OSError, ValueError) as error:
        parser.exit(1, f"RTPengine {instance.name}: {error}\n")
    print(json.dumps(evidence))


if __name__ == "__main__":
    main()
