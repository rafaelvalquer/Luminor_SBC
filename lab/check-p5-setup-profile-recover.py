#!/usr/bin/env python3
"""Exercise recovery of a persisted setup-retention revision across a package downgrade."""

import argparse
import hashlib
import json
from pathlib import Path
from runpy import run_path
import subprocess


CONFIG = Path("/etc/luminor/sbc/opensips.cfg")
SIGNALING = "luminor-sbc-signaling.service"
MEDIA = "luminor-sbc-media.service"
PACKAGES = ("config", "opensips-modules", "rtpengine")
MARKER = b"# luminor-requires: b2b-setup-retention-v1\n"


def switch_packages(directory, log):
    packages = []
    for name in PACKAGES:
        matches = list(directory.glob(f"luminor-sbc-{name}_*.deb"))
        assert len(matches) == 1, name
        packages.append(matches[0])
    subprocess.run(["sha256sum", "--strict", "--quiet", "-c", "SHA256SUMS"], cwd=directory, check=True)
    with log.open("w") as output:
        subprocess.run(["dpkg", "-i", *packages], check=True, stdout=output,
                       stderr=subprocess.STDOUT, timeout=90)
    assert not subprocess.check_output(["dpkg", "--audit"], text=True).strip()
    subprocess.run(["systemctl", "daemon-reload"], check=True, timeout=15)


def run(baseline_path, evidence, legacy, supported):
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}, "isolated guest required"
    deploy = run_path(str(Path(__file__).with_name("check-routing-v2-deploy.py")))
    call = deploy["call"]
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = call("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    state = json.loads((evidence / "setup-profile-state.json").read_text())
    baseline = baseline_path.read_bytes()
    enabled = CONFIG.read_bytes()
    assert MARKER in enabled and MARKER not in baseline
    assert hashlib.sha256(baseline).hexdigest() == state["baseline"]["opensips_sha256"]
    assert hashlib.sha256(enabled).hexdigest() == state["enabled"]["opensips_sha256"]
    active = call("GET", "config/deployments", 200, token=token)["active"]
    assert active == state["deployment"]
    request = call("POST", "config/rollback", 202, {
        "revision_id": state["baseline"]["id"], "restart_authorized": True,
        "expected_active_deployment_id": active["id"],
    }, token)
    operation = request["id"]
    endpoint = f"config/deployments/{operation}"

    addresses = json.loads(subprocess.check_output(["ip", "-j", "-4", "addr", "show", "dev", "lo"]))
    prefix = next(entry["prefixlen"] for entry in addresses[0]["addr_info"] if entry["local"] == "192.168.56.20")
    address = [f"192.168.56.20/{prefix}", "dev", "lo"]
    subprocess.run(["ip", "address", "del", *address], check=True)
    try:
        interrupted = subprocess.run(["systemctl", "start", "luminor-sbc-deploy.service"], timeout=175)
        assert interrupted.returncode != 0, "deployment unexpectedly succeeded without its listener"
        assert call("GET", endpoint, 200, token=token)["status"] == "recovery_required"
    finally:
        subprocess.run(["ip", "address", "add", *address], check=True)

    backup = CONFIG.with_name(f"{CONFIG.name}.before-{operation}")
    assert backup.read_bytes() == enabled
    subprocess.run(["systemctl", "stop", SIGNALING, MEDIA], check=True, timeout=45)
    # Leave the known target artifact in place, as after a cut before compensation.
    CONFIG.write_bytes(baseline)
    switch_packages(legacy, evidence / "recovery-downgrade.log")
    unit = f"luminor-sbc-deploy-recover@{operation}.service"
    refused = subprocess.run(["systemctl", "start", unit], timeout=95)
    assert refused.returncode != 0, "incompatible runtime restored the marked backup"
    failure = subprocess.check_output(["journalctl", "--no-pager", "-u", unit, "-o", "cat"], text=True)
    assert "previous configuration requires a compatible OpenSIPS setup retention pair" in failure
    assert CONFIG.read_bytes() == baseline and backup.read_bytes() == enabled
    assert subprocess.run(["systemctl", "is-active", "--quiet", SIGNALING]).returncode != 0
    assert call("GET", endpoint, 200, token=token)["status"] == "recovery_required"

    switch_packages(supported, evidence / "recovery-return.log")
    subprocess.run(["systemctl", "start", MEDIA], check=True, timeout=45)
    subprocess.run(["systemctl", "start", unit], check=True, timeout=95)
    recovered = call("GET", endpoint, 200, token=token)
    assert recovered["status"] == "failed" and recovered["finished_at"]
    assert CONFIG.read_bytes() == enabled and backup.read_bytes() == enabled
    assert call("GET", "config/deployments", 200, token=token)["active"] == active
    summary = {
        "operation": operation, "before": "recovery_required", "after": recovered["status"],
        "active_while_refused_sha256": hashlib.sha256(baseline).hexdigest(),
        "restored_sha256": hashlib.sha256(enabled).hexdigest(),
    }
    (evidence / "setup-profile-recovery.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("legacy", type=Path)
    parser.add_argument("supported", type=Path)
    args = parser.parse_args()
    run(args.baseline, args.evidence, args.legacy, args.supported)
