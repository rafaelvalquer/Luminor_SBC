"""Verify trusted P-Asserted-Identity as a calling number with real SIP Digest."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
import subprocess

from test_routing_plan_v2 import number_filter, route


FROM = run_path(str(Path(__file__).with_name("verify-trunk-egress-from.py")))
HOLD, SIP, SUPPORT, MUX, SECRET = (FROM[name] for name in ("HOLD", "SIP", "SUPPORT", "MUX", "SIP_SECRET"))
ORIGINAL = "6000"
ASSERTED = "+55116100"


def authenticated_invite(caller, callee, identity_headers, *, offer=None):
    if offer is None:
        offer = caller.sdp("sendrecv")
    cseq, branch = caller.send_request("INVITE", body=offer, headers=identity_headers)
    original_to = caller.destination
    for password in (SECRET + "invalid", SECRET):
        challenge = SIP["expect"](caller.sip, "SIP/2.0", status=407, call_id=caller.call_id, cseq=f"{cseq} INVITE")
        assert not select.select([callee.sip], [], [], 0.1)[0]
        caller.destination = challenge.fields["to"]
        caller.send_request("ACK", cseq=cseq, branch=branch)
        caller.destination = original_to
        auth = FROM["DIGEST"](challenge.header, password, caller.uri).strip()
        cseq, branch = caller.send_request("INVITE", body=offer, headers=(*identity_headers, auth))
    return cseq, branch


def verify(stack, identity_headers, expected=ASSERTED, *, rejected=None, original=ORIGINAL):
    call = SIP["Call"](stack)
    caller, callee = call.legs
    original_uri = f"sip:{original}@{caller.address}"
    caller.origin = f"<{original_uri}>;tag={caller.local_tag}"
    cseq, branch = authenticated_invite(caller, callee, identity_headers)
    if rejected:
        final = SIP["expect"](caller.sip, "SIP/2.0", status=rejected, call_id=caller.call_id, cseq=f"{cseq} INVITE")
        caller.destination = final.fields["to"]
        caller.send_request("ACK", cseq=cseq, branch=branch)
        assert not select.select([callee.sip], [], [], 0.1)[0]
        SIP["wait_empty_media"]()
        return
    invite = SIP["forwarded_invite"](caller, callee)
    emitted = f"sip:{expected}@{SIP['SBC'][0]}"
    outbound_tag = FROM["verify_identity"](invite, emitted)
    assert "p-asserted-identity" not in invite.fields
    assert "proxy-authorization" not in invite.fields
    assert invite.fields["x-sbc-pai-test"] == "preserved"
    MUX["set_callee_dialog"](callee, invite)
    callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"))
    final = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} INVITE")
    FROM["verify_identity"](final, original_uri, caller.local_tag)
    caller.destination = final.fields["to"]
    caller.uri = SIP["contact"](final.fields)
    caller.send_request("ACK", cseq=cseq)
    ack = SIP["expect"](callee.sip, "ACK", call_id=callee.call_id, cseq=invite.fields["cseq"].replace("INVITE", "ACK"))
    FROM["verify_identity"](ack, emitted, outbound_tag)
    cseq, _ = caller.send_request("BYE")
    bye = SIP["expect"](callee.sip, "BYE", call_id=callee.call_id)
    FROM["verify_identity"](bye, emitted, outbound_tag)
    callee.send_reply(bye, "200 OK")
    response = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} BYE")
    FROM["verify_identity"](response, original_uri, caller.local_tag)
    SIP["wait_empty_media"]()


def compile_profile(out, modules, mode):
    config, _ = MUX["compile_profile"](out, modules, False, None, False)
    profile_file = out / "profile.json"
    profile = json.loads(profile_file.read_text(encoding="utf-8"))
    profile["trunks"][0].update(
        caller_id={"allowed": [ORIGINAL, ASSERTED]},
        digest={"username": "pbx", "realm": "pai-fixture", "secret_env": "LUMINOR_SIP_FIXTURE_PASSWORD"},
        trust_asserted_identity=mode != "off",
    )
    if mode == "replacement":
        profile["trunks"][0]["caller_id"]["replacement"] = ORIGINAL
    if mode == "v2":
        del profile["routes"]
        profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
        profile["routing_v2"] = {"routes": [route(
            inbound="incoming", target={"trunk": "provider"}, a=number_filter("exact", source="original", value=ASSERTED),
        )]}
    profile["header_rules"] = [{
        "name": "pai-observation", "priority": 1, "direction": "outbound", "message": "request",
        "method": "INVITE", "inbound": "incoming", "prefix": "7000", "header": "X-SBC-PAI-Test",
        "operation": "add", "value": "preserved", "enabled": True,
    }]
    profile_file.write_text(json.dumps(profile), encoding="utf-8")
    compiled = out / "compiled.cfg"
    subprocess.run(["python3", "-B", HOLD["COMPILER"], profile_file, "--out", compiled], check=True)
    config.write_text(f'mpath="{modules.rstrip("/")}/"\n' + compiled.read_text(encoding="utf-8"), encoding="utf-8")
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    for component in ("opensips", "modules", "rtpengine"):
        parser.add_argument("--" + component, required=True)
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    os.environ["LUMINOR_SIP_FIXTURE_PASSWORD"] = SECRET
    SIP["expect"].__globals__["Message"] = FROM["RawMessage"]
    for ip in (*SIP["ENDPOINTS"], SIP["SBC"][0]):
        subprocess.run(["ip", "addr", "add", f"{ip}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    sip_pai = f"P-Asserted-Identity: <sip:{ASSERTED}@peer.example>"
    cases = {
        "off": [("opt-out", (sip_pai,), {"expected": ORIGINAL})],
        "on": [
            ("fallback-from", (), {"expected": ORIGINAL}),
            ("sip", (sip_pai,), {}),
            ("tel", (f"P-Asserted-Identity: <tel:{ASSERTED}>",), {}),
            ("unlisted-pai", ("P-Asserted-Identity: <sip:6199@peer.example>",), {"rejected": 403}),
            ("unlisted-from", (sip_pai,), {"rejected": 403, "original": "6199"}),
            ("duplicate", (sip_pai, sip_pai), {"rejected": 400}),
            ("list", (sip_pai + f", <tel:{ASSERTED}>",), {"rejected": 400}),
            ("privacy", (sip_pai, "Privacy: id"), {"rejected": 500}),
        ],
        "replacement": [("explicit-replacement", (sip_pai,), {"expected": ORIGINAL})],
        "v2": [("v2-route-from-pai", (sip_pai,), {}), ("v2-no-match-on-from", (), {"rejected": 404})],
    }
    with ExitStack() as runtime:
        media = SUPPORT["start"](runtime, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SIP['SBC'][0]}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        for mode, scenarios in cases.items():
            out = args.out / mode
            out.mkdir()
            config = compile_profile(out, args.modules, mode)
            with ExitStack() as stack:
                sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], out / "sip.log")
                HOLD["wait_for_sip"](sip)
                for name, headers, settings in scenarios:
                    with ExitStack() as call:
                        verify(call, headers, **settings)
                    print(json.dumps({"case": name, "status": settings.get("rejected", 200), "drained": True}), flush=True)


if __name__ == "__main__":
    main()
