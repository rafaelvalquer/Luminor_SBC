"""Run the SBC side of a private mixed-media SIPp and CDR regression."""

import argparse
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time

import mixed_sip_ladder as ladder
from routing_benchmark_collector import Collector, PG_SOCKET
from rtpengine_ng import exchange
from mixed_workload_budget import (EXTENDED_ANALYSIS_S, EXTENDED_CALLS, MAX_CALLS_PER_CLASS,
                                   MAX_CAPS_PER_CLASS, MAX_DURATION_S)


LAB = Path(__file__).resolve().parent
ENGINE = LAB.parent / "engines/opensips"
SBC = "192.168.57.20"
ROUTES = (("pbx", "192.168.57.30"), ("pbx_transcode", "192.168.57.31"))
CLASSES = ("bridge", "transcode")
NG_ENDPOINTS = {
    "offer": dict(zip(("192.168.57.10", "192.168.57.11"), CLASSES, strict=True)),
    "answer": dict(zip((host for _, host in ROUTES), CLASSES, strict=True)),
}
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
           media_observations=False, media_writer_socket=None, native_metrics_config=None):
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
    if native_metrics_config is not None:
        loader = 'loadmodule "tm.so"\n'
        if text.count(loader) != 1:
            raise RuntimeError("expected one TM module load for native metrics")
        text = text.replace(loader, loader + native_metrics_config, 1)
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
import re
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


def per_class_rates(default, bridge, transcode, seconds):
    if not 10 <= seconds <= MAX_DURATION_S:
        raise ValueError(f"--seconds must be between 10 and {MAX_DURATION_S} per class")
    explicit = bridge is not None or transcode is not None
    if explicit and (bridge is None or transcode is None):
        raise ValueError("--bridge-cps and --transcode-cps must be used together")
    rates = dict(zip(CLASSES, (bridge, transcode) if explicit else (default, default), strict=True))
    if any(not 1 <= rate <= MAX_CAPS_PER_CLASS for rate in rates.values()):
        raise ValueError(f"each class must be between 1 and {MAX_CAPS_PER_CLASS} CPS")
    if any(seconds * rate > MAX_CALLS_PER_CLASS for rate in rates.values()):
        raise ValueError(f"rate and duration must produce between 1 and {MAX_CALLS_PER_CLASS} calls per class")
    return rates, explicit


def verify_ng_by_class(exchanges, expected):
    sessions = {}
    established = set()
    deleted = set()
    for _, request, _, response in sorted(exchanges, key=lambda exchange: exchange[2]):
        command = request["command"]
        if command not in {"offer", "answer", "delete"}:
            continue
        call = request.get("call-id")
        if not call or response.get("result") != "ok":
            raise ValueError(f"unsuccessful NG {command}")
        if command != "delete":
            addresses = set(re.findall(r"(?m)^c=IN IP4 ([0-9.]+)\r?$", request.get("sdp", "")))
            if len(addresses) != 1:
                raise ValueError(f"ambiguous endpoint in NG {command}")
            traffic_class = NG_ENDPOINTS[command].get(addresses.pop())
            if traffic_class is None:
                raise ValueError(f"unrecognized endpoint in NG {command}")
        if command == "offer":
            if call in sessions:
                raise ValueError("duplicate NG offer")
            sessions[call] = traffic_class
        elif command == "answer":
            if sessions.get(call) != traffic_class or call in established or call in deleted:
                raise ValueError("NG answer does not match its traffic class or call")
            established.add(call)
        else:
            if call not in established or call in deleted:
                raise ValueError("NG delete does not match an established call")
            deleted.add(call)
    if sessions.keys() != established or established != deleted or Counter(sessions.values()) != expected:
        raise ValueError("NG class totals differ from the workload or a session did not drain")
    return {traffic_class: {"offered": count, "answered": count, "deleted": count, "remaining": 0}
            for traffic_class, count in expected.items()}


def begin_ng_capture(stack, directory, service):
    path = directory / "ng.pcap"
    log = directory / "ng-capture.log"
    process = stack.enter_context(service(["tcpdump", "-B", "4096", "-n", "-i", "lo", "-w", str(path),
                                           "udp port 2223"], log))
    deadline = time.monotonic() + 5
    while "listening on" not in log.read_text():
        if process.poll() is not None or time.monotonic() >= deadline:
            raise RuntimeError("NG capture did not start")
        time.sleep(.05)
    return path, log


