"""Resuma a telemetria Linux coletada durante a janela estável SIP."""

import argparse
from collections import defaultdict
import json
from math import isfinite
from pathlib import Path
from statistics import median


SECOND = 1_000_000_000
MAX_EDGE_NS = 1_500_000_000
MAX_GAP_NS = 3 * SECOND
# The raw sampler also stores one full kernel table per tick. The independent
# kernel validator reads those tables, while this summary only needs these fields.
SUMMARY_FIELDS = {
    "utc_ns", "monotonic_ns", "cgroup", "cpus", "frequency_mhz", "net_dev", "udp",
    "socket_limits", "clock_ticks_per_second", "page_size_bytes", "processes", "workers",
}
NET_FIELDS = (
    "rx_bytes", "rx_packets", "rx_errors", "rx_dropped", "rx_fifo", "rx_frame",
    "rx_compressed", "rx_multicast", "tx_bytes", "tx_packets", "tx_errors",
    "tx_dropped", "tx_fifo", "tx_collisions", "tx_carrier", "tx_compressed",
)


def select_samples(samples, start, end):
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise ValueError("janela UTC inválida")
    previous_utc = previous_mono = -1
    selected = []
    for sample in samples:
        utc, mono = sample["utc_ns"], sample["monotonic_ns"]
        if type(utc) is not int or type(mono) is not int or utc <= previous_utc or mono <= previous_mono:
            raise ValueError("relógio UTC ou monotônico deixou de avançar")
        previous_utc, previous_mono = utc, mono
        if start <= utc <= end:
            selected.append({key: value for key, value in sample.items() if key in SUMMARY_FIELDS})
    if len(selected) < 2:
        raise ValueError("menos de duas amostras dentro da janela SIP")
    left = selected[0]["utc_ns"] - start
    right = end - selected[-1]["utc_ns"]
    if max(left, right) > MAX_EDGE_NS:
        raise ValueError("falta de amostra próxima a uma das bordas da janela")
    adjacent = list(zip(selected, selected[1:]))
    gaps = [b["monotonic_ns"] - a["monotonic_ns"] for a, b in adjacent]
    utc_gaps = [b["utc_ns"] - a["utc_ns"] for a, b in adjacent]
    if max(*gaps, *utc_gaps) > MAX_GAP_NS:
        raise ValueError("hiato superior a 3 s")
    return selected, {
        "amostras": len(selected),
        "inicio_utc_ns": selected[0]["utc_ns"],
        "fim_utc_ns": selected[-1]["utc_ns"],
        "margem_inicial_s": left / SECOND,
        "margem_final_s": right / SECOND,
        "intervalo_monotonico_s": (selected[-1]["monotonic_ns"] - selected[0]["monotonic_ns"]) / SECOND,
        "maior_hiato_monotonico_s": max(gaps) / SECOND,
        "maior_desvio_utc_vs_monotonico_s": max(
            abs(utc - mono) for utc, mono in zip(utc_gaps, gaps)
        ) / SECOND,
    }


def counters(text):
    return None if text is None else {name: int(value) for name, value in map(str.split, text.splitlines())}


def delta(rows, label):
    """Cheque toda a sequência para que um reset não se esconda nos extremos."""
    if any(row is None for row in rows):
        return None
    baseline = rows[0]
    for previous, current in zip(rows, rows[1:]):
        if previous.keys() != current.keys():
            raise ValueError(f"conjunto de contadores mudou em {label}")
        if any(current[key] < previous[key] for key in previous):
            raise ValueError(f"reset de contador em {label}")
    if any(value < 0 for value in baseline.values()):
        raise ValueError(f"contador negativo em {label}")
    return {key: rows[-1][key] - value for key, value in baseline.items()}


def gauge(values):
    if any(value is None for value in values):
        return None
    values = list(map(int, values))
    return {"inicio": values[0], "fim": values[-1], "maximo_amostrado": max(values)}


def parse_cpuset(text):
    if not text or not text.strip():
        return None
    allowed = set()
    for part in text.strip().split(","):
        first, sep, last = part.partition("-")
        low, high = int(first), int(last) if sep else int(first)
        if not 0 <= low <= high:
            raise ValueError("faixa inválida no cpuset efetivo")
        allowed.update(range(low, high + 1))
    return allowed


