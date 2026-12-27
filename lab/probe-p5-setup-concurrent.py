"""Keep a confirmed call active while a second setup attempt ends."""

import argparse
import json
import re
import select
import socket
import time
import uuid
from contextlib import ExitStack
from pathlib import Path
from runpy import run_path

from rtpengine_ng import request
from sip_cancel import CALLER, SBC, answer, invite, reply_fields, wire


PRIMARY = ("192.168.56.30", 5060)
ALTERNATE = ("192.168.56.31", 5060)
SDP = ("v=0\r\no=lab 1 1 IN IP4 192.168.56.31\r\ns=lab\r\n"
       "c=IN IP4 192.168.56.31\r\nt=0 0\r\nm=audio {port} RTP/AVP 8\r\n"
       "a=rtpmap:8 PCMA/8000\r\n")


def field(headers, name):
    return headers[name].split(":", 1)[1].strip()


def receive_event(endpoint):
    packet, peer = endpoint.recvfrom(8192)
    head = packet.split(b"\r\n", 1)[0].decode("ascii").split()
    headers = reply_fields(packet)
    event = head[1] + "/" + headers["cseq"].split()[-1] if head[0] == "SIP/2.0" else head[0]
    return event, packet, peer, headers


class Call:
    def __init__(self, caller, mode):
        packet, self.headers, self.uri, call_id = invite("7000", CALLER[0])
        self.id = call_id.split(":", 1)[1].strip()
        caller.sendto(packet, SBC)
        self.started = time.monotonic()
        self.events = {}
        self.legs = {}
        self.mode = mode
        self.answer_at = None
        self.dialog = None

    def mark(self, name):
        self.events.setdefault(name, round(time.monotonic() - self.started, 3))

    def in_dialog(self, caller, method, seq):
        contact, to = self.dialog
        via = re.sub(r"branch=[^;]+", "branch=z9hG4bK" + uuid.uuid4().hex, self.headers[0])
        caller.sendto(wire([f"{method} {contact} SIP/2.0", via, *self.headers[1:],
                           to, f"CSeq: {seq} {method}"]), SBC)

    def receive(self, role, event, endpoint, packet, peer, headers, caller):
        self.mark(f"{role}:{event}")
        if role in ("primary", "alternate") and event == "INVITE" and role not in self.legs:
            self.legs[role] = (field(headers, "call-id"), packet, peer)
            answer(endpoint, packet, peer, "100 Trying")
        elif role == "alternate" and event in ("CANCEL", "BYE"):
            answer(endpoint, packet, peer, "200 OK", tag=True)
        elif role == "caller" and event in ("408/INVITE", "487/INVITE"):
            caller.sendto(wire([f"ACK {self.uri} SIP/2.0", *self.headers, headers["to"], "CSeq: 1 ACK"]), SBC)
        elif role == "caller" and event == "200/INVITE":
            contact = field(headers, "contact").split("<", 1)[1].split(">", 1)[0]
            self.dialog = contact, headers["to"]
            self.in_dialog(caller, "ACK", 1)

    def advance(self, caller, primary, alternate):
        if "primary" in self.legs and "sent:503" not in self.events:
            if time.monotonic() - self.started >= 2:
                _, packet, peer = self.legs["primary"]
                answer(primary, packet, peer, "503 Service Unavailable", tag=True)
                self.mark("sent:503")
        if "alternate" in self.legs and self.answer_at is None:
            _, packet, peer = self.legs["alternate"]
            headers = reply_fields(packet)
            paused = self.mode != "preserved"
            tag = "lab-hold-confirm" if paused else "lab-normal-confirm"
            body = SDP.format(port=22002 if paused else 22000)
            alternate.sendto(wire(["SIP/2.0 200 OK", headers["via"], headers["from"],
                                   headers["to"] + ";tag=" + tag, headers["call-id"], headers["cseq"],
                                   "Contact: <sip:lab@192.168.56.31:5060>",
                                   "Content-Type: application/sdp"], body), peer)
            self.mark("sent:200")
            self.answer_at = time.monotonic()
        if (self.mode == "canceled" and self.answer_at is not None and "sent:CANCEL" not in self.events
                and time.monotonic() - self.answer_at >= .5):
            caller.sendto(wire([f"CANCEL {self.uri} SIP/2.0", *self.headers,
                                f"To: <{self.uri}>", "CSeq: 1 CANCEL"]), SBC)
            self.mark("sent:CANCEL")


