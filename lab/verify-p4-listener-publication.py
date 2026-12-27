#!/usr/bin/env python3
"""Exercise listener publication and rollback on a single installed offline guest."""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
import signal
import subprocess
import time
from runpy import run_path


LAB = Path(__file__).resolve().parent
INSTALLED = Path("/etc/luminor/sbc/opensips.cfg")
RUNTIME = Path("/run/luminor-sbc-signaling/opensips.cfg")
MEDIA = Path("/etc/luminor/sbc/rtpengine.conf")
EXECUTOR = "luminor-sbc-deploy.service"
SIGNALING_UNIT = "luminor-sbc-signaling.service"
COLLECTOR_UNIT = "luminor-sbc-sip-trace.service"
BASE = "192.168.56.20"
NEXT = "192.168.56.21"


def ensure_listener(ip, out):
    deadline = time.monotonic() + 10
    while True:
        actual = subprocess.check_output(["ss", "-Hlun", "sport = :5060"], text=True)
        if RUNTIME.is_file() and {line.split()[3] for line in actual.splitlines()} == {f"{ip}:5060"}:
            break
        assert time.monotonic() < deadline, f"OpenSIPS runtime or UDP socket did not appear: {actual}"
        time.sleep(.1)
    declared = [line for line in RUNTIME.read_text().splitlines() if line.startswith("socket=udp:")]
    assert f"socket=udp:{ip}:5060" in declared, declared
    (out / "listeners.txt").write_text(actual)


def ensure_bind_context(ip):
    runtime = RUNTIME.read_text()
    assert f":b1:{ip}:1" in runtime, "active artifact omitted listener context"
    assert "\n# luminor-ladder-bind-context: b1\n" in runtime
    assert ":b1:" not in INSTALLED.read_text(), "launcher changed the saved revision"


