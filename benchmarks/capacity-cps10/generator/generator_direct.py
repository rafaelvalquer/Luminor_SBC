#!/usr/bin/env python3
"""Qualificação direta do gerador SIPp (UAC -> UAS, sem SBC), em loopback isolado.

Usa os mesmos cenários, fixtures, taxa CAPS 10 e modelo de duração da campanha
para estabelecer o teto do próprio gerador (dois processos SIPp, um por núcleo).
"""
from __future__ import annotations

import argparse
import json
import math
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import experiment  # noqa: E402
import media  # noqa: E402
import rtp_analysis  # noqa: E402
import scenarios  # noqa: E402
import sip_analysis  # noqa: E402
import system_sampler  # noqa: E402

UAC_IP = experiment.UAC_IP
SBC_IP = experiment.SBC_IP
UAS_IP = experiment.UAS_IP
SIP_PORT = experiment.SIP_PORT


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", default="bridge", choices=("bridge", "passthrough_g729"))
    p.add_argument("--calls", type=int, required=True)
    p.add_argument("--caps", type=float, default=10.0)
    p.add_argument("--window", type=float, required=True)
    p.add_argument("--settle", type=float, default=3.0)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--sipp", type=Path, default=Path("/usr/bin/sipp"))
    p.add_argument("--gen-cpus", required=True)
    p.add_argument("--uac-cpus", required=True)
    p.add_argument("--uas-cpus", required=True)
    p.add_argument("--g729-lib", type=Path, default=None)
    p.add_argument("--capture", choices=("sip", "none"), default="sip")
    p.add_argument("--rtp-sample-seconds", type=float, default=0.0)
    p.add_argument("--rtp-sample-packets", type=int, default=300000)
    p.add_argument("--tcpdump-cpu", type=int, default=None)
    p.add_argument("--keep-full-pcap", action="store_true")
    p.add_argument("--tag", default="")
    p.add_argument("--run-id", default=None)
    return p.parse_args()


