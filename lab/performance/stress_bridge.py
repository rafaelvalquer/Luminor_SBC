"""Descubra patamares Bridge com qualificação independente do gerador e diagnóstico."""
import argparse
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
import secrets
import subprocess
import sys

from campaign import REFINEMENT_TOLERANCE
from capture_sink import valid_lightsail_capture
from hold_plan import DEFAULT_BUDGET, WINDOWS, ResourceLimit, SafetyBudget, hold_plan
from hold_series import ROOT, atomic_json, controller_lock, digest, executor_alive, now
from routed_calibration import HOSTS, WARMUP_RESERVE_SECONDS, command, kernel_issues, runtime_index


PASS = "PASS"
SBC = "FAIL_SBC"
GEN = "FAIL_GENERATOR"
NETWORK = "FAIL_NETWORK"
CAPTURE = "FAIL_CAPTURE"
RESOURCE = "FAIL_RESOURCE_LIMIT"
INVALID = "INVALID_EVIDENCE"
UNSUPPORTED = "UNSUPPORTED"
RUNNING = "EM_ANDAMENTO"
INBOUND = ("uac_sbc", "uas_sbc")
OUTBOUND = ("sbc_uac", "sbc_uas")


def oom(metrics):
    if not metrics:
        return False
    events = metrics["cgroup"]["memoria"]["delta_eventos"] or {}
    return any(events.get(key, 0) for key in ("oom", "oom_kill", "oom_group_kill"))


def leg_valid(leg, calls, seconds):
    return (
        leg["flows"] == calls and leg["min_frames_per_flow"] == seconds*50
        and leg["max_frames_per_flow"] == seconds*50 and leg["window_continuous"]
        and not any(leg[key] for key in ("duplicates", "payload_errors", "cadence_errors",
                                        "offset_errors", "sequence_gaps"))
    )


def classify(report, failure=""):
    if "FAIL_RESOURCE_LIMIT" in failure:
        return RESOURCE, "guarda de recursos da bancada"
    if "FAIL_CAPTURE" in failure:
        return CAPTURE, "captura inválida ou interrompida"
    if "UNSUPPORTED" in failure:
        return UNSUPPORTED, "modo indisponível na bancada"
    if not report or "hold" not in report or "sbc" not in report:
        return INVALID, "relatório dos dois pontos de captura ausente"
    generator, sbc = report["hold"], report["sbc"]
    if any(oom(side.get("metrics")) for side in (generator, sbc)):
        return RESOURCE, "OOM no cgroup da rodada"
    if not generator["capture_complete"] or not sbc["capture_complete"]:
        return CAPTURE, "o capturador perdeu pacotes ou encerrou com erro"
    if report.get("quality_valid") and report.get("status") == "preliminar":
        actual = (generator.get("sip") or {}).get("caps_observed")
        if actual is None or actual < .99 * generator["caps_configured"]:
            return GEN, "taxa de tentativas observada abaixo da oferta reservada"
        return PASS, "patamar exploratório confirmado com drenagem"
    if not generator.get("rtp") or not sbc.get("rtp") or not generator.get("sip") or not sbc.get("sip"):
        return INVALID, "SIP ou RTP sem cobertura suficiente para atribuição"
    glegs, slegs = generator["rtp"]["legs"], sbc["rtp"]["legs"]
    calls, seconds = generator["calls"], generator["media_s"]
    if not all(leg_valid(glegs[key], calls, seconds) for key in INBOUND):
        return GEN, "o PCAP na própria origem não comprova emissão PCMA íntegra"
    if any(glegs[key]["sequence_sha256"] != slegs[key]["sequence_sha256"] for key in INBOUND):
        return NETWORK, "divergência entre emissão do gerador e entrada do SBC"
    if not all(leg_valid(slegs[key], calls, seconds) for key in INBOUND):
        return INVALID, "a entrada do SBC perdeu integridade de mídia ou de janela"
    if not all(leg_valid(slegs[key], calls, seconds) for key in OUTBOUND):
        return SBC, "entrada íntegra nos dois sentidos e saída do relay degradada"
    if any(glegs[key]["sequence_sha256"] != slegs[key]["sequence_sha256"] for key in OUTBOUND):
        return NETWORK, "divergência entre saída do SBC e recepção do gerador"
    return INVALID, "a evidência não localiza a falha no produto"


