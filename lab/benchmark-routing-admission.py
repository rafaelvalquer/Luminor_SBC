"""Compare the SIP path with and without Routing Trace in an offline container."""

import argparse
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

LAB = Path(__file__).resolve().parent
REPO = LAB.parent
OPENSIPS = "/usr/sbin/opensips"
RTPENGINE = "/usr/bin/rtpengine"
SIGNALING_SHM_MIB = 128
CPU_STAT = Path("/sys/fs/cgroup/cpu.stat")
TRACE = ("baseline", "trace", "trace", "baseline") * 2
MODES = ("baseline", "attempts", "trace")


@contextmanager
def service(command, log, *, env=None):
    with log.open("wb") as stream:
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, env=env)
        try:
            yield process
            if process.poll() is not None:
                raise RuntimeError(f"{command[0]} exited unexpectedly with {process.returncode}; see {log}")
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


def render(directory, modules, mode, collector):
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


def measure_block(sip, refusal, directory, modules, mode, count, collector):
    config, cdr, trace = render(directory, modules, mode, collector)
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
        opensips = services.enter_context(service(
            [*prefix, OPENSIPS, "-F", "-m", str(SIGNALING_SHM_MIB), "-f", str(config)], directory / "opensips.log"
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
        with ExitStack() as stack:
            check = sip["Call"](stack)
            check.setup()
            refusal(sip, check.legs[0], "Route Group Session Capacity Unavailable")
            check.sample("warmup")
            assert check.received["warmup"] == [sip["WIDTH"]] * 2
            check.finish()
        if collector:
            warm = collector.wait_projection(spool, (0, 0, 0, 0), mode, 1, journals)
            initial_wal = collector.wal_bytes()
            initial_spool_cpu = cpu_ticks(spool.pid)
        else:
            drain_datagrams(receiver)
        initial_cdr = cdr.stat().st_size
        initial_trace = trace.stat().st_size if trace.exists() else 0
        initial_cpu = cpu_ticks(opensips.pid)
        initial_throttled = throttled_us()
        start = time.perf_counter_ns()
        datagrams = 0
        setup_samples, refusal_samples = [], []
        for _ in range(count):
            with ExitStack() as stack:
                call = sip["Call"](stack)
                timer = time.perf_counter_ns()
                call.setup()
                setup_samples.append((time.perf_counter_ns() - timer) / 1000)
                timer = time.perf_counter_ns()
                refusal(sip, call.legs[0], "Route Group Session Capacity Unavailable")
                refusal_samples.append((time.perf_counter_ns() - timer) / 1000)
                assert not select.select([call.legs[1].sip], [], [], 0)[0], "refused INVITE reached egress"
                call.finish()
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
    return {"mode": mode, "setup_us": setup_samples, "refusal_us": refusal_samples,
            "signaling_cpu_ticks": used_cpu, "duration_ms": elapsed / 1_000_000,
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
    parser.add_argument("--matrix", action="store_true", help="run all six orders of CDR, attempts and admissions")
    parser.add_argument("--collector-bin", type=Path, help="Linux CDR spool binary for the PostgreSQL-backed measurement")
    parser.add_argument("--psql", type=Path, help="offline PostgreSQL client for the benchmark sidecar")
    args = parser.parse_args()
    if not 10 <= args.calls <= 1000:
        parser.error("--calls must be between 10 and 1000 per block")
    if bool(args.collector_bin) != bool(args.psql):
        parser.error("--collector-bin and --psql must be provided together")
    assert len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) == 1
    for family in ("-4", "-6"):
        assert not subprocess.check_output(["ip", family, "route", "show", "default"], text=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for endpoint in (10, 20, 30, 31):
        subprocess.run(["ip", "addr", "add", f"192.168.56.{endpoint}/32", "dev", "lo"], check=True)
    collector = Collector(args.collector_bin.resolve(strict=True), args.psql.resolve(strict=True)) if args.collector_bin else None
    args.output = args.output.resolve()
    args.output.mkdir(mode=0o755)
    sip = runpy.run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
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
            blocks.append(measure_block(sip, refusal, directory, args.modules.resolve(), mode, args.calls, collector))
            print(f"PASS: {mode} block {index}, {args.calls} calls and refusals", flush=True)
    summary = {}
    for mode in MODES if args.matrix else ("baseline", "trace"):
        selected = [block for block in blocks if block["mode"] == mode]
        samples = {key: [value for block in selected for value in block[key]] for key in ("setup_us", "refusal_us")}
        summary[mode] = {key: {"p50": statistics.median(values), "p95": p95(values)}
                         for key, values in samples.items()}
        for key in ("signaling_cpu_ticks", "trace_bytes", "attempt_bytes", "admission_bytes"):
            summary[mode][key] = sum(block[key] for block in selected)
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
    filesystem = subprocess.check_output(["stat", "-f", "-c", "%T", str(args.output)], text=True).strip()
    affinity = sorted(os.sched_getaffinity(0))
    report = {"linux": platform.release(), "sha256": manifest, "ticks_per_second": os.sysconf("SC_CLK_TCK"),
              "signaling_shm_mib": SIGNALING_SHM_MIB,
              "cpu_affinity": affinity, "cpu_affinity_count": len(affinity), "journal_filesystem": filesystem,
              "container_cgroup": Path("/proc/self/cgroup").read_text().strip(),
              "cpu_quota": cpu_quota.read_text().strip() if cpu_quota.exists() else None,
              "calls_per_block": args.calls, "summary": summary, "blocks": blocks,
              "postgres_settings": collector.settings if collector else None}
    if args.matrix:
        report["paired_deltas"] = matrix_deltas(blocks)
    (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
