"""Compare the SIP path with and without Routing Trace in an offline container."""

import argparse
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
import hashlib
from itertools import permutations
import json
import math
import os
from pathlib import Path
import platform
import runpy
import select
import socket
import statistics
import subprocess
import time

from routing_benchmark_collector import Collector
from routing_benchmark_media import stream_pcma

LAB = Path(__file__).resolve().parent
REPO = LAB.parent
OPENSIPS = "/usr/sbin/opensips"
RTPENGINE = "/usr/bin/rtpengine"
SIGNALING_SHM_MIB = 128
CPU_STAT = Path("/sys/fs/cgroup/cpu.stat")
TRACE = ("baseline", "trace", "trace", "baseline") * 2
MODES = ("baseline", "attempts", "trace")


@contextmanager
def service(command, log, *, env=None, one_shot=False):
    with log.open("wb") as stream:
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, env=env)
        try:
            yield process
            status = process.poll()
            if status is not None and (not one_shot or status != 0):
                raise RuntimeError(f"{command[0]} exited unexpectedly with {status}; see {log}")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
                    raise


def cpu_ticks(parent):
    tasks = Path(f"/proc/{parent}/task/{parent}/children").read_text().split()
    total = 0
    for pid in [str(parent), *tasks]:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        total += int(fields[11]) + int(fields[12])
    return total


def throttled_us():
    if CPU_STAT.is_file():
        metrics = dict(line.split() for line in CPU_STAT.read_text().splitlines())
        if "throttled_usec" in metrics:
            return int(metrics["throttled_usec"])
    return None


def render(directory, modules, mode, collector, endpoints):
    engine = REPO / "engines/opensips"
    profile = json.loads((engine / "templates/p1-trunks.example.json").read_text())
    profile["trunks"][0]["max_sessions"] = 2
    profile["routes"][0] = {"inbound": "pbx", "number": "7000", "route_group": "operators"}
    profile["route_groups"] = {"operators": {
        "strategy": "least_cost", "currency": "BRL", "max_sessions": 1,
        "members": [{"trunk": f"operator_{member}", "priority": index, "cost_micros_per_minute": index}
                    for index, member in enumerate(("a", "b"), start=1)],
        "failover": {"retries": 1, "responses": [503]},
    }}
    primary_group = profile["route_groups"]["operators"]
    primary, fallback = primary_group["members"]
    for index, (caller, callee) in enumerate(endpoints[1:], start=1):
        ingress, egress, group = f"caller_{index}", f"egress_{index}", f"group_{index}"
        profile["trunks"].extend((
            {"id": ingress, "direction": "inbound", "address": caller, "port": 5060, "max_sessions": 2},
            {"id": egress, "direction": "outbound", "address": callee, "port": 5060},
        ))
        profile["routes"].append({"inbound": ingress, "number": "7000", "route_group": group})
        profile["route_groups"][group] = {
            **primary_group, "members": [{**primary, "trunk": egress}, fallback],
        }
    source = directory / "trunks.json"
    config = directory / "opensips.cfg"
    journal = directory / "journal" if collector else directory
    evi_socket = (directory / "evi" if collector else directory) / "cdr.sock"
    cdr = journal / "commercial.journal"
    trace = journal / "routing.journal"
    source.write_text(json.dumps(profile))
    flags = []
    if mode != "baseline":
        flags.extend(("--routing-trace", "--routing-trace-journal", str(trace)))
    if mode == "trace":
        flags.append("--routing-trace-admission")
    subprocess.run(["python3", "-B", str(engine / "compile-trunks.py"), str(source), "--out", str(config),
                    "--cdr-socket", str(evi_socket), "--cdr-node", "fixture-node",
                    "--cdr-generation", "b" * 32, "--cdr-journal", str(cdr), *flags], check=True)
    config.write_text(f'mpath="{modules}/"\n' + config.read_text())
    return config, cdr, trace