def cpu_limit(cgroups):
    limits, cpus = [], []
    for row in cgroups:
        raw = row.get("cpu.max")
        if raw is None:
            limits.append(None)
        else:
            quota, period = raw.split()
            period = int(period)
            quota = None if quota == "max" else int(quota)
            if period <= 0 or (quota is not None and quota <= 0):
                raise ValueError("quota inválida no cpu.max")
            limits.append((quota, period))
        cpus.append(parse_cpuset(row.get("cpuset.cpus.effective")))
    if any(value != limits[0] for value in limits) or any(value != cpus[0] for value in cpus):
        raise ValueError("quota ou cpuset efetivo mudou na janela")
    quota, period = limits[0] if limits[0] is not None else (None, None)
    count = len(cpus[0]) if cpus[0] is not None else None
    quota_cores = quota / period if quota is not None else None
    bounds = [value for value in (count, quota_cores) if value is not None]
    return {
        "cpu_max_observado": limits[0] is not None,
        "quota_us": quota,
        "periodo_us": period,
        "quota_em_nucleos": quota_cores,
        "cpus_efetivas": sorted(cpus[0]) if cpus[0] is not None else None,
        "teto_local_em_nucleos": min(bounds) if bounds else None,
    }


def io_summary(groups):
    snapshots = []
    for row in groups:
        raw = row.get("io.stat")
        if raw is None:
            return None
        snapshot = {}
        for line in raw.splitlines():
            device, *fields = line.split()
            if not fields:
                # Uma linha sem contadores permite identificar o dispositivo, mas não medir I/O.
                return None
            snapshot[device] = {key: int(value) for key, value in (item.split("=") for item in fields)}
        snapshots.append(snapshot)
    total = defaultdict(int)
    for device in set().union(*snapshots):
        first = next(row[device] for row in snapshots if device in row)
        zeros = dict.fromkeys(first, 0)
        device_delta = delta([row.get(device, zeros) for row in snapshots], "io.stat")
        for key, value in device_delta.items():
            total[key] += value
    return dict(total)


def cgroup_summary(samples, seconds):
    groups = [sample["cgroup"] for sample in samples]
    cpu = delta([counters(row.get("cpu.stat")) for row in groups], "cpu.stat")
    if cpu is None or "usage_usec" not in cpu:
        raise ValueError("cpu.stat sem uso do cgroup para toda a janela")
    limit = cpu_limit(groups)
    cores = cpu["usage_usec"] / 1_000_000 / seconds
    memory = [counters(row.get("memory.stat")) or {} for row in groups]
    return {
        "cpu": {
            "equivalentes_de_nucleo": cores,
            "uso_percentual_do_teto_local": (
                100 * cores / limit["teto_local_em_nucleos"] if limit["teto_local_em_nucleos"] else None
            ),
            "delta_cpu_stat": cpu,
            "limite": limit,
        },
        "io_delta": io_summary(groups),
        "processos_limite": {
            "amostragem": gauge([row.get("pids.current") for row in groups]),
            "teto": groups[0].get("pids.max", "").strip() if groups[0].get("pids.max") else None,
        },
        "memoria": {
            "limite_bytes": int(groups[0]["memory.max"].strip())
                if (groups[0].get("memory.max") or "").strip().isdigit() else None,
            "bytes": gauge([row.get("memory.current") for row in groups]),
            "pico_historico_cgroup_bytes": gauge([row.get("memory.peak") for row in groups]),
            "swap_bytes": gauge([row.get("memory.swap.current") for row in groups]),
            "anon_bytes": gauge([row.get("anon") for row in memory]),
            "file_bytes": gauge([row.get("file") for row in memory]),
            "delta_eventos": delta([counters(row.get("memory.events")) for row in groups], "memory.events"),
        },
    }


