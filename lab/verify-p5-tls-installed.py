#!/usr/bin/env python3
"""Verify managed TLS retry in the offline, installed Debian guest."""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
from runpy import run_path
import subprocess
import time


LAB = Path(__file__).resolve().parent
CONFIG = Path("/etc/luminor/sbc/opensips.cfg")
MEDIA = CONFIG.with_name("rtpengine.conf")
PKI = Path("/etc/luminor-p4-tls-fixture")


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def start(stack, command, log):
    stream = stack.enter_context(log.open("w"))
    process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT)

    def stop():
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)

    stack.callback(stop)
    return process


def run_call(out, label):
    accepting = label != "closed-deny"
    control = label == "rollback-control"
    out.mkdir()
    scenario = (LAB / "sipp/p0-uac.xml").read_text()
    scenario = scenario.replace('rrs="true" timeout="10000"', 'rrs="true" timeout="48000"')
    (out / "uac.xml").write_text(scenario)
    with ExitStack() as stack:
        proxy_log = out / "tls-endpoints.log"
        proxy = start(stack, ["python3", "-u", str(LAB / "sipp/p1-tls-endpoints.py"), str(PKI),
                              "--egress-forward-source", "192.168.56.20", "--egress",
                              "192.168.56.30", "192.168.56.31"], proxy_log)
        until = time.monotonic() + 8
        while "READY" not in proxy_log.read_text().splitlines():
            assert proxy.poll() is None and time.monotonic() < until, "TLS endpoints did not start"
            time.sleep(.1)
        if control:
            command = ["sipp", "-sf", str(LAB / "sipp/p5-failover-primary.xml"), "-i", "192.168.56.30",
                       "-p", "5071", "-t", "t1", "-m", "1", "-l", "1", "-timeout", "20s", "-timeout_error"]
        else:
            command = ["python3", "-B", str(LAB / "sipp/close-initial-tcp.py"), "5071"]
        primary = start(stack, command, out / "primary.log")
        with (out / "call-results.txt").open("w") as log:
            call = subprocess.run(
                ["bash", str(LAB / "sipp/verify-published-call.sh"), str(out / "call"), "192.168.56.20",
                 "7000", "192.168.56.31", str(out / "uac.xml")],
                stdout=log, stderr=subprocess.STDOUT, timeout=65,
            )
        assert primary.wait(timeout=4) == 0, (out / "primary.log").read_text()
    assert not accepting or call.returncode == 0, (out / "call-results.txt").read_text()
    capture = out / "call/call.pcap"
    assert "0 packets dropped by kernel" in (out / "call/tcpdump.log").read_text().splitlines()
    oracle = run_path(str(LAB / "check-p1-tcp-failure.py"))
    if control:
        sip = oracle["ORACLE"]
        packets = sip["load_capture"](str(capture), sip_tcp_ports=(5070, 5071))
        result = sip["check_capture"](packets, "preserved")
        assert result["passed"], result
        primary = [p for p in packets if p["src"] == "192.168.56.30" and p["status"] == "503"]
        assert len(primary) == 1, primary
    else:
        result = oracle["check_capture"](str(capture), accepting, closed=True, tls=True)
    write_json(out / "transport-result.json", result)
    sessions = json.loads(subprocess.check_output(["python3", "-B", str(LAB / "rtpengine_ng.py"), "list"]))
    assert sessions["result"] == "ok" and not sessions["calls"], sessions
    write_json(out / "sessions-after.json", sessions)


def projected_rows(table):
    output = subprocess.check_output(
        ["runuser", "-u", "postgres", "--", "psql", "-XAtq", "-v", "ON_ERROR_STOP=1",
         "-d", "luminor_alpha", "-c", f"SELECT to_jsonb(entry)::text FROM luminor.{table} AS entry"],
        text=True, timeout=5,
    )
    return set(output.splitlines())