def drain_datagrams(receiver):
    received = 0
    while True:
        try:
            receiver.recv(4096)
        except BlockingIOError:
            return received
        received += 1


def call_wave(sip, refusal, endpoints, workers, *, warmup=False, rtp_frames=0):
    def measure(operation):
        start = time.perf_counter_ns()
        operation()
        return (time.perf_counter_ns() - start) / 1000

    def reject(call):
        latency = measure(lambda: refusal(sip, call.legs[0], "Route Group Session Capacity Unavailable"))
        assert not select.select([call.legs[1].sip], [], [], 0)[0], "refused INVITE reached egress"
        return latency

    def verify_audio(call):
        call.sample("warmup")
        assert call.received["warmup"] == [sip["WIDTH"]] * 2

    def run_together(operation, calls):
        tasks = [workers.submit(operation, call) for call in calls]
        wait(tasks)
        return [task.result() for task in tasks]

    with ExitStack() as stack:
        calls = [sip["Call"](stack, pair) for pair in endpoints]
        if workers is None:
            call = calls[0]
            setup = [measure(call.setup)]
            refused = [reject(call)]
            if warmup:
                verify_audio(call)
            call.finish()
            return setup, refused, len(call.session_ids), None

        setup = run_together(lambda call: measure(call.establish), calls)
        session_ids = sip["request"]("list")["calls"]
        active = set(session_ids)
        assert len(active) == len(calls), (active, len(calls))
        media = None
        if rtp_frames:
            tasks = []

            def timed_reject(call):
                latency = reject(call)
                return latency, time.monotonic_ns()

            def start_refusals():
                for call in calls:
                    tasks.append(workers.submit(timed_reject, call))

            try:
                media, last_send = stream_pcma(calls, sip["SBC"][0], rtp_frames, start_refusals)
            finally:
                wait(tasks)
            results = [task.result() for task in tasks]
            assert len(results) == len(calls), "missing SIP refusal results"
            margin_ns = last_send - max(finished for _, finished in results)
            assert margin_ns > 0, "refusals did not complete before the last RTP send"
            media["refusal_margin_ms"] = margin_ns / 1_000_000
            refused = [latency for latency, _ in results]
        else:
            refused = run_together(reject, calls)
        assert set(sip["request"]("list")["calls"]) == active, "refusal disturbed the active media sessions"
        if warmup:
            for call in calls:
                call.session_ids = session_ids
            run_together(verify_audio, calls)
        run_together(lambda call: call.hangup(), calls)
        sip["wait_empty_media"]()
        return setup, refused, len(active), media


