"""Verify the UDP next hop of B2BUA requests without changing the Contact URI."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
from socket import AF_INET, SOCK_DGRAM, socket
import subprocess

from rtpengine_ng import request


PAI = run_path(str(Path(__file__).with_name("verify-trunk-pai.py")))
HOLD, SIP, SUPPORT, MUX, SECRET = (PAI[name] for name in ("HOLD", "SIP", "SUPPORT", "MUX", "SECRET"))
PINNED, CALLEE = SIP["ENDPOINTS"]
CONTROL = "192.168.56.11"
CONTACT_PORT = 5098
ROUTE_PORT = 5099
PINNED_SOURCE_PORT = 5077


def compile_config(args):
    profile = args.out / "profile.json"
    config = args.out / "opensips.cfg"
    profile.write_text(json.dumps({
        "listener": SIP["SBC"][0],
        "trunks": [
            {"id": "pinned", "direction": "inbound", "address": PINNED, "port": 5060,
             "route_requests_to_source": True, "ignore_source_port": True,
             "digest": {"username": "pbx", "realm": "pin-source-lab", "secret_env": "LUMINOR_SIP_FIXTURE_PASSWORD"}},
            {"id": "control", "direction": "inbound", "address": CONTROL, "port": 5060},
            {"id": "provider", "direction": "outbound", "address": CALLEE, "port": 5060},
        ],
        "routes": [{"inbound": name, "number": "7000", "outbound": "provider"}
                   for name in ("pinned", "control")],
    }), encoding="utf-8")
    subprocess.run(["python3", "-B", HOLD["COMPILER"], profile, "--out", config], check=True)
    body = config.read_text(encoding="utf-8")
    config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + body, encoding="utf-8")
    with (args.out / "parser.log").open("wb") as log:
        subprocess.run([args.opensips, "-C", "-f", config], check=True, stdout=log, stderr=log)
    return config


def establish(call, record_route, authenticated):
    caller, callee = call.legs
    headers = (f"Record-Route: <sip:{caller.address}:{ROUTE_PORT};lr>",) if record_route else ()
    if authenticated:
        cseq, _ = PAI["authenticated_invite"](caller, callee, headers)
    else:
        cseq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"), headers=headers)
    invite = SIP["forwarded_invite"](caller, callee)
    callee.relay_port = SIP["validate_sdp"](invite.body, "sendrecv", call.payload_type, relay_address=call.relay_address)
    MUX["set_callee_dialog"](callee, invite)
    callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"))
    final = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} INVITE")
    caller.relay_port = SIP["validate_sdp"](final.body, "sendrecv", call.payload_type, relay_address=call.relay_address)
    caller.destination = final.fields["to"]
    caller.uri = SIP["contact"](final.fields)
    caller.send_request("ACK", cseq=cseq)
    SIP["expect"](callee.sip, "ACK", call_id=callee.call_id)
    call.session_ids = request("list")["calls"]
    assert len(call.session_ids) == 1


def expect_at(channel, unused, method, caller, logical, record_route):
    assert not select.select(unused, [], [], 0)[0], "request reached the wrong UDP port"
    message = SIP["expect"](channel, method, call_id=caller.call_id)
    assert message.start == f"{method} {logical} SIP/2.0", message.start
    if record_route:
        assert f"sip:{caller.address}:{ROUTE_PORT};lr" in message.fields.get("route", ""), message.fields
    else:
        assert "route" not in message.fields, message.fields
    assert not select.select(unused, [], [], .05)[0], "request also reached the other UDP port"
    return message


def verify(stack, *, pinned, record_route=False):
    call = SIP["Call"](stack, endpoints=(PINNED if pinned else CONTROL, CALLEE))
    caller, callee = call.legs
    if pinned:
        caller.sip.close()
        caller.sip = stack.enter_context(socket(AF_INET, SOCK_DGRAM))
        caller.sip.bind((caller.address, PINNED_SOURCE_PORT))
        caller.sip.connect(SIP["SBC"])
        caller.signaling_port = PINNED_SOURCE_PORT
    host = "contact.invalid" if pinned and not record_route else caller.address
    logical = f"sip:customer@{host}:{CONTACT_PORT};user=phone"
    caller.contact = f"<{logical}>"
    source = caller.sip
    contact = stack.enter_context(socket(AF_INET, SOCK_DGRAM))
    contact.bind((caller.address, CONTACT_PORT))
    contact.connect(SIP["SBC"])
    establish(call, record_route, pinned)
    call.sample("initial")
    assert call.received["initial"] == [SIP["WIDTH"], SIP["WIDTH"]]

    if record_route:
        target = stack.enter_context(socket(AF_INET, SOCK_DGRAM))
        target.bind((caller.address, ROUTE_PORT))
        target.connect(SIP["SBC"])
        unused = [source, contact]
    elif pinned:
        target, unused = source, [contact]
    else:
        target, unused = contact, [source]
    caller.sip = target
    cseq, _ = callee.send_request("INVITE", body=callee.sdp("sendrecv"))
    offer = expect_at(target, unused, "INVITE", caller, logical, record_route)
    caller.send_reply(offer, "200 OK", body=caller.sdp("sendrecv"))
    SIP["expect"](callee.sip, "SIP/2.0", status=200, call_id=callee.call_id, cseq=f"{cseq} INVITE")
    callee.send_request("ACK", cseq=cseq)
    expect_at(target, unused, "ACK", caller, logical, record_route)
    call.sample("reinvite")
    assert call.received["reinvite"] == [SIP["WIDTH"], SIP["WIDTH"]]

    cseq, _ = callee.send_request("BYE")
    bye = expect_at(target, unused, "BYE", caller, logical, record_route)
    caller.send_reply(bye, "200 OK")
    SIP["expect"](callee.sip, "SIP/2.0", status=200, call_id=callee.call_id, cseq=f"{cseq} BYE")
    SIP["wait_empty_media"]()
    return target.getsockname()[1]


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
    SIP["expect"].__globals__["Message"] = PAI["FROM"]["RawMessage"]
    for address in (PINNED, CALLEE, CONTROL, SIP["SBC"][0]):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    subprocess.run(["ip", "addr", "replace", "127.0.0.1/8", "dev", "lo"], check=True)
    cases = {"pinned": (True, False), "control": (False, False), "record-route": (True, True)}
    with ExitStack() as stack:
        config = compile_config(args)
        media = SUPPORT["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SIP['SBC'][0]}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], args.out / "sip.log")
        HOLD["wait_for_sip"](sip)
        for name, (pinned, record_route) in cases.items():
            with ExitStack() as call:
                port = verify(call, pinned=pinned, record_route=record_route)
            print(json.dumps({"case": name, "udp_port": port, "request_uri_from_contact": True,
                              "reinvite_ack_and_bye": True, "rtp_rtcp_bidirectional": True, "drained": True}), flush=True)


if __name__ == "__main__":
    main()