def next_load(attempts, start, ceiling, growth):
    observed = {entry["carga"]: entry["status"] for entry in attempts}
    passed = {load for load, status in observed.items() if status == PASS}
    failed = {load for load, status in observed.items() if status == SBC}
    lower = max(passed, default=0)
    higher = min(failed, default=None)
    if higher is not None:
        if not lower or lower >= higher or (higher-lower) <= max(1, lower*REFINEMENT_TOLERANCE):
            return None
        return (lower+higher)//2, 300
    if lower >= ceiling:
        return None
    return min(ceiling, ceil(lower*growth)) if lower else start, 60


def classify_local(report, drained):
    sip, rtp = report["sip"], report["rtp"]
    if not drained or not sip or not rtp or report["uac_status"] or report["uas_status"]:
        return INVALID
    if (sip["caps_observed"] or 0) < report["caps_configured"]*.99:
        return GEN
    # Uma captura em loopback não tem a confirmação independente dos dois hosts.
    return PASS if rtp["valid"] else INVALID


def capture_proof_valid(report, plan, mode, stored_capture_mib):
    proof = report.get("capture_sink")
    if (not report["capture_complete"] or not isinstance(proof, dict)
            or proof.get("writer_status") != 0 or proof.get("bytes_verified") is not True):
        return False
    if mode != "gzip":
        return (proof.get("method") == "fifo_writeback"
                and valid_lightsail_capture(proof.get("stats"), report.get("pcap_bytes")))
    decoded, original = report.get("rtp"), report.get("pcap_bytes")
    stored, stored_sha = proof.get("stored_bytes"), proof.get("stored_sha256")
    raw_limit = plan.file_mib * 1024**2
    stored_limit = (stored_capture_mib if stored_capture_mib is not None else plan.file_mib) * 1024**2
    return (proof.get("method") == "fifo_gzip" and proof.get("raw_limit_bytes") == raw_limit
            and proof.get("stored_limit_bytes") == stored_limit
            and isinstance(decoded, dict) and decoded.get("pcap_bytes") == original
            and type(original) is int and 24 <= original <= raw_limit
            and type(stored) is int and 24 <= stored <= stored_limit
            and isinstance(stored_sha, str) and re.fullmatch(r"[0-9a-f]{64}", stored_sha) is not None
            and valid_lightsail_capture(proof.get("stats"), stored, decoded=decoded))


