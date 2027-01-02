"""Reproduz o plano c1640 e qualifica somente os receptores do pacote instalado."""
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import time


sys.path.insert(0, str(Path(__file__).resolve().parent))
from native_sipp_canary import CPUS, RUNTIME, SBC_IP, SIPP, SIPP_SHA256, command, digest, start_sipp_unit
from experiment import cap_appendix, rtp_sample_offsets
from media import prepare_fixtures
from scenarios import write_scenarios
from sharding import plan_shards


REFERENCE_SHA256 = "b3167179092692878ae10e90332a9e9a9ab93abff41d6c218b88272aebec0912"
CALLS = 1640


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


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


def preflight(out, reference):
    plan = prepare(out, reference)
    receivers = [item for item in plan["endpoints"] if item["role"] == "uas"]
    expected = {f"{item['ip']}:5060" for item in receivers}
    before = listeners()
    if expected & before:
        raise RuntimeError("listener SIPp já presente antes do preflight")
    with ExitStack() as stack:
        units = [
            start_sipp_unit(stack, out, f"luminor-rc1-c1640-{item['label'].replace('_', '-')}",
                            item["label"], CPUS, item["argv"][1:])
            for item in receivers
        ]
        deadline = time.monotonic() + 3
        while listeners() != before | expected:
            if time.monotonic() >= deadline:
                raise RuntimeError("listeners dos quatro UAS c1640 não confirmados")
            time.sleep(0.1)
    if listeners() != before:
        raise RuntimeError("listeners residuais após parar os UAS c1640")
    proof = {
        "status": "PASS_INSTALLED_C1640_UAS_STARTUP_ONLY", "uas_started": len(units), "uac_started": 0,
        "plan_sha256": digest(out / "plan.json"), "units": units, "released_listeners": sorted(expected),
    }
    save(out / "readiness.json", proof)
    return proof
