"""Prepara o perfil selado c1640 e executa as unidades SIPp do pacote instalado."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import time


sys.path.insert(0, str(Path(__file__).resolve().parent))
from native_sipp_canary import (
    CPUS, RUNTIME, SBC_IP, SIPP, SIPP_SHA256, command, digest, launch_scheduled, show, start_sipp_unit,
    start_console, finish_console,
)
from experiment import cap_appendix, parse_sipp_csv, rtp_sample_offsets
from media import prepare_fixtures
from scenarios import write_scenarios
from sharding import plan_shards
from system_sampler import Sampler, process_start_ticks


REFERENCE_SHA256 = "b3167179092692878ae10e90332a9e9a9ab93abff41d6c218b88272aebec0912"
CALLS = 1640
CONTROL_CPU = 14


def save(path, value):
    destination = path.with_suffix(".tmp")
    destination.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    destination.replace(path)


def prepare(out, reference):
    if digest(reference) != REFERENCE_SHA256 or digest(SIPP) != SIPP_SHA256:
        raise RuntimeError("resultado ou SIPp da referência c1640 diverge do selo")
    archive = json.loads(reference.read_text())
    timing = archive["schedule"]
    capture = archive["parameters"]
    duration_s = capture["rtp_sample_seconds"]
    guard_s = capture["rtp_sample_guard_s"]
    offsets = rtp_sample_offsets(timing["planned_window_s"], duration_s + 2 * guard_s,
                                 capture["rtp_sample_count"])
    shards = plan_shards(CALLS, timing["shard_count"])
    duration = timing["call_duration_s"]
    fixtures = prepare_fixtures(
        out, "G729", "G729", duration, RUNTIME / "lab-bcg729.so",
        exact_rtp_packets=timing["p4_quiet_media_frames_per_direction"],
    )
    xml = write_scenarios(out, "passthrough_g729", duration, [shard.called_number for shard in shards])
    scenarios = {name: {"path": path.name, "sha256": digest(path)} for name, path in xml.items()}
    if fixtures != archive["fixtures"] or scenarios != archive["scenarios"]:
        raise RuntimeError("cenários ou mídia divergentes da referência c1640")

    uac_min, uac_max, uas_min, uas_max = cap_appendix(CALLS, len(shards))
    ephemeral = [int(n) for n in Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()]
    if ephemeral != [32768, 60999] or uas_max >= ephemeral[0]:
        raise RuntimeError("faixa efêmera incompatível com a referência c1640")

    endpoints = []
    for shard in shards:
        for role, ip, first, last in (("uas", shard.uas_ip, uas_min, uas_max),
                                      ("uac", shard.uac_ip, uac_min, uac_max)):
            label = shard.label(role, len(shards))
            target = []
            rate = []
            timeout = 180
            if role == "uac":
                target = [f"{SBC_IP}:5060"]
                rate = ["-r", "1", "-rp", str(timing["rate"]["rp_ms"]), "-d", str(timing["pause_ms"])]
                timeout = 120
            args = [
                *target, "-sf", str(xml[label]), "-i", ip, "-p", "5060", "-mi", ip,
                "-min_rtp_port", str(first), "-max_rtp_port", str(last), *rate,
                "-m", str(timing["calls_per_shard"][shard.index]), "-l", str(int(CALLS / len(shards) * 1.25) + 50),
                "-timeout", f"{int(timing['planned_total_s'] + timeout)}s",
                "-trace_stat", "-stf", str(out / f"{label}.csv"), "-fd", "1",
                "-trace_err", "-error_file", str(out / f"{label}_errors.log"), "-nostdin",
            ]
            endpoints.append({
                "role": role, "label": label, "ip": ip, "argv": [str(SIPP), *args],
                "offset_s": round(shard.index * timing["rate"]["offset_step_s"], 3) if rate else None,
            })
    plan = {
        "status": "PREPARED_ONLY", "reference_sha256": REFERENCE_SHA256, "sipp_sha256": SIPP_SHA256,
        "target_calls": CALLS, "schedule": timing, "cpus": list(CPUS), "ephemeral_ports": ephemeral,
        "fixtures": fixtures, "scenarios": scenarios, "endpoints": endpoints,
        "rtp_sample_offsets_s": offsets,
        "rtp_sampling": {
            "payload_seconds": duration_s, "guard_seconds": guard_s,
            "packet_caps": [sample["packet_cap"] for sample in archive["rtp_samples"]],
            "buffer_kib": [sample["buffer_kib"] for sample in archive["rtp_capture_attempts"]],
        },
    }
    save(out / "plan.json", plan)
    return plan


def listeners():
    return {line.split()[3] for line in command("ss", "-H", "-lun", "sport = :5060").splitlines()}


def begin_endpoint(stack, out, item, runtime_seconds):
    label = item["label"]
    stem = f"luminor-rc1-c1640-{label.replace('_', '-')}"
    proof = start_sipp_unit(stack, out, stem, label, CPUS, item["argv"][1:],
                            runtime_seconds=runtime_seconds, minimum_nofile=1024)
    proof["start_ticks"] = process_start_ticks(proof["pid"])
    if proof["start_ticks"] is None:
        raise RuntimeError(f"{label} saiu antes de registrar a identidade do processo")
    return proof


def start_receivers(stack, out, receivers, before, runtime_seconds):
    expected = {f"{item['ip']}:5060" for item in receivers}
    if expected & before:
        raise RuntimeError("listener SIPp já presente antes do preflight")
    units = {item["label"]: begin_endpoint(stack, out, item, runtime_seconds) for item in receivers}
    deadline = time.monotonic() + 3
    while listeners() != before | expected:
        if time.monotonic() >= deadline:
            raise RuntimeError("listeners dos quatro UAS c1640 não confirmados")
        time.sleep(0.1)
    return units, expected


def preflight(out, reference):
    plan = prepare(out, reference)
    receivers = [item for item in plan["endpoints"] if item["role"] == "uas"]
    before = listeners()
    with ExitStack() as stack:
        units, expected = start_receivers(stack, out, receivers, before, 25)
    if listeners() != before:
        raise RuntimeError("listeners residuais após parar os UAS c1640")
    proof = {
        "status": "PASS_INSTALLED_C1640_UAS_STARTUP_ONLY", "uas_started": len(units), "uac_started": 0,
        "plan_sha256": digest(out / "plan.json"), "units": list(units.values()),
        "released_listeners": sorted(expected),
    }
    save(out / "readiness.json", proof)
    return proof


class CaptureAdmission:
    def __init__(self, evidence):
        self.evidence = evidence
        self.identity = None

    def check(self):
        if not (self.evidence / "wire-ready").is_file():
            raise RuntimeError("gravador contínuo sem prontidão")
        if self.identity is None:
            state = show("luminor-rc1-wire.service", "SubState", "Result", "MainPID")
            pid = int(state["MainPID"])
            ticks = process_start_ticks(pid)
            if state["SubState"] != "running" or state["Result"] != "success" or ticks is None:
                raise RuntimeError("coletor da campanha deixou de executar")
            self.identity = pid, ticks
        else:
            pid, ticks = self.identity
            if process_start_ticks(pid) != ticks:
                raise RuntimeError("a identidade do coletor mudou durante a campanha")

    def arm(self, plan, window):
        save(self.evidence / "load-window.json", {
            "start_epoch": window["start_epoch"], "end_epoch": window["end_epoch"],
            "offsets": plan["rtp_sample_offsets_s"], "sampling": plan["rtp_sampling"],
        })


def wait_endpoints(units, observe, deadline, window_end):
    remaining = set(units)
    while remaining:
        observe()
        if time.monotonic() >= deadline:
            raise RuntimeError("tempo máximo de drenagem SIPp excedido")
        for name in sorted(remaining):
            unit = units[name]
            if process_start_ticks(unit["pid"]) == unit["start_ticks"]:
                continue
            state = show(unit["unit"], "SubState", "Result", "ExecMainStatus", "InvocationID")
            if state["InvocationID"] != unit["invocation"] or state["Result"] != "success":
                raise RuntimeError(f"falha ou troca da invocação SIPp {name}")
            if state["SubState"] == "exited":
                if state["ExecMainStatus"] != "0" or time.monotonic() < window_end:
                    raise RuntimeError(f"SIPp encerrou prematuramente ou com falha em {name}")
                remaining.remove(name)
            elif state["SubState"] != "running":
                raise RuntimeError(f"SIPp em estado inesperado em {name}")
        if remaining:
            time.sleep(0.5)


def collect_endpoint_stats(out, units, timing):
    results = {}
    for name in units:
        expected = timing["calls_per_shard"][int(name.rsplit("_", 1)[1])]
        row = parse_sipp_csv(out / f"{name}.csv")
        if (not row["present"] or row["total_created"] != expected or row["successful_cumulative"] != expected
                or row["failed_cumulative"] or row["current_call_last"]):
            raise RuntimeError(f"contagem ou drenagem SIPp incorreta em {name}")
        results[name] = row
    return results


def run_sustained(out, reference, active, observation, capture, drain):
    """Executa o plano instalado com armamento obrigatório de captura e observação."""
    original = os.sched_getaffinity(0)
    os.sched_setaffinity(0, {CONTROL_CPU})
    try:
        return measure_sustained(out, reference, active, observation, capture, drain)
    finally:
        os.sched_setaffinity(0, original)


def measure_sustained(out, reference, active, observation, capture, drain):
    plan = prepare(out, reference)
    timing = plan["schedule"]
    roots = {row["pid"]: row["start_ticks"] for row in [active["sip"], *active["media"].values()]}
    window = {}
    checked = 0.0
    browser = None

    def observe():
        nonlocal checked, browser
        observation.check()
        capture.check()
        now = time.monotonic()
        if now - checked >= 1:
            if any(process_start_ticks(pid) != started for pid, started in roots.items()):
                raise RuntimeError("o conjunto de processos instalado mudou durante a carga")
            checked = now
        if window and browser is None and now >= window["start_monotonic"]:
            browser = start_console(stack, out, minimum=1476)

    def arm(epoch, monotonic):
        offset = timing["planned_window_offset_s"]
        window.update(start_epoch=epoch + offset, end_epoch=epoch + offset + timing["planned_window_s"],
                      start_monotonic=monotonic + offset,
                      end_monotonic=monotonic + offset + timing["planned_window_s"])
        capture.arm(plan, window)
        save(out / "window.json", window)

    before = listeners()
    runtime_seconds = int(timing["planned_total_s"]) + 190
    receivers = [item for item in plan["endpoints"] if item["role"] == "uas"]
    originators = [item for item in plan["endpoints"] if item["role"] == "uac"]
    with ExitStack() as stack:
        observe()
        units, _ = start_receivers(stack, out, receivers, before, runtime_seconds)
        sampler = Sampler(out / "sampler.jsonl", (16, 18, 20, 22, *CPUS),
                          process_roots=roots.copy(), ng_ports=tuple(map(int, active["media"])), sipp_tasks=True)
        for item in units.values():
            sampler.process_roots[item["pid"]] = item["start_ticks"]
        sampler.start()
        stack.callback(sampler.stop)

        def start_originator(item):
            unit = begin_endpoint(stack, out, item, runtime_seconds)
            sampler.process_roots[unit["pid"]] = unit["start_ticks"]
            return unit

        first_epoch, senders, launches = launch_scheduled(originators, start_originator, observe, arm=arm)
        units.update(senders)
        save(out / "launches.json", launches)
        wait_endpoints(units, observe, window["end_monotonic"] + 240, window["end_monotonic"])
        if browser is None:
            raise RuntimeError("Console não entrou na janela sustentada")
        finish_console(out, browser, minimum=1476)
    if listeners() != before or sampler.is_alive() or sampler.errors:
        raise RuntimeError("listeners SIPp ou coleta de recursos sem drenagem válida")
    drained = drain()
    if any(count != 0 for count in drained.values()):
        raise RuntimeError("sessões de mídia residuais após o SIPp")
    evidence = {
        "status": "RUN_COMPLETE_PENDING_REPLAY", "capacity_eligible": False,
        "plan_sha256": digest(out / "plan.json"), "window": window,
        "units": units, "launches": launches, "generation": active,
        "control_cpu": CONTROL_CPU,
        "sipp": collect_endpoint_stats(out, units, timing),
        "sampler_records": sampler.samples, "drain": drained,
        "observation": observation.cover(first_epoch, time.time()),
    }
    save(out / "measurement.json", evidence)
    return evidence