def qualify(path, host, calls, caps, window, budget, local_runtime=None, job=None, local_sbc_vcpus=2,
            forwarding="userspace", warmup=False, capture_sink=False, trace_socket=None, trace_socket_sha256=None,
            stored_capture_mib=None):
    job = job or secrets.token_hex(6)
    ssh, payload = command("generator", job, local_runtime, (calls, window), host, forwarding, caps=caps,
                           budget=budget, qualify=True, local_bridge=local_runtime is not None,
                           local_sbc_vcpus=local_sbc_vcpus, warmup=warmup, capture_sink=capture_sink,
                           trace_socket=trace_socket, trace_socket_sha256=trace_socket_sha256,
                           stored_capture_mib=stored_capture_mib)
    plan = hold_plan(calls, caps, window, budget)
    timeout = plan.runtime_s + 45 + (WARMUP_RESERVE_SECONDS if warmup else 0)
    stdout, stderr = path/"qualify-stdout.log", path/"qualify-stderr.log"
    with stdout.open("xb") as output, stderr.open("xb") as errors:
        with subprocess.Popen(ssh, stdin=subprocess.PIPE, stdout=output, stderr=errors) as process:
            try:
                process.stdin.write((payload+"\n").encode("ascii"))
                process.stdin.flush()
                result = process.wait(timeout=timeout)
            finally:
                process.stdin.close()
                if process.poll() is None:
                    try:
                        process.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
    lines = stdout.read_text(encoding="utf-8", errors="replace").splitlines()
    if "FAIL_RESOURCE_LIMIT" in stderr.read_text(encoding="utf-8", errors="replace"):
        return RESOURCE, job
    report = next((json.loads(line)["hold"] for line in lines if line.startswith('{"hold":')), None)
    if result or "TEARDOWN OK" not in lines or not report:
        return INVALID, job
    metrics = report.get("metrics")
    if not metrics and (not capture_sink or report["capture_complete"]):
        return INVALID, job
    if not capture_sink and not report["capture_complete"]:
        return CAPTURE, job
    if metrics and oom(metrics):
        return RESOURCE, job
    if local_runtime is not None:
        warmup_proof = None
        if warmup:
            markers = [line.removeprefix("WARMUP PROOF ") for line in lines if line.startswith("WARMUP PROOF ")]
            if len(markers) != 1:
                return INVALID, job
            warmup_proof = json.loads(markers[0])
            if (not isinstance(warmup_proof, dict) or warmup_proof.get("chamadas") != 1
                    or warmup_proof.get("sessoes_ng_finais") != 0 or not warmup_proof.get("sha256")):
                return INVALID, job
        trace_proof = None
        if trace_socket:
            prefix = "SOCKET TRACE PROOF "
            markers = [line.removeprefix(prefix) for line in lines if line.startswith(prefix)]
            if len(markers) != 1:
                return INVALID, job
            trace_proof = json.loads(markers[0])
            if (not isinstance(trace_proof, dict)
                    or trace_proof.get("instrumentacao") != "strace_socket_bind_epoll_ctl"
                    or trace_proof.get("strace_sha256") != trace_socket_sha256
                    or not isinstance(trace_proof.get("sha256"), dict)
                    or not trace_proof["sha256"].get("syscalls.log")):
                return INVALID, job
        drained = "NG DRAINED" in lines
        if capture_sink and not capture_proof_valid(report, plan, capture_sink, stored_capture_mib):
            status = CAPTURE
        else:
            status = classify_local(report, drained)
            if forwarding == "kernel" and kernel_issues(report):
                status = INVALID
        atomic_json(path/"diagnostico.json", {
            "escopo": "bridge_userspace_local_strace" if trace_socket else f"bridge_{forwarding}_local",
            "host": host, "job": job, "status": status,
            "sessoes_ng_finais": 0 if drained else None, "sha256_runtime_index": sha256(local_runtime).hexdigest(),
            "cpus_sbc": list(range(local_sbc_vcpus)), "cpus_gerador_captura": [1] if host == "lightsail" else [2, 3],
            "relatorio": report,
            **({"aquecimento": warmup_proof} if warmup else {}),
            **({"trace_socket": trace_proof} if trace_socket else {}),
        })
        return status, job
    if not report["rtp"] or not report["rtp"]["valid"] or report["uac_status"] or report["uas_status"]:
        return GEN, job
    sip = report["sip"]
    cpu = report["metrics"]["sistema"]["por_cpu"]
    udp = report["metrics"]["rede"]["udp_delta"]
    workers = [proc for proc in report["metrics"]["processos"]["processos"] if proc["nome"] == "sipp"]
    if (not sip or sip["caps_observed"] is None or not cpu or not udp or len(workers) != 2
            or any(proc.get("maior_fd_amostrado") is None for proc in workers)):
        return INVALID, job
    if (sip["caps_observed"] < caps*.99 or any(entry["execucao_pct"] > 90 for entry in cpu.values())
            or any(proc["maior_fd_amostrado"] >= budget.generator_fds - 8 for proc in workers)
            or any(udp.get(field, 0) for field in ("RcvbufErrors", "SndbufErrors", "InErrors"))):
        return GEN, job
    atomic_json(path / "qualificacao.json", {
        "host": host, "job": job, "chamadas": calls, "caps": caps, "janela": window,
        "relatorio": report, "status": PASS,
    })
    return PASS, job


def final_report(path):
    reports = sorted(path.glob("routed-*/hold-*.json"))
    matches = [item for item in reports if not item.name.endswith(".provisorio.json")]
    return matches[0] if len(matches) == 1 and matches[0].resolve().is_relative_to(path.resolve()) else None


