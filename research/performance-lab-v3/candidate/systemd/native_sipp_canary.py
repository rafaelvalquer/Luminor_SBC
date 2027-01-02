"""SIPp c4 e replay de mídia para o canário instalado em systemd nativo."""
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path[:0] = [str(REPO / "benchmarks/capacity-cps10/generator"),
               str(REPO / "research/performance-lab-v3/multi-instance")]

from bridge_config import QUAD_PEERS, SBC_IP
from experiment import parse_sipp_csv
from media import ensure_g729
from rtp_analysis import _ipv4_udp, _iter_pcap
from scenarios import write_scenarios

SIPP_SHA256 = "ef2e158727f8b197a24c2bde93a9bfd333bddab8876a9d11538ef28f0a8ef4a5"
SIPP = Path("/opt/luminor-rc1/bin/sipp")
RUNTIME = Path("/opt/luminor-rc1/runtime")
CPUS = (24, 26, 28, 30)
PORTS = {"uac": 21000, "uas": 41000}
FRAMES = 50
DURATION_MS = 1600
CONSOLE_DURATION_MS = 8500
SAMPLED_FRAMES = 500
SAMPLED_DURATION_MS = 10_600


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def command(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def show(unit, *properties):
    output = command("systemctl", "show", *(f"-p{item}" for item in properties), unit)
    return dict(line.split("=", 1) for line in output.splitlines())


def start_sipp_unit(stack, out, unit_stem, name, cpus, args, *, runtime_seconds=25,
                    minimum_nofile=None):
    unit = f"{unit_stem}.service"
    cpu_list = ",".join(map(str, cpus))
    stack.callback(command, "systemctl", "stop", unit)
    command(
        "systemd-run", "--quiet", f"--unit={unit}", "--slice=luminoraux.slice",
        "-pType=exec", "-pRemainAfterExit=yes", f"-pAllowedCPUs={cpu_list}", f"-pCPUAffinity={cpu_list}",
        "-pNoNewPrivileges=yes", f"-pRuntimeMaxSec={runtime_seconds}s", "-pTimeoutStopSec=8s",
        f"-pWorkingDirectory={out}",
        f"-pStandardOutput=append:{out / (name + '.log')}",
        f"-pStandardError=append:{out / (name + '.log')}",
        f"--setenv=LD_LIBRARY_PATH={RUNTIME / 'lib'}",
        "--", str(SIPP), *args,
    )
    state = show(unit, "MainPID", "ControlGroup", "InvocationID")
    pid = int(state["MainPID"])
    group = f"/luminoraux.slice/{unit}"
    if not pid or state["ControlGroup"] != group or not state["InvocationID"]:
        raise RuntimeError(f"{unit} não iniciou no cgroup esperado")
    path = Path("/sys/fs/cgroup") / group.lstrip("/")
    proc = Path("/proc") / str(pid)
    tasks = sorted(int(child.name) for child in (proc / "task").iterdir())
    if ((path / "cpuset.cpus.effective").read_text().strip() != cpu_list
            or not (proc / "exe").samefile(SIPP)
            or any(os.sched_getaffinity(tid) != set(cpus) for tid in tasks)):
        raise RuntimeError(f"{unit} não respeitou o binário e a CPU selados")
    proof = {"unit": unit, "invocation": state["InvocationID"], "cpus": list(cpus), "threads": len(tasks)}
    if minimum_nofile is not None:
        match = re.search(r"^Max open files[ \t]+(\d+)[ \t]+\d+[ \t]+files[ \t]*$",
                          (proc / "limits").read_text(), re.M)
        if not match or int(match[1]) < minimum_nofile:
            raise RuntimeError(f"{unit} não tem descritores suficientes para o perfil selado")
        proof["nofile"] = int(match[1])
        proof["pid"] = pid
    return proof


def launch_scheduled(entries, start_endpoint, observe, *, arm=None):
    """Preserva o mesmo relógio de rampa para todos os originadores SIPp."""
    offsets = [entry["offset_s"] for entry in entries]
    if not offsets or offsets[0] != 0 or any(right <= left for left, right in zip(offsets, offsets[1:])):
        raise ValueError("ordem de lançamento SIPp inválida")
    origin = time.monotonic()
    first_epoch = time.time()
    if arm is not None:
        arm(first_epoch, origin)
    units = {}
    launches = []
    for entry in entries:
        offset = entry["offset_s"]
        time.sleep(max(0, origin + offset - time.monotonic()))
        observe()
        stamp = time.monotonic() - origin
        units[entry["label"]] = start_endpoint(entry)
        launches.append({"name": entry["label"], "planned_offset_s": offset, "actual_offset_s": stamp})
    return first_epoch, units, launches


def start(stack, out, role, shard, ip, options):
    base = PORTS[role] + 20 * shard
    cpu = CPUS[shard]
    name = f"{role}_{shard}"
    args = [*options, "-sf", str(out / f"{name}.xml"),
            "-i", ip, "-p", "5060", "-mi", ip, "-min_rtp_port", str(base),
            "-max_rtp_port", str(base + 19), "-m", "1", "-l", "1", "-timeout", "20s",
            "-trace_stat", "-stf", str(out / f"{name}.csv"), "-fd", "1", "-nostdin"]
    proof = start_sipp_unit(stack, out, f"luminor-rc1-sipp-{role}-{shard}", name, [cpu], args)
    proof["cpu"], = proof.pop("cpus")
    return proof


def verify_finished(unit, invocation, observe=lambda: None):
    deadline = time.monotonic() + 22
    while time.monotonic() < deadline:
        observe()
        state = show(unit, "SubState", "Result", "ExecMainStatus", "InvocationID")
        if state["InvocationID"] != invocation or state["Result"] != "success":
            raise RuntimeError(f"{unit} falhou ou reiniciou")
        if state["SubState"] == "exited":
            if state["ExecMainStatus"] != "0":
                raise RuntimeError(f"{unit} saiu com falha")
            return
        time.sleep(0.1)
    raise RuntimeError(f"{unit} não encerrou no prazo")


def console_messages(log):
    if not log.is_file():
        return []
    return [json.loads(line) for line in log.read_text().splitlines(keepends=True)
            if line.endswith("\n")]


def start_console(stack, out, minimum=None):
    unit = "luminor-rc1-console.service"
    log = out.parent / "console-browser.log"
    args = ["--wait-for-baseline", "--expect-sessions", "4"] if minimum is None else [
        "--expect-sessions", str(minimum), "--minimum-sessions",
    ]
    stack.callback(command, "systemctl", "stop", unit)
    command(
        "systemd-run", "--quiet", f"--unit={unit}", "--slice=luminoraux.slice",
        "-pType=exec", "-pRemainAfterExit=yes", "-pAllowedCPUs=6", "-pCPUAffinity=6",
        "-pRuntimeMaxSec=48s", "-pTimeoutStopSec=6s",
        "-pStandardInput=file:/tmp/rc1-queue-pg/admin-password",
        f"-pStandardOutput=append:{log}",
        "--setenv=NODE_PATH=/modules", "--setenv=HOME=/tmp",
        "--setenv=TMPDIR=/tmp", "--setenv=XDG_CONFIG_HOME=/tmp",
        "--", "/usr/local/bin/p4-console-browser", *args,
    )
    deadline = time.monotonic() + 25
    if minimum is None:
        while time.monotonic() < deadline:
            messages = console_messages(log)
            if {"event": "ready", "sessions": 0} in messages:
                break
            if any(message.get("status") == "FAIL" for message in messages):
                raise RuntimeError("Console recusou o preflight do navegador")
            time.sleep(0.1)
        else:
            raise RuntimeError("Console não observou a linha de base de zero sessões")
    state = show(unit, "ControlGroup", "InvocationID")
    group = Path("/sys/fs/cgroup") / state["ControlGroup"].lstrip("/")
    if (state["ControlGroup"] != f"/luminoraux.slice/{unit}"
            or (group / "cpuset.cpus.effective").read_text().strip() != "6"):
        raise RuntimeError("cgroup da sonda do Console diverge da CPU 6")
    browsers = 0
    while not browsers and time.monotonic() < deadline:
        pids = [int(value) for value in (group / "cgroup.procs").read_text().split()]
        for pid in pids:
            proc = Path("/proc") / str(pid)
            try:
                if (proc / "exe").samefile("/usr/lib/chromium/chromium"):
                    browsers += 1
                    if any(os.sched_getaffinity(int(tid.name)) != {6} for tid in (proc / "task").iterdir()):
                        raise RuntimeError("thread Chromium fora da CPU 6")
            except (FileNotFoundError, ProcessLookupError):
                continue
        if not browsers:
            time.sleep(0.1)
    if browsers < 1:
        raise RuntimeError("nenhum processo Chromium verificado na unidade")
    return unit, state["InvocationID"], log, browsers


def finish_console(out, state, minimum=None):
    unit, invocation, log, browsers = state
    verify_finished(unit, invocation)
    messages = console_messages(log)
    results = [row for row in messages if "status" in row]
    if len(results) != 1:
        raise RuntimeError("resultado do navegador ausente ou duplicado")
    result, = results
    sessions_ok = result["sessions"] == 4 if minimum is None else result["sessions"] >= minimum
    if (result["status"] != "PASS" or result["telemetry"] != "live"
            or not sessions_ok or result["login"] is not True or result["logout"] is not True):
        raise RuntimeError("Console não confirmou login, telemetria e logout")
    session_proof = {"baseline_sessions": 0} if minimum is None else {"minimum_sessions": minimum}
    result.update({**session_proof, "cpu": 6, "chromium_processes_verified": browsers})
    (out.parent / "console.json").write_text(json.dumps(result, indent=2) + "\n")


def run_canary(out, with_console=False, with_samples=False, observation=None):
    checksum = digest(SIPP)
    if checksum != SIPP_SHA256:
        raise RuntimeError("SIPp do canário diverge do binário da referência")
    duration_ms = CONSOLE_DURATION_MS if with_console else DURATION_MS
    frames = FRAMES
    if with_samples:
        duration_ms = SAMPLED_DURATION_MS
        frames = SAMPLED_FRAMES
    write_scenarios(out, "passthrough_g729", duration_ms / 1000,
                    [number for _, _, number in QUAD_PEERS])
    for role, tone in (("uac", 440), ("uas", 660)):
        ensure_g729(out / f"{role}.g729", RUNTIME / "lab-bcg729.so",
                    tone, frames * 0.02, exact_rtp_packets=frames)
    units = {}
    trace_ids = []
    observe = observation.check if observation is not None else lambda: None
    with ExitStack() as stack:
        observe()
        console = start_console(stack, out) if with_console else None
        for shard, (_, uas, _) in enumerate(QUAD_PEERS):
            units[f"uas_{shard}"] = start(stack, out, "uas", shard, uas, [])
        deadline = time.monotonic() + 5
        while True:
            sockets = command("ss", "-H", "-lun", "sport = :5060")
            if all(f"{uas}:5060" in sockets for _, uas, _ in QUAD_PEERS):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("faltam sockets dos quatro UAS")
            time.sleep(0.05)
        def originator(entry):
            shard = entry["shard"]
            message_log = out / f"uac_{shard}.sip"
            options = [f"{SBC_IP}:5060", "-r", "1", "-rp", "100", "-d", str(duration_ms),
                       "-cid_str", f"rc1-native-sipp-{shard}-%u@fixture",
                       "-trace_msg", "-message_file", str(message_log)]
            return start(stack, out, "uac", shard, entry["ip"], options)

        endpoints = [
            {"shard": shard, "ip": uac, "label": f"uac_{shard}", "offset_s": shard / 10}
            for shard, (uac, _, _) in enumerate(QUAD_PEERS)
        ]
        first_epoch, origins, launches = launch_scheduled(endpoints, originator, observe)
        units.update(origins)
        if with_samples:
            (out.parent / "sample-media-ready").touch(exist_ok=False)
        for name, proof in units.items():
            verify_finished(proof["unit"], proof["invocation"], observe)
            stats = parse_sipp_csv(out / f"{name}.csv")
            if (not stats["present"] or stats["total_created"] != 1 or stats["successful_cumulative"] != 1
                    or stats["failed_cumulative"] != 0):
                raise RuntimeError(f"contadores SIPp divergentes em {name}")
            proof["completed"] = 1
        for shard in range(len(QUAD_PEERS)):
            message = (out / f"uac_{shard}.sip").read_text()
            ids = re.findall(rf"^Call-ID: (rc1-native-sipp-{shard}-\d+@fixture)\s*$", message, re.M)
            if len(set(ids)) != 1:
                raise RuntimeError(f"Call-ID ambíguo no shard {shard}")
            trace_ids.append(hashlib.sha256(ids[0].encode("ascii")).hexdigest())
        ended_epoch = time.time()
        if console is not None:
            finish_console(out, console)
    proof = {"sipp_sha256": checksum, "calls_completed": len(trace_ids),
             "call_duration_ms": duration_ms, "window_epoch": [first_epoch, ended_epoch],
             "origins": trace_ids, "units": units, "launches": launches}
    if with_samples:
        proof["frames_per_direction"] = frames
    if observation is not None:
        proof["observation"] = observation.cover(first_epoch, ended_epoch)
    (out / "signaling.json").write_text(json.dumps(proof, indent=2) + "\n")
    return proof


def audit_media(path, proof):
    legs = {index: {key: Counter() for key in ("uac_in", "uas_out", "uas_in", "uac_out")}
            for index in range(len(QUAD_PEERS))}
    first, ended = proof["window_epoch"]
    frames = proof.get("frames_per_direction", FRAMES)
    for at, frame, linktype in _iter_pcap(path, strict_records=True):
        if not first <= at <= ended:
            continue
        item = _ipv4_udp(frame, linktype)
        if not item:
            continue
        src, dst, sport, dport, payload, _ = item
        if len(payload) != 32 or payload[0] != 0x80 or payload[1] & 127 != 18:
            continue
        for shard, (uac, uas, _) in enumerate(QUAD_PEERS):
            for role, address in (("uac", uac), ("uas", uas)):
                base = PORTS[role] + shard * 20
                if src == address and dst == SBC_IP and base <= sport < base + 20:
                    legs[shard][f"{role}_in"][payload[2:]] += 1
                if dst == address and src == SBC_IP and base <= dport < base + 20:
                    legs[shard][f"{role}_out"][payload[2:]] += 1
    result = {}
    for shard, values in legs.items():
        result[shard] = {}
        for sender, receiver in (("uac", "uas"), ("uas", "uac")):
            ingress, egress = values[f"{sender}_in"], values[f"{receiver}_out"]
            if ingress != egress or len(ingress) != frames or any(n != 1 for n in ingress.values()):
                raise RuntimeError(f"RTP não conciliado no shard {shard}, sentido {sender}")
            result[shard][f"{sender}_to_{receiver}"] = len(ingress)
    return {"status": "PASS", "rtp_pairs": result}


if __name__ == "__main__":
    capture, evidence = map(Path, sys.argv[1:])
    result = audit_media(capture, json.loads(evidence.read_bytes()))
    print(json.dumps(result, indent=2))
