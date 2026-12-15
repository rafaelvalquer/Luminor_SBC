"""Run the SBC side of a private mixed-media SIPp and CDR regression."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time

import mixed_archive_sweep
import mixed_sip_ladder as ladder
from routing_benchmark_collector import Collector, PG_SOCKET
from rtpengine_ng import exchange


LAB = Path(__file__).resolve().parent
ENGINE = LAB.parent / "engines/opensips"
SBC = "192.168.57.20"
ROUTES = (("pbx", "192.168.57.30"), ("pbx_transcode", "192.168.57.31"))
CGROUP = Path("/sys/fs/cgroup")


def check_network(link):
    for family in ("-4", "-6"):
        if subprocess.check_output(["ip", family, "route", "show", "table", "all", "default"], text=True).strip():
            raise RuntimeError("mixed CDR regression requires a network without a default route")
    interfaces = json.loads(subprocess.check_output(["ip", "-j", "-4", "addr", "show", "dev", link]))
    addresses = {item["local"] for interface in interfaces for item in interface["addr_info"]}
    if SBC not in addresses or (link == "eth0" and addresses != {SBC}):
        raise RuntimeError("unexpected SBC address for the private regression")
    for endpoint in ("192.168.57.10", "192.168.57.11", *(host for _, host in ROUTES)):
        route, = json.loads(subprocess.check_output(
            ["ip", "-j", "-4", "route", "get", endpoint, "from", SBC]))
        if route.get("dev") != link or route.get("gateway"):
            raise RuntimeError(f"unexpected route to {endpoint} for the private regression")


def current_cgroup():
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        if line.startswith("0::/"):
            path = CGROUP / line[4:]
            if all((path / name).is_file() for name in ("cpu.stat", "memory.current", "memory.events")):
                return path
    raise RuntimeError("mixed CDR regression requires readable cgroup v2 CPU and memory counters")


def render(directory, modules, cdr, trace, cdr_format="v1", profile_level=None, *,
           media_observations=False, media_writer_socket=None):
    profile = json.loads((ENGINE / "templates/p1-trunks.example.json").read_text().replace("192.168.56.", "192.168.57."))
    profile["trunks"].append({"id": "pbx_transcode", "direction": "inbound", "address": "192.168.57.11", "port": 5060})
    profile["routes"][1]["inbound"] = "pbx_transcode"
    spec = directory / "trunks.json"
    config = directory / "opensips.cfg"
    level = "essential" if profile_level == "essential" else "standard"
    profile["observability"] = {"level": level, "cdr_journal_format": cdr_format}
    if level == "standard" and profile_level is not None:
        profile["observability"]["sip_ladder_trunks"] = [ladder.TRACED_INGRESS]
    spec.write_text(json.dumps(profile), encoding="utf-8")
    env = os.environ | {
        "LUMINOR_OBSERVABILITY_CDR_SOCKET": str(directory / "evi/cdr.sock"),
        "LUMINOR_OBSERVABILITY_NODE": "fixture-node",
        "LUMINOR_OBSERVABILITY_GENERATION": "b" * 32,
        "LUMINOR_OBSERVABILITY_CDR_JOURNAL": str(cdr),
    }
    if trace is not None:
        env["LUMINOR_OBSERVABILITY_ROUTING_JOURNAL"] = str(trace)
    command = [sys.executable, "-B", str(ENGINE / "compile-trunks.py"), str(spec), "--out", str(config)]
    if media_observations:
        command.append("--media-observations")
    subprocess.run(command, check=True, env=env)
    text = config.read_text()
    marker = '    $rtp_relay_peer = "replace-origin replace-session-connection";'
    if text.count(marker) != 1:
        raise RuntimeError("expected one common media initialization in the compiled routing profile")
    transcode = ('    if ($rU == "7001") {\n'
                 '        $rtp_relay = "replace-origin replace-session-connection codec-mask-PCMA codec-transcode-G729";\n'
                 '    }\n')
    if media_writer_socket is not None:
        loader = 'loadmodule "tm.so"\n'
        if text.count(loader) != 1:
            raise RuntimeError("expected one TM module load in the benchmark configuration")
        settings = ('loadmodule "mi_datagram.so"\n'
                    f'modparam("mi_datagram", "socket_name", "{media_writer_socket}")\n'
                    'modparam("mi_datagram", "unix_socket_mode", 0600)\n')
        text = text.replace(loader, loader + settings, 1)
    config.write_text(f'mpath="{modules}/"\n' + text.replace(marker, transcode + marker))
    config.chmod(0o644)
    return config


def counters(path):
    return {name: int(value) for name, value in (line.split() for line in path.read_text().splitlines())}


def media_writer_sample(prefix, directory, kind):
    # Reuse the authenticated-by-UID MI laboratory client. Both benchmark
    # variants run the same private MI module and sample it outside the window.
    probe = """