def cpu_summary(samples):
    rows = [sample["cpus"] for sample in samples]
    names = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")

    def named(ticks):
        if len(ticks) < len(names):
            raise ValueError("/proc/stat sem os oito campos de CPU esperados")
        return dict(zip(names, ticks))

    if any(row.keys() != rows[0].keys() for row in rows):
        raise ValueError("lista de CPUs do sistema mudou na janela")
    summary = {}
    for cpu in sorted(rows[0]):
        ticks = delta([named(row[cpu]) for row in rows], "/proc/stat")
        total = sum(ticks.values())
        busy = total - ticks["idle"] - ticks["iowait"] - ticks["steal"]
        summary[cpu] = {
            "execucao_pct": 100 * busy / total if total else None,
            "steal_pct": 100 * ticks["steal"] / total if total else None,
            "iowait_pct": 100 * ticks["iowait"] / total if total else None,
            "delta_ticks": ticks,
        }
    frequencies = [
        value for sample in samples for value in sample.get("frequency_mhz", ())
        if type(value) in (int, float) and isfinite(value) and value > 0
    ]
    return {
        "total": summary.pop("cpu", None),
        "por_cpu": summary,
        "frequencia_mediana_mhz": median(frequencies) if frequencies else None,
        "leituras_frequencia": len(frequencies),
    }


def network_rows(lines):
    rows = {}
    for line in lines:
        interface, separator, fields = line.partition(":")
        if not separator:
            raise ValueError("linha inválida em /proc/net/dev")
        if interface.strip() == "lo":
            continue
        values = list(map(int, fields.split()))
        if len(values) != len(NET_FIELDS):
            raise ValueError("contadores incompletos em /proc/net/dev")
        rows[interface.strip()] = dict(zip(NET_FIELDS, values))
    return rows


def udp_rows(lines):
    if not lines:
        return None
    if len(lines) != 2:
        raise ValueError("seção Udp inválida em /proc/net/snmp")
    header, values = [line.split()[1:] for line in lines]
    if len(header) != len(values) or len(set(header)) != len(header):
        raise ValueError("contadores Udp incompletos em /proc/net/snmp")
    return dict(zip(header, map(int, values)))


def network_summary(samples, seconds):
    # Valide resets por interface antes de somar. As identidades não são exportadas.
    rows = [network_rows(sample["net_dev"]) for sample in samples]
    if any(row.keys() != rows[0].keys() for row in rows):
        raise ValueError("lista de interfaces privadas mudou na janela")
    counters_by_interface = [delta([row[iface] for row in rows], "/proc/net/dev") for iface in rows[0]]
    total = {key: sum(row[key] for row in counters_by_interface) for key in NET_FIELDS} if rows[0] else None
    udp = delta([udp_rows(sample["udp"]) for sample in samples], "UDP")
    return {
        "interfaces_sem_loopback": len(rows[0]),
        "delta": total,
        "recepcao_pps": total["rx_packets"] / seconds if total is not None else None,
        "transmissao_pps": total["tx_packets"] / seconds if total is not None else None,
        "recepcao_bytes_por_s": total["rx_bytes"] / seconds if total is not None else None,
        "transmissao_bytes_por_s": total["tx_bytes"] / seconds if total is not None else None,
        "udp_delta": udp,
        "udp_datagramas_por_s": {
            field: udp[field] / seconds for field in ("InDatagrams", "OutDatagrams") if field in udp
        } if udp else None,
        "limites_socket": {name: int(value) if value is not None else None
                           for name, value in samples[0].get("socket_limits", {}).items()
                           if name != "conntrack_count"},
        "conntrack": gauge([sample.get("socket_limits", {}).get("conntrack_count") for sample in samples]),
    }


def constant_sample_value(samples, key):
    values = [sample.get(key) for sample in samples]
    if any(value != values[0] for value in values):
        raise ValueError(f"{key} mudou na janela")
    if values[0] is not None and (type(values[0]) is not int or values[0] <= 0):
        raise ValueError(f"{key} inválido")
    return values[0]