def run(out, mode):
    with ExitStack() as stack:
        sockets = {}
        for role, address in (("caller", CALLER), ("primary", PRIMARY), ("alternate", ALTERNATE)):
            endpoint = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            endpoint.bind(address)
            sockets[endpoint] = role
        caller, primary, alternate = sockets
        survivor = Call(caller, "preserved")
        calls = [survivor]
        original_sessions = []
        retained_sessions = None
        while time.monotonic() - survivor.started < 25:
            for endpoint in select.select(list(sockets), [], [], .05)[0]:
                event, packet, peer, headers = receive_event(endpoint)
                role = sockets[endpoint]
                call_id = field(headers, "call-id")
                if role == "caller":
                    call, = [call for call in calls if call.id == call_id]
                else:
                    matches = [call for call in calls if role in call.legs and call.legs[role][0] == call_id]
                    if not matches:
                        assert event == "INVITE", (role, event)
                        matches = [call for call in calls if role not in call.legs]
                    call, = matches
                call.receive(role, event, endpoint, packet, peer, headers, caller)
            for call in calls:
                call.advance(caller, primary, alternate)
            if len(calls) == 1 and "alternate:ACK" in survivor.events:
                original_sessions = request("list")["calls"]
                assert len(original_sessions) == 1, original_sessions
                calls.append(Call(caller, mode))
            if len(calls) == 2 and "alternate:BYE" in calls[1].events and retained_sessions is None:
                sessions = request("list")["calls"]
                if sessions == original_sessions:
                    retained_sessions = len(sessions)
                    survivor.in_dialog(caller, "BYE", 2)
                    survivor.mark("sent:BYE")
            if "caller:200/BYE" in survivor.events and "alternate:BYE" in survivor.events:
                break
        deadline = time.monotonic() + 3
        while (remaining := len(request("list")["calls"])) and time.monotonic() < deadline:
            time.sleep(.1)
        result = {
            "calls": [{"mode": call.mode, "ingress": call.id,
                       "alternate": call.legs.get("alternate", [None])[0], "events": call.events}
                      for call in calls],
            "sessions_after_teardown": retained_sessions,
            "sessions_remaining": remaining,
        }
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        assert retained_sessions == 1 and remaining == 0, result
        assert "caller:200/BYE" in survivor.events and "caller:408/INVITE" not in survivor.events, result
        stopped = calls[1]
        final = "caller:487/INVITE" if mode == "canceled" else "caller:408/INVITE"
        assert final in stopped.events and "caller:200/INVITE" not in stopped.events, result
        if mode == "canceled":
            assert "caller:200/CANCEL" in stopped.events, result


def cancel_with_active_media(out):
    sip = run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
    with ExitStack() as stack:
        survivor = sip["Call"](stack)
        survivor.setup()
        survivor.sample("before-cancel")
        survivor_ids = {leg.call_id for leg in survivor.legs}
        sessions = set(survivor.session_ids)
        caller, primary = (leg.sip for leg in survivor.legs)
        alternate = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        alternate.bind(ALTERNATE)
        roles = {caller: "caller", primary: "primary", alternate: "alternate"}
        canceled = Call(caller, "canceled")
        saw_both_sessions = False
        terminal = {"caller:200/CANCEL", "caller:487/INVITE", "alternate:ACK", "alternate:BYE"}
        while time.monotonic() - canceled.started < 25:
            for endpoint in select.select(list(roles), [], [], .05)[0]:
                event, packet, peer, headers = receive_event(endpoint)
                role = roles[endpoint]
                call_id = field(headers, "call-id")
                assert call_id not in survivor_ids, (role, event, call_id)
                if role == "caller":
                    assert call_id == canceled.id, (role, event, call_id)
                elif role in canceled.legs:
                    assert call_id == canceled.legs[role][0], (role, event, call_id)
                else:
                    assert event == "INVITE", (role, event, call_id)
                canceled.receive(role, event, endpoint, packet, peer, headers, caller)
            canceled.advance(caller, primary, alternate)
            if "alternate:INVITE" in canceled.events and not saw_both_sessions:
                pending = set(request("list")["calls"])
                assert sessions < pending and len(pending) == 2, pending
                saw_both_sessions = True
            if terminal <= canceled.events.keys() and set(request("list")["calls"]) == sessions:
                break
        else:
            raise RuntimeError(f"the canceled dialog did not drain while media remained active: {canceled.events}")

        assert saw_both_sessions and "caller:200/INVITE" not in canceled.events, canceled.events
        survivor.sample("after-cancel")
        assert list(survivor.received.values()) == [[sip["WIDTH"], sip["WIDTH"]]] * 2, survivor.received
        assert set(request("list")["calls"]) == sessions
        survivor.finish()
        result = {
            "active_dialog": [leg.call_id for leg in survivor.legs],
            "canceled_dialog": [canceled.id, canceled.legs["alternate"][0]],
            "canceled_events": canceled.events,
            "survivor_session": next(iter(sessions)),
            "samples": survivor.received,
            "sessions_remaining": request("list")["calls"],
        }
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        assert result["sessions_remaining"] == [], result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=("expired", "canceled"), default="expired")
    parser.add_argument("--preserve-media", action="store_true",
                        help="verify PCMA and RTCP on a direct call while canceling the second dialog")
    args = parser.parse_args()
    if args.preserve_media:
        if args.mode != "canceled":
            parser.error("--preserve-media requires --mode canceled")
        cancel_with_active_media(args.output)
    else:
        run(args.output, args.mode)