def await_mix(summary, processes, collector, cgroup, timeout, *, native_scrape=None, native_samples=None,
              operational_queries=None, health=None):
    deadline = time.monotonic() + timeout
    poll_projection_at = poll_native_at = poll_operator_at = time.monotonic()
    peak_sessions = 0
    peak_memory = 0
    projected_while_active = 0
    health_samples = []
    active_since = None
    while time.monotonic() < deadline:
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("one of the SBC processes exited during the mixed regression")
        active = current_media_sessions()
        active_probe_at = datetime.now(timezone.utc) if active and health is not None else None
        if active_probe_at is not None and active_since is None:
            active_since = active_probe_at
        peak_sessions = max(peak_sessions, active)
        peak_memory = max(peak_memory, int((cgroup / "memory.current").read_text()))
        if active and not (summary.parent / "ended-utc.txt").exists() and time.monotonic() >= poll_projection_at:
            projected_while_active = max(projected_while_active, collector.counts()[0])
            poll_projection_at = time.monotonic() + 5
        if active and native_scrape is not None and time.monotonic() >= poll_native_at:
            native_samples.append(native_scrape()[1])
            poll_native_at = time.monotonic() + 2
        if active and operational_queries is not None and time.monotonic() >= poll_operator_at:
            operational_queries.sample()
            if health is not None:
                units, baseline = health
                sample = units.active_sample(operational_queries, baseline, active_since, active_probe_at)
                if sample is not None and (not health_samples or health_samples[-1]["observed_at"] != sample["observed_at"]):
                    health_samples.append(sample)
            poll_operator_at = time.monotonic() + 3
        if summary.is_file():
            if projected_while_active == 0:
                raise RuntimeError("no CDR projection was observed during active media")
            result = {"peak_sessions": peak_sessions, "media_session_sampler": "ng-statistics-sessionstotal",
                      "peak_memory_bytes": peak_memory, "cdr_events_while_media_active": projected_while_active}
            if health is not None:
                if not health_samples or active_since is None:
                    raise RuntimeError("Health Intelligence did not record a fresh sample during active media")
                result["health_intelligence"] = {"before": baseline, "active_since": active_since.isoformat(),
                                                 "active_samples": health_samples, "units": units.identities,
                                                 "slice": units.slice}
            return result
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
    parser.add_argument("--bridge-cps", type=int)
    parser.add_argument("--transcode-cps", type=int)
    parser.add_argument("--media-seconds", type=int, default=0)
    parser.add_argument("--evi-batch", action="store_true")
    parser.add_argument("--media-observations", action="store_true",
                        help="enable the native media journal writer in the Standard profile")
    parser.add_argument("--measure-media-writer", action="store_true",
                        help="measure final writer counters and process CPU using private MI")
    parser.add_argument("--cdr-format", choices=("v1", "v2"), default="v1")
    parser.add_argument("--observability-profile", choices=ladder.PROFILE_LEVELS)
    parser.add_argument("--sip-trace-collector", type=Path)
    parser.add_argument("--packet-capture", choices=("off", "sip", "sip-media"))
    parser.add_argument("--packet-capture-mib", type=int)
    parser.add_argument("--native-sip-metrics", action="store_true")
    parser.add_argument("--operational-queries", type=Path, help="offline build of the management API and CLI")
    parser.add_argument("--operational-web-root", type=Path, help="pinned built Console assets")
    parser.add_argument("--operational-browser", action="store_true",
                        help="wait for the private browser fixture over its Unix relay")
    parser.add_argument("--health-units", help="dedicated per-block systemd name prefix")
    parser.add_argument("--health-agent", type=Path, help="pinned Node Agent executable")
    parser.add_argument("--link", default="eth0", help="private interface already configured in the lab namespace")
    parser.add_argument("--pg-socket", type=Path, default=os.environ.get("LUMINOR_BENCH_PG_SOCKET", PG_SOCKET))
    parser.add_argument("--publisher-user", default="opensips")
    parser.add_argument("--opensips", type=Path, default=Path("/usr/sbin/opensips"))
    parser.add_argument("--rtpengine", type=Path, default=Path("/usr/bin/rtpengine"))
    args = parser.parse_args()
    try:
        rates, explicit = per_class_rates(args.cps_per_class, args.bridge_cps, args.transcode_cps, args.seconds)
    except ValueError as error:
        parser.error(str(error))
    if explicit and args.observability_profile == "essential":
        parser.error("class-level CDR reconciliation needs routing attempts")
    expected = {key: args.seconds * rate for key, rate in rates.items()}
    total = sum(expected.values())
    analysis_extra = EXTENDED_ANALYSIS_S if total > EXTENDED_CALLS else 0
    if args.media_seconds and (
        not explicit or not 30 <= args.media_seconds <= 60 or max(rates.values()) > 4
        or total * args.media_seconds * 200 > 600000
    ):
        parser.error("long media needs 30–60 s, explicit class rates up to 4 CPS each and at most 600000 RTP packets per block")
    calls_by_ingress = {ingress: expected[key] for key, (ingress, _) in zip(CLASSES, ROUTES, strict=True)}
    if args.generator_summary.exists() or args.report.exists():
        parser.error("the result paths must be fresh")
    if bool(args.observability_profile) != bool(args.sip_trace_collector):
        parser.error("--observability-profile and --sip-trace-collector must be supplied together")
    if (args.media_observations or args.measure_media_writer) and args.observability_profile != "standard":
        parser.error("media observation options require --observability-profile standard")
    if args.packet_capture_mib is not None:
        from mixed_operational_capture import capture_limit_mib

        if args.packet_capture is None:
            parser.error("--packet-capture-mib requires an operational capture profile")
        try:
            capture_limit_mib(args.packet_capture_mib)
        except ValueError as error:
            parser.error(str(error))
    if args.packet_capture is not None and (not explicit or args.link != "sbcv"):
        parser.error("operational capture requires explicit class rates on the private SBC interface")
    if args.operational_browser and args.operational_web_root is None:
        parser.error("--operational-browser requires the pinned web root")
    if (args.seconds > 300 and args.health_agent and args.operational_web_root
            and args.packet_capture == "sip-media" and not args.operational_browser):
        parser.error("long full observability benchmark requires the browser proof")
    if args.operational_web_root is not None and not args.operational_queries:
        parser.error("--operational-web-root requires --operational-queries")
    if (args.native_sip_metrics or args.operational_queries) and (not explicit or args.link != "sbcv"):
        parser.error("native metrics and operational queries require explicit rates on the private SBC interface")
    if (args.health_agent and not args.health_units) or (
        args.health_units and (not args.operational_queries or not args.native_sip_metrics)
    ):
        parser.error("Health requires separate engines, native metrics and the management API")
    check_network(args.link)
    health_units = None
    if args.health_units:
        from mixed_health_units import HealthUnits

        health_units = HealthUnits(args.health_units, args.seconds + args.media_seconds
                                   + (45 if args.operational_browser else 0) + 105 + analysis_extra)
    native_metrics = runpy.run_path(str(LAB / "verify-opensips-native-prometheus.py")) if args.native_sip_metrics else None
    cgroup = health_units.cgroup if health_units is not None else current_cgroup()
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
                    media_writer_socket=mi / "server.sock" if mi is not None else None,
                    native_metrics_config=native_metrics["METRICS_CONFIG"] if native_metrics else None)
    trace_collector = args.sip_trace_collector.resolve(strict=True) if args.sip_trace_collector else None
    ladder_calls = calls_by_ingress[ladder.TRACED_INGRESS] if trace_collector and mode == "attempts" else 0
    ladder_log = directory / "sip-trace.log"
    prefix = collector.signaling_prefix
    with (directory / "parser.log").open("wb") as parse:
        subprocess.run([*prefix, str(opensips), "-C", "-f", str(config)],
                       stdout=parse, stderr=subprocess.STDOUT, check=True)
    with ExitStack() as stack:
        media_command = [str(rtpengine), "--config-file=none", "--table=-1", "--foreground", "--log-stderr",
                         "--interface=" + SBC, "--listen-ng=127.0.0.1:2223", "--port-min=20000",
                         "--port-max=23999", "--delete-delay=0"]
        media_context = (health_units.service("media", media_command, directory / "media.log", rtpengine)
                         if health_units else service(media_command, directory / "media.log"))
        media = stack.enter_context(media_context)
        subprocess.run([sys.executable, "-B", str(LAB / "rtpengine_ng.py"), "--wait", "5", "ping"],
                       stdout=subprocess.DEVNULL, check=True)
        spool_env = {key: value for key, value in os.environ.items() if not key.startswith("LUMINOR_CDR_")}
        spool = stack.enter_context(service(command, directory / "spool.log", env=spool_env))
        processes = [media, spool]
        if trace_collector:
            trace_command = ladder.collector_command(trace_collector, directory, args.observability_profile,
                                                     SBC, args.seconds + args.media_seconds)
            trace_env = {key: value for key, value in os.environ.items() if not key.startswith("LUMINOR_SIP_TRACE_")}
            trace_process = stack.enter_context(service(trace_command, ladder_log, env=trace_env))
            processes.append(trace_process)
        sip_command = [*prefix, str(opensips), "-F", "-m", "128", "-f", str(config)]
        sip_context = (health_units.service("sip", sip_command, directory / "sip.log", opensips)
                       if health_units else service(sip_command, directory / "sip.log"))
        sip = stack.enter_context(sip_context)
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
            sip_pid = health_units.identities["sip"]["pid"] if health_units else sip.pid
            writer_pid = media_writer_pid(prefix, mi, sip_pid, args.media_observations)
        if explicit:
            ng_stack = stack.enter_context(ExitStack())
            ng_capture, ng_log = begin_ng_capture(ng_stack, directory, service)
        operational = None
        if args.packet_capture in ("sip", "sip-media"):
            from mixed_operational_capture import OperationalCapture

            operational = stack.enter_context(OperationalCapture(directory, args.link, args.packet_capture, file_mib=args.packet_capture_mib))
            processes.append(operational.process)
        queries = browser_result = health_socket = health_baseline = None
        if args.health_agent:
            agent, health_socket, health_baseline = stack.enter_context(health_units.agent(directory, args.health_agent))
            processes.append(agent)
        if args.operational_queries:
            from mixed_operational_queries import browser_evidence, start_operational_queries

            web_root = args.operational_web_root.resolve(strict=True) if args.operational_web_root else None
            queries, api, browser_result = stack.enter_context(start_operational_queries(
                directory, args.operational_queries.resolve(strict=True), collector, service,
                web_root=web_root, browser=args.operational_browser, agent=health_socket,
                workload_seconds=args.seconds + args.media_seconds))
            processes.append(api)
        native_before = native_metrics["wait_ready"](sip)[1] if native_metrics else None
        native_samples = []
        start_wal = collector.wal_bytes()
        writer_start_ticks = process_cpu_ticks(writer_pid) if writer_pid is not None else 0
        start_cpu = counters(cgroup / "cpu.stat")
        start_memory_events = counters(cgroup / "memory.events")
        args.report.with_suffix(".ready").touch(exist_ok=False)
        usage = await_mix(args.generator_summary, processes, collector, cgroup,
                          args.seconds + args.media_seconds + 65 + analysis_extra,
                          native_scrape=native_metrics["scrape"] if native_metrics else None,
                          native_samples=native_samples, operational_queries=queries,
                          health=(health_units, health_baseline) if health_baseline is not None else None)
        if health_units:
            usage["engine_units"] = {"slice": health_units.slice, "units": health_units.identities}
        if operational is not None:
            usage["operational_capture"] = operational.stop_and_sample(process_cpu_ticks)
        elif args.packet_capture == "off":
            usage["operational_capture"] = {"mode": "off"}
        samples = json.loads(args.generator_summary.read_text())
        if samples.get("media_seconds", 0) != args.media_seconds:
            raise RuntimeError("generator media duration differs from the selected workload")
        if explicit and samples.get("calls_by_class") != expected:
            raise RuntimeError("generator class settings differ from the selected workload")
        if any(samples[scenario][leg]["completed"] != expected[scenario] or samples[scenario][leg]["failed"]
               for scenario in ("bridge", "transcode") for leg in ("uac", "uas")):
            raise RuntimeError("generator counts differ from selected workload")
        expected_media = total if args.media_observations else (0 if args.measure_media_writer else None)
        try:
            counts = collector.wait_projection(spool, (0, 0, 0, 0), mode, total, journals,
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
        end_wal = collector.wal_bytes()
        if native_metrics:
            native_after = native_metrics["wait_idle"]()[1]
            if (not native_samples or not any(item["inuse_transactions"] > 0 for item in native_samples)
                    or native_before["inuse_transactions"] or native_after["inuse_transactions"]
                    or native_after["UAS_transactions"] <= native_before["UAS_transactions"]):
                raise RuntimeError("native SIP metrics did not show transaction activity and release")
            usage["native_sip_metrics"] = {"listener": "127.0.0.1:18888", "before": native_before,
                                           "active_samples": native_samples, "after": native_after}
        if queries is not None:
            proof = (browser_evidence(browser_result, workload_seconds=args.seconds)
                     if browser_result is not None else None)
            usage["operational_queries"] = queries.finish(browser_result=proof)
        if operational is not None:
            usage["operational_capture"].update(operational.verify(args.generator_summary.parent / "mixed.pcap"))
        if mi is not None:
            writer_end_ticks = process_cpu_ticks(writer_pid) if writer_pid is not None else 0
            usage["media_writer_cpu_ticks"] = writer_end_ticks - writer_start_ticks
            usage["media_writer_clock_ticks_per_second"] = os.sysconf("SC_CLK_TCK")
            usage["media_writer_counters"] = (
                media_writer_counters(prefix, mi, total) if args.media_observations else None
            )
        collector.verify_projection(cdr, trace, mode, cdr_format=args.cdr_format)
        if trace is not None:
            collector.verify_rows([f"{ingress}|{host}|{calls_by_ingress[ingress]}" for ingress, host in ROUTES], """
SELECT facts->>'ingress', facts->>'next_hop_host', count(*)
FROM luminor.call_routing_attempt GROUP BY 1, 2
""", "mixed routing split")
        if args.media_observations or args.measure_media_writer:
            usage.update(collector.verify_media_projection(
                cdr, trace, enabled=args.media_observations,
                calls_by_ingress=calls_by_ingress, cdr_format=args.cdr_format
            ))
        if trace_collector:
            ladder_result = ladder.verify_projection(collector, args.observability_profile, ladder_calls)
        answered = collector.query("""
SELECT count(*) FROM luminor.cdr_milestone
WHERE phase = 'cdr.ended' AND producer_sequence = 3 AND sip_response = 200
""")
        if int(answered) != total or current_media_sessions():
            raise RuntimeError("mixed workload did not complete or left media sessions")
        mix_metrics = {}
        if explicit:
            ng_stack.close()
            if "0 packets dropped by kernel" not in ng_log.read_text().splitlines():
                raise RuntimeError("NG capture lost packets")
            read_ng = runpy.run_path(str(LAB / "check-p7-media-call-correlation.py"))["ng_exchanges"]
            with ng_capture.open("rb") as source:
                ng_sha256 = hashlib.file_digest(source, "sha256").hexdigest()
            mix_metrics.update(caps_by_class=rates, calls_by_class=expected,
                               ng_by_class=verify_ng_by_class(read_ng(ng_capture), expected), ng_pcap_sha256=ng_sha256)
            sql = """
SELECT ingress, count(*), min(milestones), max(milestones)
FROM (
    SELECT a.facts->>'ingress' AS ingress, count(*) AS milestones
    FROM luminor.call_routing_attempt a
    JOIN luminor.cdr_milestone m USING (node, boot, logical_call)
    GROUP BY a.node, a.boot, a.logical_call, a.attempt, 1
) per_call
GROUP BY ingress
"""
            expected_rows = [f"{ingress}|{count}|5|5" for ingress, count in calls_by_ingress.items()]
            collector.verify_rows(expected_rows, sql, "mixed CDR split")
            mix_metrics["cdr_milestones_by_class"] = {key: count * 5 for key, count in expected.items()}
        if args.media_seconds:
            mix_metrics["media_seconds"] = args.media_seconds
        observed_memory_events = counters(cgroup / "memory.events")
        if any(observed_memory_events[key] != start_memory_events[key] for key in ("oom", "oom_kill")):
            raise RuntimeError("SBC cgroup recorded an OOM during the workload or verification")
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
        if args.operational_queries:
            binaries.extend(args.operational_queries / name for name in ("admin-bootstrap", "management-api", "luminorctl"))
        if args.health_agent:
            binaries.append(args.health_agent)
        if native_metrics:
            binaries.extend(args.modules / name for name in native_metrics["NATIVE_MODULES"])
        if trace_collector:
            binaries.append(trace_collector)
            binaries.extend(args.modules / f"{name}.so" for name in ("tracer", "proto_hep"))
        artifacts = {}
        for path in binaries:
            with path.open("rb") as stream:
                artifacts[str(path)] = hashlib.file_digest(stream, "sha256").hexdigest()
        report = {"seconds_per_class": args.seconds, "calls_per_second_per_class": rates["bridge"] if rates["bridge"] == rates["transcode"] else None, "evi_batch": args.evi_batch,
                  "cdr_format": args.cdr_format, "postgres_delta": counts, "media_sessions_remaining": 0,
                  "media_observations": args.media_observations, "measure_media_writer": args.measure_media_writer,
                  "generator": samples,
                  "affinity": sorted(os.sched_getaffinity(0)), "link": args.link,
                  "cgroup": str(Path("/") / cgroup.relative_to(CGROUP)),
                  "postgres_cgroup": pg_cgroup, "sha256": artifacts,
                  "opensips_config_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
                  "profile_sha256": hashlib.sha256((directory / "trunks.json").read_bytes()).hexdigest(),
                  **usage, **mix_metrics}
    if trace_collector:
        ladder_result["counters"] = ladder.verify_counters(ladder_log, ladder_result["messages"])
        report.update(observability_profile=args.observability_profile, sip_ladder=ladder_result)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    return int(bool(samples["failures"]))


if __name__ == "__main__":
    sys.exit(main())
