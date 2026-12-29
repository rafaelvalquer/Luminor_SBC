#!/usr/bin/env python3
"""Executor de uma rodada da campanha CAPS 10 (SBC, gerador SIPp e coleta isolados).

Roda como root dentro de container/namespace sem rota padrão, com endereços
192.168.56.10 (UAC), 192.168.56.20 (SBC) e 192.168.56.30 (UAS) no loopback.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
import hashlib
import json
import math
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import media  # noqa: E402
import bridge_udp_probe  # noqa: E402
import ng  # noqa: E402
import rtp_analysis  # noqa: E402
import scenarios  # noqa: E402
import sharding  # noqa: E402
import sip_analysis  # noqa: E402
import sipp_start_probe  # noqa: E402
import system_sampler  # noqa: E402

UAC_IP = "192.168.56.10"
SBC_IP = "192.168.56.20"
UAS_IP = "192.168.56.30"
SIP_PORT = 5060
P4_MODES = frozenset(("bridge", "passthrough_g711", "passthrough_g729"))
P5_VETH_DRAIN_MS = 160
P5_VETH_PCMA_BYTES = 640 * 160
P4_RTP_QUIET_MS = 160
P4_SAMPLE_GUARD_S = 0.25
P4_SCHED_SLICE_S = 6
P4_SCHED_RTP_MARGIN_S = 1.0
SIPP_EXIT_RTPCHECK_FAILED = 253  # EXIT_RTPCHECK_FAILED (-3) truncado pelo SO
SIPP_FAULT_EXIT_CODES = {
    -getattr(signal, name) for name in ("SIGABRT", "SIGBUS", "SIGFPE", "SIGILL", "SIGSEGV")
    if hasattr(signal, name)
}


def is_rtpcheck_exit(rc: int | None) -> bool:
    """SIPp retorna -3 (253 no SO) quando sua checagem interna de RTP falha.

    A checagem interna do SIPp compara o payload recebido com o enviado em
    janela fixa e pode falhar em bordas de chamada/carga sem perda real; a
    decisão de mídia da campanha usa a amostra PCAP independente.
    """
    return rc in (SIPP_EXIT_RTPCHECK_FAILED, -3)


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_json(path: Path, value: object) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def parse_cpus(text: str) -> list[int]:
    result: list[int] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            result.extend(range(int(a), int(b) + 1))
        else:
            result.append(int(part))
    return sorted(set(result))


def run_cmd(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, text=True, **kwargs)


def configure_loopback(extra_ips: list[str] | None = None) -> None:
    run_cmd(["ip", "link", "set", "lo", "up"])
    addresses = [UAC_IP, SBC_IP, UAS_IP, *(extra_ips or [])]
    for addr in dict.fromkeys(addresses):
        subprocess.run(["ip", "addr", "add", f"{addr}/32", "dev", "lo"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # Isolamento obrigatório: sem rota padrão dentro do namespace/container.
    out = subprocess.run(["ip", "route", "show", "default"], text=True, capture_output=True)
    if out.stdout.strip():
        raise RuntimeError(f"rota padrão inesperada no namespace de carga: {out.stdout.strip()}")


def write_profile(path: Path, engine: str | None,
                  shards: list[sharding.Shard] | None = None) -> None:
    if shards and len(shards) > 1:
        trunks = []
        routes = []
        for shard in shards:
            inbound_id = f"pbx_{shard.index}"
            outbound_id = f"operator_{shard.index}"
            trunks.append({"id": inbound_id, "direction": "inbound",
                           "address": shard.uac_ip, "port": SIP_PORT})
            trunks.append({"id": outbound_id, "direction": "outbound",
                           "address": shard.uas_ip, "port": SIP_PORT})
            routes.append({"inbound": inbound_id, "outbound": outbound_id,
                           "number": shard.called_number, "media_profile": "voz"})
        profile = {
            "listener": SBC_IP,
            "trunks": trunks,
            "routes": routes,
            "media_profiles": {"voz": {"caller": "rtp", "callee": "rtp"}},
        }
    else:
        profile = {
            "listener": SBC_IP,
            "trunks": [
                {"id": "pbx", "direction": "inbound", "address": UAC_IP, "port": SIP_PORT},
                {"id": "operator_a", "direction": "outbound", "address": UAS_IP, "port": SIP_PORT},
            ],
            "routes": [{"inbound": "pbx", "outbound": "operator_a", "number": "7000", "media_profile": "voz"}],
            "media_profiles": {"voz": {"caller": "rtp", "callee": "rtp"}},
        }
    if engine is not None:
        profile["media_profiles"]["voz"]["transcoding_engine"] = engine
    save_json(path, profile)


def compile_sbc_config(compile_script: Path, profile_path: Path, raw_path: Path,
                       final_path: Path, modules_dir: Path, rc2: bool, relay_line: str | None) -> None:
    cmd = [sys.executable, str(compile_script), str(profile_path), "--out", str(raw_path)]
    if rc2:
        cmd.append("--rc2-affinity")
    subprocess.run(cmd, check=True, text=True)
    text = raw_path.read_text(encoding="utf-8")
    if rc2:
        anchor = '    $var(rc2_set) = "43";'
        if text.count(anchor) != 1:
            raise RuntimeError("âncora rc2_set ausente/ambígua na configuração")
        if not relay_line:
            raise RuntimeError("relay_line obrigatória em modo RC.2")
        text = text.replace(anchor, f"    {relay_line}\n" + anchor, 1)
    final_path.write_text(f'mpath="{modules_dir}/"\n' + text, encoding="utf-8")


def wait_ping(port: int, process: subprocess.Popen, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"RTPengine encerrou na partida (rc={process.returncode})")
        if ng.ping(port=port, timeout=0.3):
            return
        time.sleep(0.1)
    raise RuntimeError("RTPengine não respondeu ao ping NG")


def wait_opensips(process: subprocess.Popen, log_path: Path, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            tail = log_path.read_text(errors="replace")[-2000:] if log_path.exists() else ""
            raise RuntimeError(f"OpenSIPS encerrou na partida (rc={process.returncode}): {tail}")
        if log_path.exists() and "Listening on" in log_path.read_text(errors="replace"):
            return
        time.sleep(0.1)
    raise RuntimeError("OpenSIPS sem confirmação de listener")


def parse_sipp_csv(path: Path) -> dict:
    if not path.exists():
        return {"present": False}
    lines = [line for line in path.read_text(errors="replace").splitlines() if line.strip()]
    if len(lines) < 2:
        return {"present": False, "reason": "CSV vazio"}
    header = lines[0].rstrip(";").split(";")
    rows = []
    for line in lines[1:]:
        values = line.rstrip(";").split(";")
        if len(values) != len(header):
            continue
        rows.append(dict(zip(header, values)))
    if not rows:
        return {"present": False, "reason": "sem linhas válidas"}
    def as_int(row: dict, key: str) -> int:
        try:
            return int(float(row.get(key, 0) or 0))
        except (TypeError, ValueError):
            return 0
    def as_float(row: dict, key: str) -> float:
        try:
            return float(row.get(key, 0) or 0)
        except (TypeError, ValueError):
            return 0.0
    last = rows[-1]
    current_calls = [as_int(r, "CurrentCall") for r in rows]
    result = {
        "present": True,
        "rows": len(rows),
        "elapsed_s": rows[-1].get("ElapsedTime(C)", ""),
        "total_created": max(as_int(r, "TotalCallCreated") for r in rows),
        "successful_cumulative": max(as_int(r, "SuccessfulCall(C)") for r in rows),
        "failed_cumulative": max(as_int(r, "FailedCall(C)") for r in rows),
        "failed_timeout_recv": max(as_int(r, "FailedTimeoutOnRecv(C)") for r in rows),
        "failed_timeout_send": max(as_int(r, "FailedTimeoutOnSend(C)") for r in rows),
        "failed_unexpected": max(as_int(r, "FailedUnexpectedMessage(C)") for r in rows),
        "failed_cannot_send": max(as_int(r, "FailedCannotSendMessage(C)") for r in rows),
        "failed_max_retrans": max(as_int(r, "FailedMaxUDPRetrans(C)") for r in rows),
        "retransmissions": max(as_int(r, "Retransmissions(C)") for r in rows),
        "current_call_peak": max(current_calls) if current_calls else 0,
        "current_call_last": as_int(last, "CurrentCall"),
        "outgoing_cumulative": max(as_int(r, "OutgoingCall(C)") for r in rows),
        "incoming_cumulative": max(as_int(r, "IncomingCall(C)") for r in rows),
        "call_rate_last": as_float(last, "CallRate(C)"),
        "target_rate": as_float(last, "TargetRate"),
    }
    return result


def parse_ng_transcoders(value: object) -> dict:
    result: dict[str, dict] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, dict):
                result[str(key)] = item
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                key = str(item.get("chain") or item.get("codec") or len(result))
                result[key] = item
    return result


def rtpengine_extra_args(port: int, calls: int, timeout_s: int,
                         tuning: list[str] | None = None, *,
                         media_ports: tuple[int, int] | None = None) -> list[str]:
    pmin, pmax = media_ports or (12000, min(65000, 12000 + 4 * calls + 2000))
    args = [
        "--config-file=none",
        f"--interface={SBC_IP}",
        f"--listen-ng=127.0.0.1:{port}",
        f"--port-min={pmin}",
        f"--port-max={pmax}",
        "--delete-delay=0",
        f"--offer-timeout=60",
        f"--silent-timeout={max(60, timeout_s + 120)}",
        f"--timeout={max(120, timeout_s + 180)}",
        "--table=-1",
        "--foreground",
        "--log-stderr",
    ]
    # A opção de tamanho de buffer, por si só, não seleciona io_uring.
    uring = os.environ.get("LUMINOR_RTPENGINE_IO_URING_BUFFERS")
    extra = shlex.split(os.environ.get("LUMINOR_RTPENGINE_EXTRA_ARGS", ""))
    if tuning and (uring or extra):
        raise ValueError("use opções explícitas ou variáveis de ambiente do RTPengine")
    if uring:
        if int(uring) <= 0:
            raise ValueError("LUMINOR_RTPENGINE_IO_URING_BUFFERS deve ser positivo")
        if "--io-uring" not in extra:
            args.append("--io-uring")
        args.append(f"--io-uring-buffers={uring}")
    args.extend(tuning or extra)
    return args


def rtpengine_tuning_args(args: argparse.Namespace) -> list[str]:
    tuning = []
    for key in ("threads", "poller_size", "io_uring_buffers"):
        value = getattr(args, f"rtpengine_{key}")
        if value is not None:
            if value <= 0:
                raise ValueError(f"{key} deve ser positivo")
            flag = "num-threads" if key == "threads" else key.replace("_", "-")
            tuning.append(f"--{flag}={value}")
    if args.rtpengine_io_uring_buffers is not None and not args.rtpengine_io_uring:
        raise ValueError("--rtpengine-io-uring-buffers exige --rtpengine-io-uring")
    if args.rtpengine_io_uring:
        tuning.append("--io-uring")
    if getattr(args, "rtpengine_p6_recv_batch", False):
        if args.rtpengine_io_uring:
            raise ValueError("--rtpengine-p6-recv-batch exige epoll")
        tuning.append("--luminor-p6-recv-batch")
    if args.rtpengine_poller_per_thread:
        tuning.append("--poller-per-thread")
    return tuning


def verify_engines_during_load(result, *, opensips, rtpengine, additional=None):
    exits = {
        name: rc for name, process in (("opensips", opensips), ("rtpengine", rtpengine),
                                      *(additional or {}).items())
        if (rc := process.poll()) is not None
    }
    if exits:
        result["engine_exits_during_load"] = exits
        labels = {"opensips": "OpenSIPS", "rtpengine": "RTPengine"}
        descriptions = ", ".join(f"{labels.get(name, name)} encerrou durante a carga (rc={rc})"
                                 for name, rc in exits.items())
        raise RuntimeError(descriptions)


def generator_cpu_limited(row):
    return ((row.get("sipp_max_process_core_pct") or 0) >= 95
            or (row.get("gen_sipp_cpu_avg_pct") or 0) >= 90)


def limit_cause(result, classification):
    row = result["metrics_row"]
    sipp_stats = result.get("sipp") or {}
    generator_codes = result.get("generator_exit_codes") or {}
    fd_exhausted = any(stats.get("fd_setsize_error") for stats in sipp_stats.values())
    generator_fault = any(code in SIPP_FAULT_EXIT_CODES for code in generator_codes.values())
    generator = generator_cpu_limited(row) or fd_exhausted or generator_fault
    sbc = (bool(result.get("engine_exits_during_load"))
           or (row.get("sbc_cpu_avg_pct") or 0) >= 95
           or (row.get("ng_relayedpacketerrors_delta") or 0) > 0)
    if generator and sbc:
        return "generator_and_sbc"
    if generator:
        return "generator"
    if sbc:
        return "sbc"
    return "external_or_none" if classification in ("PASS", "ENVIRONMENT_LIMITED") else "unresolved"


def measurement_classification(result, legacy, *, expected_topology, require_sip, require_rtp):
    if result.get("engine_exits_during_load"):
        return "FAIL", "encerramento de engine observado durante a carga"
    if expected_topology and not result.get("rtpengine_topology", {}).get("verified"):
        return "INVALID_CONFIGURATION", "configuração do RTPengine divergente ou não comprovada"
    row = result["metrics_row"]
    if (row.get("host_steal_avg_pct") or 0) > 5:
        return "ENVIRONMENT_LIMITED", "steal sustentado acima de 5%"
    if generator_cpu_limited(row):
        return "GENERATOR_LIMITED", "gerador sem margem de CPU para essa carga"
    system = result.get("system", {})
    coverage = system.get("cpu", {}).get("allocated_wall_s") or 0
    if (system.get("process_scope") != "pid_start_ticks_tree_session"
            or not system.get("valid") or coverage < row["window_s"] - 2.5):
        return "INVALID_MEASUREMENT", "cobertura insuficiente da CPU dos processos da rodada"
    if require_sip and not result.get("sip_pcap"):
        return "INVALID_MEASUREMENT", "análise SIP indisponível"
    if require_sip and result.get("sip_capture_dropped", "0 packets dropped by kernel") != "0 packets dropped by kernel":
        return "INVALID_MEASUREMENT", "captura SIP sem prova de zero descartes"
    samples = result.get("rtp_samples", [result.get("rtp_sample", {})])
    expected_samples = result.get("parameters", {}).get("rtp_sample_count", 1)
    window = result.get("window", {})
    if require_rtp and (len(samples) != expected_samples or any(
        not rtp.get("available") or rtp.get("packet_cap_hit")
        or rtp.get("capture_log_dropped") != "0 packets dropped by kernel"
        or not window.get("start_epoch", 0) <= rtp.get("start_epoch", -1) < rtp.get("end_epoch", -1) <= window.get("end_epoch", 0)
        for rtp in samples
    )):
        return "INVALID_MEASUREMENT", "amostra RTP indisponível ou truncada pelo coletor"
    if (row.get("success_ratio") or 0) < 0.999:
        return "FAIL", "sucesso SIP abaixo de 99,9%"
    residual = row.get("ng_calls_after_bye")
    if type(residual) is int and residual > 0:
        return "FAIL", f"{residual} sessões NG observadas após a drenagem"
    if legacy == "PASS" and residual != 0:
        return "INCONCLUSIVE", "drenagem de sessões não comprovada"
    return legacy, None


def rtp_sample_offsets(window_s: float, duration_s: float, count: int) -> list[float]:
    if count < 1 or duration_s <= 0:
        raise ValueError("quantidade e duração das amostras devem ser positivas")
    if count == 1:
        first = min(2.0, max(0.5, window_s * 0.2))
        if first + duration_s >= window_s:
            raise ValueError("a amostra RTP não cabe na janela")
        return [first]
    gap = (window_s - 3 - duration_s) / (count - 1)
    if gap <= duration_s + 0.5:
        raise ValueError("as amostras RTP não cabem sem sobreposição na janela")
    return [1 + index * gap for index in range(count)]


def mapped_shared_libraries(pid: int) -> list[str]:
    libraries = set()
    for line in Path(f"/proc/{pid}/maps").read_text().splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) == 6 and fields[5].startswith("/") and ".so" in fields[5]:
            libraries.add(fields[5])
    return sorted(libraries)


def poller_snapshot(pid: int, descriptors: list[str] | None = None) -> dict:
    proc = Path("/proc") / str(pid)
    if descriptors is None:
        descriptors = sorted(fd.name for fd in (proc / "fd").iterdir())
    epoll_fds = []
    rings = []
    for number in descriptors:
        try:
            target = os.readlink(proc / "fd" / number)
        except FileNotFoundError:
            continue
        if target == "anon_inode:[eventpoll]":
            epoll_fds.append(number)
        elif target == "anon_inode:[io_uring]":
            rings.append(number)
    tasks = sorted((proc / "task").iterdir(), key=lambda task: int(task.name))
    task_info = [{"tid": int(task.name), "name": (task / "comm").read_text().strip(),
                  "cpus": sorted(os.sched_getaffinity(int(task.name)))} for task in tasks]
    return {
        "epoch": time.time(),
        "argv": os.fsdecode((proc / "cmdline").read_bytes()).rstrip("\0").split("\0"),
        "task_count": len(tasks),
        "pollers": [{"tid": t["tid"], "cpus": t["cpus"]} for t in task_info if t["name"] == "poller"],
        "auxiliary_threads": [t for t in task_info if t["name"] != "poller"],
        "io_uring_fds": rings,
        "epoll_watches": {
            fd: sum(line.startswith("tfd:") for line in (proc / "fdinfo" / fd).read_text().splitlines())
            for fd in epoll_fds
        },
    }


def cap_appendix(calls: int, shard_count: int = 1) -> tuple[int, int, int, int]:
    per_shard_calls = int(math.ceil(calls / max(1, shard_count)))
    uac_min = 21000
    # Margem ampla: as portas RTP ficam ocupadas durante a troca de chamadas e
    # a faixa 2*C+200 esgotava em janelas longas ("Could not bind port for RTP
    # streaming after 800 tries"). Cai para a margem antiga se nao couber.
    for multiplier, margin in ((4, 4000), (2, 200)):
        uac_max = uac_min + multiplier * per_shard_calls + margin
        uas_min = uac_max + 100
        uas_max = uas_min + multiplier * per_shard_calls + margin
        if uas_max <= 65535:
            break
    else:
        raise ValueError(f"faixa de portas RTP excede 65535 para {calls} chamadas em {shard_count} shards")
    return uac_min, uac_max, uas_min, uas_max


def sipp_names(role: str, shard_count: int) -> list[str]:
    if shard_count == 1:
        return [role]
    return [f"{role}_{index}" for index in range(shard_count)]


def parse_sipp_role(out: Path, role: str, shard_count: int) -> dict:
    names = sipp_names(role, shard_count)
    if len(names) == 1:
        return parse_sipp_csv(out / f"{names[0]}.csv")
    per_shard = {name: parse_sipp_csv(out / f"{name}.csv") for name in names}
    present = [stats for stats in per_shard.values() if stats.get("present")]
    if not present:
        return {"present": False, "reason": "nenhum CSV de shard válido", "per_shard": per_shard}
    sum_keys = (
        "total_created", "successful_cumulative", "failed_cumulative", "failed_timeout_recv",
        "failed_timeout_send", "failed_unexpected", "failed_cannot_send", "failed_max_retrans",
        "retransmissions", "outgoing_cumulative", "incoming_cumulative",
    )
    aggregate: dict = {
        "present": len(present) == len(names),
        "per_shard": per_shard,
        "rows": sum(stats.get("rows", 0) for stats in present),
        "elapsed_s": max((stats.get("elapsed_s", "") for stats in present), default=""),
        "current_call_peak": sum(stats.get("current_call_peak", 0) or 0 for stats in present),
        "current_call_last": sum(stats.get("current_call_last", 0) or 0 for stats in present),
        "call_rate_last": sum(stats.get("call_rate_last", 0.0) or 0.0 for stats in present),
        "target_rate": sum(stats.get("target_rate", 0.0) or 0.0 for stats in present),
    }
    for key in sum_keys:
        aggregate[key] = sum(stats.get(key, 0) or 0 for stats in present)
    return aggregate


def last_lines(path: Path, count: int = 15) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(errors="replace").splitlines()[-count:]


def wait_p5_first_invite(path: Path, uac_ip: str, tcpdump: subprocess.Popen) -> float:
    """Localiza o INVITE inicial sem esperar a captura SIP terminar."""
    partial_eof = {
        "PCAP SIP truncado no cabeçalho",
        "PCAP SIP com cabeçalho de registro truncado",
        "PCAP SIP com dados truncados",
    }
    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline and tcpdump.poll() is None:
        try:
            for at, data, linktype in sip_analysis._parse_pcap(path):
                packet = sip_analysis._ipv4_udp(data, linktype)
                if packet is None or packet[0] != uac_ip or packet[1] != SBC_IP or packet[3] != SIP_PORT:
                    continue
                msg = sip_analysis._parse_sip(at, *packet)
                if msg and msg.kind == "request" and msg.method == msg.cseq_method == "INVITE" and not msg.to_tag:
                    return msg.at
        except ValueError as exc:
            if str(exc) not in partial_eof:
                raise
        time.sleep(0.025)
    raise RuntimeError("captura SIP sem INVITE inicial do shard 0 no prazo de ancoragem")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machine", required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--calls", type=int, required=True, help="concorrência alvo do patamar")
    parser.add_argument("--caps", type=float, default=10.0)
    parser.add_argument("--window", type=float, required=True, help="janela de medição estável (s)")
    parser.add_argument("--settle", type=float, default=5.0)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--compile-trunks", type=Path, required=True)
    parser.add_argument("--sipp", type=Path, default=Path("/usr/bin/sipp"))
    parser.add_argument("--sipp-lib-dir", type=Path, default=None,
                        help="diretório extra de bibliotecas do SIPp (ex.: bundle Debian 13)")
    parser.add_argument("--sample-sipp-tasks", action="store_true",
                        help="coleta diagnóstica de CPU e espera de escalonamento por thread SIPp")
    parser.add_argument("--sipp-no-stdin", action="store_true", help="executa SIPp com -nostdin")
    parser.add_argument("--sbc-cpus", required=True)
    parser.add_argument("--gen-cpus", required=True)
    parser.add_argument("--uac-cpus", default=None)
    parser.add_argument("--uas-cpus", default=None)
    parser.add_argument("--rc2-lib", type=Path, default=None)
    parser.add_argument("--g729-lib", type=Path, default=None)
    parser.add_argument("--opensips-shm-mib", type=int, default=None)
    parser.add_argument("--rtpengine-sizing-calls", type=int,
                        help="dimensiona portas e timeouts do relay para o maior patamar do par")
    parser.add_argument("--opensips-startup-timeout", type=float, default=15.0,
                        help="prazo em segundos para confirmar o listener antes da carga")
    parser.add_argument("--veth-generator-netns", type=Path,
                        help="namespace descartável do gerador para o canário Bridge P5")
    parser.add_argument("--p5-veth-drain", type=Path,
                        help="PCAP integral do SBC para ancorar o controle P5 veth c128")
    parser.add_argument("--p4-rtp-quiet", action="store_true",
                        help="P4 sem transcodificação com 160 ms planejados entre o fim do RTP e o BYE")
    parser.add_argument("--p4-sample-guard", action="store_true",
                        help="captura 250 ms antes e depois da janela RTP avaliada em P4")
    parser.add_argument("--capture", choices=("sip", "all", "none"), default="sip")
    parser.add_argument("--rtp-capture", choices=("sample", "off"), default="sample",
                        help="amostra curta de RTP durante a janela para perda/jitter/atraso")
    parser.add_argument("--rtp-sample-seconds", type=float, default=None,
                        help="duração da amostra RTP (padrão: 2 s até 250 chamadas, 1 s acima)")
    parser.add_argument("--rtp-sample-packets", type=int, default=800000)
    parser.add_argument("--rtp-sample-count", type=int, default=1,
                        help="distribui esta quantidade de amostras na janela estável")
    parser.add_argument("--tcpdump-cpu", type=int, default=None,
                        help="CPU dedicada para o tcpdump (evita contaminar SBC/gerador)")
    parser.add_argument("--tcpdump-user", default=None,
                        help="usuário mapeado da captura em namespace de usuário privado")
    parser.add_argument("--expect-poller-threads", type=int, default=None,
                        help="exige esta quantidade de threads poller do RTPengine")
    parser.add_argument("--expect-media-epolls", type=int, default=None,
                        help="exige esta quantidade de epolls com sockets de mídia na janela")
    parser.add_argument("--rtpengine-threads", type=int)
    parser.add_argument("--rtpengine-poller-per-thread", action="store_true")
    parser.add_argument("--rtpengine-poller-size", type=int)
    parser.add_argument("--rtpengine-epoll-observer", type=Path,
                        help="interpositor epoll para diagnóstico Bridge PCMA exploratório")
    parser.add_argument("--rtpengine-io-uring", action="store_true")
    parser.add_argument("--rtpengine-io-uring-buffers", type=int)
    parser.add_argument("--rtpengine-p6-recv-batch", action="store_true")
    parser.add_argument("--rtpengine-p6-tracefs", nargs=2, type=Path, metavar=("TRACEFS", "TID_HELPER"),
                        help="histograma de recvmmsg no diagnóstico Bridge veth P6")
    parser.add_argument("--bridge-engine-sched", nargs=3, metavar=("TRACEFS", "TID_HELPER", "INSTANCE"),
                        help="diagnóstico isolado de escalonamento das duas engines")
    parser.add_argument("--bridge-sched-slice", nargs=2, type=float, metavar=("OFFSET", "DURATION"),
                        help="janela de escalonamento em segundos a partir do lançamento do SIPp")
    parser.add_argument("--bridge-sched-rtp-sample", type=int, choices=(1, 2, 3),
                        help="alinha o tracefs ao recorte RTP selecionado no Bridge P4")
    parser.add_argument("--sipp-start-probe", nargs=2, metavar=("HELPER", "PMU_TYPE"),
                        help="coleta experimental do início RTP nos UAS do canário nativo G.729")
    parser.add_argument("--bridge-udp-stage-records", type=int,
                        help="capacidade da sonda UDP P4 em registros")
    parser.add_argument("--bridge-udp-stage-so", type=Path,
                        help="sonda UDP isolada no primeiro recorte Bridge completo c32")
    parser.add_argument("--bridge-sched-buffer-kib", type=int, default=None,
                        help="buffer tracefs por CPU, em KiB")
    parser.add_argument("--bridge-sched-cpu-occupancy", action="store_true",
                        help="captura despachos e softirq nas quatro vCPUs do diagnóstico Bridge P4")
    parser.add_argument("--keep-full-pcap", action="store_true")
    parser.add_argument("--pcap-sample-packets", type=int, default=1000)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--qualification", action="store_true",
                        help="rodada curta de qualificação do gerador (não homologa capacidade)")
    parser.add_argument("--p4-instances", type=int, choices=(1, 2, 4, 8),
                        help="triagem Bridge P4 com quatro ou oito shards e reserva fixa de mídia")
    parser.add_argument("--p4-cdr-nice", type=int, choices=(0, 5), default=0,
                        help="Prioridade nice do CDR spool no G.729 completo 4×1.")
    parser.add_argument("--p4-full-services", action="store_true",
                        help="ativa CDR, Node Agent, Management API e Console no P4 Docker sem transcodificação")
    parser.add_argument("--sip-process-order", type=Path,
                        help="biblioteca do diagnóstico da ordem SIP/NG no processo OpenSIPS")
    parser.add_argument("--p4-native-selection", action="store_true",
                        help="agrupa os sockets no mesmo set para seleção nativa do OpenSIPS")
    parser.add_argument("--p4-rotate-relay-cpus", action="store_true",
                        help="gira apenas as afinidades RTPengine no diagnóstico Bridge 4×1")
    parser.add_argument("--p4-rc1-ports", action="store_true", help="usa os pools fixos da candidata RC.1 G.729")
    parser.add_argument("--p4-rc1-mi-module", type=Path, help="qualifica o gate selado no G.729 nativo RC.1")
    parser.add_argument("--p4-port-reserve-pct", type=int, default=25,
                        help="reserva RTP do laboratório P4 por instância (0 a 100%%, padrão 25%%)")
    parser.add_argument("--strict-measurement", action="store_true",
                        help="exige telemetria, mídia e carga verificáveis para PASS")
    parser.add_argument("--exploration", action="store_true",
                        help="sondagem curta de fronteira; não conta como patamar oficial")
    parser.add_argument("--tag", default="")
    parser.add_argument("--shards", type=int, default=None,
                        help="número fixo de shards SIPp (padrão: automático por --max-calls-per-shard)")
    parser.add_argument("--max-calls-per-shard", type=int,
                        default=sharding.DEFAULT_MAX_CALLS_PER_SHARD,
                        help="teto de chamadas concorrentes por processo SIPp (FD_SETSIZE)")
    args = parser.parse_args()
    if not math.isfinite(args.opensips_startup_timeout) or args.opensips_startup_timeout <= 0:
        parser.error("--opensips-startup-timeout deve ser finito e positivo")
    try:
        tuning = rtpengine_tuning_args(args)
    except ValueError as exc:
        parser.error(str(exc))
    if tuning and args.rtpengine_threads is None:
        parser.error("os ajustes explícitos exigem --rtpengine-threads")
    if args.rtpengine_threads is not None:
        threads = args.rtpengine_threads
        epolls = 0 if args.rtpengine_io_uring else threads if args.rtpengine_poller_per_thread else 1
        if (args.expect_poller_threads not in (None, threads)
                or args.expect_media_epolls not in (None, epolls)):
            parser.error("a topologia esperada diverge das opções explícitas")
        args.expect_poller_threads, args.expect_media_epolls = threads, epolls
    if (args.expect_poller_threads is None) != (args.expect_media_epolls is None):
        parser.error("informe as duas expectativas de topologia ou omita ambas")
    if args.expect_poller_threads is not None and (args.expect_poller_threads < 1 or args.expect_media_epolls < 0):
        parser.error("informe threads positivas e quantidade não negativa de epolls")
    if (os.environ.get("LUMINOR_RTPENGINE_IO_URING_BUFFERS")
            or os.environ.get("LUMINOR_RTPENGINE_EXTRA_ARGS")) and args.expect_poller_threads is None:
        parser.error("ajustes via ambiente exigem expectativas de topologia explícitas")

    mode = scenarios.canonical_mode(args.mode)
    if args.p4_sample_guard and not args.p4_instances:
        parser.error("--p4-sample-guard exige a topologia P4")
    rtp_guard_s = P4_SAMPLE_GUARD_S if args.p4_sample_guard else 0.0
    if args.rtpengine_sizing_calls is not None and (
        args.rtpengine_sizing_calls < args.calls or mode != "bridge" or not args.exploration
        or args.qualification or args.p4_instances
    ):
        parser.error("--rtpengine-sizing-calls exige Bridge exploratório e patamar pelo menos igual a --calls")
    if args.rtpengine_p6_recv_batch and (mode != "bridge" or not args.exploration or args.qualification):
        parser.error("--rtpengine-p6-recv-batch exige Bridge exploratório")
    if args.rtpengine_p6_tracefs and (
        not args.rtpengine_p6_recv_batch or not args.p5_veth_drain or not args.veth_generator_netns
        or args.rtpengine_epoll_observer
    ):
        parser.error("--rtpengine-p6-tracefs exige Bridge veth com drenagem, lote P6 e observador epoll desligado")
    udp_stage_scope = (
        (mode == "bridge" and (args.calls, args.window) == (32, 30))
        or (mode == "passthrough_g729" and (args.calls, args.window) in ((32, 30), (640, 90)))
    )
    g729_udp_stage = mode == "passthrough_g729" and args.bridge_udp_stage_so is not None and udp_stage_scope
    udp_target_ng = bridge_udp_probe.G729_NG_PORT if g729_udp_stage else bridge_udp_probe.NG_PORT
    if args.bridge_engine_sched and (
        (mode != "bridge" and not g729_udp_stage) or not args.exploration or args.qualification or args.veth_generator_netns
        or args.rtpengine_p6_recv_batch or args.rtpengine_epoll_observer
    ):
        parser.error("--bridge-engine-sched exige Bridge exploratório em loopback e sem observadores de dataplane concorrentes")
    if args.bridge_engine_sched and args.p4_instances and (
        not args.p4_full_services or args.calls > 752 or args.window > 120 or args.caps != 10
    ):
        parser.error("tracefs P4 exige SBC completo, 10 CAPS, até c752 e até 120 s")
    if args.bridge_sched_rtp_sample is not None and (
        not args.bridge_engine_sched or not args.p4_full_services or args.bridge_sched_slice
        or args.bridge_sched_rtp_sample > args.rtp_sample_count
    ):
        parser.error("--bridge-sched-rtp-sample exige tracefs P4, amostra existente e janela automática")
    if args.bridge_udp_stage_records is not None and (
            not args.bridge_udp_stage_so
            or not bridge_udp_probe.RECORDS <= args.bridge_udp_stage_records <= bridge_udp_probe.MAX_RECORDS):
        parser.error("--bridge-udp-stage-records exige sonda UDP e capacidade de 8192 a 131072")
    if args.bridge_udp_stage_so is not None and (
        not udp_stage_scope or not args.p4_full_services or args.p4_instances != 4
        or args.caps != 10 or not args.bridge_engine_sched
        or args.bridge_sched_rtp_sample != 1 or args.p4_rotate_relay_cpus
        or not args.p4_sample_guard or args.rtp_capture != "sample" or args.rtp_sample_seconds != 1.2
    ):
        parser.error("--bridge-udp-stage-so exige SBC completo 4×1 a 10 CAPS, tracefs no primeiro recorte e guardas RTP: Bridge c32/30 s ou G.729 c32/30 s e c640/90 s")
    if args.bridge_sched_rtp_sample is not None and args.rtp_sample_seconds is not None:
        duration = args.rtp_sample_seconds
        if not 0 < duration <= P4_SCHED_SLICE_S - 2 * (P4_SCHED_RTP_MARGIN_S + rtp_guard_s):
            parser.error("--rtp-sample-seconds deve caber no tracefs com guardas e margens")
    if args.bridge_engine_sched:
        links = json.loads(run_cmd(["ip", "-j", "link", "show"], capture_output=True).stdout)
        if {link["ifname"] for link in links} != {"lo"} or any(
            run_cmd(["ip", family, "route", "show", "table", "all", "default"], capture_output=True).stdout.strip()
            for family in ("-4", "-6")
        ):
            parser.error("--bridge-engine-sched exige somente loopback e ausência de rota padrão")
    if args.bridge_sched_slice:
        offset, duration = args.bridge_sched_slice
        if (not args.bridge_engine_sched or not all(math.isfinite(value) for value in (offset, duration))
                or offset < 0 or duration < 1):
            parser.error("--bridge-sched-slice exige tracefs, deslocamento não negativo e duração de pelo menos um segundo")
    if args.bridge_sched_buffer_kib is not None and (not args.bridge_engine_sched or args.bridge_sched_buffer_kib <= 0):
        parser.error("--bridge-sched-buffer-kib exige tracefs e tamanho positivo")
    observer = args.rtpengine_epoll_observer
    if observer is not None:
        if (mode != "bridge" or not args.exploration or args.qualification
                or args.expect_poller_threads is None or args.rtpengine_io_uring):
            parser.error("o observador exige Bridge exploratório com topologia epoll explícita")
        observer = observer.resolve()
        if not observer.is_file() or any(char.isspace() or char == ":" for char in str(observer)):
            parser.error("informe um arquivo de observador sem espaços ou dois-pontos no caminho")
    spec = scenarios.MODES[mode]
    p4_layout = None
    if args.sipp_start_probe and (
        args.machine != "ryzen-wsl2-native" or mode != "passthrough_g729" or not args.p4_full_services
        or (args.calls, args.window, args.caps, args.p4_instances) != (32, 30, 10, 4)
        or not args.p4_rtp_quiet or args.tcpdump_cpu is None or not args.sipp_start_probe[1].isdigit()
    ):
        parser.error("A sonda SIPp exige o canário nativo G.729 4×1 c32/30 s, 10 CAPS e SIPp qualificado.")
    if args.sipp_start_probe:
        try:
            sipp_probe_offset = sipp_start_probe.playback_offset(args.sipp)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    if args.p4_full_services and (mode not in P4_MODES or args.p4_instances not in (1, 2, 4)
                                  or args.p4_native_selection or len(parse_cpus(args.sbc_cpus)) != 4):
        parser.error("--p4-full-services exige P4 por trunk sem transcodificação com quatro CPUs do SBC")
    if args.p4_rc1_ports and (
        args.machine != "ryzen-wsl2-native" or mode != "passthrough_g729" or not args.p4_full_services or args.p4_instances != 4
        or args.caps != 10 or args.bridge_engine_sched
    ):
        parser.error("--p4-rc1-ports exige o perfil nativo G.729 4×1 completo a 10 CAPS sem sonda")
    if args.p4_rc1_mi_module is not None:
        canary = (args.calls, args.window) == (32, 30)
        confirmation = args.calls in (1500, 1640) and args.window in (300, 600, 1800) and args.p4_cdr_nice == 5
        if (not args.p4_rc1_ports or not (canary or confirmation)
                or args.p4_rc1_mi_module != Path("/scratch/mi_datagram.so")
                or not args.p4_rc1_mi_module.is_file()):
            parser.error("--p4-rc1-mi-module exige MI privado e c32/30 s ou c1500/c1640 por 300/600/1800 s com CDR nice 5")
    if args.p4_rc1_ports:
        if args.calls == 1640 and args.p4_rc1_mi_module is None:
            parser.error("o perfil RC.1 c1640 exige admissão selada")
        try:
            ephemeral_min, ephemeral_max = map(
                int, Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()
            )
        except (OSError, ValueError):
            parser.error("--p4-rc1-ports exige a faixa efêmera efetiva do namespace")
    if args.p4_cdr_nice and (mode != "passthrough_g729" or not args.p4_full_services
                             or args.p4_instances != 4 or args.caps != 10 or args.bridge_engine_sched):
        parser.error("--p4-cdr-nice exige G.729 completo 4×1 a 10 CAPS sem sonda de escalonamento")
    if args.sip_process_order and (
        mode != "bridge" or not args.p4_full_services or args.p4_instances != 4
        or args.caps != 10 or args.calls > 752 or args.window > 120
        or args.bridge_engine_sched
    ):
        parser.error("--sip-process-order exige Bridge P4 completo 4×1, até c752/120 s e sem tracefs")
    if args.p4_rotate_relay_cpus and (
        not args.bridge_engine_sched or not args.p4_full_services or args.p4_instances != 4
    ):
        parser.error("--p4-rotate-relay-cpus exige diagnóstico tracefs Bridge P4 completo com quatro instâncias")
    if args.bridge_sched_cpu_occupancy and (
        not args.bridge_engine_sched or not args.p4_full_services or args.p4_instances != 4
    ):
        parser.error("--bridge-sched-cpu-occupancy exige diagnóstico tracefs Bridge P4 completo com quatro instâncias")
    if args.p4_native_selection and args.p4_instances is None:
        parser.error("--p4-native-selection exige --p4-instances")
    if args.p4_port_reserve_pct != 25 and args.p4_instances is None:
        parser.error("--p4-port-reserve-pct exige --p4-instances")
    if args.p4_instances is not None:
        if (mode not in P4_MODES or not args.exploration or args.qualification or tuning
                or args.expect_poller_threads is not None
                or args.capture != "sip" or args.rtp_capture != "sample" or args.rtp_sample_count != 3
                or not args.keep_full_pcap):
            parser.error("P4 exige encaminhamento sem transcodificação, modo exploratório, "
                         "captura SIP integral e três amostras RTP")
        p4_dir = HERE.parents[2] / "research/performance-lab-v3/multi-instance"
        sys.path.insert(0, str(p4_dir))
        from capacity_config import capacity_layout, socket_inode
        from capacity_media import verify_flow_bindings
        from capacity_wire import TAIL_PORT, audit as audit_p4_wire
        from run_bridge import capture_barrier
        sys.path.insert(0, str(p4_dir.parent / "regression-tests"))
        from audit_pcma_payload import audit as audit_p4_payload
        p4_codec = spec["uac_codec"]
        p4_media = scenarios.CODEC_PROFILE[p4_codec]
        relay_cpus = parse_cpus(args.sbc_cpus)
        if args.p4_rotate_relay_cpus:
            relay_cpus = relay_cpus[1:] + relay_cpus[:1]
        try:
            p4_layout = capacity_layout(
                relay_cpus, args.p4_instances, args.calls, native=args.p4_native_selection,
                port_reserve_pct=args.p4_port_reserve_pct, shards=args.shards, rc1_ports=args.p4_rc1_ports)
        except ValueError as exc:
            parser.error(str(exc))
        if args.p4_rc1_ports and any(
            d.port_min <= ephemeral_max and d.port_max >= ephemeral_min for d in p4_layout.daemons
        ):
            parser.error("--p4-rc1-ports sobrepõe a faixa efêmera efetiva do namespace")
        args.shards = p4_layout.shard_count
        if os.getpid() != 1:
            parser.error("P4 exige que o executor seja PID 1 no namespace descartável")
        interfaces = run_cmd(["ip", "-o", "link", "show"], capture_output=True).stdout.splitlines()
        if [line.split(": ", 2)[1] for line in interfaces] != ["lo"]:
            parser.error("P4 exige namespace com interface exclusivamente loopback")
        for family in ("-4", "-6"):
            if run_cmd(["ip", family, "route", "show", "table", "all", "default"], capture_output=True).stdout.strip():
                parser.error("P4 exige namespace sem rota padrão")
    shards = sharding.plan_shards(args.calls, args.shards, args.max_calls_per_shard)
    shard_count = len(shards)
    generator_prefix = []
    capture_device = "lo"
    if args.veth_generator_netns:
        if (mode != "bridge" or not args.exploration or args.qualification or p4_layout
                or args.capture != "sip" or args.rtp_capture != "off"):
            parser.error("P5 exige Bridge exploratório e captura RTP externa nas duas pontas")
        from veth_topology import validate
        try:
            generator_namespace = args.veth_generator_netns.open("rb")
            generator_prefix = validate(generator_namespace, shards)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            parser.error(f"topologia veth inválida: {exc}")
        capture_device = "sbcv"
    if args.p5_veth_drain and (
        not generator_prefix or (args.calls, args.caps, args.window, args.settle, shard_count) != (128, 10, 30, 5, 4)
    ):
        parser.error("--p5-veth-drain exige P5 veth Bridge c128 a 10 CAPS, settle de 5 s, 30 s e quatro shards")
    rate = sharding.rate_parameters(args.caps, shard_count)
    call_duration_s = args.calls / args.caps
    media_frames = round(call_duration_s * 50)
    rtp_quiet_ms = 0
    if args.p5_veth_drain:
        rtp_quiet_ms = P5_VETH_DRAIN_MS
    if args.p4_rtp_quiet:
        if (mode not in P4_MODES or not p4_layout or args.p5_veth_drain
                or media_frames < 1 or abs(call_duration_s * 50 - media_frames) > 1e-9
                or args.window <= call_duration_s + P4_RTP_QUIET_MS / 1000 + 1):
            parser.error("--p4-rtp-quiet exige P4 sem transcodificação, mídia em múltiplos de 20 ms e janela que cubra diálogos completos")
        rtp_quiet_ms = P4_RTP_QUIET_MS
    rc2 = spec["rc2_engine"] is not None
    if rc2 and args.rc2_lib is None:
        raise SystemExit("modo RC.2 exige --rc2-lib com a biblioteca privada verificada")
    if not args.runtime.is_dir():
        raise SystemExit(f"runtime ausente: {args.runtime}")

    out = args.out.resolve()
    if args.p5_veth_drain and args.p5_veth_drain.resolve() != out.parent / "sbc.pcap":
        parser.error("--p5-veth-drain exige o sbc.pcap do próprio ensaio veth")
    observer_report = out / "epoll-observer.tsv"
    if observer is not None and (observer_report.exists() or observer_report.is_symlink()):
        parser.error("o relatório do observador já existe no destino")
    if (out / "result.json").exists() and not args.force:
        raise SystemExit(f"resultado já existe (use --force para reexecutar): {out}")
    out.mkdir(parents=True, exist_ok=True)

    run_id = args.run_id or f"{args.machine}-{mode}-c{args.calls}-w{int(args.window)}-r{args.repeat}-{uuid.uuid4().hex[:8]}"
    title = args.tag or run_id
    result: dict = {
        "schema": 1,
        "run_id": run_id,
        "uuid": str(uuid.uuid4()),
        "tag": title,
        "started_utc": now_utc(),
        "machine": args.machine,
        "mode": mode,
        "qualification": args.qualification,
        "exploration": args.exploration,
        "parameters": {
            "target_calls": args.calls,
            "caps": args.caps,
            "window_s": args.window,
            "settle_s": args.settle,
            "repeat": args.repeat,
            "mode_spec": spec,
            "sbc_cpus": parse_cpus(args.sbc_cpus),
            "gen_cpus": parse_cpus(args.gen_cpus),
            "uac_cpus": parse_cpus(args.uac_cpus or args.gen_cpus),
            "uas_cpus": parse_cpus(args.uas_cpus or args.gen_cpus),
            "sample_sipp_tasks": args.sample_sipp_tasks,
            "sipp_no_stdin": args.sipp_no_stdin,
            "shard_count": shard_count,
            "max_calls_per_shard": args.max_calls_per_shard,
            "shards": [
                {"index": s.index, "uac_ip": s.uac_ip, "uas_ip": s.uas_ip,
                 "called_number": s.called_number}
                for s in shards
            ],
            "capture": args.capture,
            "rtp_capture": args.rtp_capture,
            "rtp_sample_seconds": args.rtp_sample_seconds,
            "rtp_sample_count": args.rtp_sample_count,
            "rtp_sample_guard_s": rtp_guard_s,
            "tcpdump_cpu": args.tcpdump_cpu,
            "sipp_lib_dir": str(args.sipp_lib_dir) if args.sipp_lib_dir else None,
            "runtime": str(args.runtime),
            "rc2_lib": str(args.rc2_lib) if args.rc2_lib else None,
        },
        "environment": {},
        "events": [],
        "errors": [],
    }
    if args.rtpengine_p6_tracefs:
        result["rtpengine_p6_diagnostic"] = "tracefs_recvmmsg"
    if args.bridge_engine_sched:
        result["bridge_engine_sched_diagnostic"] = True

    # Identidade e hashes
    try:
        result["environment"] = {
            "hostname": socket.gethostname(),
            "kernel": platform.release(),
            "python": platform.python_version(),
            "nproc": os.cpu_count(),
            "cpu_model": next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                               if line.startswith("model name")), "unknown"),
            "mem_total_bytes": int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                                        if line.startswith("MemTotal:"))) * 1024,
            "dockerenv": Path("/.dockerenv").exists(),
            "uname": platform.uname()._asdict(),
        }
    except Exception as exc:  # diagnóstico, não invalida sozinho
        result["events"].append(f"falha ao coletar ambiente: {exc}")

    hashes_inputs: dict[str, str] = {}
    for label, path in (("opensips", args.runtime / "bin/opensips"), ("rtpengine", args.runtime / "bin/rtpengine"),
                        ("sipp", args.sipp), ("compile_trunks", args.compile_trunks)):
        if path.exists():
            hashes_inputs[label] = digest(path)
    if args.rc2_lib and args.rc2_lib.exists():
        hashes_inputs["rc2_lib"] = digest(args.rc2_lib)
    g729_lib = args.g729_lib or (args.runtime / "lib/libbcg729.so.0")
    if g729_lib.exists():
        hashes_inputs["g729_encoder_lib"] = digest(g729_lib)
    result["hashes_inputs"] = hashes_inputs

    if not generator_prefix:
        configure_loopback([addr for s in shards for addr in (s.uac_ip, s.uas_ip) if addr not in (UAC_IP, UAS_IP)])

    # Parâmetros derivados
    d_ms = int(round(call_duration_s * 1000)) + rtp_quiet_ms
    settle = max(0.0, args.settle)
    launch_span_s = call_duration_s + settle + args.window
    total_calls = int(math.ceil(args.caps * launch_span_s)) + 2
    calls_per_shard = sharding.distribute_calls(total_calls, shard_count)
    if min(calls_per_shard) < 1:
        raise SystemExit(f"shards ({shard_count}) excedem total_calls ({total_calls})")
    total_runtime_s = launch_span_s + rate["stagger_last_s"] + call_duration_s + 60.0 + rtp_quiet_ms / 1000
    result["schedule"] = {
        "call_duration_s": round(call_duration_s, 3),
        "pause_ms": d_ms,
        "settle_s": settle,
        "launch_span_s": round(launch_span_s, 3),
        "total_calls": total_calls,
        "shard_count": shard_count,
        "calls_per_shard": calls_per_shard,
        "rate": rate,
        "stagger_s": rate["stagger_last_s"],
        "planned_ramp_s": round(call_duration_s + rate["stagger_last_s"], 3),
        "planned_window_offset_s": round(call_duration_s + rate["stagger_last_s"] + settle, 3),
        "planned_window_s": args.window,
        "planned_total_s": round(total_runtime_s, 3),
    }
    if rtp_quiet_ms:
        result["schedule"]["rtp_quiet_ms"] = rtp_quiet_ms
    if args.p4_rtp_quiet:
        result["schedule"]["p4_quiet_media_frames_per_direction"] = media_frames

    # Cenários e fixtures
    if shard_count == 1:
        sc = scenarios.write_scenarios(out, mode, call_duration_s)
    else:
        sc = scenarios.write_scenarios(out, mode, call_duration_s,
                                       called_numbers=[s.called_number for s in shards])
    fixture_seconds = call_duration_s if rtp_quiet_ms else call_duration_s + 15.0
    fixtures = media.prepare_fixtures(out, spec["uac_codec"], spec["uas_codec"], fixture_seconds, g729_lib,
                                      exact_rtp_packets=media_frames if args.p4_rtp_quiet else None)
    if args.p5_veth_drain and any(fixture["bytes"] != P5_VETH_PCMA_BYTES for fixture in fixtures.values()):
        raise SystemExit("o controle P5 veth exige fixtures PCMA de 640 quadros; use uma saída nova")
    if args.p4_rtp_quiet and any(fixture["bytes"] != media_frames * scenarios.RTP_20MS_BYTES[fixture["codec"]]
                                for fixture in fixtures.values()):
        raise SystemExit("o controle P4 de drenagem exige fixtures com a duração exata; use uma saída nova")
    result["fixtures"] = fixtures
    result["scenarios"] = {k: {"path": v.name, "sha256": digest(v)} for k, v in sc.items()}

    # Configuração OpenSIPS
    profile_path = out / "profile.json"
    engine_value = None
    if rc2:
        engine_value = "standard" if spec["rc2_engine"] == "reference" else "luminor_optimized"
    write_profile(profile_path, engine_value, shards)
    modules_dir = args.runtime / "modules"
    relay_line = None
    if rc2:
        relay_line = ('$rtp_relay = "replace-origin replace-session-connection '
                      f'codec-mask-PCMA codec-transcode-G729";')
    compile_sbc_config(args.compile_trunks, profile_path, out / "opensips.raw.cfg", out / "opensips.cfg",
                       modules_dir, rc2, relay_line)
    rc1_cfgutils_hash = None
    if p4_layout:
        cfg_path = out / "opensips.cfg"
        result["p4"] = p4_layout.evidence()
        result["p4"]["port_reserve_pct"] = args.p4_port_reserve_pct
        if args.p4_rc1_ports:
            from rc1_revision import digest_bytes, seal_revision

            if args.p4_rc1_mi_module is not None:
                from rc1_admission import CFGUTILS

                rc1_cfgutils_hash = digest(Path(CFGUTILS))
            base = cfg_path.read_bytes()
            artifact, manifest = seal_revision(profile_path.read_bytes(), base, relay_cpus, hashes_inputs,
                                               cdr_nice=args.p4_cdr_nice,
                                               capacity_calls=max(1500, args.calls),
                                               admission_cfgutils_sha256=rc1_cfgutils_hash)
            (out / "opensips.base.cfg").write_bytes(base)
            (out / "opensips.rc1.cfg").write_bytes(artifact)
            cfg_path.write_bytes(artifact)
            (out / "rc1-revision.json").write_bytes(manifest)
            result["p4"]["rc1_revision_sha256"] = digest_bytes(manifest)
            result["p4"]["rc1_ports"] = True
            result["p4"]["ephemeral_port_range"] = [ephemeral_min, ephemeral_max]
        else:
            cfg_path.write_text(p4_layout.render(cfg_path.read_text(encoding="utf-8")), encoding="utf-8")
    if rc2:
        # O modulo rtpengine faz health-check de todos os sockets declarados.
        # Remove o socket RC.2 nao utilizado nesta rodada para nao desabilitar
        # o modulo quando a instancia inativa nao responde.
        active_port = 22230 if spec["rc2_engine"] == "reference" else 22231
        idle_port = 22231 if active_port == 22230 else 22230
        cfg_path = out / "opensips.cfg"
        original_lines = cfg_path.read_text(encoding="utf-8").splitlines(keepends=True)
        kept_lines = [line for line in original_lines
                      if not ("rtpengine_sock" in line and f":{idle_port}" in line)]
        if len(kept_lines) != len(original_lines):
            cfg_path.write_text("".join(kept_lines), encoding="utf-8")
            result["events"].append(f"rc2_unused_socket_removed:{idle_port}")
    result["config_sha256"] = digest(out / "opensips.cfg")

    # NG: RC.2 associa o perfil voz ao conjunto 43 (Standard, 22230) ou
    # 44 (Optimized, 22231); bridge/passthrough usa 2223.
    ng_port = int(spec["ng_port"])
    if rc2:
        ng_port = 22230 if spec["rc2_engine"] == "reference" else 22231
    if p4_layout:
        ng_port = p4_layout.daemons[0].ng_port
    uac_min, uac_max, uas_min, uas_max = cap_appendix(args.calls, shard_count)
    env = os.environ.copy()
    if observer is not None:
        for key in ("LD_PRELOAD", "LUMINOR_EPOLL_OBSERVER_EXE", "LUMINOR_EPOLL_OBSERVER_OUTPUT"):
            env.pop(key, None)
    env["LD_LIBRARY_PATH"] = f"{args.runtime / 'lib'}:{args.runtime / 'modules'}"
    env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    # tcpdump usa a libpcap do sistema; o runtime do SBC pode trazer uma
    # libpcap incompatível que quebra a captura quando LD_LIBRARY_PATH aponta
    # para o diretório de bibliotecas do runtime.
    capture_env = env.copy()
    capture_env.pop("LD_LIBRARY_PATH", None)
    capture_command = ["tcpdump"]
    if args.tcpdump_user:
        capture_command.extend(["-Z", args.tcpdump_user])
    sipp_env = {"LD_LIBRARY_PATH": env["LD_LIBRARY_PATH"]}
    if args.sipp_lib_dir:
        sipp_env["LD_LIBRARY_PATH"] += f":{args.sipp_lib_dir}"

    processes: dict[str, subprocess.Popen] = {}
    process_roots: dict[int, int] = {}
    additional_relays: dict[str, subprocess.Popen] = {}
    relay_instances: dict[int, tuple[int, int]] = {}
    relay_sockets: dict[int, str] = {}
    p4_capture_marker = None
    owned_groups = set()
    isolated_groups = bool(p4_layout or generator_prefix)
    interrupted = False

    def register(name: str, proc: subprocess.Popen) -> None:
        processes[name] = proc
        if isolated_groups:
            owned_groups.add(proc.pid)
        start_ticks = system_sampler.process_start_ticks(proc.pid)
        if start_ticks is None:
            raise RuntimeError(f"sem identidade em /proc para {name} (PID {proc.pid})")
        process_roots[proc.pid] = start_ticks

    def spawn(name: str, cmd: list[str], log_name: str, cpus: list[int] | None = None,
              extra_env: dict | None = None, *, generator: bool = False, stdin=None,
              clean_libs: bool = False, pass_fds: tuple[int, ...] = ()) -> subprocess.Popen:
        log_path = out / log_name
        if cpus:
            cmd = ["taskset", "-c", ",".join(str(c) for c in cpus)] + cmd
        if generator:
            cmd = generator_prefix + cmd
        use_env = env.copy()
        if clean_libs:
            use_env.pop("LD_LIBRARY_PATH", None)
            use_env.pop("LD_PRELOAD", None)
        if extra_env:
            use_env.update(extra_env)
        stream = log_path.open("wb")
        try:
            proc = subprocess.Popen(cmd, stdin=stdin, stdout=stream, stderr=subprocess.STDOUT, env=use_env,
                                    cwd=str(out), start_new_session=True, pass_fds=pass_fds)
        finally:
            stream.close()
        register(name, proc)
        return proc

    def stop(name: str, sig: int = signal.SIGTERM, wait_s: float = 8.0) -> None:
        proc = processes.pop(name, None)
        if not proc:
            return
        if isolated_groups or proc.poll() is None:
            try:
                if isolated_groups:
                    os.killpg(proc.pid, sig)
                else:
                    proc.send_signal(sig)
            except ProcessLookupError:
                pass
        try:
            proc.wait(timeout=wait_s)
        except subprocess.TimeoutExpired:
            try:
                if isolated_groups:
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass

    sampler: system_sampler.Sampler | None = None
    tcpdump_proc: subprocess.Popen | None = None
    rtp_captures: list[dict] = []
    active_rtp_capture = None
    if args.rtp_sample_seconds:
        rtp_sample_duration = args.rtp_sample_seconds
    else:
        # Alvo ~300k pacotes RTP na amostra (4 pernas x 50 pps x concorrência),
        # limitado entre 0,25 s e 2 s para manter memória/análise sob controle.
        target_packet_rate = max(1.0, 4.0 * 50.0 * args.calls)
        rtp_sample_duration = min(2.0, max(0.25, 300000.0 / target_packet_rate))
    cap_start_epoch = None
    cap_end_epoch = None
    launch_start_epoch = None
    wire_window = None
    uac_rcs: dict[str, int | None] = {}
    uas_rcs: dict[str, int | None] = {}
    sipp_rtpcheck_warnings: list[str] = []
    cleanup_done = False

    def cleanup() -> None:
        nonlocal cleanup_done
        if cleanup_done:
            return
        cleanup_done = True
        for name in reversed(list(processes)) if isolated_groups else list(processes):
            stop(name)

    def mark_interrupted(_signum, _frame):
        nonlocal interrupted
        interrupted = True

    def check_p4_relays(check_sockets=False):
        if interrupted:
            raise RuntimeError("ensaio Bridge interrompido")
        if not p4_layout:
            return
        for port, (pid, start) in relay_instances.items():
            if (system_sampler.process_start_ticks(pid) != start
                    or check_sockets and socket_inode(pid, port) != relay_sockets[port]):
                raise RuntimeError(f"identidade RTPengine mudou no NG {port}")

    prior_term = signal.signal(signal.SIGTERM, mark_interrupted) if isolated_groups else None
    trace_stack = ExitStack()
    trace_event = None
    arm_sched_trace = None
    services = None
    console_started = False
    cdr_probes = {}
    sip_order_log = None
    udp_stage = None
    udp_stage_writer = None
    try:
        rtp_offsets = rtp_sample_offsets(
            args.window, rtp_sample_duration + 2 * rtp_guard_s, args.rtp_sample_count
        ) if args.rtp_capture == "sample" else []
        if args.p4_full_services:
            from capacity_services import CapacityServices
            from p4_cdr import read_load_cdr_counts, verify_load_cdr
            arm = f"{args.p4_instances}x{4 // args.p4_instances}"
            sbc_cpus = parse_cpus(args.sbc_cpus)
            services = CapacityServices(p4_layout, out, arm, sbc_cpus, browser_cpu=6,
                                        cdr_nice=args.p4_cdr_nice)
            services.configure(out / "opensips.cfg", rc1_mi_module=args.p4_rc1_mi_module)
            cdr_reader = trace_stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="p4-cdr"))

            def observe_active_cdr():
                started = time.time()
                counts = read_load_cdr_counts(services.credentials)
                return {**counts, "query_start_epoch": started, "query_end_epoch": time.time()}

            result["config_sha256"] = digest(out / "opensips.cfg")
            result["p4_full_services"] = services.evidence
        # SBC: RTPengine + OpenSIPS
        relay_binary = str(args.runtime / "bin/rtpengine")
        lead = p4_layout.daemons[0] if p4_layout else None
        sizing_calls = args.rtpengine_sizing_calls or args.calls
        sizing_duration_s = sizing_calls / args.caps
        relay_timeout_s = int(sizing_duration_s + settle + args.window + rate["stagger_last_s"]
                              + sizing_duration_s + 60.0 + rtp_quiet_ms / 1000)
        rtp_cmd = [relay_binary] + rtpengine_extra_args(
            ng_port, sizing_calls, relay_timeout_s,
            [f"--num-threads={len(lead.cpus)}"] if lead else tuning,
            media_ports=(lead.port_min, lead.port_max) if lead else None)
        launch_cmd = rtp_cmd
        rtp_env = {"LD_PRELOAD": str(args.rc2_lib)} if rc2 else None
        if observer is not None:
            launch_cmd = [
                "/usr/bin/env", f"LD_PRELOAD={observer}",
                f"LUMINOR_EPOLL_OBSERVER_EXE={Path(rtp_cmd[0]).resolve()}",
                f"LUMINOR_EPOLL_OBSERVER_OUTPUT={observer_report}", *rtp_cmd,
            ]
            result["rtpengine_epoll_observer"] = {
                "sha256": digest(observer), "library": str(observer),
                "report": observer_report.name, "loaded": False,
            }
        rtp = spawn("rtpengine", launch_cmd, "rtpengine.log",
                    list(lead.cpus) if lead else parse_cpus(args.sbc_cpus), rtp_env)
        wait_ping(ng_port, rtp)
        if p4_layout:
            relay_instances[ng_port] = (rtp.pid, process_roots[rtp.pid])
            result["p4"]["startup"] = {ng_port: poller_snapshot(rtp.pid)}
            for daemon in p4_layout.daemons[1:]:
                port = daemon.ng_port
                name = f"rtpengine-{port}"
                command = [relay_binary] + rtpengine_extra_args(
                    port, p4_layout.targets[port], int(total_runtime_s),
                    [f"--num-threads={len(daemon.cpus)}"], media_ports=(daemon.port_min, daemon.port_max))
                if args.bridge_udp_stage_so and port == udp_target_ng:
                    library = args.bridge_udp_stage_so.resolve(strict=True)
                    evidence = result["bridge_udp_stage"] = {"library_sha256": digest(library)}
                    udp_stage = bridge_udp_probe.UdpProbe(
                        library, Path(relay_binary).resolve(strict=True), daemon, evidence,
                        capacity=args.bridge_udp_stage_records or bridge_udp_probe.RECORDS, codec=p4_codec)
                    proc = spawn(name, command, name + ".log", list(daemon.cpus),
                                 udp_stage.child_env(), pass_fds=(udp_stage.fd,))
                    udp_stage_writer = proc
                else:
                    proc = spawn(name, command, name + ".log", list(daemon.cpus))
                additional_relays[name] = proc
                wait_ping(port, proc)
                relay_instances[port] = (proc.pid, process_roots[proc.pid])
                if udp_stage is not None and port == udp_target_ng:
                    evidence.update(relay_pid=proc.pid, relay_start_ticks=process_roots[proc.pid])
                result["p4"]["startup"][port] = poller_snapshot(proc.pid)
            result["p4"]["processes"] = relay_instances
            initial_stats = {}
            loaded_runtime = {}
            for daemon in p4_layout.daemons:
                pid, _ = relay_instances[daemon.ng_port]
                executable_sha256 = digest(Path(f"/proc/{pid}/exe"))
                if executable_sha256 != hashes_inputs.get("rtpengine"):
                    raise RuntimeError(f"executável do RTPengine divergente no NG {daemon.ng_port}")
                loaded_runtime[daemon.ng_port] = {"executable_sha256": executable_sha256,
                                                  "loaded_libraries": mapped_shared_libraries(pid)}
                if udp_stage is not None:
                    loaded = str(udp_stage.library) in loaded_runtime[daemon.ng_port]["loaded_libraries"]
                    if loaded != (daemon.ng_port == udp_target_ng):
                        raise RuntimeError(f"Escopo da sonda UDP divergente no NG {daemon.ng_port}")
                relay_sockets[daemon.ng_port] = socket_inode(pid, daemon.ng_port)
                startup = result["p4"]["startup"][daemon.ng_port]
                if (len(startup["pollers"]) != len(daemon.cpus) or startup["io_uring_fds"]
                        or any(poller["cpus"] != list(daemon.cpus) for poller in startup["pollers"])):
                    raise RuntimeError(f"topologia inicial divergente no NG {daemon.ng_port}")
                inventory = ng.list_calls(port=daemon.ng_port)
                if inventory["count"] or inventory["limit_reached"]:
                    raise RuntimeError(f"inventário inicial NG não vazio ou truncado na porta {daemon.ng_port}")
                initial_stats[daemon.ng_port] = ng.statistics(port=daemon.ng_port)
            result["p4"]["socket_inodes"] = relay_sockets
            result["p4"]["initial_statistics"] = initial_stats
            result["p4"]["loaded_runtime"] = loaded_runtime
            check_p4_relays(check_sockets=True)
        if args.expect_poller_threads is not None:
            startup = poller_snapshot(rtp.pid)
            expect_uring = "--io-uring" in rtp_cmd
            version = subprocess.run([rtp_cmd[0], "--version"], env={**env, **(rtp_env or {})},
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, timeout=5, check=True).stdout.strip()
            libraries = mapped_shared_libraries(rtp.pid)
            if observer is not None:
                observation = result["rtpengine_epoll_observer"]
                observation["pid"] = rtp.pid
                observation["loaded"] = str(observer) in libraries
                if not observation["loaded"]:
                    raise RuntimeError("o observador não foi mapeado pelo RTPengine")
            result["rtpengine_topology"] = {
                "expected_poller_threads": args.expect_poller_threads,
                "expected_media_epolls": args.expect_media_epolls,
                "executable_sha256": digest(Path(f"/proc/{rtp.pid}/exe")),
                "version": version,
                "loaded_libraries": libraries,
                "expect_io_uring": expect_uring,
                "startup": startup,
                "verified": False,
            }
            if (startup["argv"] != rtp_cmd
                    or result["rtpengine_topology"]["executable_sha256"] != hashes_inputs.get("rtpengine")
                    or bool(startup["io_uring_fds"]) != expect_uring
                    or len(startup["pollers"]) != args.expect_poller_threads
                    or any(p["cpus"] != sorted(parse_cpus(args.sbc_cpus)) for p in startup["pollers"])):
                raise RuntimeError("argv, contagem ou afinidade dos pollers diverge na partida")
        shm = args.opensips_shm_mib or (128 if args.calls <= 250 else 512 if args.calls <= 1000 else 2048)
        result["parameters"]["opensips_shm_mib"] = shm
        sip_prefix = []
        sip_pid = out / "opensips.pid"
        sip_config = out / "opensips.cfg"
        if services is not None:
            services.start(spawn)
            sip_prefix = services.sip_prefix
            sip_pid = services.sip_pid
            sip_config = services.sip_config
        if args.p4_rc1_ports:
            from rc1_revision import verify_effective_config

            effective = sip_config.read_bytes()
            verify_effective_config((out / "opensips.rc1.cfg").read_bytes(), effective)
            result["p4"]["rc1_effective_config_sha256"] = digest_bytes(effective)
            if result["p4"]["rc1_effective_config_sha256"] != result["config_sha256"]:
                raise ValueError("configuração RC.1 do processo difere da cópia em evidência")
        if args.sip_process_order:
            library = args.sip_process_order.resolve(strict=True)
            result["sip_process_order"] = {"library_sha256": digest(library)}
            sip_order_log = sip_config.parent / "sip-process-order.jsonl"
            sip_order_log.touch(mode=0o600, exist_ok=False)
            publisher = sip_config.parent.stat()
            os.chown(sip_order_log, publisher.st_uid, publisher.st_gid)
            sip_prefix = [*sip_prefix, "/usr/bin/env", f"LD_PRELOAD={library}",
                          f"LUMINOR_SIP_ORDER_EXE={(args.runtime / 'bin/opensips').resolve(strict=True)}",
                          f"LUMINOR_SIP_ORDER_LOG={sip_order_log}"]
        sip_cmd = [*sip_prefix, str(args.runtime / "bin/opensips"), "-m", str(shm), "-F", "-P", str(sip_pid),
                   "-f", str(sip_config)]
        sip = spawn("opensips", sip_cmd, "opensips.log", parse_cpus(args.sbc_cpus))
        startup_started = time.monotonic()
        result["opensips_startup"] = {"timeout_s": args.opensips_startup_timeout, "listener_confirmed": False}
        try:
            wait_opensips(sip, out / "opensips.log", timeout=args.opensips_startup_timeout)
            result["opensips_startup"]["listener_confirmed"] = True
        finally:
            result["opensips_startup"]["wait_s"] = round(time.monotonic() - startup_started, 3)
        time.sleep(1.0)
        if sip.poll() is not None:
            raise RuntimeError("OpenSIPS encerrou após iniciar")
        if rc1_cfgutils_hash is not None:
            from rc1_admission import CFGUTILS, publisher_switch, refuse_startup_invite

            server = services.rc1_mi_server
            deadline = time.monotonic() + 5
            while not server.is_socket():
                if sip.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("OpenSIPS não disponibilizou o MI privado")
                time.sleep(0.05)
            mapped = mapped_shared_libraries(sip.pid)
            if (CFGUTILS not in mapped or str(args.p4_rc1_mi_module) not in mapped
                    or digest(Path(CFGUTILS)) != rc1_cfgutils_hash):
                raise RuntimeError("OpenSIPS não carregou os módulos da admissão selada")
            if publisher_switch(sip_prefix, server, "read") != 0:
                raise RuntimeError("a revisão RC.1 não iniciou com a admissão fechada")
            refuse_startup_invite(shards[0].uac_ip, shards[0].called_number)
            check_p4_relays(check_sockets=True)
            for port in relay_instances:
                if not ng.ping(port=port, timeout=0.3) or ng.list_calls(port=port, limit=1)["count"]:
                    raise RuntimeError(f"NG {port} indisponível ou com mídia antes de abrir a admissão")
            check_p4_relays(check_sockets=True)
            if publisher_switch(sip_prefix, server, "open") != 1:
                raise RuntimeError("o MI não confirmou abertura da admissão RC.1")
            result["p4"]["rc1_admission"] = {
                "closed_on_start": True, "closed_invite_status": 503, "opened_after_ng_ready": True,
                "ng_ports": sorted(relay_instances), "cfgutils_sha256": rc1_cfgutils_hash,
                "mi_datagram_sha256": digest(args.p4_rc1_mi_module),
            }
        module = (modules_dir / "rtpengine.so").resolve()
        try:
            info = module.stat()
            device = os.major(info.st_dev), os.minor(info.st_dev)
            for line in Path(f"/proc/{sip.pid}/maps").read_text().splitlines():
                fields = line.split(maxsplit=5)
                if len(fields) != 6 or fields[5] != str(module):
                    continue
                mapped_device = tuple(int(part, 16) for part in fields[3].split(":"))
                if mapped_device == device and int(fields[4]) == info.st_ino:
                    result["opensips_rtpengine_module"] = {"sha256": digest(module),
                                                          "mapped_path": str(module), "inode": info.st_ino}
                    break
        except (OSError, ValueError) as exc:
            result["events"].append(f"falha ao coletar identidade de rtpengine.so: {exc}")
        verify_engines_during_load(result, opensips=sip, rtpengine=rtp, additional=additional_relays)
        # estabiliza health-check do relay
        time.sleep(0.5)
        if args.bridge_engine_sched:
            sys.path.insert(0, str(HERE.parents[2] / "research/performance-lab-v3/network"))
            import bridge_sched_trace
            mount, calibration, instance = args.bridge_engine_sched
            tracefs, helper = (Path(path).resolve(strict=True) for path in (mount, calibration))
            roots = {"opensips": {sip.pid: process_roots[sip.pid]}, "rtpengine": {rtp.pid: process_roots[rtp.pid]}}
            relay_ports = None
            if p4_layout:
                roots["rtpengine"] = {pid: start for pid, start in relay_instances.values()}
                relay_ports = {pid: port for port, (pid, _) in relay_instances.items()}
                if args.bridge_sched_slice is None:
                    offset = call_duration_s + rate["stagger_last_s"] + settle
                    if args.bridge_sched_rtp_sample is not None:
                        offset += max(0, rtp_offsets[args.bridge_sched_rtp_sample - 1] - P4_SCHED_RTP_MARGIN_S)
                        result["bridge_sched_rtp_sample"] = args.bridge_sched_rtp_sample
                    args.bridge_sched_slice = (offset, P4_SCHED_SLICE_S)
            trace_buffer = args.bridge_sched_buffer_kib or 8192
            diagnostic_services = ({proc.pid: process_roots[proc.pid] for proc in services.processes.values()}
                                   if g729_udp_stage else {})
            arm_sched_trace = trace_stack.enter_context(bridge_sched_trace.observe(
                roots, tracefs, helper, instance, out, args.bridge_sched_slice, trace_buffer,
                relay_ports=relay_ports, occupancy_cpus=sbc_cpus if args.bridge_sched_cpu_occupancy else (),
                diagnostic_services=diagnostic_services))
        if args.rtpengine_p6_tracefs:
            sys.path.insert(0, str(HERE.parents[2] / "research/performance-lab-v3/native-rtp"))
            import recv_tracefs
            tracefs, helper = (path.resolve(strict=True) for path in args.rtpengine_p6_tracefs)
            trace_event = trace_stack.enter_context(
                recv_tracefs.observe(rtp.pid, os.readlink("/proc/self/ns/net"), tracefs, helper, out))

        # Captura SIP (e opcionalmente RTP) antes do tráfego.
        pcap_path = out / "capture.pcap"
        if args.capture != "none":
            proto_filter = "udp" if args.capture == "all" else f"udp port {SIP_PORT}"
            if p4_layout:
                proto_filter += "".join(f" or udp port {port}" for port in (*relay_instances, TAIL_PORT))
            capture_mode = ["--immediate-mode"] if p4_layout or generator_prefix else []
            tcpdump_cmd = [*capture_command, *capture_mode, "-i", capture_device, "-s", "0", "-B", "16384", "-U",
                           "-w", str(pcap_path), proto_filter]
            if args.tcpdump_cpu is not None:
                tcpdump_cmd = ["taskset", "-c", str(args.tcpdump_cpu)] + tcpdump_cmd
            cap_start_epoch = time.time()
            tcpdump_proc = subprocess.Popen(tcpdump_cmd, stdout=(out / "capture.log").open("wb"),
                                            stderr=subprocess.STDOUT, env=capture_env, start_new_session=True)
            register("tcpdump", tcpdump_proc)
            if p4_layout or generator_prefix:
                readiness = time.monotonic() + 4
                while f"listening on {capture_device}" not in (out / "capture.log").read_text(errors="replace"):
                    if tcpdump_proc.poll() is not None or time.monotonic() >= readiness or interrupted:
                        raise RuntimeError("captura SIP sem prontidão")
                    time.sleep(0.05)
                check_p4_relays(check_sockets=True)
            else:
                time.sleep(0.4)

        # UAS SIPp (um processo por shard, cada um em IP dedicado)
        uas_cpus = parse_cpus(args.uas_cpus) if args.uas_cpus else parse_cpus(args.gen_cpus)
        uac_cpus = parse_cpus(args.uac_cpus) if args.uac_cpus else parse_cpus(args.gen_cpus)
        per_shard_target = int(math.ceil(args.calls / shard_count))
        # Teto abaixo de FD_SETSIZE=1024 do select() do SIPp por processo.
        shard_limit = "100" if args.p5_veth_drain else str(max(100, min(900, int(per_shard_target * 1.25) + 50)))
        uas_timeout = "115s" if args.p5_veth_drain else f"{int(total_runtime_s + 180)}s"
        uac_timeout = "115s" if args.p5_veth_drain else f"{int(total_runtime_s + 120)}s"
        uas_names: list[str] = []
        for shard in shards:
            uas_label = shard.label("uas", shard_count)
            uas_names.append(uas_label)
            uas_cmd = [
                str(args.sipp), "-sf", str(sc[shard.xml_key("uas", shard_count)]),
                "-i", shard.uas_ip, "-p", str(SIP_PORT), "-mi", shard.uas_ip,
                "-min_rtp_port", str(uas_min), "-max_rtp_port", str(uas_max),
                "-m", str(calls_per_shard[shard.index]), "-l", shard_limit,
                "-timeout", uas_timeout,
                "-trace_stat", "-stf", str(out / f"{uas_label}.csv"), "-fd", "1",
                "-trace_err", "-error_file", str(out / f"{uas_label}_errors.log"),
            ]
            if args.sipp_no_stdin:
                uas_cmd.append("-nostdin")
            spawn(uas_label, uas_cmd, f"{uas_label}.log", uas_cpus, extra_env=sipp_env, generator=True)
        time.sleep(0.6)
        for name in uas_names:
            proc = processes[name]
            if proc.poll() is not None:
                raise RuntimeError(f"UAS SIPp {name} encerrou na partida (rc={proc.returncode})")

        if args.sipp_start_probe:
            helper, pmu_type = args.sipp_start_probe
            result["sipp_start_probe"] = {"clock": "CLOCK_MONOTONIC", "offset_hex": sipp_probe_offset,
                                          "helper_sha256": digest(Path(helper)), "uas": {}}
            for name in uas_names:
                pid = processes[name].pid
                if not os.path.samefile(f"/proc/{pid}/exe", args.sipp):
                    raise RuntimeError(f"O PID de {name} não executa o SIPp qualificado")
                label = f"{name}_start_probe"
                trace = out / f"{label}.tsv"
                probe = spawn(label, [helper, str(pid), pmu_type, str(args.sipp), sipp_probe_offset],
                              trace.name, [args.tcpdump_cpu], stdin=subprocess.PIPE, clean_libs=True)
                deadline = time.monotonic() + 3.0
                while not trace.read_bytes().startswith(b"ready\n"):
                    if probe.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError(f"Sonda SIPp sem prontidão para {name}")
                    time.sleep(0.01)
                result["sipp_start_probe"]["uas"][name] = {"pid": pid, "file": trace.name}

        # Amostragem e início do UAC (shards defasados para somar CAPS exato)
        sampler = system_sampler.Sampler(out / "sampler.jsonl",
                                         parse_cpus(args.sbc_cpus) + parse_cpus(args.gen_cpus),
                                         interval=1.0, ng_port=None if p4_layout else ng_port,
                                         ng_ports=tuple(relay_instances), process_roots=process_roots,
                                         sipp_tasks=args.sample_sipp_tasks)
        sampler.start()
        launch_mono_base = time.monotonic()
        launch_start_epoch = time.time()
        if arm_sched_trace is not None and args.bridge_sched_slice:
            arm_sched_trace(launch_mono_base)
        if generator_prefix and not args.p5_veth_drain:
            offset = call_duration_s + rate["stagger_last_s"] + settle
            save_json(out / "veth-window.json",
                      {"start_epoch": launch_start_epoch + offset,
                       "end_epoch": launch_start_epoch + offset + args.window})
        result["events"].append("uac_launch_start")
        launch_records: list[dict] = []
        for shard in shards:
            uac_label = shard.label("uac", shard_count)
            offset_s = shard.index * rate["offset_step_s"]
            wait_s = (launch_mono_base + offset_s) - time.monotonic()
            if wait_s > 0:
                time.sleep(wait_s)
            uac_cmd = [
                str(args.sipp), f"{SBC_IP}:{SIP_PORT}",
                "-sf", str(sc[shard.xml_key("uac", shard_count)]),
                "-i", shard.uac_ip, "-p", str(SIP_PORT), "-mi", shard.uac_ip,
                "-min_rtp_port", str(uac_min), "-max_rtp_port", str(uac_max),
                "-r", "1", "-rp", str(rate["rp_ms"]),
                "-d", str(d_ms), "-m", str(calls_per_shard[shard.index]),
                "-l", shard_limit,
                "-timeout", uac_timeout,
                "-trace_stat", "-stf", str(out / f"{uac_label}.csv"), "-fd", "1",
                "-trace_err", "-error_file", str(out / f"{uac_label}_errors.log"),
            ]
            if args.sipp_no_stdin:
                uac_cmd.append("-nostdin")
            spawn(uac_label, uac_cmd, f"{uac_label}.log", uac_cpus, extra_env=sipp_env, generator=True)
            actual_epoch = time.time()
            launch_records.append({
                "shard": shard.index, "name": uac_label, "calls": calls_per_shard[shard.index],
                "planned_offset_s": round(offset_s, 6),
                "actual_offset_s": round(actual_epoch - launch_start_epoch, 6),
                "uac_ip": shard.uac_ip, "uas_ip": shard.uas_ip,
                "called_number": shard.called_number,
            })
            if shard_count > 1:
                result["events"].append(f"{uac_label}_launched")
        result["uac_launch_records"] = launch_records
        uac_procs = {record["name"]: processes[record["name"]] for record in launch_records}
        window_offset = call_duration_s + rate["stagger_last_s"] + settle
        measurement_start = launch_start_epoch + window_offset
        if args.p5_veth_drain:
            first_invite = wait_p5_first_invite(args.p5_veth_drain, shards[0].uac_ip, tcpdump_proc)
            measurement_start = first_invite + window_offset
            wire_window = {"start_epoch": measurement_start, "end_epoch": measurement_start + args.window}
            save_json(out / "veth-window.json", wire_window)
        topology_at = measurement_start + args.window / 2
        topology = result.get("rtpengine_topology")
        rtp_schedule = [measurement_start + offset for offset in rtp_offsets]

        # Acompanha com guarda de segurança; também impede execução indefinida.
        deadline = time.monotonic() + total_runtime_s + 120
        uac_done: set[str] = set()
        uas_done: set[str] = set()
        generator_exit_codes: dict[str, int] = {}
        result["generator_exit_codes"] = generator_exit_codes
        while any(proc.poll() is None for proc in uac_procs.values()):
            verify_engines_during_load(result, opensips=sip, rtpengine=rtp, additional=additional_relays)
            check_p4_relays()
            if services is not None:
                services.check_live()
            if time.monotonic() > deadline:
                raise RuntimeError("timeout global do executor aguardando UAC")
            for name, proc in uac_procs.items():
                rc = proc.poll()
                if rc is not None and name not in uac_done:
                    uac_done.add(name)
                    result["events"].append(f"{name}_finished_rc_{rc}")
                    if rc != 0 and not is_rtpcheck_exit(rc):
                        uac_rcs[name] = rc
                        generator_exit_codes[name] = rc
                        raise RuntimeError(f"gerador SIPp {name} encerrou com rc={rc}")
                    if is_rtpcheck_exit(rc):
                        sipp_rtpcheck_warnings.append(name)
            for name in uas_names:
                proc = processes[name]
                rc = proc.poll()
                if rc is not None and name not in uas_done:
                    uas_done.add(name)
                    result["events"].append(f"{name}_finished_rc_{rc}")
                    if rc != 0 and not is_rtpcheck_exit(rc):
                        uas_rcs[name] = rc
                        generator_exit_codes[name] = rc
                        raise RuntimeError(f"UAS SIPp {name} encerrou com rc={rc}")
                    if is_rtpcheck_exit(rc):
                        sipp_rtpcheck_warnings.append(name)
            now_epoch = time.time()
            if services is not None and measurement_start <= now_epoch <= measurement_start + args.window:
                if not console_started:
                    console_started = True
                    services.evidence["console_start_epoch"] = now_epoch
                    services.start_console(spawn, max(1, (9 * args.calls) // 10))
                if services.console.poll() is not None and "console" not in services.evidence:
                    services.check_console(timeout=0)
                    services.evidence["console_seen_by_epoch"] = time.time()
                for phase, scheduled in (("cdr_at_window_start", measurement_start), ("active_cdr", topology_at)):
                    if phase not in cdr_probes and now_epoch >= scheduled:
                        cdr_probes[phase] = cdr_reader.submit(observe_active_cdr)
                    probe = cdr_probes.get(phase)
                    if probe is not None and probe.done() and phase not in services.evidence:
                        services.evidence[phase] = probe.result()
            if p4_layout and "sustained" not in result["p4"] and now_epoch >= topology_at:
                check_p4_relays(check_sockets=True)
                sustained_by_port = {}
                result["p4"]["sustained"] = sustained_by_port
                for port, (pid, _) in relay_instances.items():
                    startup = result["p4"]["startup"][port]
                    snapshot = poller_snapshot(pid)
                    sustained_by_port[port] = snapshot
                    minimum_growth = min(32, 2 * p4_layout.targets[port])
                    media_epolls = [fd for fd, count in snapshot["epoll_watches"].items()
                                    if count - startup["epoll_watches"].get(fd, 0) > minimum_growth]
                    snapshot["media_epolls"] = media_epolls
                    if (snapshot["epoch"] >= measurement_start + args.window
                            or snapshot["argv"] != startup["argv"] or snapshot["pollers"] != startup["pollers"]
                            or snapshot["io_uring_fds"] or len(media_epolls) != 1):
                        raise RuntimeError(f"topologia sustentada divergente no NG {port}")
                result["p4"]["topology_verified"] = True
            if topology is not None and "sustained" not in topology and now_epoch >= topology_at:
                startup = topology["startup"]
                sustained = poller_snapshot(rtp.pid, [*startup["epoll_watches"], *startup["io_uring_fds"]])
                topology["sustained"] = sustained
                # Os epolls de mídia ganham registros quando as chamadas enchem o relay.
                # Acima de 32 registros, os descritores auxiliares da engine são excluídos.
                media_epolls = [fd for fd, count in sustained["epoll_watches"].items()
                                if count - startup["epoll_watches"][fd] > 32]
                topology["media_epolls"] = media_epolls
                topology["verified"] = (
                    sustained["epoch"] < measurement_start + args.window
                    and sustained["argv"] == startup["argv"]
                    and sustained["pollers"] == startup["pollers"]
                    and sustained["io_uring_fds"] == startup["io_uring_fds"]
                    and len(media_epolls) == args.expect_media_epolls
                )
            if active_rtp_capture is not None:
                capture = active_rtp_capture
                capture_proc = processes["rtp_tcpdump"]
                if capture["start"] is None:
                    capture_log = capture["log"].read_text(errors="replace")
                    if "listening on " in capture_log:
                        capture["start"] = now_epoch
                        if udp_stage is not None and capture is rtp_captures[0]:
                            udp_stage.arm(rtp_sample_duration + 2 * rtp_guard_s)
                    elif capture_proc.poll() is not None or now_epoch >= capture["requested"] + 3:
                        capture["error"] = "tcpdump não confirmou prontidão"
                if (capture.get("error") or capture_proc.poll() is not None
                        or (capture["start"] is not None
                            and now_epoch >= capture["start"] + rtp_sample_duration + 2 * rtp_guard_s)):
                    capture["end"] = now_epoch
                    stop("rtp_tcpdump", signal.SIGINT, wait_s=6)
                    capture["exit_status"] = capture_proc.returncode
                    active_rtp_capture = None
            sample_index = len(rtp_captures)
            if (active_rtp_capture is None and sample_index < len(rtp_schedule)
                    and now_epoch >= rtp_schedule[sample_index]):
                suffix = f"_{sample_index + 1}" if sample_index else ""
                rtp_pcap = out / f"rtp_sample{suffix}.pcap"
                rtp_filter = ("udp and not port 5060 and not port 15060 and not net 127.0.0.0/8")
                buffer_kib = min(131072, max(16384, 128 * args.calls))
                rtp_cmd = [*capture_command, "-i", "lo", "-n", "-s", "256", "-B", str(buffer_kib), "-U",
                           "-c", str(args.rtp_sample_packets), "-w", str(rtp_pcap), rtp_filter]
                if args.tcpdump_cpu is not None:
                    rtp_cmd = ["taskset", "-c", str(args.tcpdump_cpu)] + rtp_cmd
                rtp_log = out / f"rtp_capture{suffix}.log"
                with rtp_log.open("wb") as stream:
                    rtp_tcpdump_proc = subprocess.Popen(rtp_cmd, stdout=stream, stderr=subprocess.STDOUT,
                                                        env=capture_env, start_new_session=True)
                register("rtp_tcpdump", rtp_tcpdump_proc)
                active_rtp_capture = {"path": rtp_pcap, "log": rtp_log, "requested": now_epoch,
                                      "start": None, "buffer_kib": buffer_kib}
                rtp_captures.append(active_rtp_capture)
            time.sleep(0.25)
        if active_rtp_capture is not None:
            active_rtp_capture["end"] = time.time()
            active_rtp_capture["error"] = "gerador terminou durante a amostra RTP"
            stop("rtp_tcpdump", signal.SIGINT, wait_s=6)
            result["events"].append("rtp_capture_end_at_uac_exit")
        verify_engines_during_load(result, opensips=sip, rtpengine=rtp, additional=additional_relays)
        uac_rcs = {record["name"]: processes[record["name"]].poll() for record in launch_records}
        for name, rc in uac_rcs.items():
            if rc != 0 and not is_rtpcheck_exit(rc):
                # Nao aborta aqui: um crash no teardown do SIPp nao e falha do SBC.
                # A decisao usa as metricas SIP/RTP (ver classificacao final).
                generator_exit_codes[name] = rc
                result["events"].append(f"{name}_generator_exit_rc_{rc}")
            if is_rtpcheck_exit(rc) and name not in sipp_rtpcheck_warnings:
                sipp_rtpcheck_warnings.append(name)
        result["events"].append("uac_finished")
        # Aguarda UAS terminar (normalmente encerra após a última chamada).
        uas_deadline = time.monotonic() + max(10.0, call_duration_s + rate["stagger_last_s"] + 20.0)
        forced_uas: set[str] = set()
        while (any(processes[name].poll() is None for name in uas_names)
               and time.monotonic() < uas_deadline):
            if p4_layout:
                check_p4_relays()
                verify_engines_during_load(result, opensips=sip, rtpengine=rtp, additional=additional_relays)
            for name in uas_names:
                rc = processes[name].poll()
                if rc is not None and rc != 0 and not is_rtpcheck_exit(rc) and name not in uas_done:
                    generator_exit_codes[name] = rc
                    result["events"].append(f"{name}_generator_exit_rc_{rc}")
                if is_rtpcheck_exit(rc) and name not in sipp_rtpcheck_warnings:
                    sipp_rtpcheck_warnings.append(name)
            time.sleep(0.25)
        for name in uas_names:
            proc = processes[name]
            if proc.poll() is None:
                forced_uas.add(name)
                result["events"].append("uas_forced_stop" if shard_count == 1 else f"{name}_forced_stop")
                stop(name, signal.SIGTERM, wait_s=5)
            uas_rcs[name] = proc.returncode
        for name in uas_names:
            rc = uas_rcs[name]
            if rc != 0 and not is_rtpcheck_exit(rc):
                generator_exit_codes[name] = rc
                result["events"].append(f"{name}_generator_exit_rc_{rc}")
            if is_rtpcheck_exit(rc) and name not in sipp_rtpcheck_warnings:
                sipp_rtpcheck_warnings.append(name)
        if (args.machine == "ryzen-wsl2-native" and args.p4_full_services
                and all(code is not None for code in (*uac_rcs.values(), *uas_rcs.values()))):
            (out / "traffic-ended").touch(exist_ok=False)
        if args.sipp_start_probe:
            for name, evidence in result["sipp_start_probe"]["uas"].items():
                probe = processes[f"{name}_start_probe"]
                probe.stdin.close()
                if probe.wait(timeout=5) != 0:
                    raise RuntimeError(f"Coleta de início RTP incompleta para {name}")
                lines = (out / evidence["file"]).read_text(encoding="utf-8").splitlines()
                samples = [tuple(map(int, row.split("\t"))) for row in lines[1:]]
                if not samples or any(pid != evidence["pid"] or tid != pid or at <= 0
                                      for pid, tid, at in samples):
                    raise RuntimeError(f"Marcas de início RTP inválidas para {name}")
                evidence["samples"] = len(samples)
        time.sleep(1.0)
        # Encerra captura
        if tcpdump_proc is not None and not p4_layout:
            cap_end_epoch = time.time()
            stop("tcpdump", signal.SIGINT, wait_s=8)
        # Amostra final e drenagem NG
        time.sleep(1.0)
        result["drain"] = {"ng_ping": ng.ping(port=ng_port, timeout=1.0)}
        result["drain"]["processes"] = system_sampler.read_processes(process_roots, extended_memory=True)
        if p4_layout:
            check_p4_relays(check_sockets=True)
            drained = {}
            result["p4"]["drain_by_port"] = drained
            for port in relay_instances:
                evidence = {}
                drained[port] = evidence
                try:
                    evidence.update(ng.list_calls(port=port, timeout=2.0))
                    evidence["statistics"] = ng.statistics(port=port, timeout=2.0)
                except (OSError, ValueError) as exc:
                    evidence["error"] = str(exc)
            complete = all(
                "error" not in record and record.get("limit_reached") is False
                and type(record.get("statistics", {}).get("currentstatistics", {}).get("sessionsown")) is int
                and record["statistics"]["currentstatistics"]["sessionsown"] == record["count"]
                for record in drained.values()
            )
            if complete:
                result["drain"]["ng_calls_after_bye"] = sum(record["count"] for record in drained.values())
            result["drain"]["ng_calls_after_bye_list_complete"] = complete
            verify_engines_during_load(result, opensips=sip, rtpengine=rtp, additional=additional_relays)
            check_p4_relays(check_sockets=True)
            _, p4_capture_marker = capture_barrier(tcpdump_proc, pcap_path, TAIL_PORT)
            result["p4"]["capture_tail"] = p4_capture_marker.decode("ascii")
            cap_end_epoch = time.time()
            stop("tcpdump", signal.SIGINT, wait_s=8)
            if tcpdump_proc.returncode != 0:
                raise RuntimeError("captura SIP/NG P4 encerrou com falha")
            if services is not None:
                required = ("console_seen_by_epoch", "cdr_at_window_start", "active_cdr")
                if any(item not in services.evidence for item in required):
                    raise RuntimeError("perfil completo sem observação de Console e CDR durante a carga")
                before = services.evidence["cdr_at_window_start"]
                later = services.evidence["active_cdr"]
                window_end = measurement_start + args.window
                if (later["milestones"] <= before["milestones"]
                        or later["query_end_epoch"] > window_end
                        or services.evidence["console_seen_by_epoch"] > window_end):
                    raise RuntimeError("Console e progresso CDR não comprovados na janela sustentada")
                successful = parse_sipp_role(out, "uac", shard_count)["successful_cumulative"]
                services.evidence["final_cdr"] = verify_load_cdr(
                    services.credentials, services.journal, successful, state_dir=services.spool_state)
                services.management.finish()
        else:
            try:
                listed = ng.list_calls(port=ng_port, timeout=2.0)
                result["drain"]["ng_calls_after_bye"] = listed["count"]
                result["drain"]["ng_calls_after_bye_list_complete"] = not listed["limit_reached"]
                if args.keep_full_pcap:
                    result["drain"]["ng_call_ids_after_bye"] = listed["calls"]
            except Exception as exc:
                result["drain"]["ng_list_error"] = str(exc)
            try:
                final_stats = ng.statistics(port=ng_port, timeout=2.0)
                result["ng_final"] = final_stats
            except Exception as exc:
                result["ng_final_error"] = str(exc)
        if trace_event is not None:
            if result["drain"].get("ng_calls_after_bye") != 0 or not result["drain"].get("ng_calls_after_bye_list_complete"):
                raise RuntimeError("inventário NG incompleto na leitura do histograma")
            histogram = recv_tracefs.finish(rtp.pid, trace_event, out)
            if not any(ret > 0 for ret in histogram):
                raise RuntimeError("histograma tracefs sem recepção de datagramas")
            result["rtpengine_recvmmsg"] = histogram
    except Exception as exc:
        result["errors"].append(f"{type(exc).__name__}: {exc}")
        result["failed"] = True
    finally:
        result.setdefault("drain", {})
        try:
            trace_stack.close()
        except (OSError, ValueError) as exc:
            result["errors"].append(f"falha ao fechar instância tracefs: {exc}")
            result["failed"] = True
        cleanup()
        if udp_stage is not None:
            try:
                udp_stage.finish(out, writer_stopped=udp_stage_writer is not None
                                 and udp_stage_writer.poll() is not None)
            except (OSError, ValueError) as exc:
                result["errors"].append(f"falha ao exportar a sonda UDP: {exc}")
                result["failed"] = True
        if sip_order_log is not None:
            try:
                artifact = out / "sip-process-order.jsonl"
                shutil.copyfile(sip_order_log, artifact)
                result["sip_process_order"]["trace_sha256"] = digest(artifact)
                if not artifact.stat().st_size:
                    raise ValueError("trace SIP/NG vazio")
            except (OSError, ValueError) as exc:
                result["errors"].append(f"falha no diagnóstico de ordem SIP/NG: {exc}")
                result["failed"] = True
        if services is not None:
            try:
                services.close()
            except OSError as exc:
                result["errors"].append(f"falha ao encerrar os serviços administrativos P4: {exc}")
                result["failed"] = True
        observation = result.get("rtpengine_epoll_observer")
        if observation and observation.get("loaded"):
            observation["daemon_exit_code"] = rtp.returncode
            if observer_report.is_file():
                observation["report_sha256"] = digest(observer_report)
        if sampler:
            sampler.stop()
        if isolated_groups:
            signal.signal(signal.SIGTERM, prior_term)
            residual = []
            for pid in sorted(owned_groups):
                try:
                    os.killpg(pid, 0)
                except ProcessLookupError:
                    continue
                residual.append(pid)
                try:
                    os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            result.setdefault("p4" if p4_layout else "p5", {})["residual_groups_after_stop"] = residual
        if p4_layout:
            result["p4"]["listeners_after_stop"] = [
                daemon.ng_port for daemon in p4_layout.daemons if ng.ping(port=daemon.ng_port, timeout=0.15)]
        if interrupted:
            result["failed"] = True
            result["errors"].append("ensaio Bridge interrompido")
        try:
            result["drain"]["ng_ping_after_stop"] = ng.ping(port=ng_port, timeout=0.5)
        except Exception:
            pass

    result["ended_utc"] = now_utc()
    result["process_rc"] = {
        **{name: uac_rcs.get(name) for name in sipp_names("uac", shard_count)},
        **{name: uas_rcs.get(name) for name in sipp_names("uas", shard_count)},
    }
    result["sipp_rtpcheck_warnings"] = sorted(set(sipp_rtpcheck_warnings))

    # Janela nominal de medição
    window_start_epoch = None
    window_end_epoch = None
    if launch_start_epoch is not None and (not args.p5_veth_drain or wire_window is not None):
        if wire_window is None:
            window_start_epoch = launch_start_epoch + call_duration_s + rate["stagger_last_s"] + settle
            window_end_epoch = window_start_epoch + args.window
        else:
            window_start_epoch, window_end_epoch = wire_window["start_epoch"], wire_window["end_epoch"]
        result["window"] = {"start_epoch": window_start_epoch, "end_epoch": window_end_epoch,
                            "duration_s": args.window}
        result["measurement_phases"] = {
            "ramp": {"start_epoch": launch_start_epoch, "end_epoch": window_start_epoch - settle},
            "settle": {"start_epoch": window_start_epoch - settle, "end_epoch": window_start_epoch},
            "sustained": result["window"],
            "drain": {"start_epoch": window_end_epoch,
                      "end_epoch": datetime.fromisoformat(result["ended_utc"]).timestamp()},
        }
    if cap_start_epoch and cap_end_epoch:
        result["capture_window"] = {"start_epoch": cap_start_epoch, "end_epoch": cap_end_epoch}

    # Estatísticas SIPp (agregadas por shard)
    result["sipp"] = {
        "uac": parse_sipp_role(out, "uac", shard_count),
        "uas": parse_sipp_role(out, "uas", shard_count),
    }
    result["sipp_logs_tail"] = {}
    fd_setsize_errors: list[str] = []
    for role in ("uac", "uas"):
        names = sipp_names(role, shard_count)
        if shard_count == 1:
            result["sipp_logs_tail"][role] = last_lines(out / f"{role}.log", 12)
        else:
            result["sipp_logs_tail"][role] = {name: last_lines(out / f"{name}.log", 12) for name in names}
        total_error_lines = 0
        error_sample: list[str] = []
        fd_hit = False
        for name in names:
            log_path = out / f"{name}.log"
            log_text = log_path.read_text(errors="replace") if log_path.exists() else ""
            if "FD_SETSIZE" in log_text or "bit out of range" in log_text:
                fd_hit = True
                fd_setsize_errors.append(name)
            err = out / f"{name}_errors.log"
            if err.exists():
                lines = err.read_text(errors="replace").splitlines()
                total_error_lines += len(lines)
                prefix = f"[{name}] " if shard_count > 1 else ""
                error_sample.extend(prefix + line for line in lines[:15])
        stats = result["sipp"][role]
        stats["error_log_lines"] = total_error_lines
        stats["error_log_sample"] = error_sample[:30]
        stats["fd_setsize_error"] = fd_hit
    if fd_setsize_errors:
        result["errors"].append(
            "gerador SIPp FD_SETSIZE/select: " + ", ".join(sorted(set(fd_setsize_errors))))

    # Amostragem de sistema
    if (out / "sampler.jsonl").exists():
        try:
            win = (window_start_epoch, window_end_epoch) if window_start_epoch else None
            service_names = system_sampler.SBC_SERVICE_NAMES if args.p4_full_services else ()
            result["system"] = system_sampler.summarize(
                out / "sampler.jsonl", parse_cpus(args.sbc_cpus), parse_cpus(args.gen_cpus),
                window_epoch=win, rtpengine_instances=relay_instances if p4_layout else None,
                sbc_services=service_names)
            if win:
                result["system_full"] = system_sampler.summarize(
                    out / "sampler.jsonl", parse_cpus(args.sbc_cpus), parse_cpus(args.gen_cpus),
                    sbc_services=service_names)
                result["system_phases"] = {"sustained": result["system"], "full": result["system_full"]}
                for phase in ("ramp", "settle", "drain"):
                    bounds = result["measurement_phases"][phase]
                    result["system_phases"][phase] = system_sampler.summarize(
                        out / "sampler.jsonl", parse_cpus(args.sbc_cpus), parse_cpus(args.gen_cpus),
                        window_epoch=(bounds["start_epoch"], bounds["end_epoch"]), sbc_services=service_names)
        except Exception as exc:
            result["errors"].append(f"sampler: {type(exc).__name__}: {exc}")

    # Análise SIP do PCAP
    # correcao local da pesquisa: pcap_path pode nao ter sido atribuido se a captura nao iniciou
    pcap_path = out / "capture.pcap"
    sip_capture_log = out / "capture.log"
    if args.capture != "none":
        log_lines = sip_capture_log.read_text(errors="replace").splitlines() if sip_capture_log.exists() else []
        dropped = [line for line in log_lines if line.endswith(" packets dropped by kernel")]
        result["sip_capture_dropped"] = dropped[-1] if dropped else None
    if pcap_path.exists() and pcap_path.stat().st_size > 24:
        cap_size = pcap_path.stat().st_size
        cap_hash = digest(pcap_path)
        try:
            win = (window_start_epoch, window_end_epoch) if window_start_epoch else None
            uac_ips = [s.uac_ip for s in shards]
            uas_ips = [s.uas_ip for s in shards]
            uac_arg = uac_ips[0] if shard_count == 1 else uac_ips
            uas_arg = uas_ips[0] if shard_count == 1 else uas_ips
            analysis = sip_analysis.analyze_pcap(pcap_path, {"uac_sbc": (uac_arg, SBC_IP),
                                                             "sbc_uas": (SBC_IP, uas_arg)}, win)
            # primeira resposta pode calibrar a janela real
            result["sip_pcap"] = analysis
        except Exception as exc:
            result["errors"].append(f"sip_analysis: {type(exc).__name__}: {exc}")
        result["capture_file"] = {"path": "capture.pcap", "bytes": cap_size, "sha256": cap_hash}
        if p4_layout and p4_capture_marker is not None:
            try:
                counts = [int(match[1]) for line in log_lines
                          if (match := re.fullmatch(r"(\d+) packets captured", line))]
                if len(counts) != 1 or dropped != ["0 packets dropped by kernel"]:
                    raise ValueError("captura P4 sem contagem e descartes verificáveis")
                result["p4"]["wire"] = audit_p4_wire(
                    pcap_path, p4_layout, shards, calls_per_shard, p4_capture_marker,
                    expected_packets=counts[0], payload_type=p4_media["pt"], rtpmap=p4_media["rtpmap"])
            except (OSError, ValueError, TypeError, KeyError) as exc:
                result["p4"]["wire_error"] = str(exc)
        # Mantém amostra pequena no Git e remove o PCAP integral (ou preserva se pedido).
        if not args.keep_full_pcap:
            sample_path = out / "sample.pcap"
            try:
                run_cmd(["tcpdump", "-r", str(pcap_path), "-c", str(args.pcap_sample_packets),
                         "-w", str(sample_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        env=capture_env)
                if sample_path.exists():
                    result["sample_pcap"] = {"path": "sample.pcap", "bytes": sample_path.stat().st_size,
                                             "sha256": digest(sample_path)}
            except Exception as exc:
                result["events"].append(f"falha ao gerar sample.pcap: {exc}")
            try:
                pcap_path.unlink()
            except OSError:
                pass

    # Análise da amostra RTP (perda, jitter, atraso de encaminhamento)
    samples = []
    result["rtp_capture_attempts"] = [
        {**capture, "path": capture["path"].name, "log": capture["log"].name} for capture in rtp_captures
    ]
    for capture in rtp_captures:
        rtp_pcap_path = capture["path"]
        if (capture["start"] is None or capture.get("error") or "end" not in capture
                or not rtp_pcap_path.exists() or rtp_pcap_path.stat().st_size <= 24):
            continue
        rtp_size = rtp_pcap_path.stat().st_size
        rtp_hash = digest(rtp_pcap_path)
        rtp_win = (capture["start"] - 0.05, capture["end"] + 0.05)
        if rtp_guard_s:
            nominal_start = capture["start"] + rtp_guard_s
            rtp_win = (nominal_start, nominal_start + rtp_sample_duration)
        evidence = {"path": rtp_pcap_path.name, "bytes": rtp_size, "sha256": rtp_hash}
        try:
            uac_ips = [s.uac_ip for s in shards]
            uas_ips = [s.uas_ip for s in shards]
            rtp_summary = rtp_analysis.analyze_rtp(
                rtp_pcap_path,
                uac_ip=uac_ips[0] if shard_count == 1 else uac_ips,
                sbc_ip=SBC_IP,
                uas_ip=uas_ips[0] if shard_count == 1 else uas_ips,
                window=rtp_win,
                shard_pairs=[(s.uac_ip, s.uas_ip) for s in shards])
            sample_bounds = rtp_win if rtp_guard_s else (capture["start"], capture["end"])
            rtp_summary["sample_window_s"] = round(sample_bounds[1] - sample_bounds[0], 3)
            rtp_summary["start_epoch"], rtp_summary["end_epoch"] = sample_bounds
            if rtp_guard_s:
                rtp_summary["payload_window_epoch"] = rtp_win
            rtp_summary["capture_file"] = evidence
            rtp_summary["packet_cap"] = args.rtp_sample_packets
            rtp_summary["packet_cap_hit"] = rtp_summary["packets_analyzed"] >= args.rtp_sample_packets
            capture_log = capture["log"]
            if capture_log.exists():
                log_lines = capture_log.read_text(errors="replace").splitlines()
                dropped = [line for line in log_lines if "dropped by kernel" in line]
                rtp_summary["capture_log_dropped"] = dropped[-1] if dropped else None
                packet_counts = [line.split()[0] for line in log_lines if line.endswith(" packets captured")]
                if packet_counts and packet_counts[-1].isdigit():
                    rtp_summary["packet_cap_hit"] = int(packet_counts[-1]) >= args.rtp_sample_packets
            samples.append(rtp_summary)
        except Exception as exc:
            result["errors"].append(f"rtp_analysis: {type(exc).__name__}: {exc}")
        keep_rtp = args.keep_full_pcap
        if not keep_rtp:
            try:
                rtp_pcap_path.unlink()
            except OSError:
                pass
    result["rtp_samples"] = samples
    if p4_layout:
        media_audits = []
        result["p4"]["media_audits"] = media_audits
        window = result.get("window", {})
        window_start = window.get("start_epoch", 0)
        third = args.window / 3
        for index, sample in enumerate(samples):
            path = sample["capture_file"]["path"]
            exits = [attempt.get("exit_status") for attempt in result["rtp_capture_attempts"]
                     if attempt["path"] == path]
            media_proof = {"capture": path, "complete": False}
            media_audits.append(media_proof)
            if (exits != [0] or sample.get("capture_log_dropped") != "0 packets dropped by kernel"
                    or sample.get("packet_cap_hit")
                    or not window_start + index * third <= sample["start_epoch"]
                    < sample["end_epoch"] <= window_start + (index + 1) * third):
                continue
            try:
                rows = audit_p4_payload(out / path, result["parameters"]["shards"],
                                        stream_delays=True, codec=p4_codec, window=sample.get("payload_window_epoch"))
                media_proof["rows"] = rows
                media_proof.update(verify_flow_bindings(
                    out / path, result["p4"].get("wire", {}).get("media_sessions", []),
                    payload_type=p4_media["pt"], window=sample.get("payload_window_epoch")))
                min_streams = math.ceil(args.calls / shard_count * 0.9)
                delay = sample.get("forwarding_delay_by_direction_ms", {})
                media_proof["complete"] = (media_proof["same_dialogue_pairs"] == sum(row["matched"] for row in rows)
                    and len(rows) == 2 * shard_count and all(
                    row["stream_delays"]["evaluated_ssrcs"] >= min_streams
                    and not any(row[field] for field in (
                        "payload_mismatches", "time_inversions",
                        "duplicate_ingress_candidates", "duplicate_egress_candidates"))
                    and not any(row[side][position] for side in ("ingress_only_positions", "egress_only_positions")
                                for position in ("inside_matched_span", "without_matched_ssrc"))
                    for row in rows) and all(
                    delay.get(direction, {}).get("p99") is not None and delay[direction]["p99"] <= 5
                    for direction in ("forward", "reverse")))
            except (OSError, ValueError) as exc:
                media_proof["error"] = str(exc)
    if samples:
        result["rtp_sample"] = samples[0]
        result["rtp_capture_file"] = samples[0]["capture_file"]
    elif args.rtp_capture == "sample":
        result["events"].append("rtp_sample_ausente")

    # Classificação e métricas derivadas
    uac_stats = result["sipp"]["uac"]
    total_created = uac_stats.get("total_created", 0) or 0
    successful = uac_stats.get("successful_cumulative", 0) or 0
    failed = uac_stats.get("failed_cumulative", 0) or 0
    row: dict = {
        "run_id": run_id, "machine": args.machine, "mode": mode, "target_calls": args.calls,
        "caps": args.caps, "window_s": args.window, "call_duration_s": round(call_duration_s, 3),
        "total_calls_created": total_created, "successful_calls": successful, "failed_calls": failed,
        "success_ratio": round(successful / total_created, 6) if total_created else None,
        "shard_count": shard_count,
        "qualification": args.qualification, "exploration": args.exploration, "tag": title,
    }
    sip_pcap = result.get("sip_pcap", {}).get("pairs", {})
    if sip_pcap:
        for leg_name in ("uac_sbc", "sbc_uas"):
            leg = sip_pcap.get(leg_name, {})
            if not leg:
                continue
            row[f"{leg_name}_attempts"] = leg.get("attempts_total")
            row[f"{leg_name}_established"] = leg.get("established_total")
            row[f"{leg_name}_completed"] = leg.get("completed_total")
            row[f"{leg_name}_caps_obs"] = leg.get("caps_observed")
            row[f"{leg_name}_active_avg"] = leg.get("active_calls", {}).get("avg")
            row[f"{leg_name}_active_min"] = leg.get("active_calls", {}).get("min")
            row[f"{leg_name}_active_max"] = leg.get("active_calls", {}).get("max")
            row[f"{leg_name}_setup_p99_ms"] = leg.get("setup_latency_ms", {}).get("p99")
            row[f"{leg_name}_retrans"] = leg.get("retransmissions_total")
        leg = sip_pcap.get("uac_sbc", {})
        row["caps_observed"] = leg.get("caps_observed")
        row["cps_observed"] = leg.get("cps_established_observed")
        row["active_avg"] = leg.get("active_calls", {}).get("avg")
        row["active_min"] = leg.get("active_calls", {}).get("min")
        row["active_max"] = leg.get("active_calls", {}).get("max")
        row["setup_p99_ms"] = leg.get("setup_latency_ms", {}).get("p99")
    system = result.get("system", {})
    if system.get("valid"):
        row["sbc_cpu_avg_pct"] = system["cpu"]["sbc_process_cpu_avg_pct_of_allocated"]
        row["rtpengine_cpu_avg_pct"] = system["cpu"]["rtpengine_process_cpu_avg_pct_of_allocated"]
        row["opensips_cpu_avg_pct"] = system["cpu"]["opensips_process_cpu_avg_pct_of_allocated"]
        row["rtpengine_core_avg_pct"] = system["cpu"].get("rtpengine_process_core_avg_pct")
        row["opensips_core_avg_pct"] = system["cpu"].get("opensips_process_core_avg_pct")
        row["gen_sipp_cpu_avg_pct"] = system["cpu"]["generator_process_cpu_avg_pct_of_allocated"]
        row["sipp_single_core_pct"] = system["cpu"]["sipp_single_core_avg_pct"]
        row["sipp_uac_core_avg_pct"] = system["cpu"].get("sipp_uac_core_avg_pct")
        row["sipp_uas_core_avg_pct"] = system["cpu"].get("sipp_uas_core_avg_pct")
        row["sipp_max_process_core_pct"] = system["cpu"].get("sipp_max_process_core_avg_pct")
        row["sipp_processes_peak"] = system.get("sipp_processes_peak")
        row["sipp_process_count"] = system["cpu"].get("sipp_process_count")
        row["host_steal_avg_pct"] = system["cpu"]["host_selected_avg_steal_pct"]
        row["host_busy_avg_pct"] = system["cpu"]["host_selected_avg_busy_pct"]
        row["sbc_rss_peak_mb"] = round((system.get("sbc_rss_peak_bytes") or 0) / 1048576, 2)
        row["sbc_rss_growth_mb"] = round((system.get("sbc_rss_growth_bytes") or 0) / 1048576, 2)
        row["sipp_rss_peak_mb"] = round((system.get("peak", {}).get("sipp_rss_bytes") or 0) / 1048576, 2)
        row["sipp_rss_total_peak_mb"] = round((system.get("sipp_rss_total_peak_bytes") or 0) / 1048576, 2)
        row["fds_peak"] = system.get("fds_peak")
        row["fds_peak_per_process"] = system.get("fds_peak_per_process")
        row["sipp_fds_peak_per_process"] = system.get("sipp_fds_peak_per_process")
        row["sipp_rtpcheck_warnings"] = len(result.get("sipp_rtpcheck_warnings") or [])
        row["threads_peak"] = system.get("threads_peak")
        row["threads_peak_per_process"] = system.get("threads_peak_per_process")
        row["ng_sessions_max"] = system.get("ng_max", {}).get("sessions_max")
        row["ng_transcoded_max"] = system.get("ng_max", {}).get("transcodedmedia_max")
        row["ng_packetrate_max"] = system.get("ng_max", {}).get("packetrate_max")
        row["ng_byterate_max"] = system.get("ng_max", {}).get("byterate_max")
        ng_delta = system.get("ng_total_delta", {})
        row["ng_relayedpackets_delta"] = ng_delta.get("relayedpackets")
        row["ng_relayedpacketerrors_delta"] = ng_delta.get("relayedpacketerrors")
        row["ng_timeoutsessions_delta"] = ng_delta.get("timeoutsessions")
        row["ng_managed_delta"] = ng_delta.get("managedsessions")
        row["mem_available_min_mb"] = round((system.get("mem_available_min_bytes") or 0) / 1048576, 2)
        row["swap_used_max_mb"] = round((system.get("swap_used_max_bytes") or 0) / 1048576, 2)
        row["ctxt_per_s"] = system.get("context", {}).get("ctxt_per_s")
    if result.get("drain", {}).get("ng_calls_after_bye") is not None:
        row["ng_calls_after_bye"] = result["drain"]["ng_calls_after_bye"]
    rtp = result.get("rtp_sample", {})
    if rtp.get("available"):
        dirs = rtp.get("directions", {})
        for key, value in dirs.items():
            row[f"rtp_{key}_flows"] = value.get("flows")
            row[f"rtp_{key}_packets"] = value.get("packets")
            row[f"rtp_{key}_pps"] = value.get("pps")
            row[f"rtp_{key}_lost_est"] = value.get("lost_estimate")
            row[f"rtp_{key}_jitter_avg_ms"] = value.get("jitter_ms_avg_per_flow")
            row[f"rtp_{key}_jitter_max_ms"] = value.get("jitter_ms_max_per_flow")
        row["rtp_payload_types"] = sorted({pt for value in dirs.values()
                                           for pt in (value.get("payload_types") or [])})
        row["rtp_forward_loss_est"] = rtp.get("forward_loss_estimate")
        row["rtp_reverse_loss_est"] = rtp.get("reverse_loss_estimate")
        row["rtp_forward_tail_missing"] = rtp.get("forward_tail_missing")
        row["rtp_reverse_tail_missing"] = rtp.get("reverse_tail_missing")
        row["rtp_unmatched_ingress_ssrcs"] = rtp.get("unmatched_ingress_ssrcs")
        row["rtp_forward_matched_packets"] = rtp.get("matched_packets")
        row["rtp_forward_delay_p50_ms"] = rtp.get("forwarding_delay_ms", {}).get("p50")
        row["rtp_forward_delay_p95_ms"] = rtp.get("forwarding_delay_ms", {}).get("p95")
        row["rtp_forward_delay_p99_ms"] = rtp.get("forwarding_delay_ms", {}).get("p99")
        row["rtp_forward_delay_max_ms"] = rtp.get("forwarding_delay_ms", {}).get("max")
        row["rtp_packet_cap_hit"] = rtp.get("packet_cap_hit")
        row["rtp_capture_dropped"] = rtp.get("capture_log_dropped")
    result["metrics_row"] = row

    # Classificação explícita
    reasons = []
    classification = "PASS"
    if result.get("failed") or result.get("errors") and any(not str(e).startswith("sampler") for e in result["errors"]):
        classification = "FAIL"
        reasons.extend(result.get("errors") or [])
    if args.expect_poller_threads is not None and not result.get("rtpengine_topology", {}).get("verified"):
        classification = "FAIL"
        reasons.append("topologia de pollers não verificada na janela sustentada")
    if not total_created or successful / max(1, total_created) < 0.995:
        classification = "FAIL" if classification != "FAIL" else classification
        reasons.append(f"sucesso SIP {successful}/{total_created}")
    gen_failures = result.get("generator_exit_codes") or {}
    if gen_failures:
        codes = ", ".join(f"{name}=rc{code}" for name, code in sorted(gen_failures.items()))
        if total_created and successful / max(1, total_created) >= 0.995:
            classification = "DEGRADED" if classification == "PASS" else classification
        else:
            classification = "FAIL"
        reasons.append(f"SIPp encerrou com código de falha ({codes})")
    if row.get("caps_observed") is not None and abs(row["caps_observed"] - args.caps) > max(0.5, args.caps * 0.05):
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append(f"CAPS observado {row['caps_observed']} diverge de {args.caps}")
    if row.get("active_avg") is not None and row["active_avg"] < args.calls * 0.9:
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append(f"concorrência média {row['active_avg']} abaixo de 90% de {args.calls}")
    if row.get("setup_p99_ms") is not None and row["setup_p99_ms"] > 200:
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append(f"p99 INVITE->200 {row['setup_p99_ms']} ms > 200 ms")
    if args.capture != "none" and not result.get("sip_pcap"):
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append("captura/análise SIP indisponível; CAPS e concorrência não verificados")
    if args.rtp_capture == "sample" and not rtp.get("available"):
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append("amostra RTP indisponível; perda de mídia não verificada")
    if row.get("ng_relayedpacketerrors_delta", 0) and row["ng_relayedpacketerrors_delta"] > 0:
        classification = "FAIL"
        reasons.append(f"erros de pacote no relay NG: {row['ng_relayedpacketerrors_delta']}")
    # Saturação de processo é causa externa/gerador ou do próprio SBC.
    gen_process = row.get("sipp_max_process_core_pct")
    if gen_process is not None and gen_process >= 95:
        reasons.append(f"possível saturação de processo SIPp ({gen_process}% de um núcleo)")
    if row.get("gen_sipp_cpu_avg_pct") is not None and row["gen_sipp_cpu_avg_pct"] >= 90:
        reasons.append(f"CPU do gerador {row['gen_sipp_cpu_avg_pct']}% do alocado")
    sbc_process = max(row.get("rtpengine_core_avg_pct") or 0, row.get("opensips_core_avg_pct") or 0)
    if row.get("sbc_cpu_avg_pct") is not None and row["sbc_cpu_avg_pct"] >= 95:
        reasons.append(f"CPU do SBC {row['sbc_cpu_avg_pct']}% do alocado")
    elif sbc_process >= 95:
        # >100% de um nucleo e normal em processo multithread; so a
        # utilizacao da alocacao total indica saturacao.
        reasons.append(f"processo do SBC ocupado ({sbc_process}% de um nucleo)")
    rtp_problem_capture = bool(rtp.get("packet_cap_hit") or (rtp.get("capture_log_dropped") not in (None, "0 packets dropped by kernel")))
    if rtp.get("available"):
        any_rtp_direction_empty = any((value.get("packets") or 0) == 0 for value in rtp.get("directions", {}).values())
        if any_rtp_direction_empty:
            classification = "FAIL"
            reasons.append("amostra RTP sem tráfego em uma ou mais pernas")
        if not rtp_problem_capture:
            if (rtp.get("forward_loss_estimate") or 0) > 0 or (rtp.get("reverse_loss_estimate") or 0) > 0:
                classification = "FAIL"
                reasons.append(f"perda RTP estimada na amostra: forward={rtp.get('forward_loss_estimate')} reverse={rtp.get('reverse_loss_estimate')}")
            if rtp.get("matched_packets", 0) == 0:
                classification = "FAIL"
                reasons.append("sem casamento de pacotes RTP entrada/saída")
        else:
            reasons.append("amostra RTP limitada pela captura (cap/drop); perda não atribuída ao SBC")
    for sample in samples[1:]:
        if (not sample.get("packet_cap_hit") and sample.get("capture_log_dropped") == "0 packets dropped by kernel"
                and ((sample.get("forward_loss_estimate") or 0) > 0
                     or (sample.get("reverse_loss_estimate") or 0) > 0
                     or any(not direction.get("packets") for direction in sample.get("directions", {}).values()))):
            classification = "FAIL"
            reasons.append(f"degradação RTP em {sample['capture_file']['path']}")
    if result.get("sipp_rtpcheck_warnings"):
        reasons.append(
            "aviso de checagem interna de mídia (rc=-3) em "
            f"{len(result['sipp_rtpcheck_warnings'])} processo(s); decisão pela amostra RTP independente")
    strict_measurement = args.strict_measurement or args.expect_poller_threads is not None or bool(p4_layout)
    if strict_measurement:
        result["legacy_classification"] = classification
        classification, measurement_reason = measurement_classification(
            result, classification, expected_topology=args.expect_poller_threads is not None,
            require_sip=args.capture != "none", require_rtp=args.rtp_capture == "sample")
        if measurement_reason:
            reasons.append(measurement_reason)
    if observer is not None and result.get("rtpengine_epoll_observer", {}).get("loaded"):
        observation = result["rtpengine_epoll_observer"]
        if classification == "PASS" and (observation["daemon_exit_code"] != 0
                                          or "report_sha256" not in observation):
            classification = "INVALID_MEASUREMENT"
            reasons.append("encerramento ou relatório do observador epoll indisponível")
    if p4_layout:
        proof = result["p4"]
        wire = proof.get("wire", {})
        counters_ok = bool(wire.get("complete"))
        known_errors = []
        for port, planned in p4_layout.targets.items():
            stats = proof.get("drain_by_port", {}).get(port, {}).get("statistics", {}).get("totalstatistics", {})
            before = proof.get("initial_statistics", {}).get(port, {}).get("totalstatistics", {})
            received = result.get("system", {}).get("rtpengine_instances", {}).get("ports", {}).get(str(port), {})
            expected_for_port = wire.get("calls_by_port", {}).get(port)
            counters = {
                "managedsessions": expected_for_port, "regularterminatedsessions": expected_for_port,
                "relayedpacketerrors": 0, "timeoutsessions": 0, "silenttimeoutsessions": 0,
                "offertimeoutsessions": 0, "finaltimeoutsessions": 0,
            }
            counters_ok &= all(type(stats.get(key)) is int and type(before.get(key)) is int
                               and stats[key] - before[key] == value for key, value in counters.items())
            for key in counters.keys() - {"managedsessions", "regularterminatedsessions"}:
                if type(stats.get(key)) is int and type(before.get(key)) is int and stats[key] > before[key]:
                    known_errors.append(f"NG {port} {key} +{stats[key] - before[key]}")
            minimum = 1 if p4_layout.native else math.ceil(0.9 * planned)
            counters_ok &= (received.get("ng_sessions_samples", 0) >= 3
                            and received.get("ng_sessions_samples") == received.get("samples")
                            and (received.get("ng_sessions_min") or 0) >= minimum)
        if p4_layout.native:
            observed_min = result.get("system", {}).get("ng_max", {}).get("sessions_min") or 0
            counters_ok &= observed_min >= math.ceil(0.9 * args.calls)
        proof["counters_verified"] = counters_ok
        positive = any(row.get("count", 0) > 0 or
                       (row.get("statistics", {}).get("currentstatistics", {}).get("sessionsown") or 0) > 0
                       for row in proof.get("drain_by_port", {}).values())
        if known_errors or positive or proof["residual_groups_after_stop"] or proof["listeners_after_stop"]:
            classification = "FAIL"
            reasons.extend(known_errors)
            if positive or proof["residual_groups_after_stop"] or proof["listeners_after_stop"]:
                reasons.append("processos, listeners ou sessões NG residuais em P4")
        elif classification == "PASS" and (
                not proof.get("topology_verified") or not counters_ok or len(proof["media_audits"]) != 3
                or not all(sample["complete"] for sample in proof["media_audits"])
                or not result["drain"].get("ng_calls_after_bye_list_complete")):
            classification = "INVALID_MEASUREMENT"
            reasons.append(proof.get("wire_error") or "evidência incompleta de NG, drenagem ou mídia por shard")
    result["classification"] = classification
    result["classification_reasons"] = reasons
    result["limit_cause"] = limit_cause(result, classification)
    save_json(out / "result.json", result)

    # Manifesto de arquivos mantidos (sem PCAP integral removido)
    manifest_lines = []
    for path in sorted(out.iterdir()):
        if path.is_file() and path.name != "manifest.sha256":
            manifest_lines.append(f"{digest(path)}  {path.name}")
    (out / "manifest.sha256").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")

    print(json.dumps({"run_id": run_id, "classification": classification, "metrics": row,
                      "reasons": reasons}, ensure_ascii=False, indent=2))
    return 0 if classification == "PASS" or (classification == "DEGRADED" and not strict_measurement) else 1


if __name__ == "__main__":
    raise SystemExit(main())
