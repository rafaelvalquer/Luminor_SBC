#!/usr/bin/env python3
"""Executor de uma rodada da campanha CAPS 10 (SBC, gerador SIPp e coleta isolados).

Roda como root dentro de container/namespace sem rota padrão, com endereços
192.168.56.10 (UAC), 192.168.56.20 (SBC) e 192.168.56.30 (UAS) no loopback.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import media  # noqa: E402
import ng  # noqa: E402
import rtp_analysis  # noqa: E402
import scenarios  # noqa: E402
import sip_analysis  # noqa: E402
import system_sampler  # noqa: E402

UAC_IP = "192.168.56.10"
SBC_IP = "192.168.56.20"
UAS_IP = "192.168.56.30"
SIP_PORT = 5060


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


def configure_loopback() -> None:
    run_cmd(["ip", "link", "set", "lo", "up"])
    for addr in (UAC_IP, SBC_IP, UAS_IP):
        subprocess.run(["ip", "addr", "add", f"{addr}/32", "dev", "lo"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # Isolamento obrigatório: sem rota padrão dentro do namespace/container.
    out = subprocess.run(["ip", "route", "show", "default"], text=True, capture_output=True)
    if out.stdout.strip():
        raise RuntimeError(f"rota padrão inesperada no namespace de carga: {out.stdout.strip()}")


def write_profile(path: Path, engine: str | None) -> None:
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


def rtpengine_extra_args(port: int, calls: int, timeout_s: int) -> list[str]:
    pmin = 12000
    pmax = min(65000, pmin + 4 * calls + 2000)
    return [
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


def cap_appendix(calls: int) -> tuple[int, int, int, int]:
    uac_min = 21000
    uac_max = uac_min + 2 * calls + 200
    uas_min = uac_max + 100
    uas_max = uas_min + 2 * calls + 200
    if uas_max > 65535:
        raise ValueError(f"faixa de portas RTP excede 65535 para {calls} chamadas")
    return uac_min, uac_max, uas_min, uas_max


def last_lines(path: Path, count: int = 15) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(errors="replace").splitlines()[-count:]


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
    parser.add_argument("--sbc-cpus", required=True)
    parser.add_argument("--gen-cpus", required=True)
    parser.add_argument("--uac-cpus", default=None)
    parser.add_argument("--uas-cpus", default=None)
    parser.add_argument("--rc2-lib", type=Path, default=None)
    parser.add_argument("--g729-lib", type=Path, default=None)
    parser.add_argument("--opensips-shm-mib", type=int, default=None)
    parser.add_argument("--capture", choices=("sip", "all", "none"), default="sip")
    parser.add_argument("--rtp-capture", choices=("sample", "off"), default="sample",
                        help="amostra curta de RTP durante a janela para perda/jitter/atraso")
    parser.add_argument("--rtp-sample-seconds", type=float, default=None,
                        help="duração da amostra RTP (padrão: 2 s até 250 chamadas, 1 s acima)")
    parser.add_argument("--rtp-sample-packets", type=int, default=800000)
    parser.add_argument("--tcpdump-cpu", type=int, default=None,
                        help="CPU dedicada para o tcpdump (evita contaminar SBC/gerador)")
    parser.add_argument("--keep-full-pcap", action="store_true")
    parser.add_argument("--pcap-sample-packets", type=int, default=1000)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--qualification", action="store_true",
                        help="rodada curta de qualificação do gerador (não homologa capacidade)")
    parser.add_argument("--exploration", action="store_true",
                        help="sondagem curta de fronteira; não conta como patamar oficial")
    parser.add_argument("--tag", default="")
    args = parser.parse_args()

    mode = scenarios.canonical_mode(args.mode)
    spec = scenarios.MODES[mode]
    rc2 = spec["rc2_engine"] is not None
    if rc2 and args.rc2_lib is None:
        raise SystemExit("modo RC.2 exige --rc2-lib com a biblioteca privada verificada")
    if not args.runtime.is_dir():
        raise SystemExit(f"runtime ausente: {args.runtime}")

    out = args.out.resolve()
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
            "capture": args.capture,
            "rtp_capture": args.rtp_capture,
            "rtp_sample_seconds": args.rtp_sample_seconds,
            "tcpdump_cpu": args.tcpdump_cpu,
            "sipp_lib_dir": str(args.sipp_lib_dir) if args.sipp_lib_dir else None,
            "runtime": str(args.runtime),
            "rc2_lib": str(args.rc2_lib) if args.rc2_lib else None,
        },
        "environment": {},
        "events": [],
        "errors": [],
    }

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

    configure_loopback()

    # Parâmetros derivados
    call_duration_s = args.calls / args.caps
    d_ms = int(round(call_duration_s * 1000))
    settle = max(0.0, args.settle)
    launch_span_s = call_duration_s + settle + args.window
    total_calls = int(math.ceil(args.caps * launch_span_s)) + 2
    total_runtime_s = launch_span_s + call_duration_s + 60.0
    result["schedule"] = {
        "call_duration_s": round(call_duration_s, 3),
        "pause_ms": d_ms,
        "settle_s": settle,
        "launch_span_s": round(launch_span_s, 3),
        "total_calls": total_calls,
        "planned_ramp_s": round(call_duration_s, 3),
        "planned_window_offset_s": round(call_duration_s + settle, 3),
        "planned_window_s": args.window,
        "planned_total_s": round(total_runtime_s, 3),
    }

    # Cenários e fixtures
    sc = scenarios.write_scenarios(out, mode, call_duration_s)
    fixture_seconds = call_duration_s + 15.0
    fixtures = media.prepare_fixtures(out, spec["uac_codec"], spec["uas_codec"], fixture_seconds, g729_lib)
    result["fixtures"] = fixtures
    result["scenarios"] = {k: {"path": v.name, "sha256": digest(v)} for k, v in sc.items()}

    # Configuração OpenSIPS
    profile_path = out / "profile.json"
    engine_value = None
    if rc2:
        engine_value = "standard" if spec["rc2_engine"] == "reference" else "luminor_optimized"
    write_profile(profile_path, engine_value)
    modules_dir = args.runtime / "modules"
    relay_line = None
    if rc2:
        relay_line = ('$rtp_relay = "replace-origin replace-session-connection '
                      f'codec-mask-PCMA codec-transcode-G729";')
    compile_sbc_config(args.compile_trunks, profile_path, out / "opensips.raw.cfg", out / "opensips.cfg",
                       modules_dir, rc2, relay_line)
    result["config_sha256"] = digest(out / "opensips.cfg")

    # NG: RC.2 associa o perfil voz ao conjunto 43 (Standard, 22230) ou
    # 44 (Optimized, 22231); bridge/passthrough usa 2223.
    ng_port = int(spec["ng_port"])
    if rc2:
        ng_port = 22230 if spec["rc2_engine"] == "reference" else 22231
    uac_min, uac_max, uas_min, uas_max = cap_appendix(args.calls)
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = f"{args.runtime / 'lib'}:{args.runtime / 'modules'}"
    env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    sipp_env = {"LD_LIBRARY_PATH": env["LD_LIBRARY_PATH"]}
    if args.sipp_lib_dir:
        sipp_env["LD_LIBRARY_PATH"] += f":{args.sipp_lib_dir}"

    processes: dict[str, subprocess.Popen] = {}

    def spawn(name: str, cmd: list[str], log_name: str, cpus: list[int] | None = None,
              extra_env: dict | None = None) -> subprocess.Popen:
        log_path = out / log_name
        if cpus:
            cmd = ["taskset", "-c", ",".join(str(c) for c in cpus)] + cmd
        use_env = env.copy()
        if extra_env:
            use_env.update(extra_env)
        stream = log_path.open("wb")
        try:
            proc = subprocess.Popen(cmd, stdout=stream, stderr=subprocess.STDOUT, env=use_env,
                                    cwd=str(out), start_new_session=True)
        finally:
            stream.close()
        processes[name] = proc
        return proc

    def stop(name: str, sig: int = signal.SIGTERM, wait_s: float = 8.0) -> None:
        proc = processes.pop(name, None)
        if not proc:
            return
        if proc.poll() is None:
            try:
                proc.send_signal(sig)
            except ProcessLookupError:
                pass
        try:
            proc.wait(timeout=wait_s)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass

    sampler: system_sampler.Sampler | None = None
    tcpdump_proc: subprocess.Popen | None = None
    rtp_tcpdump_proc: subprocess.Popen | None = None
    rtp_sample_start_epoch: float | None = None
    rtp_sample_end_epoch: float | None = None
    if args.rtp_sample_seconds:
        rtp_sample_duration = args.rtp_sample_seconds
    else:
        # Alvo ~300k pacotes RTP na amostra (4 pernas x 50 pps x concorrência),
        # limitado entre 0,25 s e 2 s para manter memória/análise sob controle.
        rate = max(1.0, 4.0 * 50.0 * args.calls)
        rtp_sample_duration = min(2.0, max(0.25, 300000.0 / rate))
    cap_start_epoch = None
    cap_end_epoch = None
    launch_start_epoch = None
    uac_rc = None
    uas_rc = None
    cleanup_done = False

    def cleanup() -> None:
        nonlocal cleanup_done
        if cleanup_done:
            return
        cleanup_done = True
        for name in ("uac", "uas", "rtp_tcpdump", "tcpdump", "opensips", "rtpengine"):
            stop(name)

    try:
        # SBC: RTPengine + OpenSIPS
        rtp_cmd = [str(args.runtime / "bin/rtpengine")] + rtpengine_extra_args(ng_port, args.calls,
                                                                               int(total_runtime_s))
        rtp_env = {"LD_PRELOAD": str(args.rc2_lib)} if rc2 else None
        rtp = spawn("rtpengine", rtp_cmd, "rtpengine.log", parse_cpus(args.sbc_cpus), rtp_env)
        wait_ping(ng_port, rtp)
        shm = args.opensips_shm_mib or (128 if args.calls <= 250 else 512 if args.calls <= 1000 else 2048)
        result["parameters"]["opensips_shm_mib"] = shm
        sip_cmd = [str(args.runtime / "bin/opensips"), "-m", str(shm), "-F", "-P", str(out / "opensips.pid"),
                   "-f", str(out / "opensips.cfg")]
        sip = spawn("opensips", sip_cmd, "opensips.log", parse_cpus(args.sbc_cpus))
        wait_opensips(sip, out / "opensips.log")
        time.sleep(1.0)
        if sip.poll() is not None:
            raise RuntimeError("OpenSIPS encerrou após iniciar")
        if rtp.poll() is not None:
            raise RuntimeError("RTPengine encerrou após iniciar")
        # estabiliza health-check do relay
        time.sleep(0.5)

        # Captura SIP (e opcionalmente RTP) antes do tráfego.
        pcap_path = out / "capture.pcap"
        if args.capture != "none":
            proto_filter = "udp" if args.capture == "all" else f"udp port {SIP_PORT}"
            tcpdump_cmd = ["tcpdump", "-i", "lo", "-s", "0", "-B", "16384", "-U", "-w", str(pcap_path), proto_filter]
            if args.tcpdump_cpu is not None:
                tcpdump_cmd = ["taskset", "-c", str(args.tcpdump_cpu)] + tcpdump_cmd
            cap_start_epoch = time.time()
            tcpdump_proc = subprocess.Popen(tcpdump_cmd, stdout=(out / "capture.log").open("wb"),
                                            stderr=subprocess.STDOUT, env=env, start_new_session=True)
            processes["tcpdump"] = tcpdump_proc
            time.sleep(0.4)

        # UAS SIPp
        uas_cpus = parse_cpus(args.uas_cpus) if args.uas_cpus else parse_cpus(args.gen_cpus)
        uac_cpus = parse_cpus(args.uac_cpus) if args.uac_cpus else parse_cpus(args.gen_cpus)
        uas_cmd = [
            str(args.sipp), "-sf", str(sc["uas"]), "-i", UAS_IP, "-p", str(SIP_PORT), "-mi", UAS_IP,
            "-min_rtp_port", str(uas_min), "-max_rtp_port", str(uas_max),
            "-m", str(total_calls), "-l", str(max(100, int(args.calls * 1.5) + 100)),
            "-timeout", f"{int(total_runtime_s + 180)}s",
            "-trace_stat", "-stf", str(out / "uas.csv"), "-fd", "1",
            "-trace_err", "-error_file", str(out / "uas_errors.log"),
        ]
        uas = spawn("uas", uas_cmd, "uas.log", uas_cpus, extra_env=sipp_env)
        time.sleep(0.6)
        if uas.poll() is not None:
            raise RuntimeError(f"UAS encerrou na partida (rc={uas.returncode})")

        # Amostragem e início do UAC
        sampler = system_sampler.Sampler(out / "sampler.jsonl",
                                         parse_cpus(args.sbc_cpus) + parse_cpus(args.gen_cpus),
                                         interval=1.0, ng_port=ng_port)
        sampler.start()
        uac_cmd = [
            str(args.sipp), f"{SBC_IP}:{SIP_PORT}", "-sf", str(sc["uac"]),
            "-i", UAC_IP, "-p", str(SIP_PORT), "-mi", UAC_IP,
            "-min_rtp_port", str(uac_min), "-max_rtp_port", str(uac_max),
            "-r", "1", "-rp", str(max(1, int(round(1000.0 / args.caps)))),
            "-d", str(d_ms), "-m", str(total_calls),
            "-l", str(max(100, int(args.calls * 1.5) + 100)),
            "-timeout", f"{int(total_runtime_s + 120)}s",
            "-trace_stat", "-stf", str(out / "uac.csv"), "-fd", "1",
            "-trace_err", "-error_file", str(out / "uac_errors.log"),
        ]
        launch_start_epoch = time.time()
        result["events"].append("uac_launch_start")
        uac = spawn("uac", uac_cmd, "uac.log", uac_cpus, extra_env=sipp_env)
        rtp_sample_requested_at = None
        if args.rtp_capture == "sample":
            rtp_sample_requested_at = (launch_start_epoch + call_duration_s + settle
                                       + min(2.0, max(0.5, args.window * 0.2)))

        # Acompanha com guarda de segurança; também impede execução indefinida.
        deadline = time.monotonic() + total_runtime_s + 120
        while uac.poll() is None:
            if time.monotonic() > deadline:
                raise RuntimeError("timeout global do executor aguardando UAC")
            if sip.poll() is not None:
                raise RuntimeError(f"OpenSIPS encerrou durante a carga (rc={sip.returncode})")
            if rtp.poll() is not None:
                raise RuntimeError(f"RTPengine encerrou durante a carga (rc={rtp.returncode})")
            now_epoch = time.time()
            if (args.rtp_capture == "sample" and rtp_sample_requested_at is not None
                    and rtp_tcpdump_proc is None and now_epoch >= rtp_sample_requested_at):
                rtp_pcap = out / "rtp_sample.pcap"
                rtp_filter = ("udp and not port 5060 and not port 15060 and not net 127.0.0.0/8")
                rtp_cmd = ["tcpdump", "-i", "lo", "-n", "-s", "256", "-B", "65536", "-U",
                           "-c", str(args.rtp_sample_packets), "-w", str(rtp_pcap), rtp_filter]
                if args.tcpdump_cpu is not None:
                    rtp_cmd = ["taskset", "-c", str(args.tcpdump_cpu)] + rtp_cmd
                rtp_log = out / "rtp_capture.log"
                rtp_tcpdump_proc = subprocess.Popen(
                    rtp_cmd, stdout=rtp_log.open("wb"), stderr=subprocess.STDOUT,
                    env=env, start_new_session=True)
                processes["rtp_tcpdump"] = rtp_tcpdump_proc
                rtp_sample_start_epoch = now_epoch
                result["events"].append("rtp_capture_start")
            if (rtp_tcpdump_proc is not None and rtp_sample_end_epoch is None
                    and now_epoch >= (rtp_sample_start_epoch + rtp_sample_duration)):
                rtp_sample_end_epoch = now_epoch
                stop("rtp_tcpdump", signal.SIGINT, wait_s=6)
                result["events"].append("rtp_capture_end")
            time.sleep(0.25)
        if rtp_tcpdump_proc is not None and rtp_sample_end_epoch is None:
            rtp_sample_end_epoch = time.time()
            stop("rtp_tcpdump", signal.SIGINT, wait_s=6)
            result["events"].append("rtp_capture_end_at_uac_exit")
        uac_rc = uac.returncode
        result["events"].append("uac_finished")
        # Aguarda UAS terminar (normalmente encerra após a última chamada).
        uas_deadline = time.monotonic() + max(10.0, call_duration_s + 20.0)
        while uas.poll() is None and time.monotonic() < uas_deadline:
            time.sleep(0.25)
        uas_rc = uas.poll()
        if uas_rc is None:
            result["events"].append("uas_forced_stop")
        stop("uas", signal.SIGTERM, wait_s=5)
        time.sleep(1.0)
        # Encerra captura
        if tcpdump_proc is not None:
            cap_end_epoch = time.time()
            stop("tcpdump", signal.SIGINT, wait_s=8)
        # Amostra final e drenagem NG
        time.sleep(1.0)
        result["drain"] = {"ng_ping": ng.ping(port=ng_port, timeout=1.0)}
        try:
            listed = ng.list_calls(port=ng_port, timeout=2.0)
            result["drain"]["ng_calls_after_bye"] = listed["count"]
        except Exception as exc:
            result["drain"]["ng_list_error"] = str(exc)
        try:
            final_stats = ng.statistics(port=ng_port, timeout=2.0)
            result["ng_final"] = final_stats
        except Exception as exc:
            result["ng_final_error"] = str(exc)
    except Exception as exc:
        result["errors"].append(f"{type(exc).__name__}: {exc}")
        result["failed"] = True
    finally:
        result.setdefault("drain", {})
        cleanup()
        if sampler:
            sampler.stop()
        try:
            result["drain"]["ng_ping_after_stop"] = ng.ping(port=ng_port, timeout=0.5)
        except Exception:
            pass

    result["ended_utc"] = now_utc()
    result["process_rc"] = {"uac": uac_rc, "uas": uas_rc}

    # Janela nominal de medição
    window_start_epoch = None
    window_end_epoch = None
    if launch_start_epoch is not None:
        window_start_epoch = launch_start_epoch + call_duration_s + settle
        window_end_epoch = window_start_epoch + args.window
        result["window"] = {"start_epoch": window_start_epoch, "end_epoch": window_end_epoch,
                            "duration_s": args.window}
    if cap_start_epoch and cap_end_epoch:
        result["capture_window"] = {"start_epoch": cap_start_epoch, "end_epoch": cap_end_epoch}

    # Estatísticas SIPp
    result["sipp"] = {"uac": parse_sipp_csv(out / "uac.csv"), "uas": parse_sipp_csv(out / "uas.csv")}
    result["sipp_logs_tail"] = {"uac": last_lines(out / "uac.log", 12), "uas": last_lines(out / "uas.log", 12)}
    for label in ("uac", "uas"):
        err = out / f"{label}_errors.log"
        if err.exists():
            lines = err.read_text(errors="replace").splitlines()
            result["sipp"][label]["error_log_lines"] = len(lines)
            result["sipp"][label]["error_log_sample"] = lines[:15]

    # Amostragem de sistema
    if (out / "sampler.jsonl").exists():
        try:
            win = (window_start_epoch, window_end_epoch) if window_start_epoch else None
            result["system"] = system_sampler.summarize(
                out / "sampler.jsonl", parse_cpus(args.sbc_cpus), parse_cpus(args.gen_cpus),
                window_epoch=win)
            if win:
                result["system_full"] = system_sampler.summarize(
                    out / "sampler.jsonl", parse_cpus(args.sbc_cpus), parse_cpus(args.gen_cpus))
        except Exception as exc:
            result["errors"].append(f"sampler: {type(exc).__name__}: {exc}")

    # Análise SIP do PCAP
    if pcap_path.exists() and pcap_path.stat().st_size > 24:
        cap_size = pcap_path.stat().st_size
        cap_hash = digest(pcap_path)
        try:
            win = (window_start_epoch, window_end_epoch) if window_start_epoch else None
            analysis = sip_analysis.analyze_pcap(pcap_path, {"uac_sbc": (UAC_IP, SBC_IP),
                                                             "sbc_uas": (SBC_IP, UAS_IP)}, win)
            # primeira resposta pode calibrar a janela real
            result["sip_pcap"] = analysis
        except Exception as exc:
            result["errors"].append(f"sip_analysis: {type(exc).__name__}: {exc}")
        result["capture_file"] = {"path": "capture.pcap", "bytes": cap_size, "sha256": cap_hash}
        # Mantém amostra pequena no Git e remove o PCAP integral (ou preserva se pedido).
        if not args.keep_full_pcap:
            sample_path = out / "sample.pcap"
            try:
                run_cmd(["tcpdump", "-r", str(pcap_path), "-c", str(args.pcap_sample_packets),
                         "-w", str(sample_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
    rtp_pcap_path = out / "rtp_sample.pcap"
    if rtp_pcap_path.exists() and rtp_pcap_path.stat().st_size > 24:
        rtp_size = rtp_pcap_path.stat().st_size
        rtp_hash = digest(rtp_pcap_path)
        rtp_win = None
        if rtp_sample_start_epoch and rtp_sample_end_epoch:
            rtp_win = (rtp_sample_start_epoch - 0.05, rtp_sample_end_epoch + 0.05)
        try:
            rtp_summary = rtp_analysis.analyze_rtp(
                rtp_pcap_path, uac_ip=UAC_IP, sbc_ip=SBC_IP, uas_ip=UAS_IP, window=rtp_win)
            rtp_summary["sample_window_s"] = round(
                (rtp_sample_end_epoch - rtp_sample_start_epoch), 3) if rtp_sample_start_epoch and rtp_sample_end_epoch else None
            rtp_summary["packet_cap"] = args.rtp_sample_packets
            rtp_summary["packet_cap_hit"] = rtp_summary["packets_analyzed"] >= args.rtp_sample_packets
            capture_log = out / "rtp_capture.log"
            if capture_log.exists():
                dropped = [line for line in capture_log.read_text(errors="replace").splitlines() if "dropped by kernel" in line]
                rtp_summary["capture_log_dropped"] = dropped[-1] if dropped else None
            result["rtp_sample"] = rtp_summary
        except Exception as exc:
            result["errors"].append(f"rtp_analysis: {type(exc).__name__}: {exc}")
        result["rtp_capture_file"] = {"path": "rtp_sample.pcap", "bytes": rtp_size, "sha256": rtp_hash}
        keep_rtp = args.keep_full_pcap and rtp_size <= 20 * 1024 * 1024
        if not keep_rtp:
            try:
                rtp_pcap_path.unlink()
            except OSError:
                pass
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
        row["host_steal_avg_pct"] = system["cpu"]["host_selected_avg_steal_pct"]
        row["host_busy_avg_pct"] = system["cpu"]["host_selected_avg_busy_pct"]
        row["sbc_rss_peak_mb"] = round((system.get("sbc_rss_peak_bytes") or 0) / 1048576, 2)
        row["sbc_rss_growth_mb"] = round((system.get("sbc_rss_growth_bytes") or 0) / 1048576, 2)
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
    if not total_created or successful / max(1, total_created) < 0.995:
        classification = "FAIL" if classification != "FAIL" else classification
        reasons.append(f"sucesso SIP {successful}/{total_created}")
    if row.get("caps_observed") is not None and abs(row["caps_observed"] - args.caps) > max(0.5, args.caps * 0.05):
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append(f"CAPS observado {row['caps_observed']} diverge de {args.caps}")
    if row.get("active_avg") is not None and row["active_avg"] < args.calls * 0.9:
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append(f"concorrência média {row['active_avg']} abaixo de 90% de {args.calls}")
    if row.get("setup_p99_ms") is not None and row["setup_p99_ms"] > 200:
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append(f"p99 INVITE->200 {row['setup_p99_ms']} ms > 200 ms")
    if row.get("ng_relayedpacketerrors_delta", 0) and row["ng_relayedpacketerrors_delta"] > 0:
        classification = "FAIL"
        reasons.append(f"erros de pacote no relay NG: {row['ng_relayedpacketerrors_delta']}")
    # Saturação de processo é causa externa/gerador ou do próprio SBC.
    gen_process = row.get("sipp_max_process_core_pct")
    if gen_process is None:
        gen_process = row.get("sipp_single_core_pct")
    if gen_process is not None and gen_process >= 95:
        reasons.append(f"possível saturação de processo SIPp ({gen_process}% de um núcleo)")
    if row.get("gen_sipp_cpu_avg_pct") is not None and row["gen_sipp_cpu_avg_pct"] >= 90:
        reasons.append(f"CPU do gerador {row['gen_sipp_cpu_avg_pct']}% do alocado")
    sbc_process = max(row.get("rtpengine_core_avg_pct") or 0, row.get("opensips_core_avg_pct") or 0)
    if row.get("sbc_cpu_avg_pct") is not None and row["sbc_cpu_avg_pct"] >= 95:
        reasons.append(f"CPU do SBC {row['sbc_cpu_avg_pct']}% do alocado")
    elif sbc_process >= 95:
        reasons.append(f"saturação de processo do SBC ({sbc_process}% de um núcleo)")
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
    result["classification"] = classification
    result["classification_reasons"] = reasons
    gen_saturated = any("SIPp" in r or "CPU do gerador" in r for r in reasons)
    sbc_saturated = any("SBC" in r and ("CPU do SBC" in r or "saturação de processo do SBC" in r) for r in reasons)
    if gen_saturated and sbc_saturated:
        limit_cause = "generator_and_sbc"
    elif gen_saturated:
        limit_cause = "generator"
    elif sbc_saturated:
        limit_cause = "sbc"
    elif any("sucesso SIP" in r or "relay NG" in r or "RTP" in r for r in reasons):
        limit_cause = "sbc"
    else:
        limit_cause = "external_or_none"
    result["limit_cause"] = limit_cause
    save_json(out / "result.json", result)

    # Manifesto de arquivos mantidos (sem PCAP integral removido)
    manifest_lines = []
    for path in sorted(out.iterdir()):
        if path.is_file() and path.name != "manifest.sha256":
            manifest_lines.append(f"{digest(path)}  {path.name}")
    (out / "manifest.sha256").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")

    print(json.dumps({"run_id": run_id, "classification": classification, "metrics": row,
                      "reasons": reasons}, ensure_ascii=False, indent=2))
    return 0 if classification in ("PASS", "DEGRADED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
