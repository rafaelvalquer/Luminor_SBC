#!/usr/bin/env python3
"""Amostra somente as threads do cgroup SBC privado, a partir do host WSL."""

import argparse
import json
import os
import re
import signal
import stat
import time


CGROUP = re.compile(r"/sys/fs/cgroup/luminor-native-profile-f\.[A-Za-z0-9]{8}/sbc")
ROOTFS = re.compile(r"/var/tmp/luminor-native-perf\.[A-Za-z0-9_-]+/rootfs")
SERVICES = {"cdr-spool", "node-agent", "management-api"}
CPU_LIST = re.compile(rb"[0-9]+(?:-[0-9]+)?(?:,[0-9]+(?:-[0-9]+)?)*")
DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
EXITED = (FileNotFoundError, ProcessLookupError)


def emit(row):
    print(json.dumps(row, separators=(",", ":")), flush=True)


def check_path(path, pattern):
    if not pattern.fullmatch(path) or os.path.realpath(path, strict=True) != path:
        raise ValueError("caminho fora do escopo")


def read_at(directory, name):
    fd = os.open(name, os.O_RDONLY, dir_fd=directory)
    with os.fdopen(fd, "rb") as source:
        return source.read()


def members(cgroup_fd):
    tids = {int(value) for value in read_at(cgroup_fd, "cgroup.threads").split()}
    if any(tid <= 0 for tid in tids):
        raise ValueError("TID inválido no cgroup")
    return tids


def start_ticks(tid_fd, tid):
    # O campo 2 do stat pode ter espaços ou parênteses. O campo 22 é starttime.
    data = read_at(tid_fd, "stat")
    fields = data.rsplit(b") ", 1)[-1].split()
    if not data.startswith(f"{tid} (".encode("ascii")) or len(fields) <= 19:
        raise ValueError("stat inválido")
    return int(fields[19])


def service_class(tid_fd, root_identity):
    name = os.path.basename(os.readlink("exe", dir_fd=tid_fd))
    if name not in SERVICES:
        return "trial_other"
    if not os.path.samestat(os.stat("root", dir_fd=tid_fd), root_identity):
        return "trial_other"
    try:
        installed = os.stat(f"root/bin-lab/{name}", dir_fd=tid_fd, follow_symlinks=False)
    except FileNotFoundError:
        return "trial_other"
    executable = os.stat("exe", dir_fd=tid_fd)
    if stat.S_ISREG(installed.st_mode) and os.path.samestat(installed, executable):
        return name
    return "trial_other"


def read_thread(tid_fd, tid, root_identity):
    birth = start_ticks(tid_fd, tid)
    tgid = None
    cpus = None
    namespace_tid = None
    for line in read_at(tid_fd, "status").splitlines():
        if line.startswith(b"Tgid:"):
            tgid = int(line.split(b":", 1)[1])
        elif line.startswith(b"NSpid:"):
            fields = line.split(b":", 1)[1].split()
            if fields and int(fields[0]) == tid:
                namespace_tid = int(fields[-1])
        elif line.startswith(b"Cpus_allowed_list:"):
            cpus = line.split(b":", 1)[1].strip()
    if (tgid is None or tgid <= 0 or cpus is None or not CPU_LIST.fullmatch(cpus)
            or namespace_tid is None or namespace_tid <= 0):
        raise ValueError("status de thread inválido")

    pidns = os.readlink("ns/pid", dir_fd=tid_fd)
    kind = service_class(tid_fd, root_identity)
    if birth != start_ticks(tid_fd, tid):
        raise ProcessLookupError
    return {"tid": tid, "tgid": tgid, "start_ticks": birth,
            "cpus_allowed_list": cpus.decode("ascii"), "class": kind,
            "namespace_tid": namespace_tid, "pidns": pidns}


def snapshot(cgroup_fd, root_identity):
    timestamp = time.monotonic_ns()
    tids = members(cgroup_fd)
    rows = []
    for tid in sorted(tids):
        try:
            # O descritor evita resolver um TID numérico reaproveitado entre leituras.
            tid_fd = os.open(f"/proc/{tid}", DIR_FLAGS)
            try:
                rows.append(read_thread(tid_fd, tid, root_identity))
            finally:
                os.close(tid_fd)
        except EXITED:
            continue
    remaining = members(cgroup_fd)
    scan_end = time.monotonic_ns()
    rows = [row for row in rows if row["tid"] in remaining]
    observed = {row["tid"] for row in rows}
    return {"status": "ok", "monotonic_ns": timestamp, "scan_end_monotonic_ns": scan_end,
            "threads": rows,
            "exited_tids": sorted(tids - observed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cgroup")
    parser.add_argument("rootfs")
    args = parser.parse_args()

    try:
        check_path(args.cgroup, CGROUP)
        check_path(args.rootfs, ROOTFS)
        root_identity = os.stat(args.rootfs, follow_symlinks=False)
        if not stat.S_ISDIR(root_identity.st_mode):
            raise ValueError("rootfs inválido")
        cgroup_fd = os.open(args.cgroup, DIR_FLAGS)
    except (OSError, ValueError):
        emit({"status": "error", "monotonic_ns": time.monotonic_ns(), "error": "invalid_scope"})
        return 2

    try:
        while True:
            row = snapshot(cgroup_fd, root_identity)
            emit(row)
            elapsed = (time.monotonic_ns() - row["monotonic_ns"]) / 1_000_000_000
            time.sleep(max(0, 1 - elapsed))
    except PermissionError:
        emit({"status": "error", "monotonic_ns": time.monotonic_ns(), "error": "access_denied"})
    except OSError:
        emit({"status": "error", "monotonic_ns": time.monotonic_ns(), "error": "snapshot_io"})
    except ValueError:
        emit({"status": "error", "monotonic_ns": time.monotonic_ns(), "error": "invalid_snapshot"})
    finally:
        os.close(cgroup_fd)
    return 2


def stop(_signum, _frame):
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    raise SystemExit(main())
