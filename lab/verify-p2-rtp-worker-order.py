#!/usr/bin/env python3
"""Run the PCMU/G.729 order diagnostic in an isolated installed Debian guest."""

import argparse
from contextlib import contextmanager, nullcontext
from collections import Counter
import json
import os
from pathlib import Path
from runpy import run_path
import select
import signal
import subprocess
import sys
import time


LAB = Path(__file__).resolve().parent
CONFIG = Path("/etc/luminor/sbc/opensips.cfg")
MEDIA = CONFIG.with_name("rtpengine.conf")
SIGNALING = "luminor-sbc-signaling.service"
RELAY = "luminor-sbc-media.service"
POLLER_PER_WORKER = b"poller-per-thread = true\n"
ARMS = (
    ("stock-first", b"", False),
    ("single-worker", b"num-threads = 1\n", False),
    ("poller-per-worker", POLLER_PER_WORKER, False),
    ("stock-last", b"", False),
)
SENDER_TRACE = b"log-level-core = 7\nlog-level-transcoding = 7\n"
PRESSURE_ARMS = (
    ("stock-idle", b"", False),
    ("stock-pressure", b"", True),
    ("poller-pressure", POLLER_PER_WORKER, True),
)
CPU_LOOP = """
import os
import signal
import sys
os.sched_setaffinity(0, {int(sys.argv[1])})
signal.alarm(300)
print(os.getpid(), flush=True)
while True:
    pass
"""


