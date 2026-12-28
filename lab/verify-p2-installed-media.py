#!/usr/bin/env python3
"""Check Bridge and fixed transcoding after managed publication in offline Debian."""

import argparse
from contextlib import ExitStack
import copy
import json
from pathlib import Path
from runpy import run_path
import subprocess


LAB = Path(__file__).resolve().parent
CONFIG = Path("/etc/luminor/sbc/opensips.cfg")
FIXED = run_path(str(LAB / "check-transcode-profile-sip.py"))
SIP = FIXED["SIP"]
RELIABLE = run_path(str(LAB / "check-p2-fixed-reliable-final.py"))


def bridge():
    result = {}
    for codec, number, egress in (("PCMA", 7000, "192.168.56.30"), ("PCMU", 7001, "192.168.56.31")):
        with ExitStack() as stack:
            call = SIP["Call"](stack, endpoints=("192.168.56.10", egress))
            caller = call.legs[0]
            caller.uri = caller.uri.replace("7000@", f"{number}@")
            caller.destination = f"<{caller.uri}>"
            caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
            call.setup(codec)
            call.sample(codec)
            assert call.received[codec] == [SIP["WIDTH"], SIP["WIDTH"]]
            call.finish()
            result[codec] = call.received[codec]
    return result


def fixed_profile(baseline):
    profile = copy.deepcopy(baseline)
    for route in profile["routes"]:
        if route["number"] not in ("7000", "7001"):
            continue
        codec = "PCMA" if route["number"] == "7000" else "PCMU"
        name = f"fixed_{codec.lower()}"
        profile.setdefault("media_profiles", {})[name] = {
            "caller": "rtp", "callee": "rtp", "allowed_codecs": [codec],
            "telephone_event": False, "transcode_to": "G729",
        }
        route["media_profile"] = name
    return profile


def transcode(tones, out, *, min_spacing=False):
    result = []
    for law, retry in ((8, False), (0, False), (8, True)):
        phase = out / f"fixed-{law}-{int(retry)}"
        phase.mkdir()
        with ExitStack() as stack:
            call, primary = FIXED["endpoints"](stack, law, retry)
            FIXED["establish"](call, law, primary=primary)
            exchanges = [FIXED["verify_audio"](call, law, tones, phase, offset=0, min_spacing=min_spacing)]
            for side in (0, 1):
                FIXED["reoffer"](call, side, (law, 18))
                exchanges.append(FIXED["verify_audio"](call, law, tones, phase, offset=225 * (side + 1),
                                                        min_spacing=min_spacing))
            call.finish()
        result.append({"law": law, "retry": retry, "audio": exchanges})

    # Exercise both offerers and both laws when the reliable final crosses PRACK.
    reliable = [RELIABLE["probe"](law, side, True, tones, min_spacing=min_spacing)
                for law in (8, 0) for side in (0, 1)]
    with ExitStack() as stack:
        call, _ = FIXED["endpoints"](stack, 8, False)
        FIXED["establish"](call, 8)
        negative = RELIABLE["reject"](call, 8, 0, "without-provisional")
    return {"fixed": result, "reliable": reliable, "negative": negative}


def execute(profile_path, tones, out, *, min_spacing=False):
    assert subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip() == "qemu"
    assert {entry.name for entry in Path("/sys/class/net").iterdir()} == {"lo"}
    deploy = run_path(str(LAB / "check-routing-v2-deploy.py"))
    api, draft, publish = (deploy[key] for key in ("call", "draft", "publish"))
    token = api("POST", "auth/login", 200, {
        "username": "admin",
        "password": Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip(),
    })["access_token"]
    baseline = json.loads(profile_path.read_text())
    initial = draft(baseline, "P2 bancada: ponte G.711", token)
    fixed = draft(fixed_profile(baseline), "P2 bancada: conversão fixa G.729", token)
    executor = "luminor-sbc-deploy.service"
    active = api("GET", "config/deployments", 200, token=token)["active"]
    media = CONFIG.with_name("rtpengine.conf")
    original_media = media.read_bytes()

    active = publish("publish", initial, active, executor, CONFIG, token)
    result = {"bridge_before": bridge()}
    active = publish("publish", fixed, active, executor, CONFIG, token)
    result.update(transcode(tones, out, min_spacing=min_spacing))
    publish("rollback", initial, active, executor, CONFIG, token)
    result["bridge_after"] = bridge()
    assert result["bridge_after"] == result["bridge_before"]
    assert media.read_bytes() == original_media
    (out / "media-result.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("tones", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--min-spacing", action="store_true", help="wait at least 20 ms between RTP sends")
    args = parser.parse_args()
    execute(args.profile, args.tones, args.evidence, min_spacing=args.min_spacing)
