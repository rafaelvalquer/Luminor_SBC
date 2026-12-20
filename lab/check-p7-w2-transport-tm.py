"""Verify transport teardown and passive TM lifetime evidence in a loopback-only lab."""

import argparse
from contextlib import ExitStack, contextmanager
import errno
import json
import os
from pathlib import Path
from runpy import run_path
import select
import subprocess
import time

sip = run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
log = Path("opensips.log")


def ip(*args):
    subprocess.run(["ip", "-4", *args], check=True)


@contextmanager
def reject_peer_send(peer):
    interfaces = subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(interfaces) != 1 or interfaces[0].split(": ", 2)[1] != "lo"
            or any(subprocess.check_output(["ip", family, "route", "show", "default"]).strip()
                   for family in ("-4", "-6"))):
        raise RuntimeError("requires a separate network namespace")
    rule = ("priority", "42", "from", "192.168.56.20", "to", peer, "ipproto", "udp", "dport", "5060", "lookup", "101")
    route = ("prohibit", f"{peer}/32", "table", "101")
    with ExitStack() as undo:
        ip("rule", "add", "priority", "100", "lookup", "local")
        undo.callback(ip, "rule", "del", "priority", "100", "lookup", "local")
        ip("rule", "del", "priority", "0", "lookup", "local")
        undo.callback(ip, "rule", "add", "priority", "0", "lookup", "local")
        ip("route", "add", *route)
        undo.callback(ip, "route", "del", *route)
        ip("rule", "add", *rule)
        undo.callback(ip, "rule", "del", *rule)
        yield


def wait_transport_error(previous, peer):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        for line in log.read_text(encoding="utf-8", errors="replace")[previous:].splitlines():
            if ("sendto(" in line and os.strerror(errno.EACCES) in line
                    and f"[{peer}:5060]" in line):
                return line
        time.sleep(.02)
    raise AssertionError("OpenSIPS did not report the expected operating system send failure")


def probe(side, codec):
    with ExitStack() as stack:
        call = sip["Call"](stack)
        call.setup(codec)
        call.sample("established")
        origin, peer = call.legs[side], call.legs[1 - side]
        origin.cseq = 40 + side * 10
        previous = len(log.read_text(encoding="utf-8", errors="replace"))
        with reject_peer_send(peer.address):
            invite, branch = origin.send_request("INVITE", body=origin.sdp("sendonly", codec=codec))
            transport_error = wait_transport_error(previous, peer.address)
        origin.send_request("CANCEL", cseq=invite, branch=branch)
        cancel_response = sip["expect"](origin.sip, "SIP/2.0", cseq=f"{invite} CANCEL", status=200, call_id=origin.call_id)
        bye, _ = origin.send_request("BYE")
        deadline = time.monotonic() + 15
        final = {"CANCEL": cancel_response.status}
        peer_bye = False
        remote_invite = None
        while not (peer_bye and {"INVITE", "CANCEL", "BYE"} <= final.keys()):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(("timed out", final))
            active = select.select([origin.sip, peer.sip], [], [], remaining)[0]
            if not active:
                raise AssertionError(("timed out", final))
            for channel in active:
                msg = sip["Message"].receive(channel, 0)
                number, method = msg.fields["cseq"].split()
                if channel is peer.sip:
                    assert msg.fields["call-id"] == peer.call_id
                    if msg.method == "BYE":
                        peer.send_reply(msg, "200 OK")
                        peer_bye = True
                    elif msg.method == "CANCEL":
                        peer.send_reply(msg, "481 Call/Transaction Does Not Exist")
                    elif msg.method == "INVITE":
                        assert remote_invite is None or remote_invite == int(number)
                        remote_invite = int(number)
                        peer.send_reply(msg, "488 Not Acceptable Here")
                    else:
                        assert msg.method == "ACK" and int(number) == remote_invite, msg.start
                elif msg.status and msg.status >= 200:
                    assert msg.fields["call-id"] == origin.call_id
                    expected_cseq = bye if method == "BYE" else invite
                    assert int(number) == expected_cseq
                    final[method] = msg.status
                    if method == "INVITE":
                        assert msg.status >= 300, msg.start
                        origin.send_request("ACK", cseq=invite, branch=branch)
        assert final == {"CANCEL": 200, "BYE": 200, "INVITE": 487}, final
        media_deadline = time.monotonic() + 2
        while sip["request"]("list")["calls"]:
            if time.monotonic() >= media_deadline:
                raise AssertionError("media session remained after the bounded SIP teardown")
            time.sleep(.05)
        assert remote_invite is not None
        expected = (f"role=uas callid={origin.call_id} cseq={invite} refs=0 ",
                    f"role=uac callid={peer.call_id} cseq={remote_invite} refs=0 ")
        deadline = time.monotonic() + 18
        while True:
            contents = log.read_text(encoding="utf-8", errors="replace")
            if all(contents.count(marker) == 1 for marker in expected):
                break
            if time.monotonic() >= deadline:
                raise AssertionError("TM destruction was not observed during service")
            time.sleep(.05)
        print(json.dumps({"side": side, "codec": codec, "transport_error": transport_error, "final": final,
                          "origin_call_id": origin.call_id, "origin_invite_cseq": invite,
                          "peer_call_id": peer.call_id, "peer_invite_cseq": remote_invite,
                          "sessions_remaining": 0}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codec", choices=("PCMA", "PCMU"), required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("requires Python assertions to validate the SIP and RTP fixture")
    for side in (0, 1):
        probe(side, args.codec)