def main() -> int:
    args = parse_args()
    out = args.out.resolve()
    if (out / "result.json").exists():
        raise SystemExit(f"resultado já existe: {out}")
    out.mkdir(parents=True, exist_ok=True)
    run_id = args.run_id or f"direct-{args.mode}-c{args.calls}-w{int(args.window)}-{uuid.uuid4().hex[:8]}"
    gen_cpus = experiment.parse_cpus(args.gen_cpus)
    uac_cpus = experiment.parse_cpus(args.uac_cpus)
    uas_cpus = experiment.parse_cpus(args.uas_cpus)
    spec = scenarios.MODES[args.mode]
    call_duration_s = args.calls / args.caps
    d_ms = int(round(call_duration_s * 1000))
    launch_span_s = call_duration_s + args.settle + args.window
    total_calls = int(math.ceil(args.caps * launch_span_s)) + 2
    total_runtime_s = launch_span_s + call_duration_s + 60.0
    result: dict = {
        "schema": 1, "run_id": run_id, "tag": args.tag or run_id,
        "started_utc": experiment.now_utc(), "machine": "generator-direct",
        "mode": args.mode, "qualification": True,
        "parameters": {
            "target_calls": args.calls, "caps": args.caps, "window_s": args.window,
            "settle_s": args.settle, "gen_cpus": gen_cpus, "uac_cpus": uac_cpus,
            "uas_cpus": uas_cpus, "tcpdump_cpu": args.tcpdump_cpu,
        },
        "schedule": {
            "call_duration_s": round(call_duration_s, 3), "pause_ms": d_ms,
            "total_calls": total_calls, "launch_span_s": round(launch_span_s, 3),
            "planned_total_s": round(total_runtime_s, 3),
        },
        "events": [], "errors": [],
    }
    try:
        result["environment"] = {
            "hostname": experiment.socket.gethostname(),
            "kernel": experiment.platform.release(),
            "nproc": experiment.os.cpu_count(),
            "python": experiment.platform.python_version(),
            "cpu_model": next((line.split(":", 1)[1].strip()
                               for line in Path("/proc/cpuinfo").read_text().splitlines()
                               if line.startswith("model name")), "unknown"),
        }
    except Exception as exc:
        result["events"].append(f"ambiente: {exc}")
    result["hashes_inputs"] = {label: experiment.digest(path)
                               for label, path in (("sipp", args.sipp),) if path.exists()}

    experiment.configure_loopback()
    sc = scenarios.write_scenarios(out, args.mode, call_duration_s)
    g729_lib = args.g729_lib
    if g729_lib is None:
        default_g729 = Path("/usr/lib/x86_64-linux-gnu/libbcg729.so.0")
        g729_lib = default_g729 if default_g729.exists() else None
    result["fixtures"] = media.prepare_fixtures(
        out, spec["uac_codec"], spec["uas_codec"], call_duration_s + 15.0, g729_lib)
    result["scenarios"] = {k: {"path": v.name, "sha256": experiment.digest(v)} for k, v in sc.items()}

    uac_min, uac_max, uas_min, uas_max = experiment.cap_appendix(args.calls)
    env = experiment.os.environ.copy()
    env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    processes: dict[str, subprocess.Popen] = {}

    def spawn(name: str, cmd: list[str], log_name: str, cpus: list[int]) -> subprocess.Popen:
        log_path = out / log_name
        full = ["taskset", "-c", ",".join(str(c) for c in cpus)] + cmd
        with log_path.open("wb") as stream:
            proc = subprocess.Popen(full, stdout=stream, stderr=subprocess.STDOUT,
                                    env=env, cwd=str(out), start_new_session=True)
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
                proc.wait(timeout=2)
            except Exception:
                pass

    sampler: system_sampler.Sampler | None = None
    pcap_path = out / "capture.pcap"
    tcpdump_proc: subprocess.Popen | None = None
    rtp_proc: subprocess.Popen | None = None
    rtp_pcap = out / "rtp_sample.pcap"
    rtp_start_epoch = rtp_end_epoch = None
    launch_start_epoch = None
    uac_rc = uas_rc = None
    try:
        if args.capture != "none":
            cap_cmd = ["tcpdump", "-i", "lo", "-s", "0", "-B", "32768", "-U", "-w", str(pcap_path),
                       f"udp port {SIP_PORT}"]
            if args.tcpdump_cpu is not None:
                cap_cmd = ["taskset", "-c", str(args.tcpdump_cpu)] + cap_cmd
            with (out / "capture.log").open("wb") as stream:
                tcpdump_proc = subprocess.Popen(cap_cmd, stdout=stream, stderr=subprocess.STDOUT,
                                                env=env, start_new_session=True)
            processes["tcpdump"] = tcpdump_proc
            time.sleep(0.4)

        uas_cmd = [
            str(args.sipp), "-sf", str(sc["uas"]), "-i", UAS_IP, "-p", str(SIP_PORT), "-mi", UAS_IP,
            "-min_rtp_port", str(uas_min), "-max_rtp_port", str(uas_max),
            "-m", str(total_calls), "-l", str(max(100, int(args.calls * 1.5) + 100)),
            "-timeout", f"{int(total_runtime_s + 180)}s",
            "-trace_stat", "-stf", str(out / "uas.csv"), "-fd", "1",
            "-trace_err", "-error_file", str(out / "uas_errors.log"),
        ]
        uas = spawn("uas", uas_cmd, "uas.log", uas_cpus)
        time.sleep(0.6)
        if uas.poll() is not None:
            raise RuntimeError(f"UAS encerrou na partida (rc={uas.returncode})")
        sampler = system_sampler.Sampler(out / "sampler.jsonl", sorted(set(gen_cpus)), interval=1.0,
                                         ng_port=None)
        sampler.start()
        uac_cmd = [
            str(args.sipp), f"{UAS_IP}:{SIP_PORT}", "-sf", str(sc["uac"]),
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
        uac = spawn("uac", uac_cmd, "uac.log", uac_cpus)
        rtp_requested_at = None
        if args.rtp_sample_seconds > 0:
            rtp_requested_at = launch_start_epoch + call_duration_s + args.settle + 1.0
        deadline = time.monotonic() + total_runtime_s + 120
        while uac.poll() is None:
            if time.monotonic() > deadline:
                raise RuntimeError("timeout global aguardando UAC")
            if uas.poll() is not None:
                raise RuntimeError(f"UAS encerrou durante a carga (rc={uas.returncode})")
            now = time.time()
            if (rtp_requested_at is not None and rtp_proc is None and now >= rtp_requested_at):
                rtp_cmd = ["tcpdump", "-i", "lo", "-n", "-s", "256", "-B", "65536", "-U",
                           "-c", str(args.rtp_sample_packets), "-w", str(rtp_pcap),
                           "udp and not port 5060 and not net 127.0.0.0/8"]
                if args.tcpdump_cpu is not None:
                    rtp_cmd = ["taskset", "-c", str(args.tcpdump_cpu)] + rtp_cmd
                with (out / "rtp_capture.log").open("wb") as stream:
                    rtp_proc = subprocess.Popen(rtp_cmd, stdout=stream, stderr=subprocess.STDOUT,
                                                env=env, start_new_session=True)
                processes["rtp_tcpdump"] = rtp_proc
                rtp_start_epoch = now
                result["events"].append("rtp_capture_start")
            if rtp_proc is not None and rtp_end_epoch is None and now >= rtp_start_epoch + args.rtp_sample_seconds:
                rtp_end_epoch = now
                stop("rtp_tcpdump", signal.SIGINT, wait_s=6)
                result["events"].append("rtp_capture_end")
            time.sleep(0.25)
        if rtp_proc is not None and rtp_end_epoch is None:
            rtp_end_epoch = time.time()
            stop("rtp_tcpdump", signal.SIGINT, wait_s=6)
        uac_rc = uac.returncode
        result["events"].append("uac_finished")
        uas_deadline = time.monotonic() + max(10.0, call_duration_s + 20.0)
        while uas.poll() is None and time.monotonic() < uas_deadline:
            time.sleep(0.25)
        uas_rc = uas.poll()
        if uas_rc is None:
            result["events"].append("uas_forced_stop")
        stop("uas", signal.SIGTERM, wait_s=5)
        time.sleep(0.5)
    except Exception as exc:
        result["errors"].append(f"{type(exc).__name__}: {exc}")
        result["failed"] = True
    finally:
        for name in ("uac", "uas", "rtp_tcpdump", "tcpdump"):
            stop(name)
        if sampler:
            sampler.stop()
    result["ended_utc"] = experiment.now_utc()
    result["process_rc"] = {"uac": uac_rc, "uas": uas_rc}
    if launch_start_epoch is not None:
        ws = launch_start_epoch + call_duration_s + args.settle
        we = ws + args.window
        result["window"] = {"start_epoch": ws, "end_epoch": we, "duration_s": args.window}
    else:
        ws = we = None

    result["sipp"] = {"uac": experiment.parse_sipp_csv(out / "uac.csv"),
                      "uas": experiment.parse_sipp_csv(out / "uas.csv")}
    for label in ("uac", "uas"):
        err = out / f"{label}_errors.log"
        if err.exists():
            lines = err.read_text(errors="replace").splitlines()
            result["sipp"][label]["error_log_lines"] = len(lines)
            result["sipp"][label]["error_log_sample"] = lines[:15]
    if (out / "sampler.jsonl").exists():
        try:
            result["system"] = system_sampler.summarize(
                out / "sampler.jsonl", [], gen_cpus, window_epoch=(ws, we) if ws else None)
        except Exception as exc:
            result["errors"].append(f"sampler: {type(exc).__name__}: {exc}")
    if pcap_path.exists() and pcap_path.stat().st_size > 24:
        try:
            result["sip_pcap"] = sip_analysis.analyze_pcap(
                pcap_path, {"uac_uas": (UAC_IP, UAS_IP)}, (ws, we) if ws else None)
        except Exception as exc:
            result["errors"].append(f"sip_analysis: {type(exc).__name__}: {exc}")
        result["capture_file"] = {"path": "capture.pcap", "bytes": pcap_path.stat().st_size,
                                  "sha256": experiment.digest(pcap_path)}
        if not args.keep_full_pcap:
            try:
                pcap_path.unlink()
            except OSError:
                pass
    if rtp_pcap.exists() and rtp_pcap.stat().st_size > 24:
        try:
            result["rtp_sample"] = analyze_direct_rtp(
                rtp_pcap, (rtp_start_epoch - 0.05, rtp_end_epoch + 0.05)
                if rtp_start_epoch and rtp_end_epoch else None)
            result["rtp_capture_file"] = {"path": "rtp_sample.pcap",
                                          "bytes": rtp_pcap.stat().st_size,
                                          "sha256": experiment.digest(rtp_pcap)}
        except Exception as exc:
            result["errors"].append(f"rtp_analysis: {type(exc).__name__}: {exc}")
        if not (args.keep_full_pcap and rtp_pcap.stat().st_size <= 20 * 1024 * 1024):
            try:
                rtp_pcap.unlink()
            except OSError:
                pass

    uac_stats = result["sipp"]["uac"]
    created = uac_stats.get("total_created", 0) or 0
    successful = uac_stats.get("successful_cumulative", 0) or 0
    row: dict = {
        "run_id": run_id, "machine": "generator-direct", "mode": args.mode,
        "target_calls": args.calls, "caps": args.caps, "window_s": args.window,
        "call_duration_s": round(call_duration_s, 3), "qualification": True,
        "tag": result["tag"], "total_calls_created": created,
        "successful_calls": successful, "failed_calls": uac_stats.get("failed_cumulative", 0) or 0,
        "success_ratio": round(successful / created, 6) if created else None,
    }
    leg = result.get("sip_pcap", {}).get("pairs", {}).get("uac_uas", {})
    if leg:
        row["caps_observed"] = leg.get("caps_observed")
        row["cps_observed"] = leg.get("cps_established_observed")
        row["active_avg"] = leg.get("active_calls", {}).get("avg")
        row["active_min"] = leg.get("active_calls", {}).get("min")
        row["active_max"] = leg.get("active_calls", {}).get("max")
        row["setup_p99_ms"] = leg.get("setup_latency_ms", {}).get("p99")
        row["retransmissions_total"] = leg.get("retransmissions_total")
    system = result.get("system", {})
    if system.get("valid"):
        cpu = system["cpu"]
        row["gen_sipp_cpu_avg_pct"] = cpu["generator_process_cpu_avg_pct_of_allocated"]
        row["sipp_single_core_pct"] = cpu["sipp_single_core_avg_pct"]
        row["sipp_uac_core_avg_pct"] = cpu.get("sipp_uac_core_avg_pct")
        row["sipp_uas_core_avg_pct"] = cpu.get("sipp_uas_core_avg_pct")
        row["sipp_max_process_core_pct"] = cpu.get("sipp_max_process_core_avg_pct")
        row["host_steal_avg_pct"] = cpu["host_selected_avg_steal_pct"]
        row["host_busy_avg_pct"] = cpu["host_selected_avg_busy_pct"]
        row["mem_available_min_mb"] = round((system.get("mem_available_min_bytes") or 0) / 1048576, 2)
        row["swap_used_max_mb"] = round((system.get("swap_used_max_bytes") or 0) / 1048576, 2)
        row["ctxt_per_s"] = system.get("context", {}).get("ctxt_per_s")
        row["sipp_rss_peak_mb"] = round((system.get("peak", {}).get("sipp_rss_bytes") or 0) / 1048576, 2)
        row["fds_peak"] = system.get("fds_peak")
        row["threads_peak"] = system.get("threads_peak")
    if result.get("rtp_sample"):
        r = result["rtp_sample"]
        row["rtp_direct_uac_to_uas_packets"] = r["uac_to_uas"]["packets"]
        row["rtp_direct_uas_to_uac_packets"] = r["uas_to_uac"]["packets"]
        row["rtp_direct_flows"] = r["uac_to_uas"]["flows"]
        row["rtp_direct_payload_types"] = r["payload_types"]
    result["metrics_row"] = row

    reasons = []
    classification = "PASS"
    if result.get("failed") or result.get("errors"):
        classification = "FAIL"
        reasons.extend(result.get("errors") or [])
    if not created or successful / max(1, created) < 0.995:
        classification = "FAIL"
        reasons.append(f"sucesso SIP {successful}/{created}")
    if row.get("caps_observed") is not None and abs(row["caps_observed"] - args.caps) > max(0.5, args.caps * 0.05):
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append(f"CAPS observado {row['caps_observed']} diverge de {args.caps}")
    if row.get("active_avg") is not None and row["active_avg"] < args.calls * 0.9:
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append(f"concorrência média {row['active_avg']} abaixo de 90% de {args.calls}")
    if row.get("setup_p99_ms") is not None and row["setup_p99_ms"] > 200:
        classification = "DEGRADED" if classification == "PASS" else classification
        reasons.append(f"p99 INVITE->200 {row['setup_p99_ms']} ms > 200 ms")
    gen_process = row.get("sipp_max_process_core_pct") or row.get("sipp_single_core_pct") or 0
    if gen_process >= 95:
        reasons.append(f"possível saturação de processo SIPp ({gen_process}% de um núcleo)")
    if (row.get("gen_sipp_cpu_avg_pct") or 0) >= 90:
        reasons.append(f"CPU do gerador {row['gen_sipp_cpu_avg_pct']}% do alocado")
    result["classification"] = classification
    result["classification_reasons"] = reasons
    result["limit_cause"] = "generator" if any("SIPp" in r or "gerador" in r for r in reasons) else "none"
    experiment.save_json(out / "result.json", result)
    manifest = []
    for path in sorted(out.iterdir()):
        if path.is_file() and path.name != "manifest.sha256":
            manifest.append(f"{experiment.digest(path)}  {path.name}")
    (out / "manifest.sha256").write_text("\n".join(manifest) + "\n", encoding="utf-8")
    print(json.dumps({"run_id": run_id, "classification": classification,
                      "limit_cause": result["limit_cause"], "metrics": row, "reasons": reasons},
                     ensure_ascii=False, indent=2))
    return 0 if classification in ("PASS", "DEGRADED") else 1


def analyze_direct_rtp(path: Path, window: tuple[float, float] | None) -> dict:
    """Resumo simples do RTP direto UAC<->UAS na amostra (sem SBC)."""
    flows: dict[tuple, dict] = {}
    payload_types: set[int] = set()
    first = last = None
    total = 0
    for at, data, linktype in rtp_analysis._iter_pcap(path):
        if window and not (window[0] <= at <= window[1]):
            continue
        parsed = rtp_analysis._ipv4_udp(data, linktype)
        if not parsed:
            continue
        src, dst, sport, dport, payload, total_len = parsed
        if {src, dst} != {UAC_IP, UAS_IP}:
            continue
        if sport == SIP_PORT or dport == SIP_PORT:
            continue
        if len(payload) < 12 or payload[0] >> 6 != 2:
            continue
        total += 1
        first = at if first is None else first
        last = at
        pt = payload[1] & 0x7F
        seq, ts, ssrc = rtp_analysis.struct.unpack_from("!HII", payload, 2)
        payload_types.add(pt)
        key = (src, sport, dst, dport, ssrc, pt)
        flow = flows.setdefault(key, {"packets": 0, "bytes": 0, "dir": "uac_to_uas" if src == UAC_IP else "uas_to_uac"})
        flow["packets"] += 1
        flow["bytes"] += total_len
    duration = max(1e-6, (last or 0) - (first or 0))
    out: dict = {"available": True, "packets_total": total,
                 "payload_types": sorted(payload_types), "duration_s": round(duration, 3),
                 "uac_to_uas": {"flows": 0, "packets": 0, "bytes": 0, "pps": 0.0},
                 "uas_to_uac": {"flows": 0, "packets": 0, "bytes": 0, "pps": 0.0}}
    for flow in flows.values():
        d = out[flow["dir"]]
        d["flows"] += 1
        d["packets"] += flow["packets"]
        d["bytes"] += flow["bytes"]
    for d in (out["uac_to_uas"], out["uas_to_uac"]):
        d["pps"] = round(d["packets"] / duration, 2)
    return out


if __name__ == "__main__":
    raise SystemExit(main())