def capture_call(ip, out, call_type, sample_width):
    capture = out / "call.pcap"
    with (out / "tcpdump.log").open("w") as log:
        monitor = subprocess.Popen(["tcpdump", "--immediate-mode", "-ni", "lo", "-U", "-s0",
                                    "-w", str(capture), "udp port 5060"], stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 4
            while "listening on" not in (out / "tcpdump.log").read_text():
                assert monitor.poll() is None and time.monotonic() < deadline, "tcpdump did not start"
                time.sleep(.05)
            with ExitStack() as stack:
                call = call_type(stack, signaling=(ip, 5060), relay_address=BASE)
                call.setup()
                call.sample("listener-publication")
                received = call.received["listener-publication"]
                assert received == [sample_width, sample_width], received
                (out / "rtp-samples.json").write_text(json.dumps(received) + "\n")
                call.finish()
        finally:
            if monitor.poll() is None:
                monitor.send_signal(signal.SIGINT)
            monitor.wait(timeout=5)
    assert "0 packets dropped by kernel" in (out / "tcpdump.log").read_text().splitlines()
    fields = subprocess.check_output(["tshark", "-n", "-r", str(capture), "-Y",
                                      'sip.Method == "INVITE" && ip.src == 192.168.56.10',
                                      "-T", "fields", "-e", "ip.dst", "-e", "sip.r-uri.host"], text=True)
    assert set(fields.splitlines()) == {f"{ip}\t{ip}"}, fields
    (out / "invite-target.tsv").write_text(fields)


def trace_ids(api, token):
    return {trace["id"] for trace in api("GET", "sip-traces", 200, token=token)["traces"]}


def collect_ladder(api, token, seen, out):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        added = trace_ids(api, token) - seen
        assert len(added) <= 1, "expected a single Ladder trace for the call"
        if added:
            detail = api("GET", f"sip-traces/{next(iter(added))}/export", 200, token=token)
            messages = detail["messages"]
            completed = sum(row["method"] == "BYE" and row["status"] == 200 for row in messages)
            if completed == 2:
                summary = {"partial": detail["trace"]["partial"], "directions": Counter(row["direction"] for row in messages),
                           "messages": [{key: row[key] for key in ("leg", "direction", "method", "status")} for row in messages]}
                (out / "ladder.json").write_text(json.dumps(summary, indent=2) + "\n")
                return summary
        time.sleep(.2)
    raise RuntimeError("Ladder did not record both BYE completions")


def run(profile_path, out, expect_switch):
    assert {item.name for item in Path("/sys/class/net").iterdir()} == {"lo"}, "isolated guest required"
    sip = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
    deploy = run_path(str(LAB / "check-routing-v2-deploy.py"))
    api, draft, publish = (deploy[key] for key in ("call", "draft", "publish"))
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    assert profile["listener"] == BASE
    assert "pbx" in profile["observability"]["sip_ladder_trunks"]
    media = MEDIA.read_bytes()
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = api("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    try:
        collector = ["systemctl", "show", "--property=MainPID", "--value", COLLECTOR_UNIT]
        initial_pid = int(subprocess.check_output(collector, text=True))
        assert initial_pid > 0, "Ladder collector inactive before publishing"
        active = api("GET", "config/deployments", 200, token=token)["active"]
        baseline = draft(profile, "Listener de referência em bancada", token)
        switched = draft({**profile, "listener": NEXT}, "Segundo listener em bancada", token)
        observed = {}
        for name, ip, operation, revision in (
            ("baseline", BASE, "publish", baseline),
            ("switched", NEXT, "publish", switched),
            ("restored", BASE, "rollback", baseline),
        ):
            stage = out / name
            stage.mkdir()
            active = publish(operation, revision, active, EXECUTOR, INSTALLED, token)
            ensure_listener(ip, stage)
            assert MEDIA.read_bytes() == media, "published listener changed the RTPengine configuration"
            assert int(subprocess.check_output(collector, text=True)) == initial_pid, "publishing restarted the Ladder collector"
            seen = trace_ids(api, token)
            capture_call(ip, stage, sip["Call"], sip["WIDTH"])
            observed[name] = collect_ladder(api, token, seen, stage)
            if expect_switch == "classified":
                ensure_bind_context(ip)
        for name, result in observed.items():
            unknown = name == "switched" and expect_switch == "unknown"
            assert bool(result["partial"]) == unknown, (name, result)
            assert set(result["directions"]) == ({"unknown"} if unknown else {"in", "out"}), (name, result)
        if expect_switch == "classified":
            stage = out / "restarted"
            stage.mkdir()
            publish("publish", switched, active, EXECUTOR, INSTALLED, token)
            subprocess.run(["systemctl", "stop", SIGNALING_UNIT, COLLECTOR_UNIT], check=True)
            assert int(subprocess.check_output(collector, text=True)) == 0
            subprocess.run(["systemctl", "start", SIGNALING_UNIT], check=True)
            new_pid = int(subprocess.check_output(collector, text=True))
            assert new_pid > 0 and new_pid != initial_pid
            assert Path("/run/luminor-sbc-sip-trace/listener-context").read_text() == f"b1 {new_pid}\n"
            ensure_listener(NEXT, stage)
            ensure_bind_context(NEXT)
            assert MEDIA.read_bytes() == media
            seen = trace_ids(api, token)
            capture_call(NEXT, stage, sip["Call"], sip["WIDTH"])
            result = collect_ladder(api, token, seen, stage)
            assert result["partial"] is False and set(result["directions"]) == {"in", "out"}, result
            (stage / "collector-pid.txt").write_text(f"{new_pid}\n")
        print("P4_LISTENER_PUBLICATION=PASS", flush=True)
        (out / "collector-pid.txt").write_text(f"{initial_pid}\n")
    finally:
        api("POST", "auth/logout", 204, token=token)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--expect-switch", choices=("unknown", "classified"), required=True)
    args = parser.parse_args()
    run(args.profile, args.output, args.expect_switch)
