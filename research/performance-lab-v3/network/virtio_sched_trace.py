#!/usr/bin/env python3
"""Grava mudanças de execução dos TIDs RTPengine em instância tracefs exclusiva."""

import argparse
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid


def identity(task):
    fields = (task / "stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[19]), fields[0]


def binding(pid):
    proc = Path(f"/proc/{pid}")
    start_ticks, _ = identity(proc)
    tasks = []
    for thread in sorted((proc / "task").iterdir(), key=lambda entry: int(entry.name)):
        thread_start, _ = identity(thread)
        tasks.append({"local_tid": int(thread.name), "start_ticks": thread_start,
                      "comm": (thread / "comm").read_text().strip()})
    return {"local_pid": pid, "start_ticks": start_ticks,
            "netns": os.readlink(proc / "ns/net"), "pidns": os.readlink(proc / "ns/pid"),
            "tasks": tasks}


def calibrate(pid, roster, mount, helper, *, confirm_stop=None, passive=False):
    event = mount / "events/sched/sched_switch"
    event_id = (event / "id").read_text().strip()
    match = re.search(r"\bprev_pid;\s+offset:(\d+);\s+size:4;", (event / "format").read_text())
    if not match:
        raise ValueError("layout sched_switch sem prev_pid de 32 bits")
    samplers = {}
    pidfd = os.pidfd_open(pid)
    try:
        for task in roster["tasks"]:
            tid = task["local_tid"]
            sampler = subprocess.Popen([helper, str(tid), event_id, match[1]],
                                       stdout=subprocess.PIPE, text=True)
            samplers[tid] = sampler
            readable, _, _ = select.select([sampler.stdout], [], [], 0.5)
            if not readable or sampler.stdout.readline().strip() != "ready":
                raise ValueError(f"perf_event_open sem prontidão no TID {tid}")
        if binding(pid) != roster:
            raise ValueError("identidade RTPengine mudou antes da calibração")
        pause_ns = 0
        if not passive:
            # Nenhuma chamada foi iniciada. A parada curta provoca um switch-out
            # inclusive nas tarefas adormecidas, sem renomear ou migrar os TIDs.
            pause_start = time.monotonic_ns()
            try:
                signal.pidfd_send_signal(pidfd, signal.SIGSTOP)
                if confirm_stop is None:
                    deadline = time.monotonic() + 1
                    while not all(identity(Path(f"/proc/{pid}/task/{tid}"))[1] == "T" for tid in samplers):
                        if time.monotonic() >= deadline:
                            raise ValueError("RTPengine não confirmou parada para mapear TIDs")
                        time.sleep(0.005)
                else:
                    confirm_stop()
            finally:
                signal.pidfd_send_signal(pidfd, signal.SIGCONT)
            pause_ns = time.monotonic_ns() - pause_start
        mapping = {}
        for local_tid, sampler in samplers.items():
            line, _ = sampler.communicate(timeout=4)
            match = re.fullmatch(r"(\d+) (\d+)\s*", line)
            if sampler.returncode or not match or int(match[1]) != local_tid or int(match[2]) <= 0:
                raise ValueError(f"sem associação perf para o TID {local_tid}")
            mapping[local_tid] = int(match[2])
        if len(mapping) != len(set(mapping.values())) or binding(pid) != roster:
            raise ValueError("mapeamento de TIDs ambíguo ou geração alterada")
        return mapping, pause_ns
    finally:
        os.close(pidfd)
        for sampler in samplers.values():
            if sampler.poll() is None:
                sampler.kill()
                sampler.wait()



def setting(path, value):
    path.write_text(f"{value}\n", encoding="ascii")


def snapshot(pid, tasks):
    rows = []
    for entry in tasks:
        thread = Path(f"/proc/{pid}/task/{entry['local_tid']}")
        start_ticks, state = identity(thread)
        if start_ticks != entry["start_ticks"]:
            raise ValueError("TID mudou de geração durante a captura")
        rows.append({"host_tid": entry["host_tid"], "state": state,
                     "wchan": (thread / "wchan").read_text().strip()})
    return rows


def anchor():
    before = time.monotonic_ns()
    wall = time.time_ns()
    return {"mono_start_ns": before, "mono_end_ns": time.monotonic_ns(), "wall_ns": wall}


def overruns(instance):
    result = {}
    keys = {"overrun", "commit_overrun", "dropped_events"}
    for path in sorted((instance / "per_cpu").glob("cpu*/stats")):
        stats = {key.strip().replace(" ", "_"): value.strip()
                 for key, value in (line.split(":", 1) for line in path.read_text().splitlines() if ":" in line)}
        result[path.parent.name] = {key: int(stats[key]) for key in sorted(keys)}
    if not result:
        raise ValueError("buffers de trace sem contadores por CPU")
    return result


def record(out, pid, instance, mount, helper):
    initial = binding(pid)
    if sum(task["comm"] == "poller" for task in initial["tasks"]) != 4:
        raise ValueError("topologia RTPengine diverge dos quatro pollers do canário")
    mapping, calibration_pause = calibrate(pid, initial, mount, helper)
    tasks = [{**task, "host_tid": mapping[task["local_tid"]]} for task in initial["tasks"]]
    tids = list(mapping.values())
    setting(instance / "tracing_on", 0)
    setting(instance / "buffer_size_kb", 8192)
    setting(instance / "trace_clock", "mono")
    if "[mono]" not in (instance / "trace_clock").read_text():
        raise ValueError("tracefs sem relógio monotônico comum")
    filters = {
        "sched_switch": " || ".join(f"{field} == {tid}" for tid in tids for field in ("prev_pid", "next_pid")),
        "sched_wakeup": " || ".join(f"pid == {tid}" for tid in tids),
    }
    for name, expression in filters.items():
        event = instance / "events/sched" / name
        setting(event / "filter", expression)
        setting(event / "enable", 1)

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    anchors, states = [], []
    started_cpu = time.process_time_ns()
    start = time.monotonic_ns()
    setting(instance / "tracing_on", 1)
    try:
        while True:
            anchors.append(anchor())
            states.append({"mono_ns": time.monotonic_ns(), "tasks": snapshot(pid, tasks)})
            if len(anchors) == 1:
                (out / "rtp-sched-ready").touch(exist_ok=False)
            if stop.wait(0.5):
                break
    finally:
        setting(instance / "tracing_on", 0)
        end = time.monotonic_ns()
    collector_cpu = time.process_time_ns() - started_cpu
    anchors.append(anchor())
    if binding(pid) != initial:
        raise ValueError("identidade ou topologia RTPengine mudou antes da coleta final")
    lost = overruns(instance)
    with (instance / "trace").open("rb") as source, (out / "rtp-sched-trace.txt").open("xb") as data:
        shutil.copyfileobj(source, data)
    (out / "rtp-sched-meta.json").write_text(json.dumps(
        {**initial, "tasks": tasks, "host_pid": mapping[pid], "clock": "mono",
         "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
         "anchors": anchors, "states": states, "overruns": lost,
         "collector_cpu_ns": collector_cpu, "calibration_pause_ns": calibration_pause,
         "tracing_start_ns": start, "tracing_end_ns": end},
        indent=2,
    ) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("pid", type=int)
    args = parser.parse_args()
    def cancel_calibration(_signum, _frame):
        raise InterruptedError("calibração do trace interrompida")

    signal.signal(signal.SIGTERM, cancel_calibration)
    base = Path(tempfile.mkdtemp(prefix="luminor-trace.", dir="/dev/shm"))
    helper, mount = base / "calibrate", base / "tracefs"
    subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", Path(__file__).with_name("virtio_sched_tid.c"),
                    "-o", helper], check=True)
    mount.mkdir()
    subprocess.run(["mount", "-t", "tracefs", "tracefs", mount], check=True)
    try:
        instance = mount / "instances" / f"luminor_{uuid.uuid4().hex[:12]}"
        instance.mkdir()
        try:
            record(args.out, args.pid, instance, mount, helper)
        finally:
            setting(instance / "tracing_on", 0)
            instance.rmdir()
    finally:
        subprocess.run(["umount", mount], check=True)
        mount.rmdir()
        helper.unlink()
        base.rmdir()

if __name__ == "__main__":
    main()
