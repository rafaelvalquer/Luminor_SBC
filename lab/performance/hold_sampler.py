"""Amostre Linux no cgroup transitório e na interface privada da rodada."""
import argparse
import json
import os
from pathlib import Path
import signal
import time


CGROUP_ROOT = Path("/sys/fs/cgroup")


def read(path):
    try:
        return Path(path).read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return None


def cpu_rows():
    return {key: list(map(int, values)) for row in (read("/proc/stat") or "").splitlines()
            if (fields := row.split()) and (key := fields[0]).startswith("cpu")
            for values in [fields[1:]]}


def cpu_frequency():
    lines = (read("/proc/cpuinfo") or "").splitlines()
    return [float(line.split(":", 1)[1]) for line in lines if line.startswith("cpu MHz")]


def process(pid):
    directory = Path("/proc") / pid
    raw = read(directory / "stat")
    if not raw:
        return None
    before, after = raw.rsplit(")", 1)
    fields = after.split()
    if len(fields) < 22:
        return None
    switches = {}
    try:
        highest_fd = max((int(fd) for fd in os.listdir(directory / "fd")), default=-1)
    except (OSError, ValueError):
        highest_fd = None
    for line in (read(directory / "status") or "").splitlines():
        if "ctxt_switches:" in line:
            key, value = line.split(":")
            switches[key] = int(value)
    return {"pid": int(pid), "comm": before.split("(", 1)[1], "start_ticks": int(fields[19]),
            "utime_ticks": int(fields[11]), "stime_ticks": int(fields[12]), "rss_pages": int(fields[21]),
            "ctx": switches, "highest_fd": highest_fd}


def workers(processes):
    for process_info in processes:
        if process_info["comm"] not in ("opensips", "rtpengine"):
            continue
        pid = process_info["pid"]
        for thread in (Path("/proc") / str(pid) / "task").glob("[0-9]*"):
            raw = read(thread / "stat")
            if not raw:
                continue
            before, after = raw.rsplit(")", 1)
            fields = after.split()
            if len(fields) < 37:
                continue
            yield {
                "pid": pid, "tid": int(thread.name), "engine": process_info["comm"],
                "comm": before.split("(", 1)[1], "start_ticks": int(fields[19]),
                "cpu_ticks": int(fields[11]) + int(fields[12]), "last_cpu": int(fields[36]),
            }


def sample(cgroup, kernel_table=None, *, sample_workers=False):
    fields = ("cpu.stat", "cpu.max", "cpuset.cpus.effective", "memory.current", "memory.peak",
              "memory.events", "memory.stat", "memory.max", "memory.swap.current", "io.stat", "pids.current", "pids.max")
    sources = {field: read(cgroup / field) for field in fields}
    network = (read("/proc/net/dev") or "").splitlines()[2:]
    udp = [line for line in (read("/proc/net/snmp") or "").splitlines() if line.startswith("Udp:")]
    procs = [value for pid in (read(cgroup / "cgroup.procs") or "").split() if (value := process(pid))]
    output = {"utc_ns": time.time_ns(), "monotonic_ns": time.monotonic_ns(), "cpus": cpu_rows(),
            "frequency_mhz": cpu_frequency(), "cgroup": sources, "net_dev": network, "udp": udp,
            "processes": procs, "clock_ticks_per_second": os.sysconf("SC_CLK_TCK"),
            "page_size_bytes": os.sysconf("SC_PAGE_SIZE"),
            "socket_limits": {name: read(f"/proc/sys/net/{path}") for name, path in {
                "rmem_default": "core/rmem_default", "rmem_max": "core/rmem_max",
                "wmem_default": "core/wmem_default", "wmem_max": "core/wmem_max",
                "conntrack_count": "netfilter/nf_conntrack_count", "conntrack_max": "netfilter/nf_conntrack_max",
            }.items()}}
    if kernel_table is not None:
        output["kernel_table"] = read(kernel_table)
    if sample_workers:
        output["workers"] = list(workers(procs))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--kernel-table", type=int, choices=(42,))
    parser.add_argument("--workers", action="store_true")
    args = parser.parse_args()
    line = next(row for row in Path("/proc/self/cgroup").read_text().splitlines() if row.startswith("0::/"))
    cgroup = CGROUP_ROOT / line.split("::", 1)[1].lstrip("/")
    kernel_table = Path("/proc/rtpengine/42/list") if args.kernel_table is not None else None
    stopped = False

    def stop(*_):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with args.output.open("x", encoding="utf-8", buffering=1) as output:
        while not stopped:
            print(json.dumps(sample(cgroup, kernel_table, sample_workers=args.workers), separators=(",", ":")), file=output)
            time.sleep(1)


if __name__ == "__main__":
    main()
