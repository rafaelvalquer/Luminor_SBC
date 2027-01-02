"""Disaggregate the accepted c624 pair using existing sustained sampler data."""

import argparse
from bisect import bisect_left
from collections import Counter
from hashlib import file_digest
import json
from pathlib import Path
from statistics import median


BLOCK_S = 30
SBC_NAMES = frozenset(("rtpengine", "opensips", "cdr-spool", "management-api", "node-agent"))
TRACKED = SBC_NAMES | {"sipp"}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def snapshot(row, ports):
    if row.get("process_scope") != "pid_start_ticks_tree_session":
        raise ValueError("Amostra sem identidade de processo")
    ng = row["ng_by_port"]
    if set(ng) != ports:
        raise ValueError("Conjunto NG diferente durante a janela")
    tracked = {
        (process["pid"], process["start_ticks"]): (process["comm"], process["cpu_ticks"])
        for process in row["processes"] if process["comm"] in TRACKED
    }
    packets = {port: ng[port]["total"]["relayedpackets_user"] for port in ports}
    active = sum(ng[port]["current"]["sessionsown"] for port in ports)
    return tracked, packets, active


def cpu_delta(before, after, cpus):
    deltas = [
        [n - p for p, n in zip(before["cpu_selected"][str(cpu)][:8],
                               after["cpu_selected"][str(cpu)][:8], strict=True)]
        for cpu in cpus
    ]
    if any(len(row) != 8 or min(row) < 0 for row in deltas):
        raise ValueError("Contadores de CPU selecionada incompletos ou regressivos")
    total = sum(map(sum, deltas))
    if not total:
        raise ValueError("Sem ticks nas CPUs selecionadas")
    return {
        "busy_pct": round(100 * sum(sum(row) - row[3] - row[4] for row in deltas) / total, 3),
        "softirq_pct": round(100 * sum(row[6] for row in deltas) / total, 3),
        "steal_pct": round(100 * sum(row[7] for row in deltas) / total, 3),
    }


def measure(first, last, ports, cpus, tick_hz):
    prev, packets_before, active_before = snapshot(first, ports)
    now, packets_after, active_after = snapshot(last, ports)
    if prev.keys() != now.keys() or {name for name, _ in now.values()} != TRACKED:
        raise ValueError("Processos observados mudaram de identidade")
    if active_before < 624 or active_after < 624:
        raise ValueError("Amostra fora do patamar ativo")
    ticks = Counter()
    for ident, (name, before) in prev.items():
        comm, after = now[ident]
        if comm != name or after < before:
            raise ValueError("Identidade ou contador de processo divergente")
        ticks[name] += after - before
    counts = [packets_after[port] - packets_before[port] for port in ports]
    if any(delta <= 0 for delta in counts):
        raise ValueError("Contador NG divergente")
    packets = sum(counts)
    return {
        "sampled_s": round(last["ts_mono"] - first["ts_mono"], 3),
        "ng_user_packets": packets,
        "cpu_us_per_ng_packet": {
            **{name: round(ticks[name] * 1e6 / tick_hz / packets, 6) for name in sorted(TRACKED)},
            "sbc": round(sum(ticks[name] for name in SBC_NAMES) * 1e6 / tick_hz / packets, 6),
        },
        "guest_sbc_cpus": cpu_delta(first, last, cpus),
    }


def analyze(run, expected_hash, instances, tick_hz):
    bridge = run / "bridge"
    result_path, sampler_path = bridge / "result.json", bridge / "sampler.jsonl"
    result_sha, sampler_sha = digest(result_path), digest(sampler_path)
    manifest = dict(reversed(line.split("  ", 1)) for line in
                    (bridge / "manifest.sha256").read_text().splitlines())
    if result_sha != expected_hash or manifest[result_path.name] != result_sha or manifest[sampler_path.name] != sampler_sha:
        raise ValueError("O ensaio ou a telemetria diverge do arquivo aprovado")
    result = json.loads(result_path.read_bytes())
    ports = {str(daemon["ng_port"]) for daemon in result["p4"]["daemons"]}
    cpus = result["parameters"]["sbc_cpus"]
    window = result["window"]
    if (len(ports) != instances or cpus != [16, 18, 20, 22] or window["duration_s"] != 300
            or result["mode"] != "passthrough_g729"):
        raise ValueError("Perfil ou orçamento divergente")
    origin = window["start_epoch"]
    with sampler_path.open(encoding="utf-8") as stream:
        samples = [row for line in stream if (row := json.loads(line)) and
                   origin <= row["ts_wall"] <= window["end_epoch"]]
    stamps = [row["ts_wall"] for row in samples]
    if len(stamps) < 11 or stamps != sorted(stamps):
        raise ValueError("Telemetria sustentada incompleta ou fora de ordem")
    ends = [bisect_left(stamps, origin + i * BLOCK_S) for i in range(10)] + [len(stamps) - 1]
    blocks = []
    for index, (first, last) in enumerate(zip(ends, ends[1:])):
        if first >= last or last >= len(samples):
            raise ValueError("Bloco sem cobertura de telemetria")
        row = measure(samples[first], samples[last], ports, cpus, tick_hz)
        if not 28 <= row["sampled_s"] <= 32:
            raise ValueError("Bloco fora da cobertura nominal de 30 s")
        blocks.append({"nominal_start_s": index * BLOCK_S, **row})
    return {"run": run.name, "result_sha256": result_sha, "sampler_sha256": sampler_sha,
            "whole_window": measure(samples[0], samples[-1], ports, cpus, tick_hz), "blocks": blocks}


def compare(legacy, candidate):
    roles = ("sbc", "rtpengine", "opensips", "sipp")
    ratios = {}
    for role in roles:
        costs_a = [row["cpu_us_per_ng_packet"][role] for row in legacy["blocks"]]
        costs_b = [row["cpu_us_per_ng_packet"][role] for row in candidate["blocks"]]
        changes = [round(100 * (b / a - 1), 3) for a, b in zip(costs_a, costs_b, strict=True)]
        ratios[role] = {"block_delta_percent": changes, "median_delta_percent": round(median(changes), 4),
                        "candidate_lower_in_all_blocks": max(changes) < 0}
    for role in ("sbc", "rtpengine"):
        control_total = legacy["whole_window"]["cpu_us_per_ng_packet"]
        candidate_total = candidate["whole_window"]["cpu_us_per_ng_packet"]
        control_ratio = control_total[role] / control_total["sipp"]
        candidate_ratio = candidate_total[role] / candidate_total["sipp"]
        ratios[role]["descriptive_cost_ratio_to_sipp"] = {
            "control": round(control_ratio, 6), "candidate": round(candidate_ratio, 6),
            "delta_percent": round(100 * (candidate_ratio / control_ratio - 1), 3),
        }
    return ratios


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("published_pair", type=Path)
    parser.add_argument("tick_hz", type=int)
    args = parser.parse_args()
    if args.tick_hz <= 0:
        parser.error("tick_hz precisa ser positivo")
    reference = json.loads(args.published_pair.read_bytes())["archive_sha256"]
    control = analyze(args.control, reference["control"], 1, args.tick_hz)
    candidate = analyze(args.candidate, reference["candidate"], 4, args.tick_hz)
    print(json.dumps({"scope": "single_accepted_pair_ten_descriptive_blocks_per_arm",
                      "clk_tck": args.tick_hz, "control": control, "candidate": candidate,
                      "comparison": compare(control, candidate)}, indent=2))


if __name__ == "__main__":
    main()
