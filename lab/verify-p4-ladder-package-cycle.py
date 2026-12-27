#!/usr/bin/env python3
"""Verify coordinated Ladder package changes in a disposable Debian 13 QEMU guest."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from runpy import run_path
import subprocess
import time


LAB = Path(__file__).resolve().parent
PACKAGES = {
    "modules.deb": "luminor-sbc-opensips-modules", "rtpengine.deb": "luminor-sbc-rtpengine",
    "config.deb": "luminor-sbc-config", "collector.deb": "luminor-sbc-sip-trace",
}
MEDIA_UNIT = "luminor-sbc-media.service"
STORAGE = Path("/var/lib/luminor-observability")
SEED_ENV = Path("/etc/luminor/sbc/observability-compiler.env")
W2_ENV = Path("/etc/luminor/sbc/rtcp-w2.env")
MARKER = Path("/run/luminor-sbc-sip-trace/listener-context")
METRICS = "/run/luminor-cdr-metrics/metrics.sock"


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def installed_version(package):
    return output("dpkg-query", "-W", "-f=${Version}", package)


def verified_inputs(root):
    assert {line.split()[1] for line in (root / "SHA256SUMS").read_text().splitlines()} == {
        f"{phase}/{file}" for phase in ("legacy", "candidate") for file in PACKAGES
    } | {"install-telemetry.sh"}
    subprocess.run(["sha256sum", "--check", "--strict", "--quiet", "SHA256SUMS"], cwd=root, check=True)
    versions = {}
    for phase in ("legacy", "candidate"):
        versions[phase] = {}
        for file, package in PACKAGES.items():
            path = root / phase / file
            assert output("dpkg-deb", "-f", path, "Package") == package
            versions[phase][package] = output("dpkg-deb", "-f", path, "Version")
    for package in PACKAGES.values():
        assert installed_version(package) == versions["legacy"][package]
        subprocess.run(["dpkg", "--compare-versions", versions["candidate"][package], "gt",
                        versions["legacy"][package]], check=True)
    for release in versions.values():
        assert len({release[PACKAGES[file]] for file in ("modules.deb", "rtpengine.deb", "config.deb")}) == 1
    return versions


def main_pid(unit):
    return int(output("systemctl", "show", "--property=MainPID", "--value", unit))


def drain_journals(stage):
    expected = {
        "luminor_sbc_cdr_journal_pending_bytes 0", "luminor_sbc_cdr_spool_pending_events 0",
        "luminor_sbc_routing_trace_journal_pending_bytes 0", "luminor_sbc_routing_trace_spool_pending_events 0",
        "luminor_sbc_cdr_journal_replay_up 1", "luminor_sbc_routing_trace_journal_replay_up 1",
        "luminor_sbc_routing_trace_delivery_replay_up 1",
    }
    deadline = time.monotonic() + 15
    while True:
        metrics = [output("curl", "--unix-socket", METRICS, "--max-time", "1", "-fs", f"http://localhost/{path}")
                   for path in ("metrics", "routing/metrics")]
        samples = {line for text in metrics for line in text.splitlines() if not line.startswith("#")}
        if expected <= samples:
            (stage / "drained.txt").write_text("\n".join(sorted(expected)) + "\n")
            return
        assert time.monotonic() < deadline, expected - samples
        time.sleep(.2)


def history_hashes(api, token, identities):
    return {key: hashlib.sha256(json.dumps(api("GET", f"sip-traces/{key}/export", 200, token=token),
                                           sort_keys=True).encode()).hexdigest() for key in sorted(identities)}


def apply_packages(ladder, root, phase, versions, stage, seed, capture_id, transport):
    signaling, collector = ladder["SIGNALING_UNIT"], ladder["COLLECTOR_UNIT"]
    old_pid = main_pid(collector)
    subprocess.run(["systemctl", "stop", signaling, collector], check=True, timeout=45)
    subprocess.run(["systemctl", "stop", MEDIA_UNIT], check=True, timeout=45)
    assert main_pid(signaling) == main_pid(collector) == main_pid(MEDIA_UNIT) == 0 and not MARKER.exists()
    with (stage / "packages.log").open("w") as log:
        subprocess.run(["dpkg", "--install", *(root / phase / file for file in PACKAGES)],
                       stdout=log, stderr=subprocess.STDOUT, check=True, timeout=60)
    assert not output("dpkg", "--audit")
    assert {package: installed_version(package) for package in PACKAGES.values()} == versions[phase]
    with (stage / "telemetry.log").open("w") as log:
        subprocess.run(["bash", root / "install-telemetry.sh", "fixture-node", f"{ladder['NEXT']}:5060",
                        "1", STORAGE, seed, capture_id, "--rtcp-w2-deferred"], stdout=log,
                       stderr=subprocess.STDOUT, check=True, timeout=90)
    new_pid = main_pid(collector)
    assert new_pid > 0 and new_pid != old_pid and main_pid(signaling) == 0
    if phase == "candidate":
        assert MARKER.read_text() == f"b1 {new_pid}\n"
    else:
        assert not MARKER.exists()
    subprocess.run(["systemctl", "start", signaling], check=True, timeout=45)
    assert main_pid(MEDIA_UNIT) > 0
    ladder["ensure_listener"](ladder["NEXT"], stage, transport)
    if phase == "candidate":
        ladder["ensure_bind_context"](ladder["NEXT"], transport)
    else:
        assert ":b1:" not in ladder["RUNTIME"].read_text()
    (stage / "packages.json").write_text(json.dumps({"versions": versions[phase], "collector_pid": new_pid,
                                                     "media_pid": main_pid(MEDIA_UNIT)}) + "\n")


def ensure_cycle_directions(ladder, result, phase, transport):
    if phase is None:
        assert result["partial"] and result["directions"] == {"unknown": 10}, result
    elif phase == "legacy" and transport == "tcp":
        # The old collector matches the listening port exactly. Only the
        # ingress uses that port, while the egress uses an ephemeral port.
        expected = Counter()
        for (leg, direction, method, status), count in ladder["EXPECTED_LADDER"].items():
            key = (leg, direction, method, status) if leg == "ingress" else (None, "unknown", method, status)
            expected[key] += count
        observed = Counter((None if row["direction"] == "unknown" else row["leg"],
                            row["direction"], row["method"], row["status"]) for row in result["messages"])
        assert result["partial"] and observed == expected, result
    else:
        ladder["ensure_ladder_directions"](result)


def run(profile_path, root, out, capture_id, transport):
    assert output("systemd-detect-virt", "--vm") == "qemu"
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}
    assert output("ip", "route", "show", "table", "all", "default") == ""
    assert output("ip", "-6", "route", "show", "table", "all", "default") == ""
    assert "VERSION_ID=13" in Path("/etc/os-release").read_text().replace('"', "").splitlines()
    capture_setting = f"LUMINOR_RTCP_CAPTURE_ID={capture_id}"
    assert capture_setting in W2_ENV.read_text().splitlines(), "--capture-id must match the installed RTCP W2 identity"
    versions = verified_inputs(root)
    seed, = [line.split("=", 1)[1] for line in SEED_ENV.read_text().splitlines()
             if line.startswith("LUMINOR_OBSERVABILITY_GENERATION=")]
    ladder = run_path(str(LAB / "verify-p4-listener-publication.py"))
    sip = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
    deploy = run_path(str(LAB / "check-routing-v2-deploy.py"))
    api, draft, publish = (deploy[key] for key in ("call", "draft", "publish"))
    profile = json.loads(profile_path.read_text())
    assert profile["listener"] == ladder["BASE"] and "pbx" in profile["observability"]["sip_ladder_trunks"]
    if transport == "tcp":
        for trunk in profile["trunks"]:
            trunk["transport"] = transport
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = api("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    try:
        media = ladder["MEDIA"].read_bytes()
        original = api("GET", "config/deployments", 200, token=token)["active"]
        revision = draft({**profile, "listener": ladder["NEXT"]}, "Listener ativo durante troca de pacotes", token)
        active = publish("publish", revision, original, ladder["EXECUTOR"], ladder["INSTALLED"], token)
        saved = ladder["INSTALLED"].read_bytes()
        known = ladder["trace_ids"](api, token)
        history = history_hashes(api, token, known)
        for name, phase in (("legacy-control", None), ("upgraded", "candidate"),
                            ("downgraded", "legacy"), ("returned", "candidate")):
            stage = out / name
            stage.mkdir()
            if phase:
                apply_packages(ladder, root, phase, versions, stage, seed, capture_id, transport)
            else:
                assert not MARKER.exists()
                ladder["ensure_listener"](ladder["NEXT"], stage, transport)
            assert ladder["INSTALLED"].read_bytes() == saved and ladder["MEDIA"].read_bytes() == media
            assert api("GET", "config/deployments", 200, token=token)["active"] == active
            assert ladder["trace_ids"](api, token) == known, "existing trace history changed during package swap"
            assert history_hashes(api, token, known) == history, "existing trace exports changed during package swap"
            ladder["capture_call"](ladder["NEXT"], stage, sip["Call"], sip["WIDTH"], transport)
            result = ladder["collect_ladder"](api, token, known, stage)
            ensure_cycle_directions(ladder, result, phase, transport)
            drain_journals(stage)
            traces = ladder["trace_ids"](api, token)
            assert traces > known and len(traces) == len(known) + 1
            known = traces
            history = history_hashes(api, token, known)
            (stage / "history.json").write_text(json.dumps(history, indent=2) + "\n")
        (out / "ladder-cycle.json").write_text(json.dumps({"active_listener": ladder["NEXT"],
                                                           "transport": transport,
                                                           "active_deployment_id": active["id"],
                                                           "saved_sha256": hashlib.sha256(saved).hexdigest(),
                                                           "media_sha256": hashlib.sha256(media).hexdigest(),
                                                           "trace_count": len(known)}, indent=2) + "\n")
        print("P4_LADDER_PACKAGE_CYCLE=PASS", flush=True)
    finally:
        api("POST", "auth/logout", 204, token=token)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("packages", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--capture-id", required=True)
    parser.add_argument("--transport", choices=("udp", "tcp"), default="udp")
    args = parser.parse_args()
    run(args.profile, args.packages.resolve(strict=True), args.output, args.capture_id, args.transport)