def collect_trace(api, token, probe, seen, out, accepting):
    until = time.monotonic() + 20
    final = 200 if accepting else 408
    expected = Counter({("ingress", "in", "INVITE", None): 1, ("ingress", "out", "INVITE", final): 1,
                        ("ingress", "in", "ACK", None): 1})
    if accepting:
        expected.update(probe["EXPECTED_LADDER"] - expected)
    while time.monotonic() < until:
        added = probe["trace_ids"](api, token) - seen
        assert len(added) <= 1, added
        if added:
            detail = api("GET", f"sip-traces/{next(iter(added))}/export", 200, token=token)
            messages = detail["messages"]
            actual = Counter((m["leg"], m["direction"], m["method"], m["status"]) for m in messages)
            if expected <= actual:
                assert all(m.get("diagnostic", {}).get("transport") == "tls" for m in messages), messages
                summary = {key: detail["trace"][key] for key in ("id", "partial")}
                summary["messages"] = [{key: m[key] for key in ("leg", "direction", "method", "status")}
                                       for m in messages]
                write_json(out / "ladder.json", summary)
                return
        time.sleep(.25)
    raise AssertionError("Ladder did not project the expected SIP events")


def collect_attempts(out, previous, accepting):
    until = time.monotonic() + 20
    expected = ["operator_a", "operator_b"] if accepting else ["operator_a"]
    while time.monotonic() < until:
        added = projected_rows("call_routing_attempt") - previous
        if len(added) >= len(expected):
            rows = sorted(map(json.loads, added), key=lambda row: row["attempt"])
            assert len({row["logical_call"] for row in rows}) == 1, rows
            assert [row["attempt"] for row in rows] == list(range(1, len(expected) + 1)), rows
            assert [row["facts"]["egress_trunk"] for row in rows] == expected, rows
            write_json(out / "routing-attempts.json", rows)
            return
        time.sleep(.25)
    raise AssertionError("PostgreSQL did not project the expected routing attempts")


def main(profile_path, out):
    probe = run_path(str(LAB / "verify-p4-listener-publication.py"))
    deploy = run_path(str(LAB / "check-routing-v2-deploy.py"))
    api, draft, publish = (deploy[key] for key in ("call", "draft", "publish"))
    token = api("POST", "auth/login", 200, {
        "username": "admin",
        "password": Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip(),
    })["access_token"]
    profile = json.loads(profile_path.read_text())
    for trunk in profile["trunks"]:
        trunk.update(transport="tls", port=5061)
    profile["tls"] = {"certificate": str(PKI / "sbc.pem"), "private_key": str(PKI / "sbc-key.pem"),
                      "ingress_ca": str(PKI / "ca.pem"), "egress_ca": str(PKI / "ca.pem")}
    failover = profile["route_groups"]["operators"]["failover"]
    failover["responses"] = [503]
    deny = draft(profile, "TLS bancada: retry 503", token)
    failover["responses"] = [408]
    retry = draft(profile, "TLS bancada: retry 408", token)
    active = api("GET", "config/deployments", 200, token=token)["active"]
    media_before = MEDIA.read_bytes()
    for label, operation, revision in (("closed-deny", "publish", deny), ("closed-retry", "publish", retry),
                                       ("rollback-control", "rollback", deny)):
        active = publish(operation, revision, active, probe["EXECUTOR"], CONFIG, token)
        seen = probe["trace_ids"](api, token)
        previous = projected_rows("call_routing_attempt")
        phase = out / label
        run_call(phase, label)
        write_json(phase / "deployment.json", active)
        collect_trace(api, token, probe, seen, phase, label != "closed-deny")
        collect_attempts(phase, previous, label != "closed-deny")
        assert MEDIA.read_bytes() == media_before, "SIP policy publication changed media configuration"
        print(f"PASS {label}", flush=True)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("profile", type=Path)
    args.add_argument("evidence", type=Path)
    options = args.parse_args()
    main(options.profile, options.evidence)
