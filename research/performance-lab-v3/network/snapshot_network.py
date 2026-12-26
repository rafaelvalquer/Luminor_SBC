#!/usr/bin/env python3
"""Capture contadores Linux localmente e compare duas amostras do mesmo ensaio."""

import argparse
import errno
import json
import os
from pathlib import Path
import platform
import re
import socket
import sys
import time
from uuid import UUID


SCHEMA = 1
UDP = (
    "InDatagrams", "NoPorts", "InErrors", "OutDatagrams", "RcvbufErrors",
    "SndbufErrors", "InCsumErrors", "IgnoredMulti", "MemErrors",
)
SOFTIRQ = ("NET_RX", "NET_TX")
SOFTNET = ("processed", "dropped", "time_squeeze")
NETDEV = ("rx_bytes", "rx_packets", "rx_errors", "rx_dropped",
          "tx_bytes", "tx_packets", "tx_errors", "tx_dropped")
KINDS = ("loopback", "veth", "virtio-net", "ethernet", "wireguard", "other")
SCOPES = {
    "udp": "network_namespace",
    "netdev": "interface",
    "softirq": "kernel",
    "softnet": "kernel",
}
DECIMAL = re.compile(r"[0-9]{1,20}")
HEX = re.compile(r"[0-9a-fA-F]{1,16}")


def number(text, base=10):
    if not (DECIMAL if base == 10 else HEX).fullmatch(text):
        raise ValueError("contador inválido")
    result = int(text, base)
    if result >= 2**64:
        raise ValueError("contador fora do intervalo")
    return result


def parse_udp(text):
    rows = [line.split()[1:] for line in text.splitlines() if line.startswith("Udp:")]
    if len(rows) != 2 or len(rows[0]) != len(rows[1]) or len(set(rows[0])) != len(rows[0]):
        raise ValueError("tabela UDP inválida")
    return {key: number(value) for key, value in zip(*rows) if key in UDP}


def parse_netdev(text, device):
    rows = []
    for line in text.splitlines():
        name, sep, values = line.rpartition(":")
        if sep and name.strip() == device:
            rows.append(values.split())
    if len(rows) != 1 or len(rows[0]) != 16:
        raise ValueError("interface ausente ou tabela inválida")
    return dict(zip(NETDEV, (number(rows[0][i]) for i in (0, 1, 2, 3, 8, 9, 10, 11))))


def flat_keys(cpus, fields):
    return {f"cpu{cpu}.{field}" for cpu in cpus for field in fields}


def parse_softirqs(text):
    lines = text.splitlines()
    headers = lines.pop(0).split() if lines else []
    if not headers or any(not re.fullmatch(r"CPU[0-9]{1,8}", header) for header in headers):
        raise ValueError("cabeçalho de CPU inválido")
    cpus = [int(header[3:]) for header in headers]
    if len(cpus) != len(set(cpus)):
        raise ValueError("CPU repetida")
    seen, result = set(), {}
    for line in lines:
        name, sep, values = line.partition(":")
        name = name.strip()
        if not sep or name not in SOFTIRQ:
            continue
        row = values.split()
        if name in seen or len(row) != len(cpus):
            raise ValueError("vetor de softirq inválido")
        seen.add(name)
        result.update({f"cpu{cpu}.{name}": number(value) for cpu, value in zip(cpus, row)})
    return result, flat_keys(cpus, SOFTIRQ)


def parse_online(text):
    cpus = set()
    for item in text.strip().split(","):
        if not re.fullmatch(r"[0-9]{1,5}(?:-[0-9]{1,5})?", item):
            raise ValueError("lista de CPU inválida")
        first, _, end = item.partition("-")
        start, stop = int(first), int(end or first)
        if stop < start or stop > 65_535 or any(cpu in cpus for cpu in range(start, stop + 1)):
            raise ValueError("intervalo de CPU inválido")
        cpus.update(range(start, stop + 1))
    return sorted(cpus)


def parse_softnet(text, cpus):
    rows = [line.split() for line in text.splitlines() if line.strip()]
    # Linux 6.6 e 6.12 expõem o ID da CPU na 13ª coluna.
    if (len(rows) != len(cpus) or any(len(row) < 13 for row in rows)
            or [number(row[12], 16) for row in rows] != cpus):
        raise ValueError("linhas softnet não coincidem com CPUs online")
    return {f"cpu{cpu}.{key}": number(value, 16)
            for cpu, row in zip(cpus, rows) for key, value in zip(SOFTNET, row[:3])}


def unavailable(exc):
    if isinstance(exc, OSError):
        return {errno.EACCES: "PERMISSION", errno.EPERM: "PERMISSION",
                errno.ENOENT: "ABSENT"}.get(exc.errno, "READ_ERROR")
    return "INVALID_FORMAT"


def section(values, keys, *, reason=None):
    missing = sorted(keys - values.keys())
    status = "UNAVAILABLE" if not values else "PARTIAL" if missing else "OK"
    report = {"status": status, "values": values, "missing": missing}
    if reason:
        report["reason"] = reason
    return report


