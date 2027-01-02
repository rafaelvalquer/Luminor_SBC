"""Prove the opt-in SIP idle timeout on established B2B dialogs in a private namespace."""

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


LAB = Path(__file__).resolve().parent
HOLD = run_path(str(LAB / "verify-trunk-hold.py"))
SIP, SUPPORT = (HOLD[name] for name in ("SIP", "SUPPORT"))
CALLER, CALLEE = SIP["ENDPOINTS"]
CONTROL = "192.168.56.11"
ABSOLUTE = "192.168.56.12"
IDLE = 6
DURATION = 8


def compile_config(args):
    profile = {
        "listener": SIP["SBC"][0],
        "trunks": [
            {"id": "limited", "direction": "inbound", "address": CALLER, "port": 5060,
             "sip_idle_timeout_seconds": IDLE},
            {"id": "control", "direction": "inbound", "address": CONTROL, "port": 5060},
            {"id": "absolute", "direction": "inbound", "address": ABSOLUTE, "port": 5060,
             "sip_idle_timeout_seconds": IDLE, "max_session_duration_seconds": DURATION},
            {"id": "provider", "direction": "outbound", "address": CALLEE, "port": 5060},
        ],
        "routes": [{"inbound": name, "number": "7000", "outbound": "provider"}
                   for name in ("limited", "control", "absolute")],
    }
    source, config = args.out / "profile.json", args.out / "opensips.cfg"
    source.write_text(json.dumps(profile), encoding="utf-8")
    subprocess.run(["python3", "-B", HOLD["COMPILER"], source, "--out", config], check=True)
    compiled = config.read_text(encoding="utf-8")
    config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + compiled, encoding="utf-8")
    with (args.out / "parser.log").open("wb") as log:
        subprocess.run([args.opensips, "-C", "-f", config], stdout=log, stderr=log, check=True)
    if args.baseline_modules:
        baseline = args.out / "baseline.cfg"
        baseline.write_text(f'mpath="{args.baseline_modules.rstrip("/")}/"\n' + compiled, encoding="utf-8")
        result = subprocess.run([args.opensips, "-C", "-f", baseline], capture_output=True)
        (args.out / "parser-baseline.log").write_bytes(result.stdout + result.stderr)
        assert result.returncode and b"luminor_nap_idle_policy" in result.stderr, result
    return config


def assert_wait(call, until):
    if select.select([leg.sip for leg in call.legs], [], [], max(0, until - time.monotonic()))[0]:
        raise AssertionError("unexpected SIP message before the new deadline")


def assert_audio(call, name):
    call.sample(name)
    assert call.received[name] == [SIP["WIDTH"], SIP["WIDTH"]]


def expect_expiry(call, expected, *, early_margin=0.2):
    observed = []
    for leg in call.legs:
        bye = SIP["Message"].receive(leg.sip, 8)
        elapsed = time.monotonic() - expected
        assert bye.method == "BYE" and bye.fields["call-id"] == leg.call_id, bye
        assert -early_margin <= elapsed <= 2.3, elapsed
        observed.append(round(elapsed * 1000))
        leg.send_reply(bye, "200 OK")
    SIP["wait_empty_media"]()
    return observed


class RecordRequests:
    def __init__(self, channel):
        self.channel = channel
        self.invite = None

    def send(self, data):
        if data.startswith(b"INVITE "):
            self.invite = data
        return self.channel.send(data)

    def __getattr__(self, name):
        return getattr(self.channel, name)


def replay_invite(call, side, delay):
    leg = call.legs[side]
    recorder = RecordRequests(leg.sip)
    leg.sip = recorder
    try:
        timestamp = time.monotonic()
        HOLD["negotiate_allowed_offer"](call, side, False)
    finally:
        leg.sip = recorder.channel
    assert recorder.invite
    assert_wait(call, timestamp + delay)
    leg.sip.send(recorder.invite)
    # A transaction layer may replay the cached final response. It must not
    # create another outbound re-INVITE or move the idle deadline.
    end = time.monotonic() + 0.4
    while select.select([leg.sip], [], [], max(0, end - time.monotonic()))[0]:
        message = SIP["Message"].receive(leg.sip, 1)
        assert message.start.startswith("SIP/2.0 "), message
        if time.monotonic() >= end:
            break
    assert not select.select([call.legs[1 - side].sip], [], [], 0)[0]
    return timestamp