def measure_block(sip, refusal, directory, modules, mode, count, collector, endpoints, rtp_frames):
    config, cdr, trace = render(directory, modules, mode, collector, endpoints)
    prefix = collector.signaling_prefix if collector else []
    with (directory / "parser.log").open("wb") as parser:
        subprocess.run([*prefix, OPENSIPS, "-C", "-f", str(config)], stdout=parser, stderr=subprocess.STDOUT, check=True)
    with ExitStack() as services:
        receiver = None
        if collector:
            command, journals = collector.prepare(directory, mode)
            spool_env = {key: value for key, value in os.environ.items() if not key.startswith("LUMINOR_CDR_")}
            spool = services.enter_context(service(command, directory / "spool.log", env=spool_env))
            deadline = time.monotonic() + 5
            while not (directory / "admission/admission.json").is_file():
                if time.monotonic() >= deadline or spool.poll() is not None:
                    raise RuntimeError("benchmark spool socket did not become ready")
                time.sleep(.05)
        else:
            receiver = services.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))
            receiver.bind(str(directory / "cdr.sock"))
            receiver.setblocking(False)
        signaling_log = directory / "opensips.log"
        opensips = services.enter_context(service(
            [*prefix, OPENSIPS, "-F", "-m", str(SIGNALING_SHM_MIB), "-f", str(config)], signaling_log
        ))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            sockets = subprocess.check_output(["ss", "-Hlun", "sport", "=", ":5060"], text=True)
            if "192.168.56.20:5060" in sockets:
                break
            if opensips.poll() is not None:
                raise RuntimeError("OpenSIPS exited before the benchmark")
            time.sleep(.05)
        else:
            raise TimeoutError("OpenSIPS socket did not become ready")
        width = len(endpoints)
        workers = services.enter_context(ThreadPoolExecutor(width)) if width > 1 else None
        call_wave(sip, refusal, endpoints, workers, warmup=True)
        if collector:
            warm = collector.wait_projection(spool, (0, 0, 0, 0), mode, width, journals)
            initial_wal = collector.wal_bytes()
            initial_spool_cpu = cpu_ticks(spool.pid)
        else:
            drain_datagrams(receiver)
        initial_cdr = cdr.stat().st_size
        initial_trace = trace.stat().st_size if trace.exists() else 0
        initial_signaling_log = signaling_log.stat().st_size
        initial_cpu = cpu_ticks(opensips.pid)
        initial_throttled = throttled_us()
        start = time.perf_counter_ns()
        datagrams = 0
        setup_samples, refusal_samples = [], []
        observed_active = []
        media_waves = []
        for _ in range(0, count, width):
            setup, refused, active, media = call_wave(sip, refusal, endpoints, workers, rtp_frames=rtp_frames)
            setup_samples.extend(setup)
            refusal_samples.extend(refused)
            observed_active.append(active)
            if media is not None:
                media_waves.append(media)
            if receiver:
                datagrams += drain_datagrams(receiver)
        elapsed = time.perf_counter_ns() - start
        used_cpu = cpu_ticks(opensips.pid) - initial_cpu
        final_throttled = throttled_us()
        assert not sip["request"]("list")["calls"]
        collected = {}
        if collector:
            tail = time.perf_counter_ns()
            confirmed = collector.wait_projection(spool, warm, mode, count, journals)
            collected = {"postgres_delta": confirmed, "drain_ms": (time.perf_counter_ns() - tail) / 1_000_000,
                         "spool_cpu_ticks": cpu_ticks(spool.pid) - initial_spool_cpu,
                         "postgres_wal_bytes": collector.wal_bytes() - initial_wal}
            collector.verify_projection(cdr, trace, mode)
        else:
            deadline = time.monotonic() + .5
            while datagrams < count * 5 and select.select([receiver], [], [], max(0, deadline - time.monotonic()))[0]:
                datagrams += drain_datagrams(receiver)
            assert datagrams == count * 5, datagrams
        commerce = cdr.read_bytes()[initial_cdr:]
        assert len(commerce.splitlines()) == count * 5
        traced = trace.read_bytes()[initial_trace:] if trace.exists() else b""
        rows = traced.splitlines(keepends=True)
        assert all(row.endswith(b"\n") for row in rows)
        attempts = [row for row in rows if row.startswith(b"r1|")]
        admissions = [row for row in rows if row.startswith(b"a1|")]
        assert len(attempts) == (count if mode != "baseline" else 0)
        assert len(admissions) == (count if mode == "trace" else 0)
        assert len(rows) == len(attempts) + len(admissions)
        with signaling_log.open("rb") as log:
            log.seek(initial_signaling_log)
            evi_backpressure = log.read().count(b"datagram_raise: Cannot raise datagram event due to 11:")
    return {"mode": mode, "setup_us": setup_samples, "refusal_us": refusal_samples, "active_per_wave": observed_active,
            "media_waves": media_waves,
            "signaling_cpu_ticks": used_cpu, "duration_ms": elapsed / 1_000_000,
            "evi_backpressure_reports": evi_backpressure,
            "container_throttled_us": None if initial_throttled is None or final_throttled is None
            else final_throttled - initial_throttled,
            "cdr_datagrams_observed": datagrams if receiver else None, "cdr_bytes": len(commerce), "trace_bytes": len(traced),
            "attempt_bytes": sum(map(len, attempts)), "admission_bytes": sum(map(len, admissions)), **collected}