def assess_attempt(path, ret):
    reports = sorted(path.glob("routed-*/hold-*.json"))
    primary = [item for item in reports if not item.name.endswith(".provisorio.json")]
    candidates = primary or [item for item in reports if not item.name.startswith("hold-gerador.")]
    report = json.loads(candidates[0].read_bytes()) if len(candidates) == 1 else None
    logs = [path/"executor.log", *path.glob("routed-*/*-stderr.log")]
    failure = "\n".join(log.read_text(encoding="utf-8", errors="replace") for log in logs if log.is_file())
    status, reason = classify(report, failure)
    if status == PASS and ret != 0:
        return INVALID, "a execução retornou erro após emitir o relatório"
    return status, reason


def run(args):
    root = args.evidencias.resolve(strict=True)
    if not root.is_dir() or root.is_relative_to(ROOT):
        raise ValueError("Use área privada existente e externa ao checkout")
    if not 1 <= args.inicio <= args.teto or not 1.2 <= args.crescimento <= 2:
        raise ValueError("Verifique o teto explícito e o fator de crescimento")
    budget = SafetyBudget(args.max_pcap_mib, args.reserve_disk_mib, args.reserve_ram_mib, args.generator_fds)
    runtime = args.sbc_runtime.resolve(strict=True)
    gen = "lightsail" if args.sbc == "hostinger" else "hostinger"
    config = {"sbc": args.sbc, "gerador": gen, "eixo": args.eixo, "inicio": args.inicio, "teto": args.teto,
              "caps": args.caps, "chamadas": args.chamadas, "crescimento": args.crescimento,
              "modo": args.forwarding,
              "sha256_runtime": digest(runtime), "orcamento": list(budget.as_args())}
    checkpoint = root/"stress.json"
    with controller_lock(root/".stress.lock"):
        state = json.loads(checkpoint.read_bytes()) if checkpoint.exists() else {
            "schema": 1, "configuracao": config, "tentativas": [], "capacidade_qualificada": False,
        }
        if state["configuracao"] != config:
            raise ValueError("Parâmetros divergem do checkpoint")
        entries = state["tentativas"]
        if entries and entries[-1]["status"] == RUNNING:
            pid = entries[-1].get("pid_executor")
            if pid and executor_alive(pid):
                raise ValueError("Uma tentativa anterior continua ativa")
            entries[-1].update(status=INVALID, motivo="interrupção do controlador antes da publicação")
            atomic_json(checkpoint, state)
        while True:
            previous = entries[-1] if entries else None
            if digest(runtime) != config["sha256_runtime"]:
                raise ValueError("O índice do runtime mudou durante a campanha")
            for done in entries:
                if done["status"] != PASS:
                    continue
                base = (root/done["diretorio"]).resolve()
                report = final_report(base)
                qualification = base/"qualificacao.json"
                if (not base.is_relative_to(root) or report is None or not qualification.is_file()
                        or digest(report) != done.get("sha256_relatorio")
                        or digest(qualification) != done.get("sha256_qualificacao")):
                    raise ValueError("O histórico aprovado perdeu a vinculação com as evidências")
            if previous and previous["status"] not in (PASS, SBC):
                tries = sum(row["carga"] == previous["carga"] for row in entries)
                if previous["status"] not in (CAPTURE, NETWORK) or tries >= 2:
                    return 1
                step = previous["carga"], previous["janela_s"]
            else:
                step = next_load(entries, args.inicio, args.teto, args.crescimento)
            if not step:
                return 0
            level, window = step
            calls, caps = (level, args.caps) if args.eixo == "concorrencia" else (max(args.chamadas, level), level)
            row = {"carga": level, "chamadas": calls, "caps": caps, "janela_s": window, "status": RUNNING,
                   "inicio_utc": now(), "diretorio": f"tentativa-{len(entries)+1:03d}-{secrets.token_hex(4)}"}
            attempt = root/row["diretorio"]
            attempt.mkdir(mode=0o700)
            entries.append(row)
            atomic_json(checkpoint, state)
            try:
                hold_plan(calls, caps, window, budget)
                print(f"Qualificando {gen} para a oferta de {calls} chamadas e {caps} CAPS", flush=True)
                qualified, job = qualify(attempt, gen, ceil(1.2*calls), ceil(1.2*caps), 60, budget)
                row.update(qualificacao=qualified, job_qualificacao=job)
                atomic_json(checkpoint, state)
                if qualified != PASS:
                    row.update(status=qualified, motivo="a qualificação isolada não confirmou a folga do gerador")
                else:
                    print(f"Executando {calls} chamadas a {caps} CAPS, janela {window} s", flush=True)
                    cli = [sys.executable, "-X", "utf8", "-B", "-u", str(Path(__file__).with_name("routed_calibration.py")),
                           "--sbc-host", args.sbc, "--sbc-runtime", str(runtime), "--forwarding", args.forwarding,
                           "--caps", str(caps), "--hold-calls", str(calls), "--window", str(window),
                           "--evidencias", str(attempt), "--max-pcap-mib", str(budget.capture_mib),
                           "--reserve-disk-mib", str(budget.reserve_disk_mib), "--reserve-ram-mib",
                           str(budget.reserve_ram_mib), "--generator-fds", str(budget.generator_fds)]
                    with (attempt/"executor.log").open("xb") as log:
                        child = subprocess.Popen(cli, stdout=log, stderr=subprocess.STDOUT)
                        row["pid_executor"] = child.pid
                        atomic_json(checkpoint, state)
                        result = child.wait()
                    row["status"], row["motivo"] = assess_attempt(attempt, result)
                    if digest(runtime) != config["sha256_runtime"]:
                        row.update(status=INVALID, motivo="O índice de runtime mudou durante o degrau")
                    if row["status"] == PASS:
                        report = final_report(attempt)
                        if report is None:
                            row.update(status=INVALID, motivo="Relatório final ausente ou ambíguo")
                        else:
                            row["sha256_relatorio"] = digest(report)
                            row["sha256_qualificacao"] = digest(attempt/"qualificacao.json")
            except ResourceLimit as error:
                row.update(status=RESOURCE, motivo=str(error))
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                row.update(status=INVALID, motivo=str(error))
            row["fim_utc"] = now()
            atomic_json(checkpoint, state)
            print(f"{level}: {row['status']} – {row['motivo']}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--sbc-runtime", type=Path, required=True)
    parser.add_argument("--sbc", choices=HOSTS, default="hostinger")
    parser.add_argument("--forwarding", choices=("userspace", "kernel", "auto"), default="userspace")
    parser.add_argument("--eixo", choices=("concorrencia", "caps"), default="concorrencia")
    parser.add_argument("--inicio", type=int, default=50)
    parser.add_argument("--teto", type=int)
    parser.add_argument("--diagnostico-local", action="store_true", help="Bridge local sem WireGuard")
    parser.add_argument("--aquecimento", action="store_true",
                        help="uma chamada PCMA validada antes da coorte Bridge local na Lightsail")
    capture_mode = parser.add_mutually_exclusive_group()
    capture_mode.add_argument("--captura-sink", action="store_true",
                        help="gravador FIFO integral no diagnóstico local Kernel da Lightsail")
    capture_mode.add_argument("--captura-compacta", action="store_true",
                              help="Discovery PCMA com captura integral gzip e validação em fluxo")
    parser.add_argument("--teto-compactado-mib", type=int,
                        help="Limite de disco opcional para Discovery gzip")
    parser.add_argument("--trace-socket", metavar="STRACE_REMOTO",
                        help="grave syscalls do novo RTPengine no diagnóstico local PCMA Userspace da Lightsail")
    parser.add_argument("--trace-socket-sha256", metavar="SHA256", help="SHA-256 verificado do strace remoto")
    parser.add_argument("--janela-local", type=int, choices=WINDOWS, help="janela do patamar local, em segundos")
    parser.add_argument("--sbc-vcpus", type=int, choices=(1, 2), help="CPUs do SBC no diagnóstico local")
    parser.add_argument("--caps", type=int, default=10)
    parser.add_argument("--chamadas", type=int, default=50)
    parser.add_argument("--crescimento", type=float, default=2)
    parser.add_argument("--max-pcap-mib", type=int, default=DEFAULT_BUDGET.capture_mib)
    parser.add_argument("--reserve-disk-mib", type=int, default=DEFAULT_BUDGET.reserve_disk_mib)
    parser.add_argument("--reserve-ram-mib", type=int, default=DEFAULT_BUDGET.reserve_ram_mib)
    parser.add_argument("--generator-fds", type=int, default=DEFAULT_BUDGET.generator_fds)
    args = parser.parse_args()
    if args.aquecimento and (not args.diagnostico_local or args.sbc != "lightsail"
                             or args.forwarding not in {"userspace", "kernel"}
                             or args.captura_sink or args.captura_compacta):
        parser.error("--aquecimento exige Bridge local na Lightsail com captura regular")
    capture_sink = "gzip" if args.captura_compacta else args.captura_sink
    if args.teto_compactado_mib is not None and not args.captura_compacta:
        parser.error("--teto-compactado-mib exige --captura-compacta")
    if capture_sink and (not args.diagnostico_local or (args.sbc, args.forwarding) != ("lightsail", "kernel")):
        parser.error("O gravador opcional exige --diagnostico-local --sbc lightsail --forwarding kernel")
    if (args.trace_socket is None) != (args.trace_socket_sha256 is None):
        parser.error("--trace-socket e --trace-socket-sha256 devem ser usados juntos")
    if args.trace_socket is not None and not args.diagnostico_local:
        parser.error("--trace-socket exige --diagnostico-local")
    if args.diagnostico_local:
        if args.teto is not None or (args.forwarding != "userspace" and
                                    (args.sbc, args.forwarding) != ("lightsail", "kernel")):
            parser.error("Use um patamar local, com Kernel disponível apenas na Lightsail")
        if args.sbc == "lightsail" and args.sbc_vcpus not in (None, 1):
            parser.error("O diagnóstico local na Lightsail reserva uma vCPU para cada lado")
        sbc_vcpus = args.sbc_vcpus or (1 if args.sbc == "lightsail" else 2)
        window = args.janela_local or 60
        path = args.evidencias.resolve(strict=True)
        if not path.is_dir() or path.is_relative_to(ROOT):
            parser.error("Use um diretório privado vazio fora do checkout")
        budget = SafetyBudget(args.max_pcap_mib, args.reserve_disk_mib, args.reserve_ram_mib, args.generator_fds)
        with controller_lock(path/".stress.lock"):
            if any(item.name != ".stress.lock" for item in path.iterdir()):
                parser.error("Use um diretório privado vazio fora do checkout")
            job = secrets.token_hex(6)
            result = {"escopo": "diagnostico_local", "job": job, "status": RUNNING,
                      "chamadas": args.chamadas, "caps": args.caps, "janela_s": window, "inicio_utc": now()}
            if args.aquecimento:
                result["aquecimento_solicitado"] = True
            if capture_sink:
                result["captura_solicitada"] = "fifo_gzip" if capture_sink == "gzip" else "fifo_writeback"
            if args.teto_compactado_mib is not None:
                result["teto_compactado_mib"] = args.teto_compactado_mib
            if args.trace_socket is not None:
                result["trace_socket_solicitado"] = True
            checkpoint = path/"checkpoint.json"
            atomic_json(checkpoint, result)
            try:
                status, _ = qualify(path, args.sbc, args.chamadas, args.caps, window, budget,
                                    local_runtime=runtime_index(args.sbc_runtime), job=job,
                                    local_sbc_vcpus=sbc_vcpus, forwarding=args.forwarding, warmup=args.aquecimento,
                                    capture_sink=capture_sink, trace_socket=args.trace_socket,
                                    trace_socket_sha256=args.trace_socket_sha256,
                                    stored_capture_mib=args.teto_compactado_mib)
            except ResourceLimit as error:
                status = RESOURCE
                result["motivo"] = str(error)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                status = INVALID
                result["motivo"] = str(error)
            result.update(status=status, fim_utc=now())
            atomic_json(checkpoint, result)
        print(f"{job}: {status}", flush=True)
        return 0 if status == PASS else 1
    if args.sbc_vcpus is not None or args.janela_local is not None:
        parser.error("--sbc-vcpus e --janela-local exigem --diagnostico-local")
    if args.teto is None:
        parser.error("--teto é obrigatório na rampa adaptativa")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
