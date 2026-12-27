#!/usr/bin/env python3
"""Validate, publish and roll back the P5 setup timeout in an installed test VM."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
import subprocess
import time


CONFIG = Path("/etc/luminor/sbc/opensips.cfg")
MEDIA = Path("/etc/luminor/sbc/rtpengine.conf")
RUNTIME = Path("/run/luminor-sbc-signaling/opensips.cfg")
EXECUTOR = "luminor-sbc-deploy.service"
MARKER = "# luminor-requires: b2b-setup-retention-v1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["baseline", "enabled", "rollback"])
    parser.add_argument("profile", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--seconds", type=int, default=3, help="setup timeout for the enabled revision")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 2147483647:
        parser.error("--seconds requires a positive signed 32-bit integer")
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}, "isolated guest required"
    deploy = run_path(str(Path(__file__).with_name("check-routing-v2-deploy.py")))
    call, draft, publish = (deploy[name] for name in ("call", "draft", "publish"))
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    for attempt in range(3):
        try:
            token = call("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
            break
        except deploy["UnexpectedStatus"] as error:
            if error.status != 503 or attempt == 2:
                raise
            print("API returned 503 during fixture login; retrying", flush=True)
            time.sleep(1)
    active = call("GET", "config/deployments", 200, token=token)["active"]
    profile = json.loads(args.profile.read_text())
    assert "setup_timeout_seconds" not in profile
    state_path = args.evidence / "setup-profile-state.json"
    media_hash = sha256(MEDIA.read_bytes()).hexdigest()
    enabled = args.phase == "enabled"
    if args.phase == "baseline":
        revision = draft(profile, "P5 baseline de bancada", token)
        state = {"baseline": revision, "media_sha256": media_hash}
    else:
        state = json.loads(state_path.read_text())
        assert active["id"] == state["deployment"]["id"]
        assert media_hash == state["media_sha256"]
        if enabled:
            profile["setup_timeout_seconds"] = args.seconds
            revision = draft(profile, "P5 timeout de bancada", token)
            state["enabled"] = revision
        else:
            revision = state["baseline"]

    operation = "rollback" if args.phase == "rollback" else "publish"
    applied = publish(operation, revision, active, EXECUTOR, CONFIG, token)
    assert sha256(MEDIA.read_bytes()).hexdigest() == media_hash
    assert (MARKER in CONFIG.read_text()) == enabled
    deadline = time.monotonic() + 15
    while True:
        sockets = subprocess.check_output(["ss", "-Hlun", "sport = :5060"], text=True)
        if RUNTIME.exists() and f'{profile["listener"]}:5060' in sockets:
            break
        assert time.monotonic() < deadline, "OpenSIPS did not bind the published listener"
        time.sleep(.1)
    runtime = RUNTIME.read_text()
    for entry in (MARKER, '"setup_retention", 1', '"cleanup_period", 1', f'"setup-timeout={args.seconds}"'):
        assert (entry in runtime) == enabled, entry
    state["deployment"] = applied
    state_path.write_text(json.dumps(state, indent=2) + "\n")
    (args.evidence / f"setup-profile-{args.phase}.sha256").write_text(
        f'{revision["opensips_sha256"]}  opensips.cfg\n{media_hash}  rtpengine.conf\n'
    )


if __name__ == "__main__":
    main()
