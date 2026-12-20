"""Calibre PCMA entre Hostinger e Lightsail em rede privada WireGuard."""

import argparse
import base64
import hashlib
import io
import ipaddress
import json
from pathlib import Path
import queue
import re
import secrets
import shlex
import subprocess
import tarfile
import threading
import time

from hold_kernel import MIN_PCMA_PACKETS_PER_S
from hold_plan import DEFAULT_BUDGET, WINDOWS, SafetyBudget, hold_plan


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HOSTS = {"hostinger": "luminor-hostinger-vps", "lightsail": "luminor-sbc-lab"}
SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
       "-o", "ConnectionAttempts=2", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=5"]


RUNTIME_FILES = ("bin/opensips", "bin/rtpengine", "opensips-example.cfg")


def runtime_index(path):
    if path is None:
        return None
    with path.open(encoding="utf-8") as source:
        value = json.load(source)
    if not isinstance(value, dict) or not isinstance(value.get("diretorio"), str):
        raise ValueError("índice de runtime inválido")
    root = value["diretorio"]
    if not re.fullmatch(r"/var/tmp/luminor-candidate-[0-9a-f]{7}\.[A-Za-z0-9]+/runtime\.[A-Za-z0-9]+", root):
        raise ValueError("use um runtime preparado no diretório privado do candidato")
    hashes = value.get("sha256")
    if not isinstance(hashes, dict) or set(hashes) != set(RUNTIME_FILES) or any(
        not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) for digest in hashes.values()
    ):
        raise ValueError("índice de runtime exige os três SHA-256 verificados")
    return (root + "\n" + "".join(f"{hashes[name]}  {name}\n" for name in RUNTIME_FILES)).encode("ascii")


WARMUP_RESERVE_SECONDS = 35