def p95(samples):
    return sorted(samples)[math.ceil(.95 * len(samples)) - 1]


def matrix_deltas(blocks):
    """Compare adjacent instrumentation levels within each three-block round."""
    paired = {}
    for before, after in zip(MODES, MODES[1:]):
        changes = []
        for index in range(0, len(blocks), len(MODES)):
            sequence = blocks[index:index + len(MODES)]
            group = {block["mode"]: block for block in sequence}
            first, second = group[before], group[after]
            changes.append({"order": list(group), "delta": {
                "setup_p95_us": p95(second["setup_us"]) - p95(first["setup_us"]),
                "refusal_p95_us": p95(second["refusal_us"]) - p95(first["refusal_us"]),
                "signaling_cpu_ticks": second["signaling_cpu_ticks"] - first["signaling_cpu_ticks"],
            }})
        medians = {key: statistics.median(row["delta"][key] for row in changes) for key in changes[0]["delta"]}
        paired[f"{before}_to_{after}"] = {"rounds": changes, "median": medians}
    return paired


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--calls", type=int, default=40)
    parser.add_argument("--parallel", type=int, choices=range(1, 9), default=1,
                        help="calls per wave, each in its own route group")
    parser.add_argument("--rtp-frames", type=int, default=0,
                        help="send up to 250 paced PCMA frames per leg in each measured parallel wave")
    parser.add_argument("--matrix", action="store_true", help="run all six orders of CDR, attempts and admissions")
    parser.add_argument("--collector-bin", type=Path, help="Linux CDR spool binary for the PostgreSQL-backed measurement")
    parser.add_argument("--evi-batch", action="store_true", help="enable bounded EVI reception batches in the real spool")
    parser.add_argument("--psql", type=Path, help="offline PostgreSQL client for the benchmark sidecar")
    args = parser.parse_args()
    if not 10 <= args.calls <= 1000:
        parser.error("--calls must be between 10 and 1000 per block")
    if bool(args.collector_bin) != bool(args.psql):
        parser.error("--collector-bin and --psql must be provided together")
    if args.evi_batch and not args.collector_bin:
        parser.error("--evi-batch requires the real collector")
    if args.calls % args.parallel or (args.parallel > 1 and not args.collector_bin):
        parser.error("parallel runs require the real collector and a whole number of waves")
    if args.rtp_frames != 0 and (not 25 <= args.rtp_frames <= 250 or args.parallel < 2):
        parser.error("--rtp-frames requires parallel calls and between 25 and 250 frames")
    assert len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) == 1
    for family in ("-4", "-6"):
        assert not subprocess.check_output(["ip", family, "route", "show", "default"], text=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for endpoint in (10, 20, 30, 31):
        subprocess.run(["ip", "addr", "add", f"192.168.56.{endpoint}/32", "dev", "lo"], check=True)
    collector = Collector(args.collector_bin.resolve(strict=True), args.psql.resolve(strict=True),
                          evi_batch=args.evi_batch) if args.collector_bin else None
    args.output = args.output.resolve()
    args.output.mkdir(mode=0o755)
    sip = runpy.run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
    endpoints = [sip["ENDPOINTS"]]
    for index in range(1, args.parallel):
        pair = f"192.168.56.{100 + index}", f"192.168.56.{140 + index}"
        for address in pair:
            subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
        endpoints.append(pair)
    refusal = runpy.run_path(str(LAB / "check-routing-admission-sip.py"))["expect_refusal"]
    order = tuple(mode for sequence in permutations(MODES) for mode in sequence) if args.matrix else TRACE
    blocks = []
    with service([RTPENGINE, "--config-file=none", "--foreground", "--log-stderr", "--table=-1",
                  "--interface=192.168.56.20", "--listen-ng=127.0.0.1:2223", "--port-min=20000",
                  "--port-max=20199", "--delete-delay=0"], args.output / "rtpengine.log"):
        subprocess.run(["python3", "-B", str(LAB / "rtpengine_ng.py"), "--wait", "5", "ping"],
                       stdout=subprocess.DEVNULL, check=True)
        for index, mode in enumerate(order, start=1):
            directory = args.output / f"{index:02d}-{mode}"
            directory.mkdir()
            if collector:
                collector.start_block(index)
            blocks.append(measure_block(sip, refusal, directory, args.modules.resolve(), mode, args.calls, collector,
                                        endpoints, args.rtp_frames))
            print(f"PASS: {mode} block {index}, {args.calls} calls and refusals", flush=True)
    summary = {}
    for mode in MODES if args.matrix else ("baseline", "trace"):
        selected = [block for block in blocks if block["mode"] == mode]
        samples = {key: [value for block in selected for value in block[key]] for key in ("setup_us", "refusal_us")}
        summary[mode] = {key: {"p50": statistics.median(values), "p95": p95(values)}
                         for key, values in samples.items()}
        for key in ("signaling_cpu_ticks", "trace_bytes", "attempt_bytes", "admission_bytes", "evi_backpressure_reports"):
            summary[mode][key] = sum(block[key] for block in selected)
        if args.rtp_frames:
            waves = [wave for block in selected for wave in block["media_waves"]]
            summary[mode]["pcma_packets_received"] = sum(wave["packets"] for wave in waves)
            summary[mode]["pcma_tail_packets"] = sum(wave["tail_packets"] for wave in waves)
            summary[mode]["pcma_max_send_gap_ms"] = max(wave["max_gap_ms"] for wave in waves)
            summary[mode]["pcma_min_refusal_margin_ms"] = min(wave["refusal_margin_ms"] for wave in waves)
        if collector:
            for key in ("spool_cpu_ticks", "postgres_wal_bytes"):
                summary[mode][key] = sum(block[key] for block in selected)
            summary[mode]["drain_ms_median"] = statistics.median(block["drain_ms"] for block in selected)
            summary[mode]["postgres_delta"] = [sum(column) for column in zip(
                *(block["postgres_delta"] for block in selected), strict=True)]
    binaries = [Path(OPENSIPS), Path(RTPENGINE)]
    if collector:
        binaries.extend((collector.binary, collector.psql))
    binaries.extend(args.modules / f"{name}.so" for name in ("tm", "b2b_logic", "b2b_entities", "rtp_relay", "rtpengine"))
    manifest = {}
    for path in binaries:
        with path.open("rb") as artifact:
            manifest[str(path)] = hashlib.file_digest(artifact, "sha256").hexdigest()
    cpu_quota = Path("/sys/fs/cgroup/cpu.max")
    evi_queue_limit = Path("/proc/sys/net/unix/max_dgram_qlen")
    filesystem = subprocess.check_output(["stat", "-f", "-c", "%T", str(args.output)], text=True).strip()
    affinity = sorted(os.sched_getaffinity(0))
    report = {"linux": platform.release(), "sha256": manifest, "ticks_per_second": os.sysconf("SC_CLK_TCK"),
              "signaling_shm_mib": SIGNALING_SHM_MIB,
              "cpu_affinity": affinity, "cpu_affinity_count": len(affinity), "journal_filesystem": filesystem,
              "container_cgroup": Path("/proc/self/cgroup").read_text().strip(),
              "cpu_quota": cpu_quota.read_text().strip() if cpu_quota.exists() else None,
              "unix_dgram_queue_limit": int(evi_queue_limit.read_text()) if evi_queue_limit.exists() else None,
              "evi_batch": args.evi_batch,
              "rtp_frames_per_leg": args.rtp_frames,
              "calls_per_block": args.calls, "calls_per_wave": args.parallel, "summary": summary, "blocks": blocks,
              "postgres_settings": collector.settings if collector else None}
    if args.matrix:
        report["paired_deltas"] = matrix_deltas(blocks)
    (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
