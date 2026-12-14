"""Verify persistent Node Agent history through the Management API."""

import json
from pathlib import Path
import subprocess
import sys
import time

from intelligence_http_fixture import issue_tokens, read_api


def main(work, output, agent):
    work, output = Path(work), Path(output)
    tag = work.name.removeprefix("luminor-cdr-lab.")
    if work.parent != Path("/var/lib") or len(tag) != 8 or not tag.isalnum() or agent != f"cdr-lab-{tag}-agent.service":
        raise RuntimeError("invalid disposable health fixture")
    socket = Path("/run") / agent.removesuffix(".service") / "control.sock"
    checkpoint = work / "health-state" / "health-checkpoint.json"
    process_ns = Path("/proc/self/ns/net").stat().st_ino

    def verify_pid():
        pid = int(subprocess.check_output(
            ["systemctl", "show", "-p", "MainPID", "--value", agent], timeout=5,
        ))
        if pid <= 1 or Path(f"/proc/{pid}/ns/net").stat().st_ino != process_ns:
            raise RuntimeError("agent outside the disposable namespace")
        return pid

    def poll(action):
        for _ in range(80):
            try:
                result = action()
            except (ConnectionError, TimeoutError):
                result = None
            if result:
                return result
            time.sleep(.25)
        raise AssertionError("timed out waiting for health evidence")

    operator, viewer = issue_tokens()
    first_pid = verify_pid()
    poll(lambda: socket.is_socket() and checkpoint.is_file())
    before = json.loads(checkpoint.read_text())
    endpoint = "/api/v1/system/health/history"
    poll(lambda: read_api(endpoint)[0] == 401)

    def snapshot(token):
        status, report = read_api(endpoint, token)
        assert status in (200, 503), f"unexpected health history HTTP status {status}"
        return report if status == 200 and report.get("observed_at") and not report["stale"] else None

    initial = poll(lambda: snapshot(operator))
    assert snapshot(viewer) is not None
    assert {row["process"] for row in initial["components"]} == {"unknown"}
    assert {row["functional"] for row in initial["components"]} == {"unknown"}
    assert {row["reason"] for row in initial["components"]} == {"systemd_query_failed"}
    assert initial["storage_available"]
    subprocess.run(["systemctl", "stop", agent], check=True, timeout=15)
    assert read_api(endpoint, operator)[0] == 503
    subprocess.run(["systemctl", "start", agent], check=True, timeout=15)
    resumed_pid = verify_pid()
    assert resumed_pid != first_pid

    def resumed_snapshot():
        report = snapshot(operator)
        if report and any(event["kind"] == "observation_gap" and event["reason"] == "agent_resumed" for event in report["history"]):
            return report

    resumed = poll(resumed_snapshot)
    assert resumed["storage_available"]
    assert resumed["history"][:len(before["history"])] == before["history"]
    (output / "scrape.json").write_text(json.dumps({
        "initial_pid": first_pid, "resumed_pid": resumed_pid,
        "initial_observed_at": initial["observed_at"], "resumed": resumed, "namespace": process_ns,
    }, indent=2) + "\n")
    print("PASS: authenticated Health history survived a real Node Agent service restart")


if __name__ == "__main__":
    main(*sys.argv[1:])
