"""Registra escalonamento das duas engines em um Bridge diagnóstico."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time

from virtio_sched_trace import anchor, binding, calibrate, overruns, setting
from system_sampler import read_processes


def roster(root):
    processes = read_processes(root)
    rosters = [binding(process["pid"]) for process in processes]
    namespace = os.readlink("/proc/self/ns/net")
    if not set(root) <= {p["local_pid"] for p in rosters} or any(
        row["start_ticks"] != process["start_ticks"] or row["netns"] != namespace
        for row, process in zip(rosters, processes, strict=True)
    ):
        raise ValueError("Árvore ou namespace da engine mudou durante a coleta.")
    return rosters


def tid_filter(field, tids):
    ranges = []
    for tid in sorted(set(tids)):
        if ranges and tid == ranges[-1][1] + 1:
            ranges[-1] = ranges[-1][0], tid
        else:
            ranges.append((tid, tid))
    terms = [f"{field} == {first}" if first == last else f"({field} >= {first} && {field} <= {last})"
             for first, last in ranges]
    return " || ".join(terms)


@contextmanager
def observe(roots, tracefs, helper, instance_name, out):
    if not re.fullmatch(r"luminor_bridge_[0-9a-f]{12}", instance_name):
        raise ValueError("Nome inválido para a instância tracefs do Bridge.")
    rosters = {role: roster(root) for role, root in roots.items()}
    if len(rosters["opensips"]) < 2:
        raise ValueError("Árvore de processos do OpenSIPS sem trabalhadores filhos.")
    tasks, pauses = [], {}
    for role, processes in rosters.items():
        for process in processes:
            pid = process["local_pid"]
            mapping, pauses[pid] = calibrate(pid, process, tracefs, helper)
            tasks.extend({**task, "role": role, "process_pid": pid, "host_tid": mapping[task["local_tid"]]}
                         for task in process["tasks"])
    tids = [task["host_tid"] for task in tasks]
    if len(tids) != len(set(tids)) or any(roster(root) != rosters[role] for role, root in roots.items()):
        raise ValueError("Identidade ou mapa de TIDs mudou durante a calibração.")

    instance = tracefs / "instances" / instance_name
    instance.mkdir()
    try:
        setting(instance / "tracing_on", 0)
        setting(instance / "buffer_size_kb", 8192)
        setting(instance / "trace_clock", "mono")
        if "[mono]" not in (instance / "trace_clock").read_text():
            raise ValueError("Tracefs sem relógio monotônico comum.")
        filters = {
            "sched_switch": " || ".join(tid_filter(field, tids) for field in ("prev_pid", "next_pid")),
            "sched_wakeup": tid_filter("pid", tids),
        }
        (out / "bridge-sched-filters.json").write_text(json.dumps(filters, indent=2) + "\n", encoding="utf-8")
        for name, expression in filters.items():
            event = instance / "events" / "sched" / name
            try:
                setting(event / "filter", expression)
            except OSError as exc:
                detail = (event / "filter").read_text()
                raise ValueError(f"Tracefs recusou o filtro de {name}: {detail.strip()}") from exc
            setting(event / "enable", 1)

        done = threading.Event()
        anchors = [anchor()]
        clock_cpu_ns = 0

        def collect_clock():
            nonlocal clock_cpu_ns
            start = time.thread_time_ns()
            while not done.wait(0.5):
                anchors.append(anchor())
            clock_cpu_ns = time.thread_time_ns() - start

        clocks = threading.Thread(target=collect_clock, name="bridge-sched-clock")
        clocks.start()
        trace_start = time.monotonic_ns()
        try:
            setting(instance / "tracing_on", 1)
            yield
        finally:
            try:
                setting(instance / "tracing_on", 0)
            finally:
                trace_end = time.monotonic_ns()
                done.set()
                clocks.join()

        anchors.append(anchor())
        if any(roster(root) != rosters[role] for role, root in roots.items()):
            raise ValueError("Identidade ou topologia das engines mudou durante a coleta.")
        loss = overruns(instance)
        with (instance / "trace").open("rb") as source, (out / "bridge-sched-trace.txt").open("xb") as target:
            shutil.copyfileobj(source, target)
        (out / "bridge-sched-meta.json").write_text(json.dumps(
            {"engines": rosters, "tasks": tasks, "calibration_pause_ns": pauses, "clock": "mono",
             "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
             "anchors": anchors, "overruns": loss, "collector_cpu_ns": clock_cpu_ns,
             "tracing_start_ns": trace_start, "tracing_end_ns": trace_end},
            indent=2,
        ) + "\n", encoding="utf-8")
    finally:
        instance.rmdir()