def json_file(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def services(action, *units):
    subprocess.run(["systemctl", action, *units], check=True, timeout=45)


def relay_pid():
    return int(subprocess.check_output(["systemctl", "show", "-p", "MainPID", "--value", RELAY], text=True))


def scheduler_ticks(pid):
    runtime, queued, slices = (Path("/proc") / str(pid) / "schedstat").read_text().split()
    return {"runtime_ns": int(runtime), "queue_ns": int(queued), "slices": int(slices)}


def relay_ticks():
    tasks = Path(f"/proc/{relay_pid()}/task")
    return {
        task.name: scheduler_ticks(task.name) for task in tasks.iterdir()
        if (task / "comm").read_text().strip() in ("poller", "cpoller")
    }


@contextmanager
def cpu_contention(out):
    cpus = sorted(os.sched_getaffinity(0))
    assert len(cpus) == 2, cpus
    processes = []
    try:
        for cpu in cpus:
            for _ in range(2):
                process = subprocess.Popen([sys.executable, "-c", CPU_LOOP, str(cpu)], stdout=subprocess.PIPE)
                processes.append(process)
                ready, _, _ = select.select([process.stdout], [], [], 8)
                assert ready and process.stdout.readline().strip() == str(process.pid).encode(), cpu
        json_file(out / "cpu-affinity.json", {process.pid: sorted(os.sched_getaffinity(process.pid))
                                             for process in processes})
        yield processes
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            finally:
                process.stdout.close()


def configure_media(content):
    services("stop", SIGNALING, RELAY)
    MEDIA.write_bytes(content)
    services("start", RELAY, SIGNALING)
    until = time.monotonic() + 15
    while True:
        sockets = subprocess.check_output(["ss", "-Hlun", "sport = :5060"], text=True)
        if any(row.split()[3] == "192.168.56.20:5060" for row in sockets.splitlines()):
            break
        assert time.monotonic() < until, "OpenSIPS listener did not become ready after restart"
        time.sleep(.15)
    pid = relay_pid()
    tasks = Path(f"/proc/{pid}/task")
    threads = Counter((task / "comm").read_text().strip() for task in tasks.iterdir())
    epolls = sum(fd.readlink() == Path("anon_inode:[eventpoll]") for fd in Path(f"/proc/{pid}/fd").iterdir())
    return {"threads": dict(threads), "eventpoll_descriptors": epolls}


def trial(out, probe, tones):
    out.mkdir()
    log = out / "tcpdump.log"
    capture = out / "call.pcap"
    failure = None
    with log.open("w") as stream:
        monitor = subprocess.Popen([
            "tcpdump", "--immediate-mode", "-B", "4096", "-ni", "lo", "-U", "-s0",
            "-w", str(capture), "udp port 5060 or udp port 21000 or udp port 22000",
        ], stdout=stream, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 4
            while "listening on lo" not in log.read_text():
                assert monitor.poll() is None and time.monotonic() < deadline
                time.sleep(.05)
            try:
                result = probe(0, 0, True, tones)
            except AssertionError as exc:
                detail = exc.args[0] if exc.args else None
                if not (isinstance(detail, tuple) and len(detail) == 2
                        and detail[0] in ("before", "pending", "settled") and isinstance(detail[1], list)):
                    raise
                failure = {"window": detail[0], "received": detail[1]}
                result = None
        finally:
            if monitor.poll() is None:
                monitor.send_signal(signal.SIGINT)
            assert monitor.wait(timeout=8) == 0
    assert "0 packets dropped by kernel" in log.read_text().splitlines()
    oracle = run_path(str(LAB / "check-p2-rtp-order.py"))
    result = {"probe": result, "strict_failure": failure,
              "wire": oracle["analyze"](oracle["read_capture"](capture, 1))}
    json_file(out / "result.json", result)
    return result


def save_sender_trace(directory, start, end):
    subprocess.run(["journalctl", "--sync"], check=True, timeout=15)
    with (directory / "sender.jsonl").open("w", encoding="utf-8") as output:
        subprocess.run([
            "journalctl", "--no-pager", "-u", RELAY, "-o", "json",
            "--output-fields=MESSAGE,__REALTIME_TIMESTAMP,__MONOTONIC_TIMESTAMP,_PID,_STREAM_ID",
            "--since", f"@{start:.6f}", "--until", f"@{end + 1:.6f}",
            "--grep", "Scheduling to send RTP packet|Forward to sink endpoint",
        ], stdout=output, check=True, timeout=15)


def execute(profile_path, tones, out, repetitions, *, pressure=False, trace_sender=False):
    assert subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip() == "qemu"
    assert {entry.name for entry in Path("/sys/class/net").iterdir()} == {"lo"}
    installed = run_path(str(LAB / "verify-p2-installed-media.py"))
    deploy = run_path(str(LAB / "check-routing-v2-deploy.py"))
    probe = installed["RELIABLE"]["probe"]
    api = deploy["call"]
    token = api("POST", "auth/login", 200, {
        "username": "admin",
        "password": Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip(),
    })["access_token"]
    original = MEDIA.read_bytes()
    assert b"num-threads" not in original and b"poller-per-thread" not in original
    if trace_sender:
        assert b"log-level-core" not in original and b"log-level-transcoding" not in original
    profile = installed["fixed_profile"](json.loads(profile_path.read_text()))
    revision = deploy["draft"](profile, "P2 bancada: ordem RTP", token)
    active = api("GET", "config/deployments", 200, token=token)["active"]
    deploy["publish"]("publish", revision, active, "luminor-sbc-deploy.service", CONFIG, token)

    arms = PRESSURE_ARMS if pressure else ARMS
    if trace_sender:
        arms = (("stock-trace", SENDER_TRACE, False), ("stock-trace-pressure", SENDER_TRACE, True))
    try:
        for name, adjustment, stressed in arms:
            target = out / name
            target.mkdir()
            config = original + adjustment
            assert not adjustment or original.endswith(b"\n")
            json_file(target / "runtime.json", configure_media(config))
            (target / "rtpengine.conf").write_bytes(config)
            with cpu_contention(target) if stressed else nullcontext([]) as competing:
                for index in range(1, repetitions + 1):
                    directory = target / f"{index:02d}"
                    before = relay_ticks()
                    pressure_before = {proc.pid: scheduler_ticks(proc.pid) for proc in competing}
                    trace_start = time.time()
                    result = trial(directory, probe, tones)
                    if trace_sender:
                        save_sender_trace(directory, trace_start, time.time())
                    json_file(directory / "scheduler.json", {
                        "relay_before": before, "relay_after": relay_ticks(),
                        "competition_before": pressure_before,
                        "competition_after": {proc.pid: scheduler_ticks(proc.pid) for proc in competing},
                    })
                    if result["strict_failure"] is not None:
                        configure_media(config)
                    inversions = sum(len(flow["whole_call"]["relay_inversions"]) for flow in result["wire"].values())
                    complete = all(not flow["whole_call"]["missing_ingress"] for flow in result["wire"].values())
                    print(f"{name} {index}: strict_failure={result['strict_failure'] is not None}, "
                          f"complete_windows={complete}, relay_inversions={inversions}", flush=True)
    finally:
        configure_media(original)
        assert MEDIA.read_bytes() == original


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("tones", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--repetitions", type=int, choices=range(1, 21), default=8)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--scheduler-pressure", action="store_true",
                        help="compare stock idle with stock and per-worker pollers under CPU contention")
    modes.add_argument("--trace-sender", action="store_true", help="export the stock relay packet scheduling logs")
    args = parser.parse_args()
    execute(args.profile, args.tones, args.evidence, args.repetitions,
            pressure=args.scheduler_pressure, trace_sender=args.trace_sender)
