"""Alinha os eventos do canário instrumentado aos laudos de pausa RTP do c1720."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from compare_g729_c1720_rotation import inspect_run


PROBE = "/browser/probe/p4_console_probe.cjs"
RELAY_CPUS = [16, 18, 20, 22]


def phase_offsets(timing, start_epoch):
    anchor_ms = timing["epoch_ms"] - start_epoch * 1_000
    boundaries = {
        "navigation_start": timing["navigation_start_us"],
        "navigation_end": timing["navigation_end_us"],
        "sse_request": timing["sse"]["request_us"],
        "sse_headers": timing["sse"]["headers_us"],
        "telemetry_seen": timing["telemetry_us"],
        "logout_request": timing["logout"]["request_us"],
        "logout_response": timing["logout"]["response_us"],
    }
    for attempt, login in enumerate(timing["login"], start=1):
        boundaries[f"login_{attempt}_request"] = login["request_us"]
        boundaries[f"login_{attempt}_response"] = login["response_us"]
    return {name: anchor_ms + elapsed_us / 1_000 for name, elapsed_us in boundaries.items()}


def load_case(path, replay, *, api_cpu=None):
    identity, summary = inspect_run(path, RELAY_CPUS, console_delay_s=148, sip_ng_replay=replay, api_cpu=api_cpu)
    result = json.loads((path / "bridge/result.json").read_bytes())
    if result["p4_full_services"]["console"]["status"] != "PASS":
        raise ValueError("A sonda precisa aprovar login, telemetria e logout.")
    return identity, summary, result


def inspect_pair(control, measured, sip_ng_replay, *, control_replay=None, api_cpu=None):
    control_id, baseline, control_result = load_case(control, control_replay)
    measured_id, diagnostic, result = load_case(measured, sip_ng_replay, api_cpu=api_cpu)
    expected = control_id["services"]["component_sha256"].pop(PROBE)
    instrumented = measured_id["services"]["component_sha256"].pop(PROBE)
    if (expected == instrumented) != (api_cpu is not None) or control_id != measured_id:
        raise ValueError("Identidades incompatíveis para comparar a sonda ou a afinidade da API.")
    services = result["p4_full_services"]
    offsets = phase_offsets(services["console"]["phase_timing"], result["window"]["start_epoch"])
    start_ms = 1_000 * diagnostic["console_start_offset_s"]
    end_ms = 1_000 * diagnostic["console_seen_offset_s"]
    if not all(start_ms <= stamp <= end_ms for stamp in offsets.values()):
        raise ValueError("Eventos do navegador fora do intervalo observado pelo executor.")
    return baseline, diagnostic, result, offsets, {"control": expected, "diagnostic": instrumented}, control_result


def native_resource_identity(run):
    metrics = ("cpuset.cpus.effective", "cpu.max", "memory.max")
    environment = (run / "environment.txt").read_text(encoding="utf-8-sig").splitlines()
    postgres = (run / "postgres-resources-sample.txt").read_text(encoding="utf-8-sig").splitlines()
    sbc = {}
    db = {}
    for metric in metrics:
        values = [line.split(maxsplit=1)[1] for line in environment if line.startswith(metric + " ")]
        if len(values) != 1 or postgres.count(metric) != 1:
            raise ValueError(f"Prova de orçamento incompleta: {metric}")
        sbc[metric] = values[0]
        db[metric] = postgres[postgres.index(metric) + 1]
    if (sbc["cpuset.cpus.effective"] != "6,8,10,12,14,16,18,20,22,24,26,28,30"
            or db["cpuset.cpus.effective"] != "4"):
        raise ValueError("As reservas efetivas de CPU não correspondem ao perfil nativo ensaiado")
    return {"sbc": sbc, "postgres": db}


def comparable_native_load(control, diagnostic):
    def load(result):
        row = result["metrics_row"]
        wall = result["system"]["cpu"]["allocated_wall_s"]
        return {
            "active_calls": row["active_avg"],
            "caps": row["caps_observed"],
            "relayed_packets_per_second": row["ng_relayedpackets_delta"] / wall,
        }
    if control["window"]["end_epoch"] >= diagnostic["window"]["start_epoch"]:
        raise ValueError("As janelas da comparação precisam ser consecutivas e sem sobreposição")
    reference, candidate = load(control), load(diagnostic)
    for metric, value in reference.items():
        if value <= 0 or abs(candidate[metric] - value) / value > 0.01:
            raise ValueError(f"Carga observada diverge em mais de 1%: {metric}")
    return {"control": reference, "diagnostic": candidate}


def operational_metrics(result):
    system = result["system"]
    api = system["sbc_services"]["management-api"]
    if api["processes"] != 1 or api["cpu_s"] <= 0:
        raise ValueError("A contabilidade de CPU da Management API ficou incompleta.")
    cgroup = system["cgroups"]["/"]
    if cgroup["samples"] != system["window_samples"] or cgroup["samples"] < 3:
        raise ValueError("Contabilidade de CPU do cgroup sem cobertura da janela")
    first, last = (cgroup[key]["cpu_stat"] for key in ("first", "last"))
    counters = {}
    for key in ("usage_usec", "nr_throttled", "throttled_usec"):
        start, stop = first[key], last[key]
        if type(start) is not int or type(stop) is not int or not 0 <= start <= stop:
            raise ValueError(f"Contador inválido do cgroup: {key}")
        counters[key] = stop - start
    oom_kills = cgroup["memory_events_delta"]["oom_kill"]
    if type(oom_kills) is not int or oom_kills < 0:
        raise ValueError("Contador OOM do cgroup inválido")
    return {
        "metrics": {key: result["metrics_row"][key] for key in (
            "successful_calls", "failed_calls", "active_avg", "caps_observed", "setup_p99_ms",
            "sbc_rss_peak_mb", "host_busy_avg_pct", "ng_calls_after_bye",
        )},
        "sbc_cpu_s_including_management_api": system["cpu"]["sbc_process_cpu_s"],
        "measurement_wall_s": system["cpu"]["allocated_wall_s"],
        "management_api": api,
        "sbc_capture_and_generator_cgroup_cpu_s": counters["usage_usec"] / 1_000_000,
        "cgroup_throttled_intervals": counters["nr_throttled"],
        "cgroup_throttled_usec": counters["throttled_usec"],
        "cgroup_oom_kills": oom_kills,
        "observed_browser_cpu_busy_pct": system["cpu"]["per_cpu_busy_avg_pct"].get("6"),
    }


def login_coverage(result):
    timing = result["p4_full_services"]["console"].get("phase_timing")
    if timing is None:
        return None
    delta_ms = phase_offsets(timing, result["window"]["start_epoch"])
    last = len(timing["login"])
    sample = result["rtp_samples"][1]
    start_ms, end_ms = [(sample[key] - result["window"]["start_epoch"]) * 1_000
                        for key in ("start_epoch", "end_epoch")]
    before_ms = delta_ms["login_1_request"] - start_ms
    after_ms = end_ms - delta_ms[f"login_{last}_response"]
    return {
        "request_after_capture_start_ms": round(before_ms, 3),
        "response_before_capture_end_ms": round(after_ms, 3),
        "full_login_in_second_capture": before_ms >= 1 and after_ms >= 1,
    }


def pause_offsets(report, diagnostic, result, phases):
    start_epoch = result["window"]["start_epoch"]
    sample = report["capture"]
    if (report["result_sha256"] != diagnostic["result_sha256"]
            or not any(row["capture_file"]["sha256"] == report["capture_sha256"]
                       and row["capture_file"]["path"] == sample for row in result["rtp_samples"])):
        raise ValueError("Laudo de pausa desvinculado da captura original.")
    start_ms, end_ms = (stamp / 1_000_000 - start_epoch * 1_000
                        for stamp in report["egress_window_epoch_ns"])
    if start_ms >= end_ms:
        raise ValueError("Ordem inválida de quadros no laudo de pausa.")
    return {
        "ng_port": report["ng_port"],
        "packet_pairs": report["arrivals"],
        "duration_ms": report["egress_gap_us"] / 1_000,
        "start_offset_ms": round(start_ms, 3),
        "end_offset_ms": round(end_ms, 3),
        "start_relative_to_browser_event_ms": {
            name: round(start_ms - epoch_ms, 3) for name, epoch_ms in phases.items()
        },
        "end_relative_to_browser_event_ms": {
            name: round(end_ms - epoch_ms, 3) for name, epoch_ms in phases.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("measured", type=Path)
    parser.add_argument("pause_reports", type=Path, nargs="*")
    parser.add_argument("--sip-ng-replay", type=Path, required=True)
    parser.add_argument("--api-cpu6", action="store_true", help="compara o mesmo canário com API na CPU 6")
    parser.add_argument("--control-sip-ng-replay", type=Path)
    args = parser.parse_args()
    if args.api_cpu6 != (args.control_sip_ng_replay is not None):
        parser.error("--api-cpu6 requer --control-sip-ng-replay")
    replay = args.sip_ng_replay.read_bytes()
    control_replay = args.control_sip_ng_replay.read_bytes() if args.control_sip_ng_replay else None
    baseline, diagnostic, result, phases, probe_hash, control_result = inspect_pair(
        args.control, args.measured, json.loads(replay),
        control_replay=json.loads(control_replay) if control_replay else None,
        api_cpu=6 if args.api_cpu6 else None,
    )
    resources = None
    if args.api_cpu6:
        resources = native_resource_identity(args.control)
        if native_resource_identity(args.measured) != resources:
            raise ValueError("Limites efetivos de CPU ou memória divergem entre os braços")
    print(json.dumps({
        "capacity_eligible": False,
        "shared_native_resource_limits": resources,
        "comparable_native_load": comparable_native_load(control_result, result) if args.api_cpu6 else None,
        "clock_scope": "playwright_callback_delivery_wall_anchored_from_monotonic_deltas",
        "browser_epoch_bracket_us": result["p4_full_services"]["console"]["phase_timing"]["epoch_bracket_us"],
        "probe_sha256": probe_hash,
        "diagnostic_sip_ng_replay_sha256": sha256(replay).hexdigest(),
        "metrics": {"control": operational_metrics(control_result), "diagnostic": operational_metrics(result)},
        "second_capture_login_coverage": {"control": login_coverage(control_result), "diagnostic": login_coverage(result)},
        "control_sip_ng_replay_sha256": sha256(control_replay).hexdigest() if control_replay else None,
        "management_api_cpu_checks": result["p4_full_services"].get("management_api_cpu_checks"),
        "controls": baseline,
        "diagnostic": diagnostic,
        "browser_events_offset_ms": {name: round(ms, 3) for name, ms in phases.items()},
        "pauses": [pause_offsets(json.loads(path.read_bytes()), diagnostic, result, phases)
                   for path in args.pause_reports],
    }, indent=2))


if __name__ == "__main__":
    main()
