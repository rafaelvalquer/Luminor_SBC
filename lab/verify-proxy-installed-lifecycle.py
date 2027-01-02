"""Exercise publication, live observation and rollback in a Debian QEMU snapshot."""

import json
import os
from pathlib import Path
from runpy import run_path
import signal
import subprocess
import sys
import time

lab = Path(__file__).parent
deploy = run_path(str(lab / "check-routing-v2-deploy.py"))
api = deploy["call"]
assert Path("/proc/1/comm").read_text().strip() == "systemd"
assert Path("/sys/class/dmi/id/sys_vendor").read_text().strip() == "QEMU"
assert {item.name for item in Path("/sys/class/net").iterdir()} == {"lo"}
assert not subprocess.check_output(["ip", "route", "show", "default"])

profile = json.loads(Path(sys.argv[1]).read_text())
profile["egress_proxy_pools"] = {"provider": {
    "interval": 1, "endpoints": [
        {"address": "192.168.56.31", "port": 5060},
        {"address": "192.168.56.32", "port": 5060},
    ],
}}
first_proxy = int(sys.argv[2])
password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
token = api("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
config = Path("/etc/luminor/sbc/opensips.cfg")
executor = "luminor-sbc-deploy.service"


def wait_for_pool(revision, states):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        result = api("GET", "config/egress-proxy-health", 200, token=token)
        if result["revision_id"] == revision and result["pools"]:
            pool, = result["pools"]
            assert pool["trunk"] == "provider", result
            if [row["state"] for row in pool["endpoints"]] == states:
                print(json.dumps(result), flush=True)
                return
        time.sleep(.3)
    raise AssertionError(f"expected {states} on revision {revision}, got {result}")


try:
    active = api("GET", "config/deployments", 200, token=token)["active"]
    assert active["revision_id"] == 1
    base = api("GET", "config/versions/1", 200, token=token)
    before = api("GET", "config/egress-proxy-health", 200, token=token)
    assert before == {"revision_id": 1, "pools": []}, before
    candidate = deploy["draft"](profile, "SIP egress proxy pool", token)
    simulated = api("POST", "routing/simulate-v2", 200, {"revision_id": candidate["id"],
                     "inbound": "incoming", "number_a": "6000", "number_b": "7100"}, token)["decision"]
    attempt, = simulated["attempts"]
    assert (attempt["outbound"], attempt["a"], attempt["b"], attempt["next_hop_policy"]) == (
        "provider", "6001", "97100", "active_egress_proxy_pool"), attempt
    assert simulated["artifact_sha256"] == candidate["opensips_sha256"], simulated
    applied = deploy["publish"]("publish", candidate, active, executor, config, token)
    wait_for_pool(candidate["id"], ["up", "up"])
    os.kill(first_proxy, signal.SIGTERM)
    wait_for_pool(candidate["id"], ["down", "up"])
    deploy["publish"]("rollback", base, applied, executor, config, token)
    after = api("GET", "config/egress-proxy-health", 200, token=token)
    assert after == before, after
    print("NAP_PROXY_INSTALLED_PUBLICATION=PASS", flush=True)
finally:
    api("POST", "auth/logout", 204, token=token)
