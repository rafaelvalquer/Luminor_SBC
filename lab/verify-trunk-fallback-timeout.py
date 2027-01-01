"""Verify the first-response timeout and provisional responses on a disposable SIP bench."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
import subprocess
import time

from rtpengine_ng import request


MUX = run_path(str(Path(__file__).with_name("verify-trunk-rtcp-mux.py")))
HOLD, SIP, SUPPORT, PRIMARY = (MUX[name] for name in ("HOLD", "SIP", "SUPPORT", "PRIMARY"))
TIMEOUT_MS = 2000


def compile_profile(out, modules):
    config, _ = MUX["compile_profile"](out, modules, False, False, False)
    profile_file = out / "profile.json"
    profile = json.loads(profile_file.read_text(encoding="utf-8"))
    profile["trunks"][0]["fallback_timeout_ms"] = TIMEOUT_MS
    profile["route_groups"]["egress"]["failover"]["responses"] = [408]
    profile_file.write_text(json.dumps(profile), encoding="utf-8")
    rendered = out / "compiled.cfg"
    subprocess.run(["python3", "-B", HOLD["COMPILER"], profile_file, "--out", rendered], check=True)
    config.write_text(f'mpath="{modules.rstrip("/")}/"\n' + rendered.read_text(encoding="utf-8"), encoding="utf-8")
    return config


def verify(stack, provisional):
    call = SIP["Call"](stack)
    caller, alternative = call.legs
    primary = SIP["Leg"](stack, 1, (caller.address, PRIMARY))
    cseq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    first = SIP["forwarded_invite"](caller, primary)
    started = time.monotonic()
    if provisional:
        primary.send_reply(first, provisional)
        if provisional.startswith("180"):
            SIP["expect"](caller.sip, "SIP/2.0", status=180, call_id=caller.call_id, cseq=f"{cseq} INVITE")
        assert not select.select([alternative.sip], [], [], (TIMEOUT_MS + 600) / 1000)[0]
        selected, invite = primary, first
    else:
        selected = alternative
        invite = SIP["forwarded_invite"](caller, alternative)
        elapsed_ms = (time.monotonic() - started) * 1000
        assert TIMEOUT_MS - 950 <= elapsed_ms <= TIMEOUT_MS + 1600, elapsed_ms
        assert invite.fields["call-id"] != first.fields["call-id"]
    call.legs[1] = selected
    selected.relay_port = SIP["validate_sdp"](invite.body, "sendrecv", call.payload_type, relay_address=call.relay_address)
    MUX["set_callee_dialog"](selected, invite)
    selected.send_reply(invite, "200 OK", body=selected.sdp("sendrecv"))
    final = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} INVITE")
    caller.relay_port = SIP["validate_sdp"](final.body, "sendrecv", call.payload_type, relay_address=call.relay_address)
    caller.destination = final.fields["to"]
    caller.uri = SIP["contact"](final.fields)
    caller.send_request("ACK", cseq=cseq)
    SIP["expect"](selected.sip, "ACK", call_id=selected.call_id, cseq=invite.fields["cseq"].replace("INVITE", "ACK"))
    call.session_ids = request("list")["calls"]
    assert len(call.session_ids) == 1
    call.sample("answered")
    assert call.received["answered"] == [SIP["WIDTH"], SIP["WIDTH"]]
    call.finish()
    return {"case": provisional or "silent-peer", "rtp_rtcp_bidirectional": True, "drained": True,
            "elapsed_ms": round((time.monotonic() - started) * 1000 if provisional else elapsed_ms)}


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
    for ip in (*SIP["ENDPOINTS"], SIP["SBC"][0], PRIMARY):
        subprocess.run(["ip", "addr", "add", f"{ip}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    with ExitStack() as stack:
        media = SUPPORT["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SIP['SBC'][0]}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        config = compile_profile(args.out, args.modules)
        sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], args.out / "sip.log")
        HOLD["wait_for_sip"](sip)
        for provisional in (None, "100 Trying", "180 Ringing"):
            with ExitStack() as call:
                print(json.dumps(verify(call, provisional)), flush=True)


if __name__ == "__main__":
    main()
