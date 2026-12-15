"""Exercise readiness of persisted P7 revisions on a disposable offline QEMU guest."""

import copy
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
import time
from contextlib import contextmanager


EXECUTOR = "luminor-sbc-deploy.service"
SPOOL = "luminor-sbc-cdr-spool.service"
LADDER = "luminor-sbc-sip-trace.service"
SIGNALING = "luminor-sbc-signaling.service"
CONFIG = Path("/etc/luminor/sbc/opensips.cfg")


def systemctl(*args, check=True):
    return subprocess.run(["systemctl", *args], check=check, timeout=180, capture_output=True, text=True)


def call(method, route, expected, token=None, payload=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    connection = HTTPConnection("127.0.0.1", 8080, timeout=10)
    try:
        connection.request(method, "/api/v1/" + route, json.dumps(payload) if payload is not None else None, headers)
        response = connection.getresponse()
        body = response.read()
        assert response.status == expected, (method, route, response.status)
        return json.loads(body) if body else None
    finally:
        connection.close()


def revision(profile, description, token):
    draft = call("POST", "config/drafts", 201, token, {"profile": profile, "description": description})
    approval = call("POST", "config/validate", 200, token, {"revision_id": draft["id"]})
    assert approval["result"] == "approved"
    return draft


def signature():
    invocation = systemctl("show", "-p", "InvocationID", "--value", SIGNALING).stdout.strip()
    assert invocation
    return hashlib.sha256(CONFIG.read_bytes()).hexdigest(), invocation


def wait_for_replay(path, name, value):
    expected = f"{name} {value}"
    until = time.monotonic() + 6
    while time.monotonic() < until:
        result = subprocess.run(["curl", "-fsS", "--max-time", "1", "--unix-socket",
                                 "/run/luminor-cdr-metrics/metrics.sock", "http://localhost" + path],
                                capture_output=True, text=True)
        if result.returncode == 0 and expected in result.stdout.splitlines():
            return
        time.sleep(.15)
    raise RuntimeError(f"replay gauge did not converge: {expected}")


@contextmanager
def stop_spool_on_candidate(sha256):
    assert len(sha256) == 64 and all(value in "0123456789abcdef" for value in sha256)
    helper = Path("/run/luminor-observability-deploy-injection.sh")
    dropin = Path("/run/systemd/system") / (SIGNALING + ".d") / "zz-p7-deploy-proof.conf"
    dropin.parent.mkdir(exist_ok=True)
    with helper.open("x") as script:
        script.write("#!/bin/sh\nset -eu\n" +
                     f"if [ \"$(sha256sum /etc/luminor/sbc/opensips.cfg | cut -c1-64)\" = \"{sha256}\" ]; then\n"
                     "    /usr/bin/systemctl stop luminor-sbc-cdr-spool.service\nfi\n")
    helper.chmod(0o700)
    try:
        with dropin.open("x") as unit:
            unit.write(f"[Service]\nExecStartPre=+/usr/bin/bash {helper}\n")
        try:
            systemctl("daemon-reload")
            yield
        finally:
            dropin.unlink()
            systemctl("daemon-reload")
    finally:
        helper.unlink()


def exercise(profile, output):
    assert Path("/sys/class/dmi/id/sys_vendor").read_text().strip() == "QEMU"
    assert {item.name for item in Path("/sys/class/net").iterdir()} == {"lo"}
    assert not subprocess.check_output(["ip", "-4", "route", "show", "default"])
    assert not subprocess.check_output(["ip", "-6", "route", "show", "default"])
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = call("POST", "auth/login", 200, payload={"username": "admin", "password": password})["access_token"]
    standard = revision(profile, "P7 standard com Ladder", token)
    essential_profile = copy.deepcopy(profile)
    essential_profile["observability"] = {"level": "essential"}
    essential = revision(essential_profile, "P7 essential", token)
    without_ladder = copy.deepcopy(profile)
    without_ladder["observability"] = {"level": "standard"}
    intermediate = revision(without_ladder, "P7 standard sem Ladder", token)
    scenarios = []

    def attempt(label, operation, desired, expected, error=None, compensated=False):
        before = signature()
        state = call("GET", "config/deployments", 200, token)
        active = state["active"]
        job = call("POST", "config/" + operation, 202, token, {
            "revision_id": desired["id"], "restart_authorized": True,
            "expected_active_deployment_id": active["id"] if active else 0,
        })
        assert job["status"] == "pending"
        started = time.time()
        result = systemctl("start", EXECUTOR, check=False)
        recorded = call("GET", f"config/deployments/{job['id']}", 200, token)
        updated = call("GET", "config/deployments", 200, token)
        assert recorded["status"] == expected, (label, recorded["status"], result.stderr)
        after = signature()
        if expected == "failed":
            assert result.returncode and updated["active"] == active and after[0] == before[0], label
            assert (after[1] != before[1]) == compensated, label
        else:
            assert result.returncode == 0 and updated["active"] == recorded, label
            assert after[0] == desired["opensips_sha256"], label
        if error:
            logs = subprocess.check_output(["journalctl", "--no-pager", "-o", "cat", "-u", EXECUTOR,
                                            "--since", f"@{started:.6f}"], text=True)
            assert error in logs, (label, logs)
        scenarios.append({"scenario": label, "status": expected, "active_sha256": after[0],
                          "signaling_restarted": after[1] != before[1]})
        output.write_text(json.dumps(scenarios, indent=2) + "\n", encoding="utf-8")

    try:
        attempt("standard_baseline", "publish", standard, "applied")
        systemctl("stop", SPOOL, LADDER)
        attempt("essential_with_spool_stopped", "publish", essential, "failed", "CDR journal replay is unavailable")
        systemctl("start", SPOOL)
        wait_for_replay("/metrics", "luminor_sbc_cdr_journal_replay_up", 1)
        routing_pending = Path("/var/lib/luminor-observability/routing/events.log.pending")
        with routing_pending.open("x"):
            pass
        try:
            wait_for_replay("/routing/metrics", "luminor_sbc_routing_trace_journal_replay_up", 0)
            attempt("standard_with_routing_replay_blocked", "publish", intermediate, "failed",
                    "Routing Trace replay is unavailable")
            attempt("essential_without_ladder_or_routing", "publish", essential, "applied")
        finally:
            routing_pending.unlink()
        wait_for_replay("/routing/metrics", "luminor_sbc_routing_trace_journal_replay_up", 1)
        attempt("standard_without_ladder", "publish", intermediate, "applied")
        attempt("standard_with_required_ladder_stopped", "publish", standard, "failed", "SIP Ladder listener is unavailable")
        systemctl("start", LADDER)
        for _ in range(30):
            if b"127.0.0.1:9060" in subprocess.check_output(["ss", "-Hlun", "sport", "=", ":9060"]):
                break
            time.sleep(.1)
        with stop_spool_on_candidate(standard["opensips_sha256"]):
            attempt("spool_stopped_after_activation", "publish", standard, "failed",
                    "previous configuration was restored: observability after activation", compensated=True)
        systemctl("stop", SPOOL, LADDER)
        attempt("rollback_with_telemetry_stopped", "rollback", standard, "applied", "rollback restored signaling with degraded observability")
    finally:
        systemctl("start", SPOOL, LADDER)
        call("POST", "auth/logout", 204, token)


if __name__ == "__main__":
    exercise(json.loads(Path(sys.argv[1]).read_bytes()), Path(sys.argv[2]))