def process_summary(samples, seconds):
    observed = defaultdict(list)
    ticks_per_second = constant_sample_value(samples, "clock_ticks_per_second")
    page_bytes = constant_sample_value(samples, "page_size_bytes")
    for index, sample in enumerate(samples):
        seen = set()
        for proc in sample["processes"]:
            identity = (proc["pid"], proc["start_ticks"])
            if identity in seen:
                raise ValueError("identidade de processo repetida na amostra")
            seen.add(identity)
            observed[identity].append((index, proc))

    summary = []
    for (pid, start), observations in sorted(observed.items()):
        indices, rows = zip(*observations)
        ticks = None
        context = None
        if len(rows) > 1:
            ticks = delta(
                [{key: row[key] for key in ("utime_ticks", "stime_ticks")} for row in rows], "CPU por processo"
            )
            context = delta([row.get("ctx") or None for row in rows], "trocas de contexto por processo")
        cpu_seconds = sum(ticks.values()) / ticks_per_second if ticks is not None and ticks_per_second else None
        peak_pages = max(row["rss_pages"] for row in rows)
        summary.append({
            "pid": pid, "start_ticks": start, "nome": rows[-1]["comm"],
            "amostras": len(rows), "observado_em_toda_a_janela": len(indices) == len(samples),
            "cpu_delta_ticks": ticks,
            "cpu_s_observados": cpu_seconds,
            "equivalentes_de_nucleo_na_janela": cpu_seconds / seconds if cpu_seconds is not None else None,
            "rss_maximo_amostrado_paginas": peak_pages,
            "maior_fd_amostrado": max((row["highest_fd"] for row in rows
                                     if row.get("highest_fd") is not None), default=None),
            "rss_maximo_amostrado_bytes": peak_pages * page_bytes if page_bytes else None,
            "delta_trocas_contexto": context,
        })
    return {"clock_ticks_per_second": ticks_per_second, "page_size_bytes": page_bytes, "processos": summary}


def worker_summary(samples, seconds):
    ticks_per_second = constant_sample_value(samples, "clock_ticks_per_second")
    if not ticks_per_second:
        raise ValueError("Resolução de CPU dos workers desconhecida")
    observed = defaultdict(list)
    for sample in samples:
        current = {}
        for task in sample["workers"]:
            identity = task["pid"], task["tid"], task["start_ticks"]
            if identity in current:
                raise ValueError("Worker duplicado na amostra de CPU")
            current[identity] = task
        for identity, task in current.items():
            observed[identity].append(task)
    complete = []
    for rows in observed.values():
        if len(rows) != len(samples):
            continue
        first, last = rows[0], rows[-1]
        ticks = [row["cpu_ticks"] for row in rows]
        if any(after < before for before, after in zip(ticks, ticks[1:])):
            raise ValueError("Contador de CPU do worker regrediu")
        complete.append({
            "engine": last["engine"], "nome": last["comm"], "pid": first["pid"], "tid": first["tid"],
            "nucleos_equivalentes": (ticks[-1] - ticks[0]) / ticks_per_second / seconds,
            "cpus_amostradas": sorted({row["last_cpu"] for row in rows}),
        })
    return {"threads_observadas": len(observed), "threads_cobertas": len(complete),
            "threads": sorted(complete, key=lambda row: row["nucleos_equivalentes"], reverse=True)}


def summarize(samples, sip):
    selected, coverage = select_samples(samples, sip["window_start_ns"], sip["window_end_ns"])
    seconds = coverage["intervalo_monotonico_s"]
    worker_samples = sum("workers" in sample for sample in selected)
    if worker_samples not in (0, len(selected)):
        raise ValueError("Coleta de workers presente apenas em parte da janela")
    return {
        "cobertura": coverage,
        "escopo": {
            "janela": "primeira à última amostra interna ao intervalo UTC do SIP",
            "tempo_dos_deltas": "relógio monotônico local",
            "cgroup": "unidade da rodada, incluindo processos auxiliares, quota local e cpuset efetivo",
            "sistema": "CPUs Linux do host observado, inclusive steal reportado pelo guest",
            "rede": "interfaces sem loopback e UDP no namespace da rodada",
            "processos": "deltas entre primeira e última observação para o mesmo PID e start_ticks",
        },
        "cgroup": cgroup_summary(selected, seconds),
        "sistema": cpu_summary(selected),
        "rede": network_summary(selected, seconds),
        "processos": process_summary(selected, seconds),
        **({"workers": worker_summary(selected, seconds)} if worker_samples else {}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path)
    parser.add_argument("--sip", type=Path, required=True)
    args = parser.parse_args()
    try:
        with args.sip.open(encoding="utf-8") as source:
            sip = json.load(source)
        with args.samples.open(encoding="utf-8") as source:
            output = summarize((json.loads(line) for line in source), sip)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"Falha no resumo de métricas: {exc}\n")
    print(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
