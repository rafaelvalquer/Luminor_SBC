#!/usr/bin/env python3
"""Reconstrói intervalos observados dos TIDs RTPengine no relógio do host."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import re
import sys


SECOND = 1_000_000_000
MAX_ANCHOR_WIDTH_NS = 5_000_000
MAX_ANCHOR_GAP_NS = 1_500_000_000
EVENT = re.compile(
    r"\[(\d+)\].*?\s(\d+\.\d{1,9}):\s+"
    r"(?:(?:sched:)?(sched_switch|sched_wakeup(?:_new)?)|(?:irq:)?(softirq_entry|softirq_exit)):\s*(.*)$"
)
SWITCH = re.compile(
    r"prev_comm=(.*?) prev_pid=(\d+) prev_prio=\S+ prev_state=(\S+)\s+==>\s+"
    r"next_comm=(.*?) next_pid=(\d+) next_prio=\S+"
)
WAKE = re.compile(r"comm=(.*?) pid=(\d+) prio=\S+(?: success=([01]))? target_cpu=\d+")
SOFTIRQ = re.compile(r"vec=(\d+)(?:\s+\[action=[^\]]+\])?")
METRICS = ("running", "runnable_wait", "resolved_blocked", "indeterminate_wait")
CPU_CATEGORIES = ("idle", "opensips", "rtpengine", "untracked", "unknown")


def integer(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name}: valor inválido")
    return value


def time_ns(value):
    if isinstance(value, bool):
        raise ValueError("timestamp inválido")
    seconds = Decimal(str(value))
    if not seconds.is_finite() or seconds < 0:
        raise ValueError("timestamp inválido")
    return int((seconds * SECOND).to_integral_value())


def checked_tasks(rows):
    tasks, local_ids = {}, set()
    for row in rows:
        host_tid = integer(row["host_tid"], "host_tid", 1)
        local_tid = integer(row["local_tid"], "local_tid", 1)
        integer(row["start_ticks"], "start_ticks", 1)
        if (host_tid in tasks or local_tid in local_ids or not isinstance(row["comm"], str)
                or not row["comm"] or "\n" in row["comm"]):
            raise ValueError("mapa de TIDs ambíguo")
        tasks[host_tid] = row
        local_ids.add(local_tid)
    if not tasks:
        raise ValueError("mapa de TIDs vazio")
    return tasks


def checked_cpus(overruns):
    cpus = set()
    for name, counters in overruns.items():
        match = re.fullmatch(r"(?:cpu)?(\d+)", name)
        if not match or int(match[1]) in cpus:
            raise ValueError("contadores de CPU ambíguos")
        cpus.add(int(match[1]))
        if any(integer(counters[key], key) != 0 for key in ("overrun", "commit_overrun", "dropped_events")):
            raise ValueError(f"perda de eventos no trace da CPU {name}")
    if not cpus:
        raise ValueError("contadores de perda ausentes")
    return cpus


@dataclass(frozen=True)
class Anchor:
    start: int
    end: int
    wall: int

    @property
    def center(self):
        return (self.start + self.end) // 2


def clock_window(rows, bridge, trace_start, trace_end):
    anchors = [Anchor(integer(row["mono_start_ns"], "mono_start_ns"),
                      integer(row["mono_end_ns"], "mono_end_ns"),
                      integer(row["wall_ns"], "wall_ns", 1)) for row in rows]
    if len(anchors) < 2 or any(not 0 <= a.end - a.start <= MAX_ANCHOR_WIDTH_NS for a in anchors):
        raise ValueError("âncoras de relógio ausentes ou imprecisas")
    for a, b in zip(anchors, anchors[1:]):
        gap = b.center - a.center
        if a.end > b.start or not 0 < gap <= MAX_ANCHOR_GAP_NS or b.wall <= a.wall:
            raise ValueError("sequência de âncoras de relógio inválida")
        # Cada leitura de REALTIME ocorreu entre os dois limites monotônicos.
        separation = max(0, b.wall - b.end - (a.wall - a.start),
                         a.wall - a.end - (b.wall - b.start))
        if separation > gap // 1000 + 100_000:
            raise ValueError("descontinuidade entre CLOCK_REALTIME e monotônico")

    walls = [a.wall for a in anchors]
    start = time_ns(bridge["host_window_start"])
    end = time_ns(bridge["host_window_end"])
    if not walls[0] <= start < end <= walls[-1]:
        raise ValueError("âncoras de relógio não cobrem a janela Bridge")
    mapped, uncertainty = [], []
    for wall in (start, end):
        index = min(bisect_right(walls, wall), len(anchors) - 1)
        a, b = anchors[index - 1:index + 1]
        span = b.center - a.center
        mapped.append(a.center + (wall - a.wall) * span // (b.wall - a.wall))
        # Margem da leitura, deriva admitida entre âncoras e resolução textual.
        uncertainty.append((max(a.end - a.start, b.end - b.start) + 1) // 2 + span // 1000 + 101_000)
    if trace_start > mapped[0] - uncertainty[0] or trace_end < mapped[1] + uncertainty[1]:
        raise ValueError("trace monotônico não cobre a janela Bridge")
    return (start, end), tuple(mapped), tuple(uncertainty)


@dataclass(frozen=True)
class TraceEvent:
    at: int
    cpu: int
    out: int = 0
    next: int = 0
    state: str = ""
    wake: int = 0
    softirq_vec: int | None = None
    softirq_enter: bool = False


def read_events(lines, tasks, cpus, trace_start, trace_end, occupancy_cpus=()):
    events = []
    for number, line in enumerate(lines, 1):
        if re.search(r"\bLOST\s+\d+\s+EVENTS?\b", line, re.I):
            raise ValueError("marcador de perda encontrado no trace")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        record = EVENT.search(line)
        if record is None:
            raise ValueError(f"evento ftrace inválido na linha {number}")
        cpu, stamp, kind, irq_kind, payload = record.groups()
        cpu, at = int(cpu), time_ns(stamp)
        if cpu not in cpus or not trace_start - 999 <= at <= trace_end + 999:
            raise ValueError(f"CPU ou timestamp fora do envelope de captura na linha {number}")
        if irq_kind:
            irq = SOFTIRQ.fullmatch(payload.strip())
            if cpu not in occupancy_cpus or irq is None:
                raise ValueError(f"softirq inválida ou fora do escopo na linha {number}")
            events.append(TraceEvent(at, cpu, softirq_vec=int(irq[1]), softirq_enter=irq_kind == "softirq_entry"))
            continue
        if kind == "sched_switch":
            change = SWITCH.fullmatch(payload.strip())
            if change is None:
                raise ValueError(f"sched_switch inválido na linha {number}")
            prev_comm, prev, state, next_comm, next_tid = change.groups()
            prev, next_tid = int(prev), int(next_tid)
            if prev == next_tid:
                raise ValueError(f"sched_switch sem troca na linha {number}")
            identities = [(prev, prev_comm), (next_tid, next_comm)]
            event = TraceEvent(at, cpu, out=prev, next=next_tid, state=state)
        else:
            wake = WAKE.fullmatch(payload.strip())
            if wake is None:
                raise ValueError(f"sched_wakeup inválido na linha {number}")
            comm, tid, success = wake.groups()
            tid = int(tid)
            identities = [(tid, comm)]
            event = TraceEvent(at, cpu, wake=tid)
            if success == "0":
                continue
        tracked = [(tid, comm) for tid, comm in identities if tid in tasks]
        full_switch = kind == "sched_switch" and cpu in occupancy_cpus
        if (not tracked and not full_switch) or any(tasks[tid]["comm"] != comm for tid, comm in tracked):
            raise ValueError(f"evento fora da identidade RTPengine na linha {number}")
        if kind == "sched_switch" and any(tasks[tid].get("pinned_cpu", cpu) != cpu for tid, _ in tracked):
            raise ValueError(f"afinidade fixa diverge do escalonamento na linha {number}")
        events.append(event)
    return sorted(events, key=lambda event: event.at)


def durations(values):
    values = sorted(values)
    result = {"intervals": len(values), "total_ns": sum(values)}
    for name, percent in (("p50_ns", 50), ("p95_ns", 95), ("p99_ns", 99), ("max_ns", 100)):
        result[name] = values[(len(values) * percent + 99) // 100 - 1] if values else None
    return result


class TaskTrace:
    def __init__(self, window, *, collect_ready_intervals=False):
        self.window = window
        self.running = None
        self.off = None
        self.woken = None
        self.intervals = defaultdict(list)
        self.counts = Counter()
        self.cpus_observed = set()
        self.last_dispatch_cpu = None
        self.longest_ready_wait = None
        self.ready_intervals = [] if collect_ready_intervals else None

    def interval(self, metric, start, end):
        if end < start:
            raise ValueError("intervalo de escalonamento invertido")
        left, right = self.window
        if end <= left or start >= right:
            return
        self.intervals[metric].append(min(end, right) - max(start, left))
        self.counts["intervals_clipped"] += int(start < left or end > right)

    def switch_out(self, at, cpu, state):
        if self.off is not None:
            raise ValueError("switch-out consecutivo para o mesmo TID")
        if self.running is not None:
            start, previous_cpu = self.running
            if previous_cpu != cpu:
                raise ValueError("CPU de execução diverge entre switch-in e switch-out")
            self.interval("running", start, at)
            if start < self.window[1] and at > self.window[0]:
                self.cpus_observed.add(cpu)
        else:
            self.counts["open_at_start"] += 1
        self.running = None
        self.off = at, state
        self.woken = None

    def wake(self, at):
        if self.running is not None or (self.off is not None and self.off[1] in ("R", "R+")):
            return
        if self.woken is None:
            self.woken = at

    def ready_wait(self, start, end, cpu):
        self.interval("runnable_wait", start, end)
        left, right = self.window
        observed_start, observed_end = max(left, start), min(right, end)
        if observed_end <= observed_start:
            return
        observed = (observed_start, observed_end, cpu, observed_start != start or observed_end != end)
        if self.ready_intervals is not None:
            self.ready_intervals.append(observed)
        previous = self.longest_ready_wait
        if previous is None or observed_end - observed_start > previous[1] - previous[0]:
            self.longest_ready_wait = observed

    def switch_in(self, at, cpu):
        if self.running is not None:
            raise ValueError("switch-in consecutivo para o mesmo TID")
        if self.off is not None:
            start, state = self.off
            if state in ("R", "R+"):
                self.ready_wait(start, at, cpu)
            elif self.woken is not None:
                self.interval("resolved_blocked", start, self.woken)
                self.ready_wait(self.woken, at, cpu)
            else:
                self.interval("indeterminate_wait", start, at)
        else:
            self.counts["open_at_start"] += 1
            if self.woken is not None:
                self.ready_wait(self.woken, at, cpu)
        if self.window[0] <= at < self.window[1]:
            self.counts["dispatches"] += 1
            self.cpus_observed.add(cpu)
            if self.last_dispatch_cpu is not None and self.last_dispatch_cpu != cpu:
                self.counts["cpu_changes_between_dispatches"] += 1
            self.last_dispatch_cpu = cpu
        self.off = self.woken = None
        self.running = at, cpu

    def report(self):
        return {
            "dispatches": self.counts["dispatches"],
            "cpus_observed": sorted(self.cpus_observed),
            "cpu_changes_between_dispatches": self.counts["cpu_changes_between_dispatches"],
            "open_at_start": self.counts["open_at_start"],
            "open_at_end": int(any(state is not None for state in (self.running, self.off, self.woken))),
            "intervals_clipped": self.counts["intervals_clipped"],
            **{metric: durations(self.intervals[metric]) for metric in METRICS},
        }


def occupancy_intervals(events, tasks, occupancy_cpus):
    scheduled, softirq = defaultdict(list), defaultdict(list)
    current = {}
    irq_stack, unpaired_exits = defaultdict(list), Counter()
    for event in events:
        cpu = event.cpu
        if cpu not in occupancy_cpus:
            continue
        if event.softirq_vec is not None:
            stack = irq_stack[cpu]
            if event.softirq_enter:
                stack.append((event.at, event.softirq_vec))
            elif not stack:
                unpaired_exits[cpu] += 1
            else:
                start, vector = stack.pop()
                if vector != event.softirq_vec:
                    raise ValueError(f"softirq sem pareamento em CPU {cpu}")
                softirq[cpu].append((start, event.at, vector))
        elif not event.wake:
            if cpu in current:
                start, expected = current[cpu]
                if event.out != expected:
                    raise ValueError(f"cadeia sched_switch descontínua em CPU {cpu}")
                owner = "idle" if expected == 0 else tasks.get(expected, {}).get("role", "untracked")
                scheduled[cpu].append((start, event.at, owner, expected))
            current[cpu] = (event.at, event.next)
    return scheduled, softirq, irq_stack, unpaired_exits


def scheduled_durations(intervals, window):
    left, right = window
    by_category = dict.fromkeys(CPU_CATEGORIES, 0)
    for start, end, category, _ in intervals:
        by_category[category] += max(0, min(end, right) - max(start, left))
    by_category["unknown"] = right - left - sum(by_category.values())
    return by_category


def untracked_tid_durations(intervals, window):
    left, right = window
    by_tid = Counter()
    for start, end, category, tid in intervals:
        overlap = min(end, right) - max(start, left)
        if category == "untracked" and overlap > 0:
            by_tid[tid] += overlap
    return {str(tid): duration for tid, duration in sorted(by_tid.items())}


def union_duration(intervals):
    end = total = 0
    for left, right in sorted(intervals):
        if right > end:
            total += right - max(left, end)
            end = right
    return total


def softirq_durations(intervals, window):
    left, right = window
    by_vector = defaultdict(list)
    for start, end, vector in intervals:
        start, end = max(start, left), min(end, right)
        if end > start:
            by_vector[vector].append((start, end))
    return {
        "observed_ns": union_duration([interval for rows in by_vector.values() for interval in rows]),
        "by_vector_ns": {str(vector): union_duration(rows) for vector, rows in sorted(by_vector.items())},
    }


def occupancy_report(events, tasks, by_tid, occupancy_cpus, window):
    scheduled, softirq, irq_stack, unpaired_exits = occupancy_intervals(events, tasks, occupancy_cpus)
    cpus = {
        str(cpu): {
            "scheduled_ns": scheduled_durations(scheduled[cpu], window),
            "softirq": {
                **softirq_durations(softirq[cpu], window),
                "trace_unpaired_entries": len(irq_stack[cpu]),
                "trace_unpaired_exits": unpaired_exits[cpu],
            },
        }
        for cpu in sorted(occupancy_cpus)
    }
    poller_waits = []
    for tid, task in tasks.items():
        observed = by_tid[tid].longest_ready_wait
        if task["role"] != "rtpengine" or task["comm"] != "poller" or observed is None:
            continue
        start, end, dispatch_cpu, clipped = observed
        pinned_cpu = task.get("pinned_cpu")
        wait = {
            "host_tid": tid, "ng_port": task.get("ng_port"),
            "window_monotonic_ns": (start, end), "window_clipped": clipped,
            "dispatch_cpu": dispatch_cpu, "pinned_cpu": pinned_cpu,
        }
        if pinned_cpu in occupancy_cpus:
            wait["scheduled_ns"] = scheduled_durations(scheduled[pinned_cpu], (start, end))
            wait["untracked_tid_scheduled_ns"] = untracked_tid_durations(scheduled[pinned_cpu], (start, end))
            wait["softirq"] = softirq_durations(softirq[pinned_cpu], (start, end))
        poller_waits.append(wait)
    return {"cpus": cpus, "poller_longest_waits": poller_waits}


def analyze(lines, meta, bridge, *, ready_intervals_ng_port=None):
    if meta.get("clock", "mono") != "mono":
        raise ValueError("ftrace sem relógio monotônico comum")
    tasks = checked_tasks(meta["tasks"])
    cpus = checked_cpus(meta["overruns"])
    occupancy_cpus = set()
    if "occupancy_cpus" in meta:
        scope = meta["occupancy_cpus"]
        if not isinstance(scope, list) or not scope:
            raise ValueError("escopo de ocupação de CPU inválido")
        occupancy_cpus = {integer(cpu, "CPU de ocupação") for cpu in scope}
        if len(occupancy_cpus) != len(scope) or not occupancy_cpus <= cpus:
            raise ValueError("escopo de ocupação sem contadores de CPU confiáveis")
        if any(task.get("role") not in ("opensips", "rtpengine") for task in tasks.values()):
            raise ValueError("papel da tarefa ausente ou inválido para auditoria de ocupação")
        for task in tasks.values():
            if "pinned_cpu" in task and integer(task["pinned_cpu"], "afinidade fixa") not in cpus:
                raise ValueError("afinidade fixa fora do escopo de CPUs observado")
    trace_start = integer(meta["tracing_start_ns"], "tracing_start_ns")
    trace_end = integer(meta["tracing_end_ns"], "tracing_end_ns", trace_start + 1)
    cost = integer(meta["collector_cpu_ns"], "collector_cpu_ns")
    wall, window, uncertainty = clock_window(meta["anchors"], bridge, trace_start, trace_end)
    events = read_events(lines, tasks, cpus, trace_start, trace_end, occupancy_cpus)
    by_tid = {
        tid: TaskTrace(window, collect_ready_intervals=(
            ready_intervals_ng_port is not None and task.get("ng_port") == ready_intervals_ng_port
            and task.get("role") == "rtpengine"
        ))
        for tid, task in tasks.items()
    }
    event_counts = Counter()
    for event in events:
        if event.out in by_tid:
            by_tid[event.out].switch_out(event.at, event.cpu, event.state)
            event_counts[event.out] += 1
        if event.next in by_tid:
            by_tid[event.next].switch_in(event.at, event.cpu)
            event_counts[event.next] += 1
        if event.wake in by_tid:
            by_tid[event.wake].wake(event.at)
            event_counts[event.wake] += 1
    rows = [{**task, "events": event_counts[tid], **by_tid[tid].report()} for tid, task in tasks.items()]
    if not any(row["dispatches"] for row in rows) or not any(row["running"]["total_ns"] for row in rows):
        raise ValueError("trace sem execução RTPengine observada na janela")
    report = {
        "status": "PASS",
        "window_host_realtime_ns": wall,
        "window_host_monotonic_ns": window,
        "window_boundary_uncertainty_ns": uncertainty,
        "trace_duration_ns": trace_end - trace_start,
        "trace_events": len(events),
        "collector_cpu_ns": cost,
        "collector_cpu_pct_one_core": round(100 * cost / (trace_end - trace_start), 4),
        "tasks": rows,
    }
    if occupancy_cpus:
        report["cpu_occupancy"] = occupancy_report(events, tasks, by_tid, occupancy_cpus, window)
    if ready_intervals_ng_port is not None:
        report["ready_intervals"] = {
            "ng_port": ready_intervals_ng_port,
            "by_host_tid": {str(tid): task.ready_intervals for tid, task in by_tid.items()
                            if task.ready_intervals is not None},
        }
    return report


def load_bridge_window(root):
    try:
        return json.loads((root / "audit.json").read_text(), parse_float=Decimal), "audit.json"
    except FileNotFoundError:
        from audit_virtio_bridge import verify_load

        (start, end), _, _ = verify_load(root, root / "host.pcap")
        return {"host_window_start": start, "host_window_end": end}, "sip"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    root = parser.parse_args().run
    try:
        meta = json.loads((root / "rtp-sched-meta.json").read_text())
        bridge, source = load_bridge_window(root)
        with (root / "rtp-sched-trace.txt").open() as lines:
            report = analyze(lines, meta, bridge)
    except (OSError, ValueError, KeyError, TypeError, DecimalException) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps({**report, "window_source": source}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
