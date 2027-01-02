#!/usr/bin/env python3
"""Qualifica contadores de custo em um par PCMA no guest P3, sem alegar capacidade nativa."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import time

from rtpengine_ng import summarize_session
from verify_additional_media import (
    INSTANCES, WARMUP, Instance, calls_on, check_quiet, emit, kernel_counts_for_calls, ng, open_call, rtp_batch,
)
from verify_kernel_cohort import PCMA


USER = Instance("userspace", 22232, -1, 30200, 30299)
CALLS = 8
MEASURED = 120
CPU_FIELDS = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")
NG_FIELDS = ("relayedpackets_user", "relayedpackets_kernel", "relayedpacketerrors")


def parse_cpu_ticks(lines):
    aggregate, cpus = None, {}
    for line in lines:
        label, *fields = line.split()
        if not label.startswith("cpu"):
            break
        if len(fields) < len(CPU_FIELDS):
            raise ValueError("Contadores de CPU incompletos")
        ticks = dict(zip(CPU_FIELDS, map(int, fields[:len(CPU_FIELDS)]), strict=True))
        if label == "cpu" and aggregate is None:
            aggregate = ticks
        elif label[3:].isdecimal() and label not in cpus:
            cpus[label] = ticks
        else:
            raise ValueError("Identidade da CPU ausente ou duplicada")
    if aggregate is None or not cpus:
        raise ValueError("Contadores de CPU agregados e por CPU são obrigatórios")
    return aggregate, cpus


def parse_network_softirqs(lines):
    names = [name.lower() for name in next(lines).split()]
    if not names or len(set(names)) != len(names):
        raise ValueError("Colunas de softirq ausentes ou duplicadas")
    rows = {}
    for line in lines:
        key, separator, contents = line.partition(":")
        key = key.strip()
        if separator and key in ("NET_RX", "NET_TX"):
            if key in rows:
                raise ValueError("Linha softirq duplicada")
            rows[key] = dict(zip(names, map(int, contents.split()), strict=True))
    if rows.keys() != {"NET_RX", "NET_TX"}:
        raise ValueError("Contadores NET_RX e NET_TX ausentes")
    return rows


def cpu_snapshot(pid):
    process = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    with Path("/proc/stat").open(encoding="ascii") as stream:
        aggregate, cpus = parse_cpu_ticks(stream)
    with Path("/proc/softirqs").open(encoding="ascii") as stream:
        softirqs = parse_network_softirqs(iter(stream))
    return {"process_start_ticks": int(process[19]), "process_ticks": int(process[11]) + int(process[12]),
            "guest_ticks": aggregate, "guest_ticks_per_cpu": cpus, "network_softirqs": softirqs,
            "process_affinity": sorted(os.sched_getaffinity(pid)),
            "generator_affinity": sorted(os.sched_getaffinity(0))}


def distribution(before, after):
    cpus = before["guest_ticks_per_cpu"]
    affinities = ("process_affinity", "generator_affinity")
    if any(before[key] != after[key] for key in affinities) or cpus.keys() != after["guest_ticks_per_cpu"].keys():
        raise ValueError("Afinidade ou CPUs efetivas mudaram durante a coleta")
    delta = {}
    for key in ("guest_ticks_per_cpu", "network_softirqs"):
        if before[key].keys() != after[key].keys():
            raise ValueError("Categorias de CPU ou softirq mudaram durante a coleta")
        delta[key] = {}
        for label, counters in before[key].items():
            current = after[key][label]
            if counters.keys() != current.keys():
                raise ValueError("Colunas de CPU ou softirq mudaram durante a coleta")
            diff = {name: current[name] - counters[name] for name in counters}
            if min(diff.values()) < 0:
                raise ValueError("Contador por CPU ou softirq regrediu")
            delta[key][label] = diff
    return {"process_affinity": before["process_affinity"], "generator_affinity": before["generator_affinity"],
            "affinity_overlap": sorted(set(before["process_affinity"]) & set(before["generator_affinity"])),
            "guest_ticks_delta_per_cpu": delta["guest_ticks_per_cpu"],
            "network_softirq_events_delta": delta["network_softirqs"]}


def cost(before, after, hz, packets):
    if before["process_start_ticks"] != after["process_start_ticks"]:
        raise ValueError("RTPengine reiniciou durante a coleta")
    process = after["process_ticks"] - before["process_ticks"]
    ticks = {key: after["guest_ticks"][key] - before["guest_ticks"][key] for key in CPU_FIELDS}
    if process < 0 or min(ticks.values()) < 0 or hz <= 0 or packets <= 0:
        raise ValueError("Contadores de CPU ou pacotes inválidos")
    guest_busy = sum(ticks[key] for key in ("user", "nice", "system", "irq", "softirq"))
    return {"process_ticks": process, "guest_ticks": ticks, "guest_busy_ticks": guest_busy,
            "process_us_per_packet": 1e6 * process / (hz * packets),
            "guest_busy_us_per_packet": 1e6 * guest_busy / (hz * packets)}


def counters(instance):
    total = ng(instance, "statistics")["statistics"]["totalstatistics"]
    return {key: total[key] for key in NG_FIELDS}


def wait_for_packets(instance, expected_packets):
    deadline = time.monotonic() + 3
    while True:
        observed = counters(instance)
        total = observed["relayedpackets_user"] + observed["relayedpackets_kernel"]
        if total == expected_packets:
            return observed
        if total > expected_packets or time.monotonic() >= deadline:
            raise RuntimeError(f"Contador de relay divergente: {total}, esperado {expected_packets}")
        time.sleep(0.1)


def flow_snapshot(calls, instance, kernel, expected):
    if sorted(calls_on(instance)) != sorted(call.call_id for call in calls):
        raise RuntimeError("Inventário NG incompleto")
    table = instance.kernel_list.read_text() if kernel else ""
    counts = kernel_counts_for_calls(table, calls, PCMA) if kernel else {}
    if kernel and (len(counts) != 2 * len(calls) or set(counts.values()) != {expected}):
        raise RuntimeError("Contadores por fluxo kernel não confirmam encaminhamento")
    for call in calls:
        response = ng(instance, "query", **{"call-id": call.call_id})
        streams = [s for s in summarize_session(response, call.call_id)["streams"] if s["rtp"]]
        if (len(streams) != 2 or {s["local_port"] for s in streams} != {pair[0][1] for pair in call.endpoints}
                or any(s["kernelized"] is not kernel or s["packets"] != expected or s["errors"] for s in streams)):
            raise RuntimeError("Estatísticas NG por perna divergem do modo de encaminhamento")
    return counts


def run_arm(instance, pid, evidence, kernel):
    if calls_on(instance) or (kernel and instance.kernel_list.read_text().strip()):
        raise RuntimeError("A instância de controle precisa iniciar vazia")
    initial = counters(instance)
    warmup_total = initial["relayedpackets_user"] + initial["relayedpackets_kernel"] + 2 * CALLS * WARMUP
    packets = 2 * CALLS * MEASURED
    with ExitStack() as stack:
        calls = [open_call(stack, stack, instance, PCMA, index, evidence, suffix=f"-{index + 1:02d}")
                 for index in range(CALLS)]
        rtp_batch(calls, PCMA, 1, WARMUP)
        flows_before = flow_snapshot(calls, instance, kernel, WARMUP)
        ng_before = wait_for_packets(instance, warmup_total)
        before = cpu_snapshot(pid)
        started = time.monotonic()
        rtp_batch(calls, PCMA, WARMUP + 1, MEASURED)
        elapsed = time.monotonic() - started
        after = cpu_snapshot(pid)
        ng_after = wait_for_packets(instance, warmup_total + packets)
        flows_after = flow_snapshot(calls, instance, kernel, WARMUP + MEASURED)
        check_quiet(calls)
        delta = {key: ng_after[key] - ng_before[key] for key in NG_FIELDS}
        expected = dict(zip(NG_FIELDS, (0, packets, 0) if kernel else (packets, 0, 0), strict=True))
        if delta != expected:
            raise RuntimeError(f"Contadores globais NG divergentes: {delta}, esperado {expected}")
        hz = os.sysconf("SC_CLK_TCK")
        result = {"mode": "kernel" if kernel else "userspace", "calls": CALLS, "verified_packets": packets,
                  "elapsed_s": elapsed, "clock_ticks_per_second": hz, "ng_delta": delta,
                  "cpu_before": before, "cpu_after": after, "kernel_before": flows_before,
                  "kernel_after": flows_after, "cost": cost(before, after, hz, packets),
                  "cpu_distribution": distribution(before, after)}
    if calls_on(instance) or (kernel and instance.kernel_list.read_text().strip()):
        raise RuntimeError("Sessões ou fluxos residuais após o teste de CPU")
    emit(evidence / f"{result['mode']}.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("kernel_pid", type=int)
    parser.add_argument("userspace_pid", type=int)
    args = parser.parse_args()
    if ("luminor_kernel_proof=1" not in Path("/proc/cmdline").read_text().split()
            or sorted(path.name for path in Path("/sys/class/net").iterdir()) != ["lo"]):
        parser.error("execute no guest P3 sem interface externa")
    args.evidence.mkdir(mode=0o700)
    arms = [run_arm(USER, args.userspace_pid, args.evidence, False),
            run_arm(INSTANCES[0], args.kernel_pid, args.evidence, True)]
    report = {"status": "PASS", "scope": "qualificação dos contadores no guest TCG", "arms": arms}
    emit(args.evidence / "result.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