def setup_after_ringing(call):
    caller, callee = call.legs
    cseq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    invite = SIP["forwarded_invite"](caller, callee)
    callee.relay_port = SIP["validate_sdp"](invite.body, "sendrecv", 8, relay_address=call.relay_address)
    callee.call_id = invite.fields["call-id"]
    callee.origin = f"{invite.fields['to']};tag={callee.local_tag}"
    callee.destination = invite.fields["from"]
    callee.uri = SIP["contact"](invite.fields)
    callee.route = invite.fields.get("record-route")
    callee.send_reply(invite, "180 Ringing")
    SIP["expect"](caller.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=180, call_id=caller.call_id)
    assert_wait(call, time.monotonic() + IDLE + 1.1)
    callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"))
    answer = SIP["expect"](caller.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=200, call_id=caller.call_id)
    answered = time.monotonic()
    caller.relay_port = SIP["validate_sdp"](answer.body, "sendrecv", 8, relay_address=call.relay_address)
    caller.destination = answer.fields["to"]
    caller.uri = SIP["contact"](answer.fields)
    caller.route = answer.fields.get("record-route")
    caller.send_request("ACK", cseq=cseq)
    SIP["expect"](callee.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=callee.call_id)
    call.session_ids = request("list")["calls"]
    assert len(call.session_ids) == 1
    return answered


def run_calls():
    with ExitStack() as stack:
        call = SIP["Call"](stack, endpoints=(CONTROL, CALLEE))
        call.setup()
        assert_wait(call, time.monotonic() + IDLE + 1.6)
        assert_audio(call, "control")
        call.finish()

    with ExitStack() as stack:
        call = SIP["Call"](stack)
        answered = setup_after_ringing(call)
        for index in range(1, 4):
            assert_wait(call, answered + index)
            assert_audio(call, f"rtp-only-{index}")
        media_only = expect_expiry(call, answered + IDLE)

    with ExitStack() as stack:
        call = SIP["Call"](stack)
        call.setup()
        answered = time.monotonic()
        assert_wait(call, answered + 3.2)
        ingress = time.monotonic()
        HOLD["negotiate_allowed_offer"](call, 0, False)
        assert_wait(call, ingress + 3.2)
        assert_audio(call, "past-original-idle")
        egress = replay_invite(call, 1, 3.2)
        assert_audio(call, "past-ingress-refresh")
        refreshed = expect_expiry(call, egress + IDLE)

    with ExitStack() as stack:
        call = SIP["Call"](stack, endpoints=(ABSOLUTE, CALLEE))
        call.setup()
        answered = time.monotonic()
        for side in (0, 1):
            assert_wait(call, answered + 2.6 * (side + 1))
            HOLD["negotiate_allowed_offer"](call, side, False)
        absolute = expect_expiry(call, answered + DURATION, early_margin=1.35)

    assert request("list")["calls"] == []
    print(json.dumps({
        "disabled_control": True, "early_ringing_preserved": True, "media_did_not_refresh_ms": media_only,
        "both_legs_refreshed_replay_did_not_ms": refreshed, "absolute_deadline_ms": absolute,
        "sessions_remaining": 0,
    }), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    for component in ("opensips", "modules", "rtpengine"):
        parser.add_argument("--" + component, required=True)
    parser.add_argument("--baseline-modules")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    for address in (CALLER, CALLEE, CONTROL, ABSOLUTE, SIP["SBC"][0]):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    config = compile_config(args)
    with ExitStack() as stack:
        media = SUPPORT["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
                                 "--table=-1", f"--interface={SIP['SBC'][0]}", "--listen-ng=127.0.0.1:2223",
                                 "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"],
                                 args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        signaling = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], args.out / "sip.log")
        HOLD["wait_for_sip"](signaling)
        run_calls()


if __name__ == "__main__":
    main()
