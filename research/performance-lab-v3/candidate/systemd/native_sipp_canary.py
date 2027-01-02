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


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def command(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def show(unit, *properties):
    output = command("systemctl", "show", *(f"-p{item}" for item in properties), unit)
    return dict(line.split("=", 1) for line in output.splitlines())


def start(stack, out, role, shard, ip, options):
    unit = f"luminor-rc1-sipp-{role}-{shard}.service"
    base = PORTS[role] + 20 * shard
    cpu = CPUS[shard]
    name = f"{role}_{shard}"
    stack.callback(command, "systemctl", "stop", unit)
    command(
        "systemd-run", "--quiet", f"--unit={unit}", "--slice=luminoraux.slice",
        "-pType=exec", "-pRemainAfterExit=yes", f"-pAllowedCPUs={cpu}", f"-pCPUAffinity={cpu}",
        "-pNoNewPrivileges=yes", "-pRuntimeMaxSec=25s", "-pTimeoutStopSec=8s",
        f"-pWorkingDirectory={out}",
        f"-pStandardOutput=append:{out / (name + '.log')}",
        f"-pStandardError=append:{out / (name + '.log')}",
        f"--setenv=LD_LIBRARY_PATH={RUNTIME / 'lib'}",
        "--", str(SIPP), *options, "-sf", str(out / f"{name}.xml"),
        "-i", ip, "-p", "5060", "-mi", ip, "-min_rtp_port", str(base),
        "-max_rtp_port", str(base + 19), "-m", "1", "-l", "1", "-timeout", "20s",
        "-trace_stat", "-stf", str(out / f"{name}.csv"), "-fd", "1", "-nostdin",
    )
    state = show(unit, "MainPID", "ControlGroup", "InvocationID")
    pid = int(state["MainPID"])
    group = f"/luminoraux.slice/{unit}"
    if not pid or state["ControlGroup"] != group or not state["InvocationID"]:
        raise RuntimeError(f"{unit} não iniciou no cgroup esperado")
    path = Path("/sys/fs/cgroup") / group.lstrip("/")
    proc = Path("/proc") / str(pid)
    tasks = sorted(int(child.name) for child in (proc / "task").iterdir())
    if ((path / "cpuset.cpus.effective").read_text().strip() != str(cpu)
            or not (proc / "exe").samefile(SIPP)
            or any(os.sched_getaffinity(tid) != {cpu} for tid in tasks)):
        raise RuntimeError(f"{unit} não respeitou o binário e a CPU selados")
    return {"unit": unit, "invocation": state["InvocationID"], "cpu": cpu, "threads": len(tasks)}


def verify_finished(unit, invocation):
    deadline = time.monotonic() + 22
    while time.monotonic() < deadline:
        state = show(unit, "SubState", "Result", "ExecMainStatus", "InvocationID")
        if state["InvocationID"] != invocation or state["Result"] != "success":
            raise RuntimeError(f"{unit} falhou ou reiniciou")
        if state["SubState"] == "exited":
            if state["ExecMainStatus"] != "0":
                raise RuntimeError(f"{unit} saiu com falha")
            return
        time.sleep(0.1)
    raise RuntimeError(f"{unit} não encerrou no prazo")


def run_canary(out):
    checksum = digest(SIPP)
    if checksum != SIPP_SHA256:
        raise RuntimeError("SIPp do canário diverge do binário da referência")
    write_scenarios(out, "passthrough_g729", DURATION_MS / 1000,
                    [number for _, _, number in QUAD_PEERS])
    for role, tone in (("uac", 440), ("uas", 660)):
        ensure_g729(out / f"{role}.g729", RUNTIME / "lab-bcg729.so",
                    tone, FRAMES * 0.02, exact_rtp_packets=FRAMES)
    units = {}
    trace_ids = []
    with ExitStack() as stack:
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
        first_epoch = time.time()
        next_call = time.monotonic()
        for shard, (uac, _, _) in enumerate(QUAD_PEERS):
            time.sleep(max(0, next_call - time.monotonic()))
            message_log = out / f"uac_{shard}.sip"
            options = [f"{SBC_IP}:5060", "-r", "1", "-rp", "100", "-d", str(DURATION_MS),
                       "-cid_str", f"rc1-native-sipp-{shard}-%u@fixture",
                       "-trace_msg", "-message_file", str(message_log)]
            units[f"uac_{shard}"] = start(stack, out, "uac", shard, uac, options)
            next_call += 0.1
        for name, proof in units.items():
            verify_finished(proof["unit"], proof["invocation"])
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
    proof = {"sipp_sha256": checksum, "calls_completed": len(trace_ids),
             "window_epoch": [first_epoch, ended_epoch], "origins": trace_ids, "units": units}
    (out / "signaling.json").write_text(json.dumps(proof, indent=2) + "\n")
    return proof


def audit_media(path, proof):
    legs = {index: {key: Counter() for key in ("uac_in", "uas_out", "uas_in", "uac_out")}
            for index in range(len(QUAD_PEERS))}
    first, ended = proof["window_epoch"]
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
            if ingress != egress or len(ingress) != FRAMES or any(n != 1 for n in ingress.values()):
                raise RuntimeError(f"RTP não conciliado no shard {shard}, sentido {sender}")
            result[shard][f"{sender}_to_{receiver}"] = len(ingress)
    return {"status": "PASS", "rtp_pairs": result}


if __name__ == "__main__":
    capture, evidence = map(Path, sys.argv[1:])
    result = audit_media(capture, json.loads(evidence.read_bytes()))
    print(json.dumps(result, indent=2))