import json, sys
from pathlib import Path
from opensips_statistics import request_mi, sample_statistics

directory = Path(sys.argv[1])
if sys.argv[2] == "process":
    reply = request_mi(directory, "ps")
    result = [entry["PID"] for entry in reply["Processes"] if entry["Type"] == "Luminor media writer"]
else:
    metrics = {f"rtp_relay:media_observations_{name}" for name in (
        "enqueued", "queue_busy", "queue_full", "queue_closed", "evi_unavailable", "evi_error", "evi_ok")}
    result = sample_statistics(directory, metrics)
print(json.dumps(result))
"""
    return json.loads(subprocess.check_output(
        [*prefix, sys.executable, "-B", "-c", probe, str(directory), kind], cwd=LAB, text=True, timeout=5
    ))


def media_writer_counters(prefix, directory, expected):
    sample = media_writer_sample(prefix, directory, "counters")
    for name, count in sample.items():
        expected_count = expected if name.endswith(("_enqueued", "_evi_ok")) else 0
        if count != expected_count:
            raise RuntimeError(f"unexpected media writer counters: {sample}")
    return sample


def media_writer_pid(prefix, directory, parent, enabled):
    sample = media_writer_sample(prefix, directory, "process")
    if len(sample) != int(enabled):
        raise RuntimeError("unexpected media writer processes in mixed workload")
    if not enabled:
        return None
    (writer,) = sample
    children = Path(f"/proc/{parent}/task/{parent}/children").read_text().split()
    if type(writer) is not int or writer < 1 or str(writer) not in children:
        raise RuntimeError("the media writer is outside the benchmark OpenSIPS process")
    return writer


def process_cpu_ticks(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def current_media_sessions():
    reply = exchange({"command": "statistics"})
    stats = reply.get("statistics")
    current = stats.get("currentstatistics") if isinstance(stats, dict) else None
    sessions = current.get("sessionstotal") if isinstance(current, dict) else None
    if reply.get("result") != "ok" or type(sessions) is not int or sessions < 0:
        raise RuntimeError("RTPengine did not provide a valid current session count")
    return sessions


def await_mix(summary, processes, collector, cgroup, timeout, *, launch_sweep=None, sweep_delay=None):
    deadline = time.monotonic() + timeout
    poll_projection_at = time.monotonic()
    peak_sessions = 0
    peak_memory = 0
    projected_while_active = 0
    first_active = None
    sweep_process = None
    while time.monotonic() < deadline:
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("one of the SBC processes exited during the mixed regression")
        active = current_media_sessions()
        peak_sessions = max(peak_sessions, active)
        generation_active = active and not (summary.parent / "ended-utc.txt").exists()
        if generation_active and launch_sweep is not None and sweep_process is None:
            now = time.monotonic()
            if first_active is None:
                first_active = now
            if now - first_active >= sweep_delay:
                sweep_process = launch_sweep()
        peak_memory = max(peak_memory, int((cgroup / "memory.current").read_text()))
        if generation_active and time.monotonic() >= poll_projection_at:
            projected_while_active = max(projected_while_active, collector.counts()[0])
            poll_projection_at = time.monotonic() + 5
        if summary.is_file():
            if launch_sweep is not None and (sweep_process is None or sweep_process.poll() != 0):
                raise RuntimeError("archive fixture did not sweep successfully before the generator finished")
            if projected_while_active == 0:
                raise RuntimeError("no CDR projection was observed during active media")
            return {"peak_sessions": peak_sessions, "media_session_sampler": "ng-statistics-sessionstotal",
                    "peak_memory_bytes": peak_memory,
                    "cdr_events_while_media_active": projected_while_active}
        time.sleep(.5)
    raise TimeoutError("SIPp generator did not finish the mixed regression")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", type=Path)
    parser.add_argument("state", type=Path)
    parser.add_argument("collector", type=Path)
    parser.add_argument("psql", type=Path)
    parser.add_argument("generator_summary", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--cps-per-class", type=int, default=4)
    parser.add_argument("--evi-batch", action="store_true")
    parser.add_argument("--retention-fixture", choices=("control", "sweep"))
    parser.add_argument("--media-observations", action="store_true",
                        help="enable the native media journal writer in the Standard profile")
    parser.add_argument("--measure-media-writer", action="store_true",
                        help="measure final writer counters and process CPU using private MI")
    parser.add_argument("--cdr-format", choices=("v1", "v2"), default="v1")
    parser.add_argument("--observability-profile", choices=ladder.PROFILE_LEVELS)
    parser.add_argument("--sip-trace-collector", type=Path)
    parser.add_argument("--link", default="eth0", help="private interface already configured in the lab namespace")
    parser.add_argument("--pg-socket", type=Path, default=os.environ.get("LUMINOR_BENCH_PG_SOCKET", PG_SOCKET))
    parser.add_argument("--publisher-user", default="opensips")
    parser.add_argument("--opensips", type=Path, default=Path("/usr/sbin/opensips"))
    parser.add_argument("--rtpengine", type=Path, default=Path("/usr/bin/rtpengine"))
    args = parser.parse_args()
    if not 10 <= args.seconds <= 300:
        parser.error("--seconds must be between 10 and 300 per class")
    expected = args.seconds * args.cps_per_class
    if not 1 <= args.cps_per_class <= 80:
        parser.error("--cps-per-class must be between 1 and 80")
    if expected > 1200:
        parser.error("rate and duration must produce between 1 and 1200 calls per class")
    if args.generator_summary.exists() or args.report.exists():
        parser.error("the result paths must be fresh")
    if bool(args.observability_profile) != bool(args.sip_trace_collector):
        parser.error("--observability-profile and --sip-trace-collector must be supplied together")
    if (args.media_observations or args.measure_media_writer) and args.observability_profile != "standard":
        parser.error("media observation options require --observability-profile standard")
    check_network(args.link)
    cgroup = current_cgroup()
    pg_cgroup = os.environ.get("LUMINOR_BENCH_PG_CGROUP")
    if pg_cgroup:
        if not pg_cgroup.startswith("/"):
            raise RuntimeError("benchmark PostgreSQL cgroup must be absolute")
        postgres_group = (CGROUP / pg_cgroup[1:]).resolve(strict=True)
        if cgroup.is_relative_to(postgres_group) or postgres_group.is_relative_to(cgroup):
            raise RuntimeError("PostgreSQL and SBC must run in separate cgroups")
    bench = runpy.run_path(str(LAB / "benchmark-routing-admission.py"))
    service = bench["service"]
    opensips = args.opensips.resolve(strict=True)
    rtpengine = args.rtpengine.resolve(strict=True)
    collector = Collector(args.collector.resolve(strict=True), args.psql.resolve(strict=True), args.evi_batch,
                          pg_socket=args.pg_socket, publisher_user=args.publisher_user)
    collector.start_block(1)
    directory = args.state.resolve()
    directory.mkdir(mode=0o755)
    retention = None
    if args.retention_fixture:
        retention = directory / "archive-sweep-fixture"
        mixed_archive_sweep.prepare(retention)
    mode = "baseline" if args.observability_profile == "essential" else "attempts"
    command, journals = collector.prepare(directory, mode)
    cdr = journals[0][1]
    trace = journals[1][1] if mode == "attempts" else None
    mi = None
    if args.measure_media_writer:
        mi = directory / "mi"
        mi.mkdir(mode=0o700)
        os.chown(mi, collector.uid, collector.gid)
    config = render(directory, args.modules.resolve(strict=True), cdr, trace, args.cdr_format,
                    args.observability_profile, media_observations=args.media_observations,
                    media_writer_socket=mi / "server.sock" if mi is not None else None)
    trace_collector = args.sip_trace_collector.resolve(strict=True) if args.sip_trace_collector else None
    ladder_calls = expected if trace_collector and mode == "attempts" else 0
    ladder_log = directory / "sip-trace.log"
    prefix = collector.signaling_prefix
    with (directory / "parser.log").open("wb") as parse:
        subprocess.run([*prefix, str(opensips), "-C", "-f", str(config)],
                       stdout=parse, stderr=subprocess.STDOUT, check=True)
    with ExitStack() as stack:
        media = stack.enter_context(service([str(rtpengine), "--config-file=none", "--table=-1",
                                             "--foreground", "--log-stderr", "--interface=" + SBC,
                                             "--listen-ng=127.0.0.1:2223", "--port-min=20000",
                                             "--port-max=23999", "--delete-delay=0"], directory / "media.log"))
        subprocess.run([sys.executable, "-B", str(LAB / "rtpengine_ng.py"), "--wait", "5", "ping"],
                       stdout=subprocess.DEVNULL, check=True)
        spool_env = {key: value for key, value in os.environ.items() if not key.startswith("LUMINOR_CDR_")}
        spool = stack.enter_context(service(command, directory / "spool.log", env=spool_env))
        processes = [media, spool]
        if trace_collector:
            trace_command = ladder.collector_command(trace_collector, directory, args.observability_profile,
                                                     SBC, args.seconds)
            trace_env = {key: value for key, value in os.environ.items() if not key.startswith("LUMINOR_SIP_TRACE_")}
            trace_process = stack.enter_context(service(trace_command, ladder_log, env=trace_env))
            processes.append(trace_process)
        sip = stack.enter_context(service([*prefix, str(opensips), "-F", "-m", "128", "-f", str(config)],
                                           directory / "sip.log"))
        processes.append(sip)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if any(process.poll() is not None for process in processes):
                raise RuntimeError("an SBC process exited before readiness")
            sockets = subprocess.check_output(["ss", "-Hlun", "sport", "=", ":5060"], text=True)
            ladder_ready = True
            if trace_collector:
                hep_sockets = subprocess.check_output(["ss", "-Hlunp", "sport", "=", ":9060"], text=True)
                ladder_ready = any(ladder.HEP_LISTENER in line and f"pid={trace_process.pid}," in line
                                   for line in hep_sockets.splitlines())
            mi_ready = mi is None or (mi / "server.sock").is_socket()
            if mi_ready and ladder_ready and f"{SBC}:5060" in sockets and (directory / "admission/admission.json").is_file():
                break
            time.sleep(.05)
        else:
            raise RuntimeError("SBC and spool did not become ready")
        writer_pid = None
        if mi is not None:
            writer_pid = media_writer_pid(prefix, mi, sip.pid, args.media_observations)
        start_wal = collector.wal_bytes()
        writer_start_ticks = process_cpu_ticks(writer_pid) if writer_pid is not None else 0
        start_cpu = counters(cgroup / "cpu.stat")
        start_memory_events = counters(cgroup / "memory.events")
        args.report.with_suffix(".ready").touch(exist_ok=False)
        launch_sweep = None
        if args.retention_fixture == "sweep":
            def launch_sweep():
                return stack.enter_context(service(
                    [sys.executable, "-B", str(Path(mixed_archive_sweep.__file__)), str(retention)],
                    directory / "archive-sweep.json", one_shot=True,
                ))

        usage = await_mix(args.generator_summary, processes, collector, cgroup, args.seconds + 65,
                          launch_sweep=launch_sweep, sweep_delay=args.seconds / 4)
        if retention is not None:
            sweeps = (json.loads((directory / "archive-sweep.json").read_text())
                      if args.retention_fixture == "sweep" else {})
            usage["archive_retention"] = {"mode": args.retention_fixture, "sweeps": sweeps,
                                          "synthetic_payloads_per_stream": mixed_archive_sweep.PAYLOADS,
                                          "synthetic_receipts_per_stream": mixed_archive_sweep.RECEIPTS}
        samples = json.loads(args.generator_summary.read_text())
        if any(samples[scenario][leg]["completed"] != expected or samples[scenario][leg]["failed"]
               for scenario in ("bridge", "transcode") for leg in ("uac", "uas")):
            raise RuntimeError("generator counts differ from selected workload")
        expected_media = expected * 2 if args.media_observations else (0 if args.measure_media_writer else None)
        try:
            counts = collector.wait_projection(spool, (0, 0, 0, 0), mode, expected * 2, journals,
                                               expected_media=expected_media)
        except TimeoutError as exc:
            if mi is not None and args.media_observations:
                try:
                    writer = media_writer_sample(prefix, mi, "counters")
                except (OSError, subprocess.SubprocessError, ValueError) as mi_error:
                    exc.add_note(f"could not read media writer counters: {mi_error}")
                else:
                    exc.add_note(f"media writer counters: {writer}")
            raise
        if trace_collector:
            ladder.wait_projection(trace_process, collector, ladder_calls)
        # Keep verification work (including the v2 SHA-256 checks) outside
        # the CPU window that measures the SBC and collector.
        end_cpu = counters(cgroup / "cpu.stat")
        end_memory_events = counters(cgroup / "memory.events")
        end_wal = collector.wal_bytes()
        if mi is not None:
            writer_end_ticks = process_cpu_ticks(writer_pid) if writer_pid is not None else 0
            usage["media_writer_cpu_ticks"] = writer_end_ticks - writer_start_ticks
            usage["media_writer_clock_ticks_per_second"] = os.sysconf("SC_CLK_TCK")
            usage["media_writer_counters"] = (
                media_writer_counters(prefix, mi, expected * 2) if args.media_observations else None
            )
        collector.verify_projection(cdr, trace, mode, cdr_format=args.cdr_format)
        if trace is not None:
            collector.verify_rows([f"{ingress}|{host}|{expected}" for ingress, host in ROUTES], """
