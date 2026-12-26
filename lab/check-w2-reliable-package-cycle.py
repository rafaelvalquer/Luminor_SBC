#!/usr/bin/env python3
"""Verify negotiated-v2 → negotiated-v1 → negotiated-v2 on a published fixed profile."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path


LAB = Path(__file__).resolve().parent
FIXTURE = run_path(str(LAB / "check-w2-fixed-package-rollback.py"))
RUNTIME = Path("/run/luminor-sbc-signaling/opensips.cfg")


def verify_runtime(reliable):
    lines = RUNTIME.read_text().splitlines()
    for directive in ('modparam("rtp_relay", "codec_transactions", 1)',
                      'modparam("rtp_relay", "codec_deferred_reoffers", 1)'):
        assert lines.count(directive) == 1, directive
    for directive in ('modparam("b2b_entities", "passthru_prack", 1)',
                      'modparam("rtp_relay", "codec_reliable_reoffers", 1)'):
        assert lines.count(directive) == int(reliable), directive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("v1", type=Path)
    parser.add_argument("v2", type=Path)
    parser.add_argument("tones", type=Path)
    args = parser.parse_args()
    command = FIXTURE["command"]
    assert command("systemd-detect-virt", "--vm") == "qemu"
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}
    v1, v1_packages = FIXTURE["package_set"](args.v1)
    v2, v2_packages = FIXTURE["package_set"](args.v2)
    for packages, expected in ((v1_packages, "negotiated-v1"), (v2_packages, "negotiated-v2")):
        for package in packages:
            assert command("dpkg-deb", "-f", package, "X-Luminor-W2-Fixed-Codecs") == expected
    FIXTURE["installed"](v2)
    verify_runtime(True)

    api = run_path(str(LAB / "check-routing-v2-deploy.py"))["call"]
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = api("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    try:
        active = api("GET", "config/deployments", 200, token=token)["active"]
        config = FIXTURE["CONFIG"]
        baseline = sha256(config.read_bytes()).hexdigest()
        assert "# luminor-requires: fixed-transcode-policy-v1" in config.read_text().splitlines()
        handovers = []
        for reliable, version, packages in ((False, v1, v1_packages), (True, v2, v2_packages)):
            FIXTURE["switch_package_set"](version, packages)
            verify_runtime(reliable)
            assert sha256(config.read_bytes()).hexdigest() == baseline
            assert api("GET", "config/deployments", 200, token=token)["active"] == active
            handovers.append({"version": version, "reliable": reliable,
                              "media": FIXTURE["call_fixed"](args.tones)})
        print(json.dumps({"deployment": active["id"], "config_sha256": baseline,
                          "transitions": handovers, "sessions_remaining": 0}))
    finally:
        api("POST", "auth/logout", 204, token=token)


if __name__ == "__main__":
    main()
