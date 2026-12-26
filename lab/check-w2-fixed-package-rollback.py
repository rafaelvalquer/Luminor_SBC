#!/usr/bin/env python3
"""Exercise API rollback and the coordinated W2 package transition in the offline QEMU fixture."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import copy
from hashlib import sha256
import json
from pathlib import Path
from queue import Queue
from runpy import run_path
import subprocess
import time


LAB = Path(__file__).resolve().parent
CONFIG = Path("/etc/luminor/sbc/opensips.cfg")
EXECUTOR = "luminor-sbc-deploy.service"
COHORT = ("config", "opensips-modules", "rtpengine")
SIGNALING = "luminor-sbc-signaling.service"
MEDIA = "luminor-sbc-media.service"
NG = run_path(str(LAB / "check-transcode-profile-sip.py"))
SIP = NG["SIP"]


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def package_set(directory):
    packages = []
    versions = set()
    for member in COHORT:
        name = f"luminor-sbc-{member}"
        package, = directory.glob(f"{name}_*.deb")
        assert command("dpkg-deb", "-f", package, "Package") == name
        versions.add(command("dpkg-deb", "-f", package, "Version"))
        packages.append(package)
    version, = versions
    assert version.endswith("+w2deferred1")
    return version, packages


def installed(version):
    for member in COHORT:
        actual = command("dpkg-query", "-W", "-f=${db:Status-Status} ${db:Status-Eflag} ${Version}",
                         f"luminor-sbc-{member}")
        assert actual == f"installed ok {version}", (member, actual)
    subprocess.run(["/usr/lib/luminor/sbc/verify-w2-deferred-runtime.sh"], check=True)
    assert not command("dpkg", "--audit")


def switch_package_set(version, packages):
    SIP["wait_empty_media"]()
    subprocess.run(["systemctl", "stop", SIGNALING, MEDIA], check=True)
    subprocess.run(["dpkg", "-i", *packages], check=True)
    installed(version)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "start", MEDIA, SIGNALING], check=True)
    listener = "{}:{}".format(*SIP["SBC"])
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        assert command("systemctl", "is-active", MEDIA, SIGNALING).splitlines() == ["active", "active"]
        sockets = command("ss", "-H", "-lun", "sport = :5060").splitlines()
        if any(row.split()[3] == listener for row in sockets):
            return
        time.sleep(.15)
    raise RuntimeError(f"OpenSIPS did not bind {listener} after selecting {version}")


def call_bridge(phase, while_active=None):
    with ExitStack() as stack:
        call = SIP["Call"](stack)
        caller = call.legs[0]
        caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
        call.setup()
        call.sample(f"{phase}-before")
        if while_active is not None:
            with ThreadPoolExecutor(max_workers=1) as runner:
                pending = runner.submit(while_active)
                index = 0
                while not pending.done():
                    call.sample(f"{phase}-during-{index}")
                    index += 1
                pending.result()
                assert index > 0
        call.sample(f"{phase}-after")
        call.finish()
        assert all(value == [SIP["WIDTH"]] * 2 for value in call.received.values())
        return call.received


def call_fixed(tone_dir):
    with ExitStack() as stack:
        call, _ = NG["endpoints"](stack, 8, False)
        NG["establish"](call, 8)
        media = [(tone_dir / f"input.{codec}").read_bytes() for codec in ("alaw", "g729")]
        results = []
        for index in range(2):
            result = NG["NG"]["transmit"]([leg.rtp for leg in call.legs], [leg.relay_port for leg in call.legs],
                                          media, Queue(), offset=40 * index, frames=40,
                                          payload_types=(8, 18), frame_lengths=(160, 20))
            assert all(leg["packets"] >= 38 and not leg["unexpected"] and not leg["discontinuities"]
                       for leg in result), result
            results.append(result)
            if index == 0:
                NG["reoffer"](call, 0, (8, 18))
        call.finish()
        return results


def exercise(args):
    # The fixture mounts and checks both immutable inputs before entering this driver.
    assert command("systemd-detect-virt", "--vm") == "qemu"
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}
    old_version, old_packages = package_set(args.legacy)
    new_version, new_packages = package_set(args.candidate)
    subprocess.run(["dpkg", "--compare-versions", old_version, "lt", new_version], check=True)
    installed(new_version)

    deploy = run_path(str(LAB / "check-routing-v2-deploy.py"))
    api = deploy["call"]
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = api("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    try:
        state = api("GET", "config/deployments", 200, token=token)
        baseline = json.loads(args.profile.read_bytes())
        baseline_rev = deploy["draft"](baseline, "Revisão compatível com o par W2 anterior", token)
        baseline_active = deploy["publish"]("publish", baseline_rev, state["active"], EXECUTOR, CONFIG, token)
        bridge_before = call_bridge("baseline")

        fixed = copy.deepcopy(baseline)
        fixed.setdefault("media_profiles", {})["rollback_w2_fixed"] = {
            "caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMA"],
            "telephone_event": False, "transcode_to": "G729",
        }
        route, = [route for route in fixed["routes"] if route["number"] == "7000" and route["inbound"] == "pbx"]
        route["media_profile"] = "rollback_w2_fixed"
        fixed_rev = deploy["draft"](fixed, "Conversão fixa para a prova de rollback", token)
        fixed_active = deploy["publish"]("publish", fixed_rev, baseline_active, EXECUTOR, CONFIG, token)
        fixed_before = call_fixed(args.tones)

        rollback = deploy["publish"]("rollback", baseline_rev, fixed_active, EXECUTOR, CONFIG, token)
        bridge_rollback = call_bridge("rollback")
        switch_package_set(old_version, old_packages)
        assert sha256(CONFIG.read_bytes()).hexdigest() == baseline_rev["opensips_sha256"]
        signal_pid = command("systemctl", "show", "-p", "MainPID", "--value", SIGNALING)
        media_pid = command("systemctl", "show", "-p", "MainPID", "--value", MEDIA)

        def reject_fixed():
            revision = api("POST", "config/drafts", 201, {"profile": fixed, "description": "Perfil incompatível com par legado"}, token)
            denied = api("POST", "config/validate", 422, {"revision_id": revision["id"]}, token)
            assert denied["result"] == "rejected", denied
            api("POST", "config/publish", 409, {
                "revision_id": revision["id"], "expected_active_deployment_id": rollback["id"],
                "restart_authorized": True,
            }, token)
            assert api("GET", "config/deployments", 200, token=token) == {"active": rollback, "latest": rollback}

        bridge_legacy = call_bridge("legacy", reject_fixed)
        assert command("systemctl", "show", "-p", "MainPID", "--value", SIGNALING) == signal_pid
        assert command("systemctl", "show", "-p", "MainPID", "--value", MEDIA) == media_pid
        assert sha256(CONFIG.read_bytes()).hexdigest() == baseline_rev["opensips_sha256"]

        switch_package_set(new_version, new_packages)
        assert sha256(CONFIG.read_bytes()).hexdigest() == baseline_rev["opensips_sha256"]
        assert api("GET", "config/deployments", 200, token=token)["active"] == rollback
        restored_rev = deploy["draft"](fixed, "Conversão fixa após retorno ao par habilitado", token)
        assert restored_rev["opensips_sha256"] == fixed_rev["opensips_sha256"]
        restored = deploy["publish"]("publish", restored_rev, rollback, EXECUTOR, CONFIG, token)
        fixed_after = call_fixed(args.tones)
        SIP["wait_empty_media"]()
        summary = {
            "legacy": old_version, "candidate": new_version,
            "baseline_deployment": baseline_active["id"], "fixed_deployment": fixed_active["id"],
            "rollback_deployment": rollback["id"], "restored_deployment": restored["id"],
            "baseline_sha256": baseline_rev["opensips_sha256"], "fixed_sha256": fixed_rev["opensips_sha256"],
            "legacy_validate_http": 422, "legacy_publish_http": 409, "legacy_engines_preserved": True,
            "bridge": {**bridge_before, **bridge_rollback, **bridge_legacy},
            "fixed_before": fixed_before, "fixed_after": fixed_after, "ng_sessions_remaining": 0,
        }
        args.evidence.write_text(json.dumps(summary, indent=2) + "\n")
        print("W2_FIXED_PACKAGE_ROLLBACK=PASS")
    finally:
        api("POST", "auth/logout", 204, token=token)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("legacy", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("tones", type=Path)
    parser.add_argument("evidence", type=Path)
    exercise(parser.parse_args())
