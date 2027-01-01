"""Compara os braços selados do gerador direto e publica somente agregados."""

import argparse
from hashlib import sha256
import json
from pathlib import Path


def read_json(path):
    data = path.read_bytes()
    return json.loads(data), sha256(data).hexdigest()


def normalized_plan(plan, arm_path):
    comparable = {
        key: value for key, value in plan.items()
        if key not in {"rtp_threadtasks", "host_observation_sha256", "capture", "commands"}
    }
    comparable["capture"] = {
        key: value for key, value in plan["capture"].items() if key != "rtp_effective_offsets_s"
    }
    commands = {}
    for name, argv in plan["commands"].items():
        normalized = [arg.replace(str(arm_path), "<arm>") for arg in argv]
        parameter = normalized.index("-rtp_threadtasks") + 1
        if normalized[parameter] != str(plan["rtp_threadtasks"]):
            raise ValueError("Comando SIPp e plano discordam no número de tarefas")
        normalized[parameter] = "<tasks>"
        commands[name] = normalized
    comparable["commands"] = commands
    return comparable


def task_resources(snapshots, window_s, generator_cpus):
    def by_identity(rows):
        return {(row["tid"], row["start_ticks"]): row for row in rows}

    start, end = snapshots["start"], snapshots["end"]
    if len(start) != 8 or start.keys() != end.keys():
        raise ValueError("Cobertura incompleta dos oito processos SIPp")
    allowed_cpus = {str(cpu) for cpu in generator_cpus}
    thread_counts, cpu_ns, run_queue_ns = [], [], []
    for process, rows in start.items():
        before, after = by_identity(rows), by_identity(end[process])
        if before.keys() != after.keys() or len(before) != len(rows) or len(after) != len(end[process]):
            raise ValueError("As duas amostras do processo têm identidades de tarefas diferentes")
        thread_counts.append(len(before))
        for identity, first in before.items():
            last = after[identity]
            if (first["cpus_allowed_list"] != last["cpus_allowed_list"]
                    or not set(first["cpus_allowed_list"].split(",")).issubset(allowed_cpus)):
                raise ValueError("Afinidade do SIPp divergente")
            cpu_ns.append(last["cpu_ns"] - first["cpu_ns"])
            run_queue_ns.append(last["run_queue_ns"] - first["run_queue_ns"])
    if min(cpu_ns + run_queue_ns) < 0:
        raise ValueError("Contador de escalonamento retrocedeu")
    return {
        "threads_per_process": sorted(thread_counts),
        "cpu_seconds": round(sum(cpu_ns) / 1e9, 4),
        "cpu_pct_of_generator_allocation": round(
            sum(cpu_ns) / (window_s * len(generator_cpus) * 1e9) * 100, 4
        ),
        "run_queue_seconds_all_threads": round(sum(run_queue_ns) / 1e9, 4),
        "run_queue_seconds_max_per_thread": round(max(run_queue_ns) / 1e9, 4),
    }


def read_arm(arm_path, workers):
    plan, plan_hash = read_json(arm_path / "plan.json")
    report, report_hash = read_json(arm_path / "report.json")
    captures, capture_hash = read_json(arm_path / "capture.json")
    cadence, cadence_hash = read_json(arm_path / "rtp-samples.json")
    if (
        report["status"] not in {"PASS", "FAIL"}
        or report["worker_comparison_eligible"] != (report["status"] == "PASS")
        or report["host_observations"]["status"] != "PASS"
        or any(item["status"] != "PASS" for item in captures.values())
        or report["sbc_capacity_eligible"] or report["scope"] != "direct_sipp_g729_worker_pacing"
        or report["plan_sha256"] != plan_hash or report["capture"] != captures
        or report["rtp_cadence"] != cadence or plan["rtp_threadtasks"] != workers
    ):
        raise ValueError("Braço sem evidência íntegra e elegível para comparar o gerador")
    sip = report["sip"]
    timing = {
        label: {
            direction: {
                "interval_p99_ms": stats["interval_ms"]["p99"],
                "interval_p999_ms": stats["interval_ms"]["p99_9"],
                "max_interval_ms": stats["interval_ms"]["max"],
                "intervals_above_guard": stats["intervals_above_guard"],
                "flows": stats["flows"], "sequence_gaps": stats["sequence_gaps"],
                "clock_inversions": stats["clock_inversions"],
                "invalid_rtp_timestamp_steps": stats["rtp_timestamp_steps_invalid"],
            }
            for direction, stats in sample["directions"].items()
        }
        for label, sample in cadence.items()
    }
    summary = {
        "rtp_threadtasks": workers, "status": report["status"],
        "worker_comparison_eligible": report["worker_comparison_eligible"],
        "plan_sha256": plan_hash, "report_sha256": report_hash,
        "capture_sha256": capture_hash, "cadence_sha256": cadence_hash,
        "caps": sip["caps_observed"], "established_cps": sip["cps_established_observed"],
        "min_active": sip["active_calls"]["min"],
        "attempted": sip["attempts_total"], "completed": sip["completed_total"],
        "failed": sip["failed_total"], "receive_status": report["receive_evidence"]["status"],
        "application_frames_per_leg": report["receive_evidence"]["expected_packets_per_call"],
        "udp_receive_buffer_errors": report["udp_receive_buffer_errors"],
        "rtp_cadence": timing,
        "generator_resources": task_resources(
            report["generator_task_snapshots"], plan["window_s"], plan["generator_cpus"]
        ),
    }
    return normalized_plan(plan, arm_path), summary


def compare(run):
    reference, first = read_arm(run / "worker-50", 50)
    candidate, second = read_arm(run / "worker-25", 25)
    if reference != candidate:
        raise ValueError("Os planos diferem além do número de tarefas RTP e dos artefatos da execução")
    return {
        "scope": "direct_sipp_g729_worker_pacing_pair",
        "sbc_capacity_eligible": False,
        "calls_nominal": reference["calls_nominal"],
        "window_s": reference["window_s"],
        "caps_nominal": reference["caps_nominal"],
        "generator_cpus": reference["generator_cpus"],
        "arms": [first, second],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.run.resolve()), indent=2, ensure_ascii=False))
