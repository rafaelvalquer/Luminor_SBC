#!/usr/bin/env python3
"""Verify native OpenSIPS TM metrics during an isolated legacy SIPp call."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import rtpengine_ng


LAB = Path(__file__).resolve().parent
ENGINE = LAB.parent / "engines" / "opensips"
UAC, SBC, UAS = "192.168.56.10", "192.168.56.20", "192.168.56.30"
METRICS_HOST, METRICS_PORT = "127.0.0.1", 18888
STATISTICS = (
    "UAS_transactions", "UAC_transactions", "2xx_transactions", "3xx_transactions",
    "4xx_transactions", "5xx_transactions", "6xx_transactions", "inuse_transactions",
    "received_replies", "local_replies",
)
PREFIX = "opensips_tm_"
NATIVE_MODULES = ("httpd.so", "prometheus.so")
LAB_MODULES = ("tm.so", "b2b_logic.so", "b2b_entities.so", "rtpengine.so", "rtp_relay.so")
METRICS_CONFIG = f'''
loadmodule "httpd.so"
loadmodule "prometheus.so"
modparam("httpd", "ip", "{METRICS_HOST}")
modparam("httpd", "port", {METRICS_PORT})
modparam("httpd", "buf_size", 16384)
modparam("httpd", "conn_timeout", 2)
modparam("prometheus", "group_mode", 1)
modparam("prometheus", "statistics", "{" ".join(STATISTICS)}")
'''


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def namespace_ready():
    check(Path("/proc/self/ns/net").stat().st_ino != Path("/proc/1/ns/net").stat().st_ino,
          "run with unshare --net in a private network namespace")
    links = subprocess.check_output(["ip", "-o", "link", "show"], text=True, timeout=4).splitlines()
    check(len(links) == 1 and links[0].split(": ")[1] == "lo", "namespace must have only loopback")
    for family in ("-4", "-6"):
        default = subprocess.check_output(["ip", family, "route", "show", "default"], timeout=4)
        check(not default, "namespace must have no default route")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True, timeout=4)
    for address in (UAC, SBC, UAS):
        subprocess.run(["ip", "addr", "add", address + "/32", "dev", "lo"], check=True, timeout=4)


def sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def render_configuration(out):
    compiled = out / "compiled"
    subprocess.run([sys.executable, "-B", str(LAB / "render-p0.py"), "--out", str(compiled),
                    "--uac", UAC, "--sbc", SBC, "--uas", UAS], check=True, timeout=10)
    original = compiled / "opensips.cfg"
    original.unlink()
    profile = ENGINE / "templates" / "p1-trunks.example.json"
    subprocess.run([sys.executable, "-I", str(ENGINE / "compile-trunks.py"), str(profile),
                    "--out", str(original)], check=True, timeout=10)
    config = original.read_text(encoding="utf-8")
    check('loadmodule "tm.so"' in config and not any(f'loadmodule "{name}"' in config for name in NATIVE_MODULES),
          "unexpected fixture configuration")
    runtime = out / "runtime"
    shutil.copytree(compiled, runtime)
    (runtime / "opensips.cfg").write_text(config.replace("\nroute {", f"\n{METRICS_CONFIG}\nroute {{", 1),
                                          encoding="utf-8")
    check(METRICS_CONFIG in (runtime / "opensips.cfg").read_text(encoding="utf-8"),
          "could not add native metric modules to runtime configuration")
    return original, runtime


def request(path):
    connection = http.client.HTTPConnection(METRICS_HOST, METRICS_PORT, timeout=2)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read(16385)
        check(len(body) <= 16384, "oversized HTTP response")
        return response.status, response.getheader("Content-Type"), body
    finally:
        connection.close()


def scrape():
    status, content_type, body = request("/metrics")
    check(status == 200 and content_type == "text/plain; version=0.0.4", "unexpected /metrics response")
    values, types = {}, {}
    for row in body.decode("ascii").splitlines():
        if not row:
            continue
        parts = row.split()
        target = types if parts[:2] == ["#", "TYPE"] else values
        name, value = parts[-2:]
        check(name not in target, f"duplicate metric {name}")
        target[name] = value
    expected_types = {
        PREFIX + key: "gauge" if key == "inuse_transactions" else "counter" for key in STATISTICS
    }
    check(types == expected_types and set(values) == set(expected_types), "unexpected metric names or types")
    check(all(value.isdecimal() for value in values.values()), "unexpected non-integer metric sample")
    return body, {key: int(values[PREFIX + key]) for key in STATISTICS}


def wait_ready(process):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        check(process.poll() is None, "launcher stopped before the endpoint was ready")
        try:
            return scrape()
        except OSError:
            time.sleep(0.15)
    raise RuntimeError("native metrics endpoint did not become ready")


def sessions():
    return rtpengine_ng.request("list")["calls"]


def run_call(out):
    command = ["bash", str(LAB / "sipp" / "verify-published-call.sh"), str(out / "call"), SBC, "7000", UAS]
    env = {key: value for key, value in os.environ.items() if not key.startswith("LUMINOR_LAB_")}
    with (out / "call.log").open("w") as log:
        subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=60)
    log = (out / "call.log").read_text()
    for side in ("uac", "uas"):
        check(f"received-{side}.wav: 200 packets, 0 duplicates, 0 missing samples" in log,
              f"unexpected PCMA packet integrity for {side}")


def sample_during_call(out):
    before_calls = sessions()
    check(before_calls == [], "RTPengine should start without sessions")
    with ThreadPoolExecutor(max_workers=1) as worker:
        call = worker.submit(run_call, out)
        deadline = time.monotonic() + 15
        while True:
            active = sessions()
            if len(active) == 1:
                snapshot = scrape()
                break
            check(time.monotonic() < deadline and not call.done(), "did not observe the active RTPengine session")
            time.sleep(0.15)
        call.result()
    check(sessions() == [], "RTPengine session remained after BYE")
    return snapshot


def wait_idle():
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        sample = scrape()
        if sample[1]["inuse_transactions"] == 0:
            return sample
        time.sleep(0.2)
    raise RuntimeError("TM in-use gauge did not return to zero")


def write_evidence(out, original, artifact, before, during, after, status):
    snapshots = {"before": before, "during": during, "after": after}
    for stage, (raw, _) in snapshots.items():
        (out / (stage + ".prom")).write_bytes(raw)
    initial, active, final = before[1], during[1], after[1]
    check(all(value == 0 for value in initial.values()), "TM did not start from an idle baseline")
    check(active["inuse_transactions"] > 0 and final["inuse_transactions"] == 0,
          "TM in-use gauge did not show acquisition and release")
    for counter in ("UAS_transactions", "UAC_transactions", "received_replies"):
        check(final[counter] >= active[counter] and final[counter] > initial[counter],
              f"TM counter {counter} did not advance")
    for response_class in ("3xx", "4xx", "5xx", "6xx"):
        check(final[response_class + "_transactions"] == initial[response_class + "_transactions"],
              f"unexpected {response_class} transaction")
    check(sha256(original) == artifact, "compiled artifact changed during the test")
    result = {"compiled_sha256": artifact, "runtime_sha256": sha256(out / "engines" / "opensips-runtime.cfg"),
              "pcap_sha256": sha256(out / "call" / "call.pcap"),
              "http_status": status, "rtpengine_sessions": {"before": 0, "during": 1, "after": 0},
              "tm": {stage: sample for stage, (_, sample) in snapshots.items()}}
    (out / "result.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


def verify(modules, out, after_call_command):
    for name in (*NATIVE_MODULES, *LAB_MODULES):
        check((modules / name).is_file(), f"missing combined module {name}")
    (out / "modules.sha256").write_text("".join(
        f"{sha256(modules / name)}  {name}\n" for name in (*NATIVE_MODULES, *LAB_MODULES)))
    original, runtime = render_configuration(out)
    artifact = sha256(original)
    with (out / "launcher.log").open("w") as log:
        process = subprocess.Popen(
            [sys.executable, "-B", str(LAB / "run-p0-sbc.py"), "--config-dir", str(runtime),
             "--module-dir", str(modules), "--logs", str(out / "engines")],
            stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            before = wait_ready(process)
            listening = subprocess.check_output(["ss", "-H", "-ltn", "sport", "=", f":{METRICS_PORT}"],
                                                text=True, timeout=4)
            tcp_addresses = [row.split()[3] for row in listening.splitlines()]
            check(tcp_addresses == [f"{METRICS_HOST}:{METRICS_PORT}"], "exporter listener is not loopback-only")
            (out / "listener.txt").write_text(listening)
            status = {path: request(path)[0] for path in ("/", "/unknown", "/mi", "/mi/which")}
            check(set(status.values()) == {400}, f"unexpected HTTP route status: {status}")
            during = sample_during_call(out)
            after = wait_idle()
            write_evidence(out, original, artifact, before, during, after, status)
            if after_call_command is not None:
                with (out / "after-call-command.log").open("w") as hook_log:
                    subprocess.run([str(after_call_command)], stdout=hook_log, stderr=subprocess.STDOUT,
                                   check=True, timeout=15)
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
            process.wait(timeout=15)
    print("PASS: isolated native TM metrics, SIP dialogs, PCMA audio and session release")



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new evidence directory")
    parser.add_argument("modules", type=Path, help="combined stock, lab26 and native exporter module directory")
    parser.add_argument("--after-call-command", type=Path, help="absolute or relative path to an executable hook")
    args = parser.parse_args()
    after_call_command = args.after_call_command.resolve(strict=True) if args.after_call_command else None
    os.umask(0o077)
    namespace_ready()
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    verify(args.modules.resolve(strict=True), out, after_call_command)


if __name__ == "__main__":
    main()