def command(role, job, runtime, hold=None, host=None, forwarding="userspace", caps=2, rc2=None,
            budget=DEFAULT_BUDGET, qualify=False, local_bridge=False, local_sbc_vcpus=2, warmup=False,
            capture_sink=False, trace_socket=None, trace_socket_sha256=None, stored_capture_mib=None):
    host = host or ("hostinger" if role == "sbc" else "lightsail")
    if host == "lightsail" and role == "sbc" and runtime is None:
        raise ValueError("a Lightsail requer seu próprio runtime validado")
    local_kernel = local_bridge and qualify and host == "lightsail" and forwarding == "kernel"
    if forwarding not in {"userspace", "kernel", "auto"} or (
        forwarding != "userspace" and (hold is None or runtime is None or (role != "sbc" and not local_kernel))
    ) or (forwarding == "kernel" and host != "lightsail"):
        raise ValueError("AUTO e Kernel exigem rodada curta e runtime pareado do SBC. Kernel exige Lightsail.")
    if warmup and (role != "generator" or not hold or not qualify or not local_bridge or not runtime
                   or host != "lightsail" or forwarding not in {"userspace", "kernel"}
                   or local_sbc_vcpus != 1 or rc2):
        raise ValueError("Aquecimento exige diagnóstico Bridge PCMA local na Lightsail")
    if capture_sink not in (False, True, "gzip"):
        raise ValueError("Modo de captura local desconhecido")
    if capture_sink and (role != "generator" or not local_kernel or not hold or not runtime
                         or local_sbc_vcpus != 1 or rc2 or warmup):
        raise ValueError("Capture sink exige diagnóstico local PCMA Kernel na Lightsail")
    if trace_socket is not None or trace_socket_sha256 is not None:
        if (not trace_socket or not re.fullmatch(
                r"/var/tmp/luminor-[A-Za-z0-9._-]+(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)*/strace", trace_socket)
                or not trace_socket_sha256 or not re.fullmatch(r"[0-9a-f]{64}", trace_socket_sha256)):
            raise ValueError("Trace de sockets exige caminho privado absoluto do strace e SHA-256")
        if (role != "generator" or not hold or not qualify or not local_bridge or not runtime
                or (host, forwarding, local_sbc_vcpus) != ("lightsail", "userspace", 1)
                or rc2 or warmup or capture_sink or hold[0] > 150 or hold[1] not in (30, 60)):
            raise ValueError("Trace de sockets exige Bridge PCMA Userspace local na Lightsail, 30/60 s e até 150 chamadas")
    local_rc2 = bool(rc2 and local_bridge)
    if local_rc2 and (role != "generator" or not qualify or host not in {"hostinger", "lightsail"}
                      or forwarding != "userspace" or runtime is None):
        raise ValueError("RC.2 local exige host de bancada, runtime pareado e Userspace")
    profile = "rc2-local" if local_rc2 else f"rc2-routed-{role}" if rc2 else None
    plan = hold_plan(hold[0], caps, hold[1], budget, profile=profile) if hold is not None else None
    if stored_capture_mib is not None and (
        capture_sink != "gzip" or type(stored_capture_mib) is not int or not 32 <= stored_capture_mib <= plan.file_mib
    ):
        raise ValueError("Teto compactado exige gzip e 32 MiB até o teto original do plano")
    if plan and plan.window > 60 and role == "sbc" and (runtime is None or forwarding != "userspace"):
        raise ValueError("Janelas longas exigem SBC Userspace e runtime pareado")
    if rc2 and (not plan or forwarding != "userspace" or (role == "sbc" and runtime is None)):
        raise ValueError("RC.2 roteado exige um patamar Userspace e runtime pareado no SBC")
    files = {
        "routed_node.sh": HERE / "routed_node.sh",
        "lab/performance/verify_routed_pcma.py": HERE / "verify_routed_pcma.py",
        "lab/rtpengine_ng.py": ROOT / "lab/rtpengine_ng.py",
        "lab/verify-mixed-cdr-rtp.py": ROOT / "lab/verify-mixed-cdr-rtp.py",
        "lab/sipp/check-pcma-tones.py": ROOT / "lab/sipp/check-pcma-tones.py",
    }
    if role == "sbc":
        files["routed_sbc.sh"] = HERE / "routed_sbc.sh"
    else:
        files["routed_generator.sh"] = HERE / "routed_generator.sh"
        for scenario in ("p0-uac.xml", "p0-uas.xml"):
            files[scenario] = ROOT / "lab/sipp" / scenario
    if hold is not None:
        if plan.watch:
            files["lab/performance/routed_watch.py"] = HERE / "routed_watch.py"
            files["lab/performance/routed_resource.py"] = HERE / "routed_resource.py"
        for name in ("hold_rtp.py", "hold_sip.py", "hold_sampler.py", "hold_metrics.py", "hold_plan.py"):
            files[f"lab/performance/{name}"] = HERE / name
        if forwarding in {"kernel", "auto"} and host == "lightsail":
            files["lab/performance/hold_kernel.py"] = HERE / "hold_kernel.py"
        if forwarding == "auto":
            files["lab/performance/routed_auto.py"] = HERE / "routed_auto.py"
            files["installer/rtpengine-runtime.py"] = ROOT / "installer/rtpengine-runtime.py"
        if role == "generator":
            files["routed_hold.sh"] = HERE / "routed_hold.sh"
    if rc2:
        for name in ("routed_rc2.py", "rc2_runner.py", "rc2_report.py", "rc2_routed_media.py"):
            files[f"lab/performance/{name}"] = HERE / name
        files["lab/verify-rc2-dual-rtpengine.py"] = ROOT / "lab/verify-rc2-dual-rtpengine.py"
        if role == "sbc" or local_rc2:
            compiler = ROOT / "engines/opensips"
            for source in (*compiler.glob("*.py"), compiler / "templates/p0.cfg",
                           compiler / "templates/p1-trunks.example.json", ROOT / "lab/sipp/p0-uac.xml"):
                files[source.relative_to(ROOT).as_posix()] = source
        if role == "generator":
            files["p0-uas-g729.xml"] = ROOT / "lab/sipp/p0-uas-g729.xml"
    if local_bridge and (not qualify or runtime is None or
                         (host, local_sbc_vcpus) not in {("hostinger", 1), ("hostinger", 2), ("lightsail", 1)}):
        raise ValueError("Bridge local exige runtime pareado e afinidade suportada em namespace isolado")
    if qualify:
        if not plan or role != "generator" or (rc2 and not local_rc2):
            raise ValueError("Qualificação isolada exige um patamar PCMA ou RC.2 local")
        files["routed_qualify.sh"] = HERE / "routed_qualify.sh"
        files["lab/performance/routed_watch.py"] = HERE / "routed_watch.py"
        files["lab/performance/routed_resource.py"] = HERE / "routed_resource.py"
    if capture_sink:
        files["lab/performance/capture_sink.py"] = HERE / "capture_sink.py"
    if local_bridge:
        files["routed_sbc.sh"] = HERE / "routed_sbc.sh"
        for name in ("rc2_report.py", "bridge_internal_latency.py"):
            files[f"lab/performance/{name}"] = HERE / name
        files["lab/check-p7-media-call-correlation.py"] = ROOT / "lab/check-p7-media-call-correlation.py"
    contents = {name: file.read_bytes().replace(b"\r\n", b"\n") for name, file in files.items()}
    if rc2:
        contents.update(rc2.files("sbc" if local_rc2 else role))
    if trace_socket is not None:
        contents["socket-trace.index"] = f"{trace_socket}\n{trace_socket_sha256}\n".encode("ascii")
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
        for name, data in contents.items():
            entry = tarfile.TarInfo(name)
            entry.mode, entry.size = 0o600, len(data)
            bundle.addfile(entry, io.BytesIO(data))
        if runtime is not None and (role == "sbc" or local_bridge):
            entry = tarfile.TarInfo("runtime.index")
            entry.mode, entry.size = 0o600, len(runtime)
            bundle.addfile(entry, io.BytesIO(runtime))
    data = archive.getvalue()
    content = base64.b64encode(data).decode()
    digest = hashlib.sha256(data).hexdigest()
    mode, seconds, fsize = ("hold", plan.runtime_s, f"{plan.file_mib}M") if plan else ("pilot", 170, "64M")
    hold_args = " " + " ".join(map(str, (hold[0], caps, hold[1], *budget.as_args()))) if plan else ""
    descriptor_limit = (budget.generator_fds if role == "generator" and not local_bridge
                        else max(1024, 4*hold[0]+256) if plan else 1024)
    root = f"/var/tmp/luminor-routed-{job}" if hold is not None else f"/tmp/luminor-routed-{job}"
    unit = f"luminor-perf-{role}-{job}"
    lock = "/run/luminor-p7-native.lock" if host == "hostinger" else '"$HOME/luminor-lab/aws-suite.lock"'
    sudo = "" if host == "hostinger" else "sudo -n "
    scope = "local-kernel" if local_kernel else ("local-bridge" if local_bridge else "direct")
    entry = (f"{root}/routed_qualify.sh {job} {host} {scope} {local_sbc_vcpus}{hold_args}" if qualify else
             f"{root}/routed_node.sh {role} {job} {mode} {host} {forwarding}{hold_args}")
    if warmup:
        entry += " --aquecimento"
        seconds += WARMUP_RESERVE_SECONDS
    if capture_sink:
        entry += " --captura-compacta" if capture_sink == "gzip" else " --captura-sink"
    if stored_capture_mib is not None:
        entry += f" {stored_capture_mib}"
        fsize = f"{stored_capture_mib}M"
    memory_mib = 1024 if local_bridge and host == "hostinger" else 275
    queue_wait = 30 if local_rc2 and host == "lightsail" else 0
    lock_option = f"-w {queue_wait}" if queue_wait else "-n"
    launch = (f"{sudo}systemd-run --quiet --pipe --wait --collect --unit={unit} "
              f"-p RuntimeMaxSec={seconds + queue_wait}s -p TimeoutStopSec=15s -p KillMode=control-group "
              f"-p TasksMax=96 -p MemoryMax={memory_mib}M -p LimitNOFILE={descriptor_limit} -p LimitFSIZE={fsize} -p UMask=0077 "
              f"-p WorkingDirectory={root} /usr/bin/flock {lock_option} -E 75 {lock} "
              f"/bin/bash {entry}")
    shell = (f'set -eu; umask 077; IFS= read -r -t 45 payload; mkdir -m 700 {root}; cd {root}; '
             'printf %s "$payload" | tr -d "\\r" | base64 -d > suite.tar.gz; unset payload; '
             f"printf '%s  suite.tar.gz\\n' {digest} | sha256sum -c - >&2; "
             f"tar --no-same-owner -xzf suite.tar.gz; exec {launch}")
    return [*SSH, HOSTS[host], "bash -c " + shlex.quote(shell)], content


