"""Verify answered duration, media and the final CDR in a disposable SIP namespace."""

import argparse
from collections import defaultdict
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
from socket import AF_UNIX, SOCK_DGRAM, socket
import subprocess
import time

from rtpengine_ng import request


MUX = run_path(str(Path(__file__).with_name("verify-trunk-rtcp-mux.py")))
HOLD, SIP, SUPPORT = (MUX[name] for name in ("HOLD", "SIP", "SUPPORT"))
CALLER, CALLEE = SIP["ENDPOINTS"]
CONTROL = "192.168.56.11"
PRIMARY = MUX["PRIMARY"]
DURATION = 4


def compile_config(args, event_socket):
    config = args.out / "opensips.cfg"
    profile = args.out / "profile.json"
    data = {
        "listener": SIP["SBC"][0],
        "trunks": [
            {"id": "limited", "direction": "inbound", "address": CALLER, "port": 5060,
             "max_session_duration_seconds": DURATION},
            {"id": "control", "direction": "inbound", "address": CONTROL, "port": 5060},
            {"id": "provider", "direction": "outbound", "address": CALLEE, "port": 5060},
        ],
        "routes": [{"inbound": name, "number": "7000", "outbound": "provider"}
                   for name in ("limited", "control")],
    }
    if args.failover:
        data["trunks"].append({"id": "primary", "direction": "outbound", "address": PRIMARY, "port": 5060})
        data["routes"][0] = {"inbound": "limited", "number": "7000", "route_group": "alternate"}
        data["route_groups"] = {"alternate": {
            "strategy": "priority", "currency": "BRL",
            "members": [{"trunk": name, "priority": rank, "cost_micros_per_minute": rank}
                        for rank, name in enumerate(("primary", "provider"), start=1)],
            "failover": {"retries": 1, "responses": [503]},
        }}
        data["setup_timeout_seconds"] = 20
    profile.write_text(json.dumps(data), encoding="utf-8")
    subprocess.run(["python3", "-B", HOLD["COMPILER"], profile, "--out", config,
                    "--cdr-socket", event_socket, "--cdr-node", "duration-lab",
                    "--cdr-generation", "a" * 32], check=True)
    body = config.read_text(encoding="utf-8")
    config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + body, encoding="utf-8")
    parsed = subprocess.run([args.opensips, "-C", "-f", config], check=True, capture_output=True)
    (args.out / "parser.log").write_bytes(parsed.stdout + parsed.stderr)
    return config


def wait_for_expiry(stack, failover):
    call = SIP["Call"](stack)
    caller, callee = call.legs
    primary = SIP["Leg"](stack, 1, (CALLER, PRIMARY)) if failover else None
    cseq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    if primary is not None:
        first = SIP["forwarded_invite"](caller, primary)
        primary.send_reply(first, "503 Service Unavailable")
        SIP["expect"](primary.sip, "ACK", call_id=first.fields["call-id"])
    invite = SIP["forwarded_invite"](caller, callee)
    callee.relay_port = SIP["validate_sdp"](invite.body, "sendrecv", call.payload_type,
                                           relay_address=call.relay_address)
    MUX["set_callee_dialog"](callee, invite)
    callee.send_reply(invite, "180 Ringing")
    SIP["expect"](caller.sip, "SIP/2.0", status=180, cseq=f"{cseq} INVITE", call_id=caller.call_id)
    time.sleep(DURATION + .3)
    assert not select.select([callee.sip], [], [], 0)[0], "call expired before answer"
    started = time.monotonic()
    callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"))
    answer = SIP["expect"](caller.sip, "SIP/2.0", status=200, cseq=f"{cseq} INVITE", call_id=caller.call_id)
    caller.relay_port = SIP["validate_sdp"](answer.body, "sendrecv", call.payload_type,
                                           relay_address=call.relay_address)
    caller.destination = answer.fields["to"]
    caller.uri = SIP["contact"](answer.fields)
    caller.send_request("ACK", cseq=cseq)
    SIP["expect"](callee.sip, "ACK", call_id=callee.call_id)
    call.session_ids = request("list")["calls"]
    assert len(call.session_ids) == 1
    call.sample("answered")
    assert call.received["answered"] == [SIP["WIDTH"], SIP["WIDTH"]]
    time.sleep(max(0, started + 2.3 - time.monotonic()))
    call.renegotiate(0, "resume")
    times = []
    for leg in call.legs:
        bye = SIP["Message"].receive(leg.sip, 6)
        assert bye.method == "BYE" and bye.fields["call-id"] == leg.call_id, bye
        times.append(round((time.monotonic() - started) * 1000))
        leg.send_reply(bye, "200 OK")
    assert all(3200 <= elapsed <= 5600 for elapsed in times), times
    SIP["wait_empty_media"]()
    return times


def manual_hangup(stack):
    call = SIP["Call"](stack, endpoints=(CONTROL, CALLEE))
    call.setup()
    assert not select.select([leg.sip for leg in call.legs], [], [], DURATION + 1.5)[0]
    call.sample("control")
    assert call.received["control"] == [SIP["WIDTH"], SIP["WIDTH"]]
    call.finish()


def verify_cdr(events):
    records = defaultdict(list)
    events.settimeout(1)
    while True:
        try:
            record = json.loads(events.recv(65535))["params"]
        except TimeoutError:
            break
        if not int(record.get("attempt", 0)):
            records[record["call"]].append((int(record["sequence"]), record["kind"], int(record["status"])))
    expected = [(1, "cdr.started", 0), (2, "cdr.answered", 200), (3, "cdr.ended", 200)]
    assert list(records.values()) == [expected], records
    return next(iter(records))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    for component in ("opensips", "modules", "rtpengine"):
        parser.add_argument("--" + component, required=True)
    parser.add_argument("--failover", action="store_true")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    for address in (CALLER, CALLEE, CONTROL, PRIMARY, SIP["SBC"][0]):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    subprocess.run(["ip", "addr", "replace", "127.0.0.1/8", "dev", "lo"], check=True)
    with ExitStack() as stack:
        events = stack.enter_context(socket(AF_UNIX, SOCK_DGRAM))
        event_socket = args.out / "cdr.sock"
        events.bind(str(event_socket))
        config = compile_config(args, event_socket)
        media = SUPPORT["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SIP['SBC'][0]}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], args.out / "sip.log")
        HOLD["wait_for_sip"](sip)
        with ExitStack() as call:
            bye_times = wait_for_expiry(call, args.failover)
        expired_cdr = verify_cdr(events)
        with ExitStack() as call:
            manual_hangup(call)
        assert verify_cdr(events) != expired_cdr
        print(json.dumps({"case": "failover-503" if args.failover else "direct",
                          "bye_elapsed_ms": bye_times, "reinvite_preserved": True,
                          "bidirectional_media": True, "control_preserved": True,
                          "cdr_closed": 2, "drained": True}), flush=True)


if __name__ == "__main__":
    main()
