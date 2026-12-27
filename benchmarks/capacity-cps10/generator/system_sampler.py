"""Amostragem de sistema para a campanha CAPS 10 (Linux /proc, sem dependências externas)."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Iterable

import ng

PROC_NAMES = ("opensips", "rtpengine", "sipp", "tcpdump", "tshark")
SBC_SERVICE_NAMES = ("cdr-spool", "node-agent", "management-api")
PROCFS = Path("/proc")
CGROUP_FS = Path("/sys/fs/cgroup")
PROCESS_MEMORY_FIELDS = ("pss_bytes", "private_bytes", "shared_bytes")
CPU_FIELDS = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal", "guest", "guest_nice")
UDP_FIELDS = ("InDatagrams", "NoPorts", "InErrors", "OutDatagrams", "RcvbufErrors", "SndbufErrors", "InCsumErrors")
NG_CURRENT_FIELDS = (
    "sessionsown", "sessionsforeign", "sessionstotal", "transcodedmedia", "packetrate_user", "byterate_user",
    "errorrate_user", "packetrate", "byterate", "errorrate", "media_userspace", "media_kernel", "media_mixed",
)
NG_TOTAL_FIELDS = (
    "managedsessions", "rejectedsessions", "timeoutsessions", "silenttimeoutsessions", "finaltimeoutsessions",
    "offertimeoutsessions", "regularterminatedsessions", "forcedterminatedsessions",
    "relayedpackets_user", "relayedpacketerrors_user", "relayedbytes_user",
    "relayedpackets", "relayedpacketerrors", "relayedbytes",
    "zerowaystreams", "onewaystreams", "totalcallsduration",
)


def _read_cpu_times() -> dict[str, list[int]]:
    result: dict[str, list[int]] = {}
    for line in Path("/proc/stat").read_text().splitlines():
        if not line.startswith("cpu"):
            continue
        parts = line.split()
        name = parts[0]
        if name == "cpu" or name[3:].isdigit():
            values = [int(x) for x in parts[1:]]
            if len(values) < 1 + len(CPU_FIELDS):
                values += [0] * (1 + len(CPU_FIELDS) - len(values))
            key = "cpu" if name == "cpu" else name[3:]
            result[key] = values[:1 + len(CPU_FIELDS)]
    return result


def _read_meminfo() -> dict[str, int]:
    result: dict[str, int] = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            result[key] = int(parts[0])
            if len(parts) > 1 and parts[1] == "kB":
                result[key] *= 1024
    return result


def _read_udp() -> dict[str, int]:
    lines = Path("/proc/net/snmp").read_text().splitlines()
    result: dict[str, int] = {}
    for i, line in enumerate(lines):
        if line.startswith("Udp: InDatagrams") and i + 1 < len(lines):
            keys = line.split()[1:]
            values = [int(x) for x in lines[i + 1].split()[1:]]
            result = dict(zip(keys, values))
            break
    return {key: result.get(key, 0) for key in UDP_FIELDS}


def _read_net_dev() -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for line in Path("/proc/net/dev").read_text().splitlines()[2:]:
        iface, sep, rest = line.partition(":")
        if not sep:
            continue
        values = [int(x) for x in rest.split()]
        if len(values) < 16:
            continue
        result[iface.strip()] = {
            "rx_bytes": values[0], "rx_packets": values[1], "rx_errs": values[2], "rx_drop": values[3],
            "tx_bytes": values[8], "tx_packets": values[9], "tx_errs": values[10], "tx_drop": values[11],
        }
    return result


def _read_frequencies() -> dict[str, float]:
    current = None
    result: dict[str, float] = {}
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("processor"):
            current = line.split(":", 1)[1].strip()
        elif line.startswith("cpu MHz") and current is not None:
            try:
                result[current] = round(float(line.split(":", 1)[1].strip()), 3)
            except ValueError:
                pass
    return result


def _read_counter_file(path: Path) -> dict[str, int]:
    result: dict[str, int] = {}
    for line in (_read_optional(path) or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            result[parts[0]] = int(parts[1])
    return result


def _read_optional(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _pid_stat(pid: int) -> list[str] | None:
    stat = _read_optional(PROCFS / str(pid) / "stat")
    if stat is None:
        return None
    # O comm entre parênteses pode conter espaços e parênteses.
    fields = stat.rpartition(") ")[2].split()
    return fields if len(fields) >= 20 else None


def process_start_ticks(pid: int) -> int | None:
    fields = _pid_stat(pid)
    return int(fields[19]) if fields else None


def _process_memory(path: Path) -> dict[str, int]:
    values = {}
    for line in (_read_optional(path) or "").splitlines():
        key, _, data = line.partition(":")
        fields = data.split()
        if len(fields) == 2 and fields[0].isdigit() and fields[1] == "kB":
            values[key] = int(fields[0]) * 1024
    result = {}
    if "Pss" in values:
        result["pss_bytes"] = values["Pss"]
    for label, name in (("Private", "private_bytes"), ("Shared", "shared_bytes")):
        clean, dirty = f"{label}_Clean", f"{label}_Dirty"
        if clean in values and dirty in values:
            result[name] = values[clean] + values[dirty]
    return result


def _process_cgroup(base: Path) -> str | None:
    for line in (_read_optional(base / "cgroup") or "").splitlines():
        if line.startswith("0::/"):
            path = line[3:]
            if ".." not in Path(path).parts:
                return path
    return None


def _scoped_cgroups(processes: list[dict[str, Any]]) -> dict[str, Any]:
    # O cgroup pode conter também outros processos. Estes contadores têm o
    # escopo do cgroup real, enquanto CPU e memória do SBC usam o escopo por PID.
    result = {}
    for group in sorted({proc["cgroup_v2"] for proc in processes if proc.get("cgroup_v2")}):
        base = CGROUP_FS / group.lstrip("/")
        cpu_max = _read_optional(base / "cpu.max")
        cpuset = _read_optional(base / "cpuset.cpus.effective")
        current = _read_optional(base / "memory.current")
        result[group] = {
            "cpu_max": cpu_max,
            "cpuset_cpus_effective": cpuset,
            "cpu_stat": _read_counter_file(base / "cpu.stat"),
            "memory_current_bytes": int(current) if current is not None and current.isdigit() else None,
            "memory_events": _read_counter_file(base / "memory.events"),
        }
    return result


def _proc_info(pid: int, expected_start: int | None = None, *,
               extended_memory: bool = False, scoped: bool = False) -> dict[str, Any] | None:
    base = PROCFS / str(pid)
    try:
        fields = _pid_stat(pid)
        if not fields or (expected_start is not None and int(fields[19]) != expected_start):
            return None
        start_ticks = int(fields[19])
        comm = (base / "comm").read_text().strip()
        if comm not in PROC_NAMES and (not scoped or comm not in SBC_SERVICE_NAMES):
            return None
        cmdline = (base / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
        ticks = int(fields[11]) + int(fields[12])
        status = (base / "status").read_text().splitlines()
        info: dict[str, Any] = {
            "pid": pid, "comm": comm, "cmdline": cmdline[:200], "start_ticks": start_ticks,
            "cpu_ticks": ticks, "rss_bytes": 0, "vm_hwm_bytes": 0, "threads": 0, "fds": 0,
        }
        for line in status:
            key, _, value = line.partition(":")
            if key in ("VmRSS", "VmHWM"):
                parts = value.split()
                if parts:
                    info["rss_bytes" if key == "VmRSS" else "vm_hwm_bytes"] = int(parts[0]) * 1024
            elif key == "Threads":
                info["threads"] = int(value.strip())
            elif scoped and key == "Cpus_allowed_list":
                info["cpus_allowed_list"] = value.strip()
        try:
            info["fds"] = len(os.listdir(base / "fd"))
        except OSError:
            pass
        if scoped:
            info["cgroup_v2"] = _process_cgroup(base)
        if extended_memory:
            info.update(_process_memory(base / "smaps_rollup"))
        if scoped and process_start_ticks(pid) != start_ticks:
            return None
        return info
    except (OSError, ValueError, IndexError, ProcessLookupError):
        return None


def _scope_owners(pids: list[int], roots: dict[int, int]) -> dict[int, tuple[int, int]]:
    # ppid, sid e starttime vêm do mesmo read de /proc/<pid>/stat.
    table = {}
    for pid in pids:
        fields = _pid_stat(pid)
        if fields:
            table[pid] = (int(fields[1]), int(fields[3]), int(fields[19]))
    verified = {pid for pid, start in roots.items() if pid in table and start == table[pid][2]}
    owners = {}
    for pid, (_, sid, start) in table.items():
        ancestor = pid
        visited = set()
        while ancestor in table and ancestor not in visited:
            if ancestor in verified:
                owners[pid] = ancestor, start
                break
            visited.add(ancestor)
            parent = table[ancestor][0]
            # Um PPID cujo PID já foi reutilizado não é um ancestral.
            if parent not in table or table[parent][2] > table[ancestor][2]:
                break
            ancestor = parent
        if pid not in owners and sid in verified and table[sid][1] == sid and table[sid][2] <= start:
            # Mantém um descendente reparentado na sessão dedicada enquanto
            # seu líder registrado ainda existir com a mesma identidade.
            owners[pid] = sid, start
    return owners


def read_processes(process_roots: dict[int, int] | None = None, *,
                   extended_memory: bool = False) -> list[dict[str, Any]]:
    result = []
    if process_roots is not None and not process_roots:
        return result
    pids = [int(entry.name) for entry in PROCFS.iterdir() if entry.name.isdigit()]
    if process_roots is None:
        for pid in pids:
            if _read_optional(PROCFS / str(pid) / "comm") in PROC_NAMES:
                info = _proc_info(pid, extended_memory=extended_memory)
                if info:
                    result.append(info)
    else:
        roots = process_roots.copy()
        for pid, (root, start) in _scope_owners(pids, roots).items():
            info = _proc_info(pid, start, extended_memory=extended_memory, scoped=True)
            if info:
                info["scope_root_pid"] = root
                info["scope_root_start_ticks"] = roots[root]
                result.append(info)
        live_roots = {pid for pid, start in roots.items() if process_start_ticks(pid) == start}
        result = [proc for proc in result if proc["scope_root_pid"] in live_roots]
    result.sort(key=lambda item: (item["comm"], item["pid"]))
    return result


def _read_proc_stat() -> dict[str, int]:
    result: dict[str, int] = {}
    for line in Path("/proc/stat").read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] in ("ctxt", "processes", "procs_running", "procs_blocked"):
            try:
                result[parts[0]] = int(parts[1])
            except ValueError:
                pass
    return result


def _sipp_tasks(processes: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    observed = {}
    for process in processes:
        if process["comm"] != "sipp" or "scope_root_pid" not in process:
            continue
        pid, start = process["pid"], process["start_ticks"]
        if process_start_ticks(pid) != start:
            continue
        tasks = []
        try:
            for entry in (PROCFS / str(pid) / "task").iterdir():
                if not entry.name.isdecimal():
                    continue
                stat = (_read_optional(entry / "stat") or "").rpartition(") ")[2].split()
                sched = (_read_optional(entry / "schedstat") or "").split()
                if len(stat) < 20 or len(sched) != 3:
                    continue
                status = (_read_optional(entry / "status") or "").splitlines()
                affinity = next((line.partition(":")[2].strip() for line in status
                                 if line.startswith("Cpus_allowed_list:")), None)
                last_stat = (_read_optional(entry / "stat") or "").rpartition(") ")[2].split()
                if len(last_stat) < 20 or last_stat[19] != stat[19]:
                    continue
                tasks.append({"tid": int(entry.name), "start_ticks": int(stat[19]),
                              "cpu_ticks": int(stat[11]) + int(stat[12]),
                              "cpu_ns": int(sched[0]), "run_queue_ns": int(sched[1]),
                              "cpus_allowed_list": affinity})
        except (OSError, ValueError):
            continue
        if process_start_ticks(pid) == start:
            observed[f"{pid}-{start}"] = sorted(tasks, key=lambda task: task["tid"])
    return observed


def _compact_ng(port: int) -> dict[str, Any]:
    stats = ng.statistics(port=port, timeout=0.5)
    current = stats.get("currentstatistics", {}) if isinstance(stats, dict) else {}
    total = stats.get("totalstatistics", {}) if isinstance(stats, dict) else {}
    result: dict[str, Any] = {
        "current": {k: current.get(k) for k in NG_CURRENT_FIELDS if k in current},
        "total": {k: total.get(k) for k in NG_TOTAL_FIELDS if k in total},
        "transcoders": stats.get("transcoders"),
        "voip_metrics": stats.get("voip_metrics"),
        "mos": stats.get("mos"),
    }
    return result


def _aggregate_ng(daemons: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if not daemons or any("error" in row for row in daemons.values()):
        return None
    aggregate = {}
    for section, fields in (("current", NG_CURRENT_FIELDS), ("total", NG_TOTAL_FIELDS)):
        counters = {}
        for field in fields:
            values = [row[section].get(field) for row in daemons.values()]
            if all(type(value) in (int, float) for value in values):
                counters[field] = sum(values)
        aggregate[section] = counters
    return aggregate


def take_sample(cpus: Iterable[int], ng_port: int | None = None, *,
                process_roots: dict[int, int] | None = None,
                extended_memory: bool = False, sipp_tasks: bool = False,
                ng_ports: tuple[int, ...] = ()) -> dict[str, Any]:
    cpu_times = _read_cpu_times()
    cpu_ids = [str(c) for c in cpus]
    selected = {cid: cpu_times[cid] for cid in cpu_ids if cid in cpu_times}
    freq = _read_frequencies()
    load = Path("/proc/loadavg").read_text().split()
    sample: dict[str, Any] = {
        "ts_wall": time.time(),
        "ts_mono": time.monotonic(),
        "cpu_all": cpu_times.get("cpu"),
        "cpu_selected": selected,
        "cpu_freq_mhz": {cid: freq.get(cid) for cid in cpu_ids if cid in freq},
        "proc_stat": _read_proc_stat(),
        "load": {"1": float(load[0]), "5": float(load[1]), "15": float(load[2]),
                 "running": int(load[3].split("/")[0]), "last_pid": int(load[4])},
        "meminfo": _read_meminfo(),
        "net_dev": _read_net_dev(),
        "udp": _read_udp(),
        "processes": read_processes(process_roots, extended_memory=extended_memory),
    }
    if process_roots is None:
        sample["cgroup_cpu"] = _read_counter_file(CGROUP_FS / "cpu.stat")
    else:
        sample["process_scope"] = "pid_start_ticks_tree_session"
        sample["process_memory_sampled"] = extended_memory
        sample["cgroups"] = _scoped_cgroups(sample["processes"])
        if sipp_tasks:
            sample["sipp_tasks"] = _sipp_tasks(sample["processes"])
    if ng_port:
        try:
            sample["ng"] = _compact_ng(ng_port)
        except (OSError, ValueError) as exc:
            sample["ng_error"] = str(exc)
    if ng_ports:
        sample["ng_by_port"] = {}
        for port in ng_ports:
            try:
                sample["ng_by_port"][str(port)] = _compact_ng(port)
            except (OSError, ValueError) as exc:
                sample["ng_by_port"][str(port)] = {"error": str(exc)}
    return sample


class Sampler(threading.Thread):
    def __init__(self, path: Path, cpus: Iterable[int], interval: float = 1.0,
                 ng_port: int | None = None, *, process_roots: dict[int, int] | None = None,
                 process_memory_interval: float = 10.0, sipp_tasks: bool = False,
                 ng_ports: tuple[int, ...] = ()) -> None:
        super().__init__(name="system-sampler", daemon=True)
        self.path = path
        self.cpus = sorted(set(int(c) for c in cpus))
        self.interval = interval
        self.ng_port = ng_port
        self.ng_ports = ng_ports
        if process_memory_interval <= 0:
            raise ValueError("intervalo de memória dos processos deve ser positivo")
        self.process_roots = process_roots
        self.process_memory_interval = process_memory_interval
        self.sipp_tasks = sipp_tasks
        self.stop_event = threading.Event()
        self.samples = 0
        self.errors = 0

    def run(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as out:
            next_at = time.monotonic()
            next_memory_at = next_at
            while not self.stop_event.is_set():
                try:
                    extended_memory = self.process_roots is not None and time.monotonic() >= next_memory_at
                    sample = take_sample(
                        self.cpus, self.ng_port, process_roots=self.process_roots,
                        extended_memory=extended_memory, sipp_tasks=self.sipp_tasks, ng_ports=self.ng_ports)
                    if extended_memory:
                        next_memory_at = time.monotonic() + self.process_memory_interval
                except (OSError, ValueError) as exc:
                    sample = {"ts_wall": time.time(), "ts_mono": time.monotonic(), "error": str(exc)}
                    self.errors += 1
                out.write(json.dumps(sample, separators=(",", ":")) + "\n")
                out.flush()
                self.samples += 1
                next_at += self.interval
                delay = next_at - time.monotonic()
                if delay < 0:
                    next_at = time.monotonic()
                    delay = 0
                self.stop_event.wait(delay)

    def stop(self) -> None:
        self.stop_event.set()
        self.join(timeout=5)


def _delta(a: int | float | None, b: int | float | None) -> float | None:
    if a is None or b is None:
        return None
    return b - a


def _sipp_role(cmdline: str) -> str:
    tokens = cmdline.split()
    for index, token in enumerate(tokens):
        if token == "-sf" and index + 1 < len(tokens):
            name = Path(tokens[index + 1]).name.lower()
            if name.startswith("uac"):
                return "uac"
            if name.startswith("uas"):
                return "uas"
    lower = cmdline.lower()
    if "uac" in lower:
        return "uac"
    if "uas" in lower:
        return "uas"
    return "sipp"


def _transcoder_delta(first: Any, last: Any) -> list[dict[str, Any]]:
    def as_map(value: Any) -> dict[str, dict[str, Any]]:
        if isinstance(value, dict):
            return {str(k): v for k, v in value.items() if isinstance(v, dict)}
        if isinstance(value, list):
            out = {}
            for index, item in enumerate(value):
                if isinstance(item, dict):
                    out[str(item.get("chain") or item.get("codec") or index)] = item
            return out
        return {}
    first_map, last_map = as_map(first), as_map(last)
    if not first_map or not last_map:
        return []
    result = []
    chains = sorted(set(first_map) & set(last_map))
    for chain in chains:
        a, b = first_map.get(chain) or {}, last_map.get(chain) or {}
        if not isinstance(a, dict) or not isinstance(b, dict):
            continue
        entry: dict[str, Any] = {"chain": chain}
        for key in ("num", "packets", "bytes", "samples"):
            av, bv = a.get(key), b.get(key)
            if isinstance(av, (int, float)) and isinstance(bv, (int, float)):
                entry[f"{key}_start"] = av
                entry[f"{key}_end"] = bv
                entry[f"{key}_delta"] = bv - av
        for key in ("packetrate", "byterate", "samplerate"):
            if key in b:
                entry[f"{key}_last"] = b[key]
        result.append(entry)
    return result


def _scope_summary(samples: list[dict[str, Any]], sbc_services: tuple[str, ...] = ()) -> dict[str, Any]:
    if not samples[0].get("process_scope"):
        return {}
    memory: dict[str, Any] = {}
    groups: dict[str, list[dict[str, Any]]] = {}
    deep_samples = [sample for sample in samples if sample.get("process_memory_sampled")]
    for name, process_names in (
        ("sbc", ("rtpengine", "opensips", *sbc_services)), ("rtpengine", ("rtpengine",)),
        ("opensips", ("opensips",)), ("generator", ("sipp",)),
    ):
        observations: dict[str, list[int]] = {key: [] for key in PROCESS_MEMORY_FIELDS}
        for sample in deep_samples:
            processes = [proc for proc in sample["processes"] if proc["comm"] in process_names]
            if {proc["comm"] for proc in processes} != set(process_names):
                continue
            for key, values in observations.items():
                if all(key in proc for proc in processes):
                    values.append(sum(proc[key] for proc in processes))
        memory[name] = {
            key: {"samples": len(values), "first": values[0], "last": values[-1],
                  "peak": max(values), "growth": values[-1] - values[0]}
            for key, values in observations.items() if values
        }
    for sample in samples:
        for group, current in sample.get("cgroups", {}).items():
            groups.setdefault(group, []).append(current)
    cgroups = {}
    for path, observations in groups.items():
        first, last = observations[0], observations[-1]
        peak = max((item["memory_current_bytes"] for item in observations
                    if item["memory_current_bytes"] is not None), default=None)
        event_delta = {key: count - first["memory_events"][key]
                       for key, count in last["memory_events"].items()
                       if key in first["memory_events"] and count >= first["memory_events"][key]}
        cgroups[path] = {"samples": len(observations), "first": first, "last": last,
                         "memory_current_peak_bytes": peak, "memory_events_delta": event_delta}
    return {"process_scope": samples[0]["process_scope"], "process_memory": memory, "cgroups": cgroups}


def _rtpengine_summary(samples, intervals, instances, clk_tck):
    expected = set(instances.values())
    observed = [
        {(proc["pid"], proc["start_ticks"]): proc for proc in sample.get("processes", [])
         if proc["comm"] == "rtpengine"}
        for sample in samples
    ]
    by_sample = dict(zip(map(id, samples), observed))
    unexpected = sorted(set().union(*observed) - expected)
    window_s = sum(dt for _, _, dt in intervals)
    per_port = {}
    for port, identity in sorted(instances.items()):
        processes = [entries[identity] for entries in observed if identity in entries]
        deltas = []
        for previous, current, _ in intervals:
            left = by_sample[id(previous)].get(identity)
            right = by_sample[id(current)].get(identity)
            if left is not None and right is not None:
                change = right["cpu_ticks"] - left["cpu_ticks"]
                if change >= 0:
                    deltas.append(change)
        complete = len(processes) == len(samples) and len(deltas) == len(intervals)
        cpu_s = sum(deltas) / clk_tck
        ng_rows = [sample.get("ng_by_port", {}).get(str(port), {}) for sample in samples]
        sessions = [row.get("current", {}).get("sessionsown") for row in ng_rows]
        sessions = [value for value in sessions if type(value) is int]
        per_port[str(port)] = {
            "pid": identity[0], "start_ticks": identity[1],
            "complete": complete, "samples": len(processes), "intervals": len(deltas),
            "cpu_s_observed": round(cpu_s, 4),
            "cpu_core_avg_pct": round(100.0 * cpu_s / window_s, 3) if complete else None,
            "rss_peak_bytes": max((proc["rss_bytes"] for proc in processes), default=None),
            "ng_sessions_samples": len(sessions),
            "ng_sessions_min": min(sessions, default=None),
            "ng_sessions_max": max(sessions, default=None),
        }
    return {
        "complete": not unexpected and all(row["complete"] for row in per_port.values()),
        "unexpected_processes": [list(identity) for identity in unexpected],
        "ports": per_port,
    }


def summarize(path: Path, sbc_cpus: list[int], gen_cpus: list[int], clk_tck: int = 100,
              window_epoch: tuple[float, float] | None = None, *,
              rtpengine_instances: dict[int, tuple[int, int]] | None = None,
              sbc_services: tuple[str, ...] = ()) -> dict[str, Any]:
    """Calcula deltas entre amostras consecutivas e estatísticas por grupo de processo.

    Quando window_epoch é informado, usa somente o intervalo de medição estável.
    """
    if rtpengine_instances is not None:
        identities = set(rtpengine_instances.values())
        if (not rtpengine_instances or len(identities) != len(rtpengine_instances)
                or any(not 1 <= port <= 65535 for port in rtpengine_instances)
                or any(pid < 1 or start < 1 for pid, start in identities)):
            raise ValueError("informe portas NG e identidades RTPengine distintas")
    samples = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            line = line.strip()
            if line:
                samples.append(json.loads(line))
    if len(samples) < 2:
        return {"valid": False, "reason": "menos de duas amostras", "samples": len(samples)}
    if window_epoch is not None:
        ws, we = window_epoch
        selected_samples = [s for s in samples if "error" not in s and ws <= s.get("ts_wall", 0) <= we]
    else:
        selected_samples = [s for s in samples if "error" not in s]
    if len(selected_samples) < 2:
        return {"valid": False, "reason": "menos de duas amostras na janela", "samples": len(samples),
                "window_samples": len(selected_samples)}
    for sample in selected_samples:
        if aggregate_ng := _aggregate_ng(sample.get("ng_by_port", {})):
            sample["ng"] = aggregate_ng
    totals: dict[str, dict[str, float]] = {
        "all": {"wall_s": 0.0, "cpu_busy_s": 0.0, "user_s": 0.0, "system_s": 0.0, "iowait_s": 0.0,
                "steal_s": 0.0, "idle_s": 0.0, "periods": 0.0},
        "sbc": {"cpu_s": 0.0}, "rtpengine": {"cpu_s": 0.0}, "opensips": {"cpu_s": 0.0},
        "generator": {"cpu_s": 0.0}, "sipp": {"cpu_s": 0.0},
        "sipp_uac": {"cpu_s": 0.0}, "sipp_uas": {"cpu_s": 0.0},
    }
    sbc_names = {"opensips", "rtpengine", *sbc_services}
    service_cpu = dict.fromkeys(sbc_services, 0.0)
    service_intervals = dict.fromkeys(sbc_services, 0)
    service_peak_rss = dict.fromkeys(sbc_services, 0)
    peak: dict[str, Any] = {
        "cpu_busy_pct": 0.0, "cpu_steal_pct": 0.0, "rss_total_bytes": 0,
        "rtpengine_rss_bytes": 0, "opensips_rss_bytes": 0, "sipp_rss_bytes": 0,
        "sipp_rss_total_bytes": 0, "sipp_processes_peak": 0,
        "threads_total": 0, "fds_total": 0, "load1": 0.0, "ng_calls": 0,
        "fds_per_process": 0, "sipp_fds_per_process": 0,
        "threads_per_process": 0, "rss_per_process": 0,
        "cpu_freq_min_mhz": None, "cpu_freq_max_mhz": None,
        "mem_available_min_bytes": None, "swap_used_max_bytes": 0,
    }
    per_cpu_busy: dict[str, list[float]] = {}
    proc_identity: dict[str, set[tuple[int, int]]] = {}
    proc_cpu: dict[tuple[int, int], float] = {}
    proc_meta: dict[tuple[int, int], dict[str, str]] = {}
    ng_series: list[dict[str, Any]] = []
    intervals = []
    for prev, cur in zip(selected_samples, selected_samples[1:]):
        if prev.get("ts_mono") is None or cur.get("ts_mono") is None:
            continue
        dt = cur["ts_mono"] - prev["ts_mono"]
        if dt > 0:
            intervals.append((prev, cur, dt))
    if not intervals:
        return {"valid": False, "reason": "sem intervalos válidos na janela", "samples": len(samples)}
    for prev, cur, dt in intervals:
        pc, cc = prev.get("cpu_selected", {}), cur.get("cpu_selected", {})
        busy_delta = idle_delta = user_d = system_d = iowait_d = steal_d = 0.0
        total_d = 0.0
        for cid, c in cc.items():
            p = pc.get(cid)
            if not p:
                continue
            d = [max(0, c[i] - p[i]) for i in range(min(len(c), len(p)))]
            total = sum(d)
            if total <= 0:
                continue
            total_d += total
            idle = d[3] + d[4]
            idle_delta += idle
            user_d += d[0] + d[1]
            system_d += d[2] + d[5] + d[6]
            iowait_d += d[4]
            steal_d += d[7]
            busy_delta += total - idle
            per_cpu_busy.setdefault(cid, []).append(round(100.0 * (total - idle) / total, 3))
        if total_d > 0:
            busy_pct = 100.0 * busy_delta / total_d
            totals["all"]["wall_s"] += dt
            totals["all"]["cpu_busy_s"] += busy_pct / 100.0 * dt
            totals["all"]["user_s"] += 100.0 * user_d / total_d / 100.0 * dt
            totals["all"]["system_s"] += 100.0 * system_d / total_d / 100.0 * dt
            totals["all"]["iowait_s"] += 100.0 * iowait_d / total_d / 100.0 * dt
            totals["all"]["steal_s"] += 100.0 * steal_d / total_d / 100.0 * dt
            totals["all"]["idle_s"] += 100.0 * idle_delta / total_d / 100.0 * dt
            totals["all"]["periods"] += 1
            peak["cpu_busy_pct"] = max(peak["cpu_busy_pct"], round(busy_pct, 3))
            peak["cpu_steal_pct"] = max(peak["cpu_steal_pct"], round(100.0 * steal_d / total_d, 3))
        mem = cur.get("meminfo", {})
        avail = mem.get("MemAvailable")
        if avail is not None:
            peak["mem_available_min_bytes"] = avail if peak["mem_available_min_bytes"] is None else min(peak["mem_available_min_bytes"], avail)
        swap_used = max(0, mem.get("SwapTotal", 0) - mem.get("SwapFree", 0))
        peak["swap_used_max_bytes"] = max(peak["swap_used_max_bytes"], swap_used)
        peak["load1"] = max(peak["load1"], cur.get("load", {}).get("1", 0))
        prev_procs = {(p["pid"], p["start_ticks"]): p for p in prev.get("processes", [])}
        cur_procs = {(p["pid"], p["start_ticks"]): p for p in cur.get("processes", [])}
        sipp_count = 0
        sipp_rss_total = 0
        for key, p in cur_procs.items():
            proc_identity.setdefault(p["comm"], set()).add(key)
            rss = p.get("rss_bytes", 0)
            fds = p.get("fds", 0)
            peak["fds_per_process"] = max(peak["fds_per_process"], fds)
            peak["threads_per_process"] = max(peak["threads_per_process"], p.get("threads", 0))
            peak["rss_per_process"] = max(peak["rss_per_process"], rss)
            if p["comm"] in service_peak_rss:
                service_peak_rss[p["comm"]] = max(service_peak_rss[p["comm"]], rss)
            if p["comm"] == "rtpengine":
                peak["rtpengine_rss_bytes"] = max(peak["rtpengine_rss_bytes"], rss)
            elif p["comm"] == "opensips":
                peak["opensips_rss_bytes"] = max(peak["opensips_rss_bytes"], rss)
            elif p["comm"] == "sipp":
                sipp_count += 1
                sipp_rss_total += rss
                peak["sipp_fds_per_process"] = max(peak["sipp_fds_per_process"], fds)
                peak["sipp_rss_bytes"] = max(peak["sipp_rss_bytes"], rss)
        peak["sipp_processes_peak"] = max(peak["sipp_processes_peak"], sipp_count)
        peak["sipp_rss_total_bytes"] = max(peak["sipp_rss_total_bytes"], sipp_rss_total)
        if cur_procs:
            peak["rss_total_bytes"] = max(peak["rss_total_bytes"], sum(p["rss_bytes"] for p in cur_procs.values()))
            peak["threads_total"] = max(peak["threads_total"], sum(p["threads"] for p in cur_procs.values()))
            peak["fds_total"] = max(peak["fds_total"], sum(p["fds"] for p in cur_procs.values()))
            sbc_rss = sum(p["rss_bytes"] for p in cur_procs.values() if p["comm"] in sbc_names)
            peak["sbc_rss_bytes"] = max(peak.get("sbc_rss_bytes", 0), sbc_rss)
        for key, p in cur_procs.items():
            if key not in prev_procs:
                continue
            dtick = p["cpu_ticks"] - prev_procs[key]["cpu_ticks"]
            if dtick < 0:
                continue
            cpu_s = dtick / clk_tck
            if p["comm"] == "rtpengine":
                totals["rtpengine"]["cpu_s"] += cpu_s
            elif p["comm"] == "opensips":
                totals["opensips"]["cpu_s"] += cpu_s
            elif p["comm"] == "sipp":
                totals["sipp"]["cpu_s"] += cpu_s
                cmdline = p.get("cmdline", "")
                role = _sipp_role(cmdline)
                proc_cpu[key] = proc_cpu.get(key, 0.0) + cpu_s
                proc_meta[key] = {"comm": p["comm"], "cmdline": cmdline[:200], "role": role}
                if role == "uac":
                    totals["sipp_uac"]["cpu_s"] += cpu_s
                elif role == "uas":
                    totals["sipp_uas"]["cpu_s"] += cpu_s
            if p["comm"] in service_cpu:
                service_cpu[p["comm"]] += cpu_s
                service_intervals[p["comm"]] += 1
            if p["comm"] in sbc_names or p["comm"] == "sipp":
                totals["generator" if p["comm"] == "sipp" else "sbc"]["cpu_s"] += cpu_s
        ng_item = cur.get("ng")
        if isinstance(ng_item, dict):
            current = ng_item.get("current", {})
            ng_series.append({
                "ts_wall": cur["ts_wall"],
                "sessions": current.get("sessionsown"),
                "transcodedmedia": current.get("transcodedmedia"),
                "packetrate": current.get("packetrate"),
                "byterate": current.get("byterate"),
                "errorrate": current.get("errorrate"),
                "media_userspace": current.get("media_userspace"),
                "relayedpackets": (ng_item.get("total") or {}).get("relayedpackets"),
                "relayedbytes": (ng_item.get("total") or {}).get("relayedbytes"),
                "relayedpacketerrors": (ng_item.get("total") or {}).get("relayedpacketerrors"),
                "transcoders": ng_item.get("transcoders"),
                "voip_metrics": ng_item.get("voip_metrics"),
            })
            if current.get("sessionsown") is not None:
                peak["ng_calls"] = max(peak["ng_calls"], current["sessionsown"])
    wall = totals["all"]["wall_s"]
    if wall <= 0.0:
        return {"valid": False, "reason": "sem dados de CPU selecionados na janela",
                "samples": len(samples), "window_samples": len(selected_samples), "intervals": len(intervals)}
    sipp_proc_rates = {
        key: 100.0 * cpu_s / wall
        for key, cpu_s in proc_cpu.items()
        if proc_meta.get(key, {}).get("comm") == "sipp"
    }
    sipp_max_proc_key = max(sipp_proc_rates, key=sipp_proc_rates.get) if sipp_proc_rates else None
    sipp_max_proc_core = round(sipp_proc_rates[sipp_max_proc_key], 3) if sipp_max_proc_key else None
    sipp_max_proc_meta = proc_meta.get(sipp_max_proc_key, {}) if sipp_max_proc_key else {}
    n_all = max(1, len(set(sbc_cpus) | set(gen_cpus)))
    n_sbc = max(1, len(set(sbc_cpus)))
    n_gen = max(1, len(set(gen_cpus)))
    fallback_max_proc = max(
        100.0 * totals["sipp_uac"]["cpu_s"] / wall,
        100.0 * totals["sipp_uas"]["cpu_s"] / wall,
    ) if (totals["sipp_uac"]["cpu_s"] or totals["sipp_uas"]["cpu_s"]) else 100.0 * totals["sipp"]["cpu_s"] / wall
    cpu_summary = {
        "cpus_allowed": sorted(set(sbc_cpus) | set(gen_cpus)),
        "cpus_sbc": sorted(set(sbc_cpus)),
        "cpus_generator": sorted(set(gen_cpus)),
        "allocated_wall_s": round(wall, 3),
        "host_selected_avg_busy_pct": round(100.0 * totals["all"]["cpu_busy_s"] / wall, 3),
        "host_selected_avg_user_pct": round(100.0 * totals["all"]["user_s"] / wall, 3),
        "host_selected_avg_system_pct": round(100.0 * totals["all"]["system_s"] / wall, 3),
        "host_selected_avg_iowait_pct": round(100.0 * totals["all"]["iowait_s"] / wall, 3),
        "host_selected_avg_steal_pct": round(100.0 * totals["all"]["steal_s"] / wall, 3),
        "peak_busy_pct": peak["cpu_busy_pct"],
        "peak_steal_pct": peak["cpu_steal_pct"],
        "per_cpu_busy_avg_pct": {cid: round(sum(v) / len(v), 3) for cid, v in sorted(per_cpu_busy.items(), key=lambda kv: int(kv[0]))},
        "sbc_process_cpu_avg_pct_of_allocated": round(100.0 * totals["sbc"]["cpu_s"] / (wall * n_sbc), 3),
        "sbc_process_cpu_s": round(totals["sbc"]["cpu_s"], 4),
        "rtpengine_process_cpu_avg_pct_of_allocated": round(100.0 * totals["rtpengine"]["cpu_s"] / (wall * n_sbc), 3),
        "rtpengine_process_core_avg_pct": round(100.0 * totals["rtpengine"]["cpu_s"] / wall, 3),
        "rtpengine_process_cpu_s": round(totals["rtpengine"]["cpu_s"], 4),
        "opensips_process_cpu_avg_pct_of_allocated": round(100.0 * totals["opensips"]["cpu_s"] / (wall * n_sbc), 3),
        "opensips_process_core_avg_pct": round(100.0 * totals["opensips"]["cpu_s"] / wall, 3),
        "opensips_process_cpu_s": round(totals["opensips"]["cpu_s"], 4),
        "generator_process_cpu_avg_pct_of_allocated": round(100.0 * totals["generator"]["cpu_s"] / (wall * n_gen), 3),
        "sipp_process_cpu_s": round(totals["sipp"]["cpu_s"], 4),
        "sipp_single_core_avg_pct": round(100.0 * totals["sipp"]["cpu_s"] / wall, 3),
        "sipp_uac_core_avg_pct": round(100.0 * totals["sipp_uac"]["cpu_s"] / wall, 3),
        "sipp_uas_core_avg_pct": round(100.0 * totals["sipp_uas"]["cpu_s"] / wall, 3),
        "sipp_processes_peak": peak["sipp_processes_peak"],
        "sipp_process_count": len(proc_identity.get("sipp", set())),
        "sipp_process_core_avg_pct": {
            f"{key[0]}-{key[1]}": round(rate, 3)
            for key, rate in sorted(sipp_proc_rates.items(), key=lambda item: -item[1])
        },
        "sipp_max_process_core_avg_pct": sipp_max_proc_core if sipp_max_proc_core is not None else round(fallback_max_proc, 3),
        "sipp_max_process_pid": sipp_max_proc_key[0] if sipp_max_proc_key else None,
        "sipp_max_process_cmdline": sipp_max_proc_meta.get("cmdline"),
        "sbc_processes_observed": bool(proc_identity.get("opensips") and proc_identity.get("rtpengine")),
        "process_pids": {name: [list(x) for x in sorted(ids)] for name, ids in sorted(proc_identity.items())},
    }
    first = selected_samples[0]
    last = selected_samples[-1]
    dt_all = max(1e-9, last["ts_mono"] - first["ts_mono"])
    network = {}
    for key in ("lo",):
        a = first.get("net_dev", {}).get(key, {})
        b = last.get("net_dev", {}).get(key, {})
        network[key] = {
            "rx_bytes": b.get("rx_bytes", 0) - a.get("rx_bytes", 0),
            "tx_bytes": b.get("tx_bytes", 0) - a.get("tx_bytes", 0),
            "rx_packets": b.get("rx_packets", 0) - a.get("rx_packets", 0),
            "tx_packets": b.get("tx_packets", 0) - a.get("tx_packets", 0),
            "rx_errs": b.get("rx_errs", 0) - a.get("rx_errs", 0),
            "tx_errs": b.get("tx_errs", 0) - a.get("tx_errs", 0),
            "rx_drop": b.get("rx_drop", 0) - a.get("rx_drop", 0),
            "tx_drop": b.get("tx_drop", 0) - a.get("tx_drop", 0),
            "rx_bytes_per_s": round((b.get("rx_bytes", 0) - a.get("rx_bytes", 0)) / dt_all, 2),
            "tx_bytes_per_s": round((b.get("tx_bytes", 0) - a.get("tx_bytes", 0)) / dt_all, 2),
        }
    udp = {k: last.get("udp", {}).get(k, 0) - first.get("udp", {}).get(k, 0) for k in UDP_FIELDS}
    ps_first = first.get("proc_stat", {})
    ps_last = last.get("proc_stat", {})
    context = {
        "ctxt_delta": ps_last.get("ctxt", 0) - ps_first.get("ctxt", 0),
        "ctxt_per_s": round((ps_last.get("ctxt", 0) - ps_first.get("ctxt", 0)) / dt_all, 3),
        "processes_created_delta": ps_last.get("processes", 0) - ps_first.get("processes", 0),
        "procs_running_peak": max((s.get("proc_stat", {}).get("procs_running", 0) for s in selected_samples), default=0),
        "procs_blocked_peak": max((s.get("proc_stat", {}).get("procs_blocked", 0) for s in selected_samples), default=0),
        "mem_total_bytes": first.get("meminfo", {}).get("MemTotal"),
        "swap_total_bytes": first.get("meminfo", {}).get("SwapTotal"),
    }
    freqs = [v for s in selected_samples for v in (s.get("cpu_freq_mhz") or {}).values() if v]
    if freqs:
        peak["cpu_freq_min_mhz"] = min(freqs)
        peak["cpu_freq_max_mhz"] = max(freqs)
    transcoders_first = ng_series[0].get("transcoders") if ng_series else None
    transcoders_last = ng_series[-1].get("transcoders") if ng_series else None
    ng_total_first = next((s.get("ng", {}).get("total") for s in selected_samples if isinstance(s.get("ng"), dict)), None)
    ng_total_last = next((s.get("ng", {}).get("total") for s in reversed(selected_samples) if isinstance(s.get("ng"), dict)), None)
    ng_total_delta = {}
    if isinstance(ng_total_first, dict) and isinstance(ng_total_last, dict):
        for key in ("relayedpackets", "relayedbytes", "relayedpacketerrors", "managedsessions",
                    "rejectedsessions", "timeoutsessions", "silenttimeoutsessions", "finaltimeoutsessions",
                    "offertimeoutsessions", "regularterminatedsessions", "forcedterminatedsessions"):
            a, b = ng_total_first.get(key), ng_total_last.get(key)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                ng_total_delta[key] = b - a
    ng_max = {
        "sessions_min": min((s["sessions"] for s in ng_series if s["sessions"] is not None), default=None),
        "sessions_max": max((s.get("sessions") or 0 for s in ng_series), default=0),
        "transcodedmedia_max": max((s.get("transcodedmedia") or 0 for s in ng_series), default=0),
        "packetrate_max": max((s.get("packetrate") or 0 for s in ng_series), default=0),
        "byterate_max": max((s.get("byterate") or 0 for s in ng_series), default=0),
        "media_userspace_max": max((s.get("media_userspace") or 0 for s in ng_series), default=0),
    }
    voip = ng_series[-1].get("voip_metrics") if ng_series else None
    sbc_rss_first = next((sum(p["rss_bytes"] for p in s.get("processes", []) if p["comm"] in sbc_names)
                          for s in selected_samples), 0)
    sbc_rss_last = sum(p["rss_bytes"] for p in selected_samples[-1].get("processes", []) if p["comm"] in sbc_names)
    instance_summary = {}
    if rtpengine_instances is not None:
        instance_summary["rtpengine_instances"] = _rtpengine_summary(
            selected_samples, intervals, rtpengine_instances, clk_tck)
    services_observed = all(len(proc_identity.get(name, ())) == 1 and service_intervals[name] == len(intervals)
                            for name in sbc_services)
    if sbc_services:
        instance_summary["sbc_services"] = {
            name: {"processes": len(proc_identity.get(name, ())), "cpu_s": round(service_cpu[name], 6),
                   "intervals": service_intervals[name],
                   "rss_peak_bytes": service_peak_rss[name]}
            for name in sbc_services
        }
    return {
        "valid": len(intervals) >= 2 and services_observed
                 and instance_summary.get("rtpengine_instances", {}).get("complete", True),
        "context": context,
        "ng_transcoders_last": transcoders_last,
        "ng_total_delta": ng_total_delta,
        "ng_max": ng_max,
        "ng_transcoder_delta": _transcoder_delta(transcoders_first, transcoders_last),
        "voip_metrics_last": voip,
        "samples": len(samples),
        "window_samples": len(selected_samples),
        "intervals": len(intervals),
        "cpu": cpu_summary,
        "peak": peak,
        "network_lo": network,
        "udp_delta": udp,
        "ng_intervals": len(ng_series),
        "ng_calls_peak": peak["ng_calls"],
        "total_rss_peak_bytes": peak["rss_total_bytes"],
        "sbc_rss_peak_bytes": peak.get("sbc_rss_bytes", 0),
        "sbc_rss_first_bytes": sbc_rss_first,
        "sbc_rss_last_bytes": sbc_rss_last,
        "sbc_rss_growth_bytes": sbc_rss_last - sbc_rss_first,
        "threads_peak": peak["threads_total"],
        "threads_peak_per_process": peak["threads_per_process"],
        "fds_peak": peak["fds_total"],
        "fds_peak_per_process": peak["fds_per_process"],
        "sipp_fds_peak_per_process": peak["sipp_fds_per_process"],
        "sipp_processes_peak": peak["sipp_processes_peak"],
        "sipp_rss_total_peak_bytes": peak["sipp_rss_total_bytes"],
        "mem_available_min_bytes": peak["mem_available_min_bytes"],
        "swap_used_max_bytes": peak["swap_used_max_bytes"],
        "load1_peak": peak["load1"],
        "cpu_freq_min_mhz": peak["cpu_freq_min_mhz"],
        "cpu_freq_max_mhz": peak["cpu_freq_max_mhz"],
        **instance_summary,
        **_scope_summary(selected_samples, sbc_services),
    }