def auto_userspace_carries_rtp(metrics, calls):
    if metrics is None:
        return False
    elapsed = metrics["cobertura"]["intervalo_monotonico_s"]
    udp = metrics["rede"]["udp_delta"]
    if elapsed <= 0 or udp is None:
        return False
    # Cada diálogo produz duas pernas de 50 pacotes/s em cada sentido.
    minimum = 2 * calls * MIN_PCMA_PACKETS_PER_S * elapsed
    return all(udp.get(counter, 0) >= minimum for counter in ("InDatagrams", "OutDatagrams"))


def hold_issues(summary, forwarding="userspace", sbc_host="hostinger"):
    generator, sbc = summary["hold"], summary["sbc"]
    issues = []
    if summary["sessions_after"]:
        issues.append("sessões NG residuais")
    if generator["uac_status"] or generator["uas_status"]:
        issues.append("SIPp encerrou com erro")
    for side, party in (("gerador", generator), ("SBC", sbc)):
        if not party["capture_complete"]:
            issues.append(f"captura incompleta no {side}")
        for name in ("sip", "rtp", "metrics"):
            if party[name] is None:
                issues.append(f"{name} indefinido no {side}")
        if party["rtp"] is not None and not party["rtp"]["valid"]:
            issues.append(f"integridade RTP insuficiente no {side}")
        if party["metrics"] is not None:
            events = party["metrics"]["cgroup"]["memoria"]["delta_eventos"] or {}
            if any(events.get(event, 0) for event in ("oom", "oom_kill", "oom_group_kill")):
                issues.append(f"evento OOM no {side}")
    if forwarding == "auto":
        auto = sbc.get("auto_path") or {}
        expected = ("kernel", 42, "requesting kernel table 42") if sbc_host == "lightsail" else (
            "userspace", -1, "kernel module unavailable"
        )
        if (auto.get("effective"), auto.get("table"), auto.get("decision")) != expected:
            issues.append("caminho efetivo AUTO divergente da condição esperada")
        if sbc_host == "hostinger" and not auto_userspace_carries_rtp(sbc["metrics"], generator["calls"]):
            issues.append("AUTO sem evidência do tráfego PCMA nos sockets UDP do SBC")
    if forwarding == "kernel" or (forwarding == "auto" and sbc_host == "lightsail"):
        issues.extend(kernel_issues(sbc))
    if generator["rtp"] is not None and sbc["rtp"] is not None:
        for name, data in generator["rtp"]["legs"].items():
            if data["sequence_sha256"] != sbc["rtp"]["legs"][name]["sequence_sha256"]:
                issues.append(f"sequências diferentes nas capturas de {name}")
    return issues


