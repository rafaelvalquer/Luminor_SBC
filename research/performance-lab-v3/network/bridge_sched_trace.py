"""Registra escalonamento das duas engines em um Bridge diagnóstico."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time

from audit_virtio_sched_trace import SWITCH
from virtio_sched_trace import anchor, binding, calibrate, overruns, setting
from system_sampler import read_processes


def redact_occupancy_trace(lines, tids):
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        cpu = re.search(r"\[\d+\]\s+\S+\s+\d+\.\d+:", line)
        if cpu is None:
            raise ValueError("Linha sem identificação de CPU no trace de ocupação.")
        line = line[cpu.start():]
        prefix, separator, payload = line.partition("sched_switch:")
        if separator:
            payload = payload.strip()
            switch = SWITCH.fullmatch(payload)
            if switch is None:
                raise ValueError("Campos de processo inesperados em sched_switch.")
            for comm, pid in ((4, 5), (1, 2)):
                if int(switch[pid]) not in tids:
                    left, right = switch.span(comm)
                    payload = payload[:left] + "untracked" + payload[right:]
            line = f"{prefix}{separator} {payload}\n"
        yield line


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
def observe(roots, tracefs, helper, instance_name, out, plan=None, buffer_kib=8192, *,
            relay_ports=None, occupancy_cpus=(), diagnostic_services=None):
    if not re.fullmatch(r"luminor_bridge_[0-9a-f]{12}", instance_name):
        raise ValueError("Nome inválido para a instância tracefs do Bridge.")
    if occupancy_cpus and (relay_ports is None or plan is None or len(set(occupancy_cpus)) != 4):
        raise ValueError("Ocupação exige diagnóstico P4 limitado a quatro CPUs do SBC.")
    rosters = {role: roster(root) for role, root in roots.items()}
    if len(rosters["opensips"]) < 2:
        raise ValueError("Árvore de processos do OpenSIPS sem trabalhadores filhos.")
    if relay_ports is not None and (
        plan is None or set(relay_ports) != set(roots["rtpengine"])
        or len(relay_ports) != len({p["local_pid"] for p in rosters["rtpengine"]})
        or len(relay_ports) != len(set(relay_ports.values()))
    ):
        raise ValueError("Mapa de portas NG não cobre exatamente os daemons observados.")
    tasks, pauses = [], {}
    for role, processes in rosters.items():
        for process in processes:
            pid = process["local_pid"]
            mapping, pauses[pid] = calibrate(pid, process, tracefs, helper)
            owner = {"role": role, "process_pid": pid}
            if role == "rtpengine" and relay_ports is not None:
                owner["ng_port"] = relay_ports[pid]
            tasks.extend({**task, **owner, "host_tid": mapping[task["local_tid"]]} for task in process["tasks"])
    tids = [task["host_tid"] for task in tasks]
    if len(tids) != len(set(tids)) or any(roster(root) != rosters[role] for role, root in roots.items()):
        raise ValueError("Identidade ou mapa de TIDs mudou durante a calibração.")
    if occupancy_cpus:
        pollers = [task for task in tasks if task["role"] == "rtpengine" and task["comm"] == "poller"]
        for task in pollers:
            affinity = os.sched_getaffinity(task["local_tid"])
            if len(affinity) != 1:
                raise ValueError("Ocupação exige poller fixado em uma única CPU.")
            task["pinned_cpu"], = affinity
        if len(pollers) != 4 or {task["pinned_cpu"] for task in pollers} != set(occupancy_cpus):
            raise ValueError("Os quatro pollers devem ocupar CPUs distintas do orçamento SBC.")

    service_rosters = roster(diagnostic_services) if diagnostic_services else []
    service_tasks = []
    for process in service_rosters:
        mapping, _ = calibrate(process["local_pid"], process, tracefs, helper)
        service_tasks.extend({
            "host_tid": mapping[task["local_tid"]], "local_tid": task["local_tid"],
            "start_ticks": task["start_ticks"], "pidns": process["pidns"],
        } for task in process["tasks"])
    service_tids = {task["host_tid"] for task in service_tasks}
    if len(service_tids) != len(service_tasks) or service_tids.intersection(tids):
        raise ValueError("Calibração de TID dos serviços ambígua.")

    instance = tracefs / "instances" / instance_name
    instance.mkdir()
    try:
        setting(instance / "tracing_on", 0)
        setting(instance / "buffer_size_kb", buffer_kib)
        actual_buffer_kib = int((instance / "buffer_size_kb").read_text().strip())
        if actual_buffer_kib < buffer_kib:
            raise ValueError("Tracefs não reservou o buffer solicitado por CPU.")
        setting(instance / "trace_clock", "mono")
        if "[mono]" not in (instance / "trace_clock").read_text():
            raise ValueError("Tracefs sem relógio monotônico comum.")
        filters = {
            "sched_switch": " || ".join(tid_filter(field, tids) for field in ("prev_pid", "next_pid")),
            "sched_wakeup": tid_filter("pid", tids),
        }
        event_paths = {name: instance / "events" / "sched" / name for name in filters}
        if occupancy_cpus:
            cpu_filter = " || ".join(f"CPU == {cpu}" for cpu in occupancy_cpus)
            filters["sched_switch"] += f" || ({cpu_filter})"
            for kind in ("softirq_entry", "softirq_exit"):
                filters[kind] = cpu_filter
                event_paths[kind] = instance / "events" / "irq" / kind
        (out / "bridge-sched-filters.json").write_text(json.dumps(filters, indent=2) + "\n", encoding="utf-8")
        for name, expression in filters.items():
            event = event_paths[name]
            try:
                setting(event / "filter", expression)
            except OSError as exc:
                detail = (event / "filter").read_text()
                raise ValueError(f"Tracefs recusou o filtro de {name}: {detail.strip()}") from exc
            setting(event / "enable", 1)

        done = threading.Event()
        armed = threading.Event()
        ready = threading.Event()
        anchors = []
        bounds = []
        failures = []
        sampling = {}
        clock_cpu_ns = 0
        origin = None

        def arm(launch_mono):
            nonlocal origin
            if armed.is_set():
                raise ValueError("A janela tracefs já foi armada.")
            origin = round(launch_mono * 1e9)
            armed.set()

        def collect():
            nonlocal clock_cpu_ns
            cpu_start = time.thread_time_ns()
            armed.wait()
            if done.is_set():
                return
            if plan is not None:
                target = origin + round(plan[0] * 1e9)
                if done.wait(max(0, (target - time.monotonic_ns()) / 1e9)):
                    return
            start = time.monotonic_ns()
            try:
                setting(instance / "tracing_on", 1)
                on = time.monotonic_ns()
                deadline = None if plan is None else on + round(plan[1] * 1e9)
                try:
                    anchors.append(anchor())
                    ready.set()
                    while deadline is None or time.monotonic_ns() < deadline:
                        remaining = 0.5 if deadline is None else max(0, (deadline - time.monotonic_ns()) / 1e9)
                        if done.wait(min(0.5, remaining)):
                            break
                        anchors.append(anchor())
                    if deadline is not None:
                        sampling.update(armed_ns=origin, target_start_ns=target, tracing_on_ns=on,
                                        target_end_ns=deadline, complete=time.monotonic_ns() >= deadline)
                finally:
                    setting(instance / "tracing_on", 0)
                bounds.extend((start, time.monotonic_ns()))
            except (OSError, ValueError) as exc:
                failures.append(exc)
            finally:
                ready.set()
                clock_cpu_ns = time.thread_time_ns() - cpu_start

        clocks = threading.Thread(target=collect, name="bridge-sched-clock")
        clocks.start()
        try:
            if plan is None:
                arm(time.monotonic())
                if not ready.wait(3) or failures:
                    raise ValueError("Coleta tracefs sem prontidão.") from (failures[0] if failures else None)
            yield arm
        finally:
            done.set()
            armed.set()
            clocks.join()
        if failures:
            raise ValueError("Falha da thread de coleta tracefs.") from failures[0]
        if len(bounds) != 2 or len(anchors) < 2:
            raise ValueError("Janela tracefs não observada ou incompleta.")
        trace_start, trace_end = bounds
        if any(roster(root) != rosters[role] for role, root in roots.items()):
            raise ValueError("Identidade ou topologia das engines mudou durante a coleta.")
        if occupancy_cpus and any(os.sched_getaffinity(task["local_tid"]) != {task["pinned_cpu"]}
                                  for task in pollers):
            raise ValueError("Afinidade efetiva de poller mudou durante a coleta.")
        loss = overruns(instance)
        trace_path = out / "bridge-sched-trace.txt"
        if occupancy_cpus:
            with (instance / "trace").open(encoding="utf-8") as source, trace_path.open("x", encoding="utf-8") as target:
                target.writelines(redact_occupancy_trace(source, set(tids)))
        else:
            with (instance / "trace").open("rb") as source, trace_path.open("xb") as target:
                shutil.copyfileobj(source, target)
        (out / "bridge-sched-meta.json").write_text(json.dumps(
            {"engines": rosters, "tasks": tasks, "calibration_pause_ns": pauses, "clock": "mono",
             "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
             "anchors": anchors, "overruns": loss, "collector_cpu_ns": clock_cpu_ns,
             "relay_ports": relay_ports,
             **({"diagnostic_service_tasks": service_tasks} if service_tasks else {}),
             **({"occupancy_cpus": list(occupancy_cpus)} if occupancy_cpus else {}),
             "sampling_plan_s": plan, "sampling": sampling, "buffer_kib_per_cpu": actual_buffer_kib,
             "tracing_start_ns": trace_start, "tracing_end_ns": trace_end},
            indent=2,
        ) + "\n", encoding="utf-8")
    finally:
        instance.rmdir()