SELECT facts->>'ingress', facts->>'next_hop_host', count(*)
FROM luminor.call_routing_attempt GROUP BY 1, 2
""", "mixed routing split")
        if args.media_observations or args.measure_media_writer:
            usage.update(collector.verify_media_projection(
                cdr, trace, enabled=args.media_observations,
                calls_by_ingress={ingress: expected for ingress, _ in ROUTES}, cdr_format=args.cdr_format
            ))
        if trace_collector:
            ladder_result = ladder.verify_projection(collector, args.observability_profile, ladder_calls)
        answered = collector.query("""
SELECT count(*) FROM luminor.cdr_milestone
WHERE phase = 'cdr.ended' AND producer_sequence = 3 AND sip_response = 200
""")
        if int(answered) != expected * 2 or current_media_sessions():
            raise RuntimeError("mixed workload did not complete or left media sessions")
        if any(end_memory_events[key] != start_memory_events[key] for key in ("oom", "oom_kill")):
            raise RuntimeError("SBC cgroup recorded an OOM during the regression")
        usage["cpu_usage_usec"] = end_cpu["usage_usec"] - start_cpu["usage_usec"]
        usage["postgres_wal_bytes"] = end_wal - start_wal
        usage["cdr_journal_bytes"] = cdr.stat().st_size
        usage["routing_journal_bytes"] = trace.stat().st_size if trace is not None else 0
        usage["cpu_throttled_usec"] = None
        if "throttled_usec" in start_cpu and "throttled_usec" in end_cpu:
            usage["cpu_throttled_usec"] = end_cpu["throttled_usec"] - start_cpu["throttled_usec"]
        usage["evi_backpressure_reports"] = (directory / "sip.log").read_bytes().count(
            b"datagram_raise: Cannot raise datagram event due to 11:")
        binaries = [opensips, rtpengine, collector.binary]
        binaries.extend(args.modules / f"{name}.so" for name in ("tm", "b2b_logic", "b2b_entities", "rtp_relay", "rtpengine"))
        if trace_collector:
            binaries.append(trace_collector)
            binaries.extend(args.modules / f"{name}.so" for name in ("tracer", "proto_hep"))
        artifacts = {}
        for path in binaries:
            with path.open("rb") as stream:
                artifacts[str(path)] = hashlib.file_digest(stream, "sha256").hexdigest()
        report = {"seconds_per_class": args.seconds, "calls_per_second_per_class": args.cps_per_class, "evi_batch": args.evi_batch,
                  "cdr_format": args.cdr_format, "postgres_delta": counts, "media_sessions_remaining": 0,
                  "media_observations": args.media_observations, "measure_media_writer": args.measure_media_writer,
                  "generator": samples,
                  "affinity": sorted(os.sched_getaffinity(0)), "link": args.link,
                  "cgroup": str(Path("/") / cgroup.relative_to(CGROUP)),
                  "postgres_cgroup": pg_cgroup, "sha256": artifacts,
                  "opensips_config_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
                  "profile_sha256": hashlib.sha256((directory / "trunks.json").read_bytes()).hexdigest(),
                  **usage}
    if trace_collector:
        ladder_result["counters"] = ladder.verify_counters(ladder_log, ladder_result["messages"])
        report.update(observability_profile=args.observability_profile, sip_ladder=ladder_result)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    return int(bool(samples["failures"]))


if __name__ == "__main__":
    sys.exit(main())