def kernel_issues(report):
    kernel = report.get("kernel")
    if not kernel or not kernel["valid"] or report["kernel_status"] != 0:
        return ["encaminhamento kernel sem evidência válida por porta"]
    if report["rtp"] is not None:
        ports = {port for leg in ("uac_sbc", "uas_sbc")
                 for port in report["rtp"]["legs"][leg]["destination_ports"]}
        if ports != set(kernel["ports"]):
            return ["portas RTP capturadas divergem da tabela de kernel"]
    return []


def rc2_link_deficits(generator, sbc):
    if not generator["capture_complete"] or not sbc["capture_complete"]:
        return {}
    counts = []
    for side in (generator, sbc):
        legs = (side.get("rtp") or {}).get("legs", {})
        counts.append(side.get("rc2_counts") or {name: leg["pacotes"] for name, leg in legs.items()})
    origin, relay = counts
    names = ("g711_entrada", "g729_entrada", "g711_saida", "g729_saida")
    if any(name not in origin or name not in relay for name in names):
        return {}
    deltas = {name: (origin[name] - relay[name]) if name.endswith("_entrada") else (relay[name] - origin[name])
              for name in names}
    return {name: delta for name, delta in deltas.items() if delta > 0}


def run(job, evidence, caps, runtime, hold=None, sbc_host="hostinger", forwarding="userspace", rc2=None,
        budget=DEFAULT_BUDGET):
    profile = "rc2-routed-generator" if rc2 else None
    plan = hold_plan(hold[0], caps, hold[1], budget, profile=profile) if hold is not None else None
    hosts = {"sbc": sbc_host, "generator": "lightsail" if sbc_host == "hostinger" else "hostinger"}
    anchor = "sbc" if sbc_host == "hostinger" else "generator"
    initiator = "generator" if anchor == "sbc" else "sbc"
    options = subprocess.check_output(["ssh", "-G", HOSTS["hostinger"]], text=True, stderr=subprocess.DEVNULL)
    endpoint = ipaddress.IPv4Address(next(line.split()[1] for line in options.splitlines() if line.startswith("hostname ")))
    events = queue.Queue()
    peers = {}
    workers = []

    def collect(role, stream, suffix):
        with (evidence / f"{role}-{suffix}.log").open("w", encoding="utf-8") as log:
            for raw in stream:
                line = raw.strip()
                if not line.startswith("KEY "):
                    log.write(raw)
                    log.flush()
                if suffix == "stdout":
                    events.put((role, line))
        if suffix == "stdout":
            events.put((role, None))

    def send(role, line):
        stream = peers[role].stdin
        stream.write(line + "\n")
        stream.flush()

    def expect(callback, seconds, ended_ok=()):
        till = time.monotonic() + seconds
        while True:
            try:
                role, line = events.get(timeout=max(0, till - time.monotonic()))
            except queue.Empty as error:
                raise TimeoutError("routed-pilot stage timed out") from error
            if line is None:
                if role in ended_ok:
                    continue
                raise RuntimeError(f"{role} ended early")
            if callback(role, line):
                return line

    try:
        for role, host in hosts.items():
            role_mode = forwarding if role == "sbc" else "userspace"
            ssh_command, archive = command(role, job, runtime, hold, host, role_mode, caps, rc2, budget)
            proc = subprocess.Popen(ssh_command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, encoding="utf-8", errors="replace", bufsize=1)
            peers[role] = proc
            for stream, suffix in ((proc.stdout, "stdout"), (proc.stderr, "stderr")):
                worker = threading.Thread(target=collect, args=(role, stream, suffix), daemon=True)
                worker.start()
                workers.append(worker)
            send(role, archive)
        published, ready = {}, set()

        def keyed(role, line):
            if line.startswith("KEY "):
                published[role] = line.split()[1]
            return len(published) == 2

        expect(keyed, 65)
        send(anchor, published[initiator] + " none")
        send(initiator, published[anchor] + f" {endpoint}:51820")

        def running(role, line):
            if line in ("READY SBC", "READY generator"):
                ready.add(role)
            return len(ready) == 2

        expect(running, 20)
        send(initiator, "probe")
        probe = expect(lambda role, line: role == initiator and line.startswith("ROUTED "), 16)
        if probe != "ROUTED OK":
            raise RuntimeError("a rota WireGuard privada não estabeleceu")
        print("Rota privada WireGuard e handshake verificados", flush=True)
        if hold is None:
            stages = [("smoke", 1), (f"cps{caps}", 60 * caps)]
        else:
            calls, window = hold
            stages = [] if rc2 else [("smoke", 1)]
            stages.append((f"hold-{calls}-{caps}-{window}", calls))
        valid = True
        staged = {}
        for stage, calls in stages:
            if stage != "smoke":
                send("sbc", "record")
                expect(lambda role, line: role == "sbc" and line == "RECORDING", 8)
            if stage.startswith("hold-"):
                codec = rc2.codec if rc2 else "PCMA"
                print(f"Patamar {codec} iniciado: {calls} chamadas, {caps} CAPS, janela de {plan.window} s", flush=True)
            send("generator", stage)
            result = expect(lambda role, line: role == "generator"
                            and line.startswith(('{"uac":', '{"hold":', 'CASE FAILED ')),
                            plan.generator_deadline_s if stage.startswith("hold-") else 105)
            if not result.startswith("{"):
                raise RuntimeError(result)
            summary = json.loads(result)
            if stage.startswith("hold-"):
                (evidence / "hold-gerador.provisorio.json").write_text(json.dumps(summary, indent=2) + "\n",
                                                                    encoding="utf-8")
            expect(lambda role, line: line == f"CASE OK {stage}", 8)
            send("sbc", "sessions")
            summary["sessions_after"] = int(expect(lambda role, line: line.startswith("SESSIONS "), 8).split()[-1])
            if stage.startswith("hold-"):
                data = summary["hold"]
                if (data["calls"], data["caps_configured"], data["media_s"], data["window_s"]) != (
                    calls, caps, plan.media_s, plan.window
                ):
                    raise ValueError("Relatório do gerador divergiu do patamar reservado")
                send("sbc", f"stop_hold_record-{calls}-{plan.media_s}-{plan.window}")
                report = expect(lambda role, line: role == "sbc" and line.startswith("HOLD_CAPTURE "),
                                plan.analysis_deadline_s)
                summary["sbc"] = json.loads(report.split(" ", 1)[1])
                summary["issues"] = hold_issues(summary, forwarding, sbc_host)
                if rc2:
                    proof = summary["sbc"].get("rc2") or {}
                    if (proof.get("variant"), proof.get("codec"), proof.get("sessions_after")) != (
                        rc2.variant, rc2.codec, 0
                    ):
                        summary["issues"].append("Prova de identidade e drenagem RC.2 ausente")
                    deficits = rc2_link_deficits(summary["hold"], summary["sbc"])
                    if deficits:
                        summary["issues"].append("FAIL_NETWORK déficit de quadros entre os pontos de captura")
                        summary["rc2_link_deficits"] = deficits
                    summary["rc2_variant"] = rc2.variant
                    summary["rc2_codec"] = rc2.codec
                    summary["rc2_runtime_index_sha256"] = hashlib.sha256(runtime).hexdigest()
                valid = not summary["issues"]
            elif stage != "smoke":
                send("sbc", f"stop_record-{calls}")
                report = expect(lambda role, line: role == "sbc" and line.startswith("RECORDED "), 12)
                summary["sbc_rtp_sha256"] = report.split()[1]
            if not stage.startswith("hold-") and (summary["sessions_after"] or any(
                summary[leg]["completed"] != calls or summary[leg]["failed"] or
                summary[leg]["received_media_packets"] != calls * 100 for leg in ("uac", "uas")
            )):
                valid = False
            summary["hosts"] = hosts
            summary["forwarding"] = forwarding
            summary["scope"] = plan.scope if stage.startswith("hold-") else "calibracao"
            summary["status"] = "provisorio"
            summary["quality_valid"] = valid
            (evidence / f"{stage}.provisorio.json").write_text(json.dumps(summary, indent=2) + "\n",
                                                               encoding="utf-8")
            staged[stage] = summary
            if not valid:
                break
        finished = set()

        def reached_teardown(role, line):
            if line == "TEARDOWN OK":
                finished.add(role)
            return finished == set(peers)

        for role in peers:
            send(role, "finish")
        expect(reached_teardown, 15, finished)
        for role, proc in peers.items():
            if proc.wait(timeout=15) != 0:
                raise RuntimeError(f"teardown falhou: {role}")
        if not valid:
            reasons = ", ".join(staged[stage].get("issues", ()))
            raise RuntimeError(f"{stage} reprovou no controle. {reasons}".rstrip())
        for stage, summary in staged.items():
            summary["status"] = "preliminar" if stage.startswith("hold-") else "calibracao"
            (evidence / f"{stage}.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
            print(f"{stage} {json.dumps(summary)}", flush=True)
    finally:
        for proc in peers.values():
            try:
                proc.stdin.close()
            except OSError:
                pass
        for proc in peers.values():
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        for worker in workers:
            worker.join(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caps", type=int, required=True)
    parser.add_argument("--hold-calls", type=int)
    parser.add_argument("--window", type=int, choices=WINDOWS, default=60)
    parser.add_argument("--max-pcap-mib", type=int, default=DEFAULT_BUDGET.capture_mib)
    parser.add_argument("--reserve-disk-mib", type=int, default=DEFAULT_BUDGET.reserve_disk_mib)
    parser.add_argument("--reserve-ram-mib", type=int, default=DEFAULT_BUDGET.reserve_ram_mib)
    parser.add_argument("--generator-fds", type=int, default=DEFAULT_BUDGET.generator_fds)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--sbc-host", choices=tuple(HOSTS), default="hostinger")
    parser.add_argument("--forwarding", choices=("userspace", "kernel", "auto"), default="userspace")
    parser.add_argument("--sbc-runtime", type=Path, help="índice privado do runtime pareado")
    parser.add_argument("--rc2-codec", choices=("PCMA", "PCMU"))
    parser.add_argument("--rc2-variant", choices=("reference", "optimized"))
    parser.add_argument("--rc2-inputs", type=Path)
    args = parser.parse_args()
    rc2 = None
    if any((args.rc2_codec, args.rc2_variant, args.rc2_inputs)):
        if not all((args.rc2_codec, args.rc2_variant, args.rc2_inputs, args.hold_calls, args.sbc_runtime)):
            parser.error("RC.2 exige codec, variante, pacote privado, patamar e runtime pareado")
        if args.forwarding != "userspace":
            parser.error("RC.2 roteado exige Userspace")
        from routed_rc2 import read_profile
        try:
            rc2 = read_profile(args.rc2_codec, args.rc2_variant, args.rc2_inputs)
        except (OSError, ValueError, tarfile.TarError) as error:
            parser.error(str(error))
    if args.hold_calls is None and args.window > 60:
        parser.error("Janelas longas exigem um degrau de concorrência")
    if args.hold_calls is None and args.caps not in (2, 4, 8):
        parser.error("O piloto clássico aceita 2, 4 ou 8 CAPS. Use --hold-calls para taxas dinâmicas.")
    budget = SafetyBudget(args.max_pcap_mib, args.reserve_disk_mib, args.reserve_ram_mib, args.generator_fds)
    if args.sbc_host == "lightsail" and args.sbc_runtime is None:
        parser.error("a Lightsail requer o índice privado do seu próprio runtime")
    hold = (args.hold_calls, args.window) if args.hold_calls is not None else None
    if args.window > 60 and (args.forwarding != "userspace" or args.sbc_runtime is None):
        parser.error("Janelas longas exigem SBC Userspace e runtime pareado")
    if args.forwarding != "userspace" and (hold is None or args.sbc_runtime is None):
        parser.error("AUTO e Kernel exigem um degrau de concorrência e runtime pareado")
    if args.forwarding == "kernel" and args.sbc_host != "lightsail":
        parser.error("kernel exige a Lightsail")
    job = secrets.token_hex(6)
    base = args.evidencias.resolve(strict=True)
    if not base.is_dir() or base.is_relative_to(ROOT):
        parser.error("use um diretório privado de evidências fora do repositório")
    evidence = base / f"routed-{job}"
    evidence.mkdir(mode=0o700)
    print(f"Routed pilot {job}", flush=True)
    try:
        run(job, evidence, args.caps, runtime_index(args.sbc_runtime), hold, args.sbc_host, args.forwarding, rc2, budget)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        (evidence / "falha.txt").write_text(str(exc) + "\n", encoding="utf-8")
        parser.exit(1, f"{exc}\n")
