#!/usr/bin/env python3
"""Exercise TLS and compare the restored Ladder from the offline P8 guests."""

import argparse
import hashlib
import json
from pathlib import Path
from runpy import run_path


LAB = Path(__file__).resolve().parent
CONFIG = Path("/etc/luminor/sbc/opensips.cfg")


def export_digest(api, token, trace_ids):
    history = {trace_id: api("GET", f"sip-traces/{trace_id}/export", 200, token=token)
               for trace_id in sorted(trace_ids)}
    data = json.dumps(history, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("baseline", "capture", "restore"))
    parser.add_argument("profile", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("pki", type=Path)
    parser.add_argument("--expected-history", type=Path)
    args = parser.parse_args()
    if (args.phase == "restore") != (args.expected_history is not None):
        parser.error("--expected-history is required only for restore")
    assert {item.name for item in Path("/sys/class/net").iterdir()} == {"lo"}

    probe = run_path(str(LAB / "verify-p4-listener-publication.py"))
    sip = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
    deploy = run_path(str(LAB / "check-routing-v2-deploy.py"))
    api, draft, publish = (deploy[key] for key in ("call", "draft", "publish"))
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = api("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    seen = probe["trace_ids"](api, token)
    start, target = probe["BASE"], probe["NEXT"]
    if args.phase == "capture":
        assert not seen
        profile = json.loads(args.profile.read_text(encoding="utf-8"))
        assert profile["listener"] == start
        revision = draft({**profile, "listener": target}, "Listener TLS do backup de bancada", token)
        active = api("GET", "config/deployments", 200, token=token)["active"]
        publish("publish", revision, active, probe["EXECUTOR"], CONFIG, token)
    elif args.phase == "restore":
        expected = json.loads(args.expected_history.read_text(encoding="utf-8"))
        assert sorted(seen) == expected["ids"]
        assert export_digest(api, token, seen) == expected["sha256"], "restored Ladder history differs"
    else:
        assert not seen, "rolled-back target must have empty Ladder history"
        target = start

    out = args.evidence / "call"
    out.mkdir()
    probe["ensure_listener"](target, out, "tls")
    probe["ensure_bind_context"](target, "tls")
    probe["capture_call"](target, out, sip["Call"], sip["WIDTH"], "tls", pki=args.pki)
    result = probe["collect_ladder"](api, token, seen, out, "tls")
    probe["ensure_ladder_directions"](result)
    current = probe["trace_ids"](api, token)
    assert seen < current and len(current - seen) == 1
    if args.phase == "restore":
        assert export_digest(api, token, seen) == expected["sha256"], "a new call changed restored history"
    history = {"ids": sorted(current), "sha256": export_digest(api, token, current)}
    (args.evidence / "ladder-history.json").write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
