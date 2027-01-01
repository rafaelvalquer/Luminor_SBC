"""Verify the HOLD policy through OpenSIPS and RTPengine in an isolated network namespace."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
import subprocess
import sys
import time


LAB = Path(__file__).resolve().parent
SIP = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
SUPPORT = run_path(str(LAB / "verify-named-sip-listeners.py"))
COMPILER = LAB.parent / "engines/opensips/compile-trunks.py"


def compile_config(out, policy):
    profile = {
        "listener": SIP["SBC"][0],
        "trunks": [
            {"id": name, "direction": direction, "address": address, "port": 5060}
            for name, direction, address in zip(("incoming", "provider"), ("inbound", "outbound"), SIP["ENDPOINTS"])
        ],
        "routes": [{"inbound": "incoming", "number": "7000", "outbound": "provider"}],
    }
    if policy is not None:
        for trunk, forward in zip(profile["trunks"], policy):
            trunk["hold_forwarding"] = forward
    source, artifact = out / "profile.json", out / "opensips.cfg"
    out.mkdir()
    source.write_text(json.dumps(profile), encoding="utf-8")
    subprocess.run([sys.executable, "-B", COMPILER, source, "--out", artifact], check=True)
    return artifact.read_bytes()


def wait_for_sip(process):
    deadline = time.monotonic() + 5
    host, port = SIP["SBC"]
    while time.monotonic() < deadline:
        assert process.poll() is None, "OpenSIPS exited during startup"
        if f"{host}:{port}" in subprocess.check_output(["ss", "-Hlun"], text=True):
            return
        time.sleep(0.05)
    raise TimeoutError("OpenSIPS SIP socket did not start")


def reject_hold(call, side, method, direction, *, zero_address=False, session_level=False):
    origin, peer = call.legs[side], call.legs[1-side]
    offer = origin.sdp(direction)
    if zero_address:
        offer = offer.replace(f"c=IN IP4 {origin.address}", "c=IN IP4 0.0.0.0")
    if session_level:
        offer = offer.replace(f"a={direction}\r\n", "").replace("m=audio ", f"a={direction}\r\nm=audio ")
    cseq, branch = origin.send_request(method, body=offer)
    response = SIP["expect"](origin.sip, "SIP/2.0", status=488, call_id=origin.call_id, cseq=f"{cseq} {method}")
    assert response.start == "SIP/2.0 488 HOLD Disabled" and response.fields["to"] == origin.destination
    if method == "INVITE":
        origin.send_request("ACK", cseq=cseq, branch=branch)
    assert not select.select([peer.sip], [], [], 0.2)[0], "the blocked reoffer reached the independent SIP leg"


def negotiate_allowed_offer(call, side, hold):
    origin, peer = call.legs[side], call.legs[1-side]
    direction = "sendonly" if hold else "sendrecv"
    cseq, _ = origin.send_request("INVITE", body=origin.sdp(direction))
    invite = SIP["forwarded_invite"](origin, peer, call_id=peer.call_id)
    assert f";tag={peer.local_tag}" in invite.fields["to"]
    peer_port = SIP["validate_sdp"](invite.body, direction, call.payload_type,
                                    relay_address=call.relay_address)
    answer_mode = "recvonly" if hold else "sendrecv"
    peer.send_reply(invite, "200 OK", body=peer.sdp(answer_mode))
    response = SIP["expect"](origin.sip, "SIP/2.0", status=200, call_id=origin.call_id, cseq=f"{cseq} INVITE")
    assert response.fields["to"] == origin.destination
    origin_port = SIP["validate_sdp"](response.body, answer_mode, call.payload_type,
                                      relay_address=call.relay_address)
    origin.send_request("ACK", cseq=cseq)
    SIP["expect"](peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=peer.call_id)
    peer.relay_port, origin.relay_port = peer_port, origin_port
    call.sample("hold-settled" if hold else "resume-settled")


def run_case(args, path, blocked_side, permitted_side):
    with ExitStack() as stack:
        sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", str(path)], path.with_name("sip.log"))
        wait_for_sip(sip)
        call = SIP["Call"](stack)
        call.setup()
        width = SIP["WIDTH"]
        both = [width, width]
        call.sample("original")
        assert call.received["original"] == both
        if blocked_side is not None:
            for method, direction, zero_address in (
                ("INVITE", "sendonly", False), ("INVITE", "inactive", False),
                ("INVITE", "sendrecv", True), ("UPDATE", "sendonly", False),
            ):
                reject_hold(call, blocked_side, method, direction, zero_address=zero_address)
                sample = f"blocked-{method}-{direction}-{'zero' if zero_address else 'media'}"
                call.sample(sample)
                assert call.received[sample] == both
            for direction in ("sendonly", "inactive"):
                reject_hold(call, blocked_side, "INVITE", direction, session_level=True)
                sample = f"blocked-session-{direction}"
                call.sample(sample)
                assert call.received[sample] == both
        if permitted_side is None:
            call.finish()
            print(json.dumps({"blocked_side": blocked_side, "rtp": call.received,
                              "rtcp_bidirectional": True, "sessions_remaining": 0}), flush=True)
            return
        negotiate_allowed_offer(call, permitted_side, True)
        held = [0, width] if permitted_side == 0 else [width, 0]
        assert call.received["hold-settled"] == held, call.received
        negotiate_allowed_offer(call, permitted_side, False)
        assert call.received["resume-settled"] == both, call.received
        call.finish()
        print(json.dumps({
            "blocked_side": blocked_side, "permitted_side": permitted_side,
            "rtp": call.received, "rtcp_bidirectional": True, "sessions_remaining": 0,
        }), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--opensips", required=True)
    parser.add_argument("--modules", required=True)
    parser.add_argument("--rtpengine", required=True)
    parser.add_argument("--vendor-opensips", required=True)
    parser.add_argument("--vendor-modules", required=True)
    parser.add_argument("--case", action="append", choices=("legacy", "legacy-reverse", "block-in", "block-out"))
    parser.add_argument("--rejection-only", action="store_true")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    for address in {*SIP["ENDPOINTS"], SIP["SBC"][0]}:
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    legacy = compile_config(args.out / "legacy", None)
    assert compile_config(args.out / "explicit-allow", (True, True)) == legacy

    with ExitStack() as stack:
        media = SUPPORT["start"](stack, [args.rtpengine, "--config-file=none", "--foreground", "--table=-1",
                                 f'--interface={SIP["SBC"][0]}', "--listen-ng=127.0.0.1:2223", "--port-min=20000",
                                 "--port-max=20999", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        for name, policy, blocked_side, permitted_side in (
            ("legacy", None, None, 0),
            ("legacy-reverse", None, None, 1),
            ("block-in", (False, True), 0, 1),
            ("block-out", (True, False), 1, 0),
        ):
            if args.case and name not in args.case:
                continue
            raw = legacy if name == "legacy" else compile_config(args.out / name, policy)
            path = args.out / name / "tested.cfg"
            path.write_bytes(f'mpath="{args.modules.rstrip("/")}/"\n'.encode() + raw)
            with path.with_name("parser.log").open("xb") as log:
                subprocess.run([args.opensips, "-C", "-f", path], stdout=log, stderr=log, check=True)
            if blocked_side is not None:
                vendor = path.with_name("vendor.cfg")
                vendor.write_bytes(f'mpath="{args.vendor_modules.rstrip("/")}/"\n'.encode() + raw)
                rejected = subprocess.run([args.vendor_opensips, "-C", "-f", vendor], capture_output=True)
                assert rejected.returncode and b"luminor_hold_policy" in rejected.stderr, rejected.stderr
            print(f"case={name}", flush=True)
            run_case(args, path, blocked_side, None if args.rejection_only else permitted_side)


if __name__ == "__main__":
    main()