def read_metrics(path, parser, expected=()):
    try:
        values = parser(path.read_text(encoding="ascii"))
    except (OSError, ValueError) as exc:
        return section({}, set(expected), reason=unavailable(exc))
    if isinstance(values, tuple):
        values, expected = values
    return section(values, set(expected))


def namespace(proc, ns, readlink):
    link = readlink(proc / "self/ns" / ns)
    if not re.fullmatch(rf"{ns}:\[[0-9]{{1,20}}\]", link):
        raise ValueError("identidade de namespace inválida")
    return link


def context(proc, readlink, release):
    return {
        "boot_id": str(UUID((proc / "sys/kernel/random/boot_id").read_text(encoding="ascii").strip())),
        "netns": namespace(proc, "net", readlink),
        "timens": namespace(proc, "time", readlink),
        "kernel": release(),
    }


def inventory(if_names):
    pairs = if_names()
    interfaces = {name: index for index, name in pairs}
    if (len(interfaces) != len(pairs) or len(set(interfaces.values())) != len(interfaces)
            or any(not isinstance(name, str) or not name or type(index) is not int or index <= 0
                   for name, index in interfaces.items())):
        raise ValueError("inventário de interfaces inválido")
    return interfaces


def online(sysfs):
    try:
        return parse_online((sysfs / "devices/system/cpu/online").read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None


def collect(device, kind, *, expected_ifindex=None, proc=Path("/proc"), sysfs=Path("/sys"),
            if_names=socket.if_nameindex, readlink=os.readlink, release=platform.release,
            mono_ns=time.monotonic_ns):
    start = mono_ns()
    identity = context(proc, readlink, release)
    ifaces = inventory(if_names)
    if device not in ifaces:
        raise ValueError("dispositivo ausente no namespace atual")
    if expected_ifindex is not None and ifaces[device] != expected_ifindex:
        raise ValueError("ifindex do dispositivo divergente")
    cpu_set = online(sysfs)
    metrics = {
        "udp": read_metrics(proc / "net/snmp", parse_udp, UDP),
        "netdev": read_metrics(proc / "net/dev", lambda text: parse_netdev(text, device), NETDEV),
        "softirq": read_metrics(proc / "softirqs", parse_softirqs),
    }
    if cpu_set is None:
        metrics["softnet"] = section({}, set(), reason="CPU_ONLINE_UNAVAILABLE")
    else:
        metrics["softnet"] = read_metrics(proc / "net/softnet_stat", lambda text: parse_softnet(text, cpu_set),
                                          flat_keys(cpu_set, SOFTNET))
    if online(sysfs) != cpu_set:
        cpu_set = None
        metrics["softirq"] = section({}, set(), reason="CPU_ONLINE_CHANGED")
        metrics["softnet"] = section({}, set(), reason="CPU_ONLINE_CHANGED")
    if context(proc, readlink, release) != identity or inventory(if_names) != ifaces:
        raise ValueError("identidade ou interfaces mudaram durante a coleta")
    finish = mono_ns()
    return {
        "schema": SCHEMA,
        "type": "snapshot",
        "monotonic_start_ns": start,
        "monotonic_end_ns": finish,
        "context": identity,
        "device": {"name": device, "ifindex": ifaces[device], "declared_kind": kind},
        "interfaces": ifaces,
        "cpu_online": cpu_set,
        "metrics": {name: {"scope": SCOPES[name], **values} for name, values in metrics.items()},
    }


def validate_snapshot(snapshot):
    if type(snapshot.get("schema")) is not int or snapshot["schema"] != SCHEMA or snapshot.get("type") != "snapshot":
        raise ValueError("schema de snapshot incompatível")
    bounds = snapshot["monotonic_start_ns"], snapshot["monotonic_end_ns"]
    if any(type(value) is not int or value < 0 for value in bounds) or bounds[0] > bounds[1]:
        raise ValueError("relógio monotônico inválido")
    identity = snapshot["context"]
    if (str(UUID(identity["boot_id"])) != identity["boot_id"] or not identity["kernel"]
            or not re.fullmatch(r"net:\[[0-9]{1,20}\]", identity["netns"])
            or not re.fullmatch(r"time:\[[0-9]{1,20}\]", identity["timens"])):
        raise ValueError("contexto incompatível")
    cpus = snapshot["cpu_online"]
    if cpus is not None and (not isinstance(cpus, list) or not cpus
                             or any(type(cpu) is not int or not 0 <= cpu <= 65_535 for cpu in cpus)
                             or cpus != sorted(set(cpus))):
        raise ValueError("lista de CPUs inválida")
    device = snapshot["device"]
    interfaces = inventory(lambda: [(index, name) for name, index in snapshot["interfaces"].items()])
    index = interfaces.get(device["name"])
    if (set(device) != {"name", "ifindex", "declared_kind"}
            or index is None or type(device["ifindex"]) is not int or index != device["ifindex"]
            or device["declared_kind"] not in KINDS):
        raise ValueError("dispositivo inválido")
    if set(snapshot["metrics"]) != set(SCOPES):
        raise ValueError("grupos de métricas inválidos")
    for group, item in snapshot["metrics"].items():
        validate_metrics(group, item)


def validate_metrics(group, item):
    values, missing = item["values"], item["missing"]
    if (item["scope"] != SCOPES[group] or not isinstance(values, dict) or not isinstance(missing, list)
            or any(not isinstance(key, str) for key in missing)
            or any(type(value) is not int or not 0 <= value < 2**64 for value in values.values())):
        raise ValueError("métricas inválidas")
    covered = values.keys() | set(missing)
    fixed = {"udp": UDP, "netdev": NETDEV}
    if group in fixed:
        valid_keys = covered == set(fixed[group])
    else:
        fields = SOFTIRQ if group == "softirq" else SOFTNET
        pattern = re.compile(r"cpu[0-9]{1,8}[.](?:" + "|".join(fields) + ")")
        valid_keys = all(pattern.fullmatch(key) for key in covered)
    expected_status = "UNAVAILABLE" if not values else "PARTIAL" if missing else "OK"
    if (not valid_keys or len(set(missing)) != len(missing) or values.keys() & set(missing)
            or item["status"] != expected_status):
        raise ValueError("cobertura de métricas inválida")


def compare_group(name, before, after, same_online):
    scope = SCOPES[name]
    if scope == "kernel" and not same_online:
        return {"scope": scope, "status": "UNAVAILABLE", "reason": "CPU_ONLINE_UNVERIFIED_OR_CHANGED"}
    left, right = before["values"], after["values"]
    common = left.keys() & right.keys()
    if not common:
        return {"scope": scope, "status": "UNAVAILABLE", "reason": "NO_COMMON_METRICS"}
    if scope == "kernel" and left.keys() != right.keys():
        return {"scope": scope, "status": "UNAVAILABLE", "reason": "KERNEL_COUNTERS_CHANGED"}
    decreasing = sorted(key for key in common if right[key] < left[key])
    if decreasing:
        return {"scope": scope, "status": "UNAVAILABLE", "reason": "RESET_OR_WRAP", "decreasing": decreasing}
    missing = sorted(set(before["missing"]) | set(after["missing"]) | (left.keys() ^ right.keys()))
    complete = not missing and before["status"] == after["status"] == "OK"
    return {
        "scope": scope, "status": "OK" if complete else "PARTIAL",
        "delta": {key: right[key] - left[key] for key in sorted(common)}, "missing": missing,
    }


def compare(before, after):
    validate_snapshot(before)
    validate_snapshot(after)
    report = {"schema": SCHEMA, "type": "comparison", "status": "INCOMPARABLE"}
    for key, reason in (("context", "KERNEL_OR_NAMESPACE_CHANGED"),
                        ("device", "DEVICE_CHANGED"), ("interfaces", "INTERFACE_INVENTORY_CHANGED")):
        if before[key] != after[key]:
            return {**report, "reason": reason}
    if after["monotonic_start_ns"] <= before["monotonic_end_ns"]:
        return {**report, "reason": "WINDOWS_OVERLAP_OR_OUT_OF_ORDER"}
    edge_deltas = [after[key] - before[key] for key in ("monotonic_start_ns", "monotonic_end_ns")]
    same_online = before["cpu_online"] is not None and before["cpu_online"] == after["cpu_online"]
    groups = {name: compare_group(name, before["metrics"][name], after["metrics"][name], same_online)
              for name in SCOPES}
    if all(group["status"] == "OK" for group in groups.values()):
        status = "COMPARED"
    elif any("delta" in group for group in groups.values()):
        status = "PARTIAL"
    else:
        status = "INCOMPARABLE"
    return {
        **report, "status": status, "device": before["device"],
        "window_midpoint_seconds": sum(edge_deltas) / 2e9, "metrics": groups,
    }


def write_report(path, report):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    snapshot = commands.add_parser("snapshot")
    snapshot.add_argument("--device", required=True)
    snapshot.add_argument("--kind", choices=KINDS, required=True)
    snapshot.add_argument("--expect-ifindex", type=int)
    snapshot.add_argument("--out", type=Path, required=True)
    window = commands.add_parser("compare")
    window.add_argument("before", type=Path)
    window.add_argument("after", type=Path)
    window.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "snapshot":
            if sys.platform != "linux":
                parser.error("a coleta requer Linux")
            if args.expect_ifindex is not None and args.expect_ifindex <= 0:
                parser.error("ifindex deve ser positivo")
            result = collect(args.device, args.kind, expected_ifindex=args.expect_ifindex)
            write_report(args.out, result)
            return int(any(item["status"] != "OK" for item in result["metrics"].values()))
        with args.before.open(encoding="utf-8") as first, args.after.open(encoding="utf-8") as last:
            result = compare(json.load(first), json.load(last))
        write_report(args.out, result)
        return int(result["status"] != "COMPARED")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"coleta ou comparação indisponível ({unavailable(exc)})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
