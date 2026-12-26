#!/usr/bin/env python3
"""Exercise persisted revisions and their SIP/RTP effects on the installed defer7 guest."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import copy
import json
from pathlib import Path
import re
from runpy import run_path
import subprocess
import sys
import time


LAB = Path(__file__).resolve().parent
CONFIG = Path("/etc/luminor/sbc/opensips.cfg")
EXECUTOR = "luminor-sbc-deploy.service"
DEPLOY = run_path(str(LAB / "check-routing-v2-deploy.py"))
SIP = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))


def call_with_media(address, expected_a, expected_b, during=None):
    with ExitStack() as stack:
        call = SIP["Call"](stack, endpoints=("192.168.56.10", address))
        caller = call.legs[0]
        caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
        invite = call.setup()
        assert invite.start == f"INVITE sip:{expected_b}@{address}:5060 SIP/2.0", invite.start
        assert re.search(rf"<sip:{expected_a}@", invite.fields["from"]), "unexpected caller number"
        call.sample("before")
        if during:
            with ThreadPoolExecutor(max_workers=1) as pool:
                job = pool.submit(during)
                windows = 0
                while not job.done():
                    windows += 1
                    call.sample(f"during-{windows}")
                job.result()
                assert windows, "no media samples while the invalid revision was being rejected"
        call.sample("after")
        assert all(hits == [SIP["WIDTH"]] * 2 for hits in call.received.values()), call.received
        call.hangup()
        deadline = time.monotonic() + 40
        while SIP["request"]("list")["calls"]:
            assert time.monotonic() < deadline, "RTPengine kept a session past terminal retention"
            time.sleep(.25)
    print(json.dumps({"address": address, "a": expected_a, "b": expected_b,
                      "rtp": call.received, "rtcp_bidirectional": True, "sessions_after": 0}), flush=True)


def login(password):
    deadline = time.monotonic() + 30
    while True:
        try:
            return DEPLOY["call"]("POST", "auth/login", 200, {
                "username": "admin", "password": password,
            })["access_token"]
        except DEPLOY["UnexpectedStatus"] as error:
            if error.status != 503 or time.monotonic() >= deadline:
                raise
            time.sleep(1)


def exercise(profile):
    assert Path("/proc/1/comm").read_text().strip() == "systemd"
    assert Path("/sys/class/dmi/id/sys_vendor").read_text().strip() == "QEMU"
    assert {entry.name for entry in Path("/sys/class/net").iterdir()} == {"lo"}
    for family in ("-4", "-6"):
        assert not subprocess.check_output(["ip", family, "route", "show", "default"])
    assert profile["observability"]["routing_journal_format"] == "r2"
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    api = DEPLOY["call"]
    token = login(password)
    try:
        previous = api("GET", "config/deployments", 200, token=token)["active"]
        base = DEPLOY["draft"](profile, "defer7: P7 r2 baseline", token)
        active = DEPLOY["publish"]("publish", base, previous, EXECUTOR, CONFIG, token)
        candidate = DEPLOY["ere_profile"](profile)
        invalid = copy.deepcopy(candidate)
        invalid["routing_v2"]["routes"][0]["b"]["filter"]["pattern"] = "^(7000$"

        def reject():
            DEPLOY["reject_invalid_draft"](invalid, "defer7: ERE inválida",
                                         "routing_v2.routes[0].b.filter.pattern", active, token, CONFIG)

        call_with_media("192.168.56.30", "6000", "7000", reject)
        desired = DEPLOY["draft"](candidate, "defer7: ERE válida", token)
        simulation = api("POST", "routing/simulate-v2", 200, {
            "revision_id": desired["id"], "inbound": "pbx", "number_a": "6000", "number_b": "7000",
        }, token)["decision"]
        assert simulation["artifact_sha256"] == desired["opensips_sha256"], simulation
        assert simulation["profile_sha256"] == desired["profile_sha256"], simulation
        assert [(item["a"], item["b"], item["uri"]) for item in simulation["attempts"]] == [
            ("6100", "97000", "sip:97000@192.168.56.31:5060")], simulation
        applied = DEPLOY["publish"]("publish", desired, active, EXECUTOR, CONFIG, token)
        call_with_media("192.168.56.31", "6100", "97000")
        api("POST", "config/rollback", 409, {
            "revision_id": base["id"], "restart_authorized": True,
            "expected_active_deployment_id": active["id"],
        }, token)
        assert api("GET", "config/deployments", 200, token=token) == {"active": applied, "latest": applied}
        DEPLOY["publish"]("rollback", base, applied, EXECUTOR, CONFIG, token)
        call_with_media("192.168.56.30", "6000", "7000")
        print("DEFER7_CONFIG_PUBLICATION=PASS", flush=True)
    finally:
        api("POST", "auth/logout", 204, token=token)


if __name__ == "__main__":
    exercise(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
