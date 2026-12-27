"""Keep one confirmed call active while another times out before TM selection."""

import json
import re
import select
import socket
import sys
import time
import uuid
from contextlib import ExitStack
from pathlib import Path

from rtpengine_ng import request
from sip_cancel import CALLER, SBC, answer, invite, reply_fields, wire


PRIMARY = ("192.168.56.30", 5060)
ALTERNATE = ("192.168.56.31", 5060)
SDP = ("v=0\r\no=lab 1 1 IN IP4 192.168.56.31\r\ns=lab\r\n"
       "c=IN IP4 192.168.56.31\r\nt=0 0\r\nm=audio {port} RTP/AVP 8\r\n"
       "a=rtpmap:8 PCMA/8000\r\n")


def field(headers, name):
    return headers[name].split(":", 1)[1].strip()


class Call:
    def __init__(self, caller, *, expires):
        packet, self.headers, self.uri, call_id = invite("7000", CALLER[0])
        self.id = call_id.split(":", 1)[1].strip()
        caller.sendto(packet, SBC)
        self.started = time.monotonic()
        self.events = {}
        self.legs = {}
        self.expires = expires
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
        elif role == "caller" and event == "408/INVITE":
            caller.sendto(wire([f"ACK {self.uri} SIP/2.0", *self.headers, headers["to"], "CSeq: 1 ACK"]), SBC)
        elif role == "caller" and event == "200/INVITE":
            contact = field(headers, "contact").split("<", 1)[1].split(">", 1)[0]
            self.dialog = contact, headers["to"]
            self.in_dialog(caller, "ACK", 1)

    def advance(self, primary, alternate):
        if "primary" in self.legs and "sent:503" not in self.events:
            if time.monotonic() - self.started >= 2:
                _, packet, peer = self.legs["primary"]
                answer(primary, packet, peer, "503 Service Unavailable", tag=True)
                self.mark("sent:503")
        if "alternate" in self.legs and "sent:200" not in self.events:
            _, packet, peer = self.legs["alternate"]
            headers = reply_fields(packet)
            tag = "lab-hold-confirm" if self.expires else "lab-normal-confirm"
            body = SDP.format(port=22002 if self.expires else 22000)
            alternate.sendto(wire(["SIP/2.0 200 OK", headers["via"], headers["from"],
                                   headers["to"] + ";tag=" + tag, headers["call-id"], headers["cseq"],
                                   "Contact: <sip:lab@192.168.56.31:5060>",
                                   "Content-Type: application/sdp"], body), peer)
            self.mark("sent:200")


def main(out):
    with ExitStack() as stack:
        sockets = {}
        for role, address in (("caller", CALLER), ("primary", PRIMARY), ("alternate", ALTERNATE)):
            endpoint = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            endpoint.bind(address)
            sockets[endpoint] = role
        caller, primary, alternate = sockets
        survivor = Call(caller, expires=False)
        calls = [survivor]
        original_sessions = []
        retained_sessions = None
        while time.monotonic() - survivor.started < 25:
            for endpoint in select.select(list(sockets), [], [], .05)[0]:
                packet, peer = endpoint.recvfrom(8192)
                head = packet.split(b"\r\n", 1)[0].decode("ascii").split()
                headers = reply_fields(packet)
                role = sockets[endpoint]
                event = head[1] + "/" + headers["cseq"].split()[-1] if head[0] == "SIP/2.0" else head[0]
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
                call.advance(primary, alternate)
            if len(calls) == 1 and "alternate:ACK" in survivor.events:
                original_sessions = request("list")["calls"]
                assert len(original_sessions) == 1, original_sessions
                calls.append(Call(caller, expires=True))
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
            "calls": [{"mode": "expired" if call.expires else "preserved", "ingress": call.id,
                       "alternate": call.legs.get("alternate", [None])[0], "events": call.events}
                      for call in calls],
            "sessions_after_expiry": retained_sessions,
            "sessions_remaining": remaining,
        }
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        expired = calls[1]
        assert retained_sessions == 1 and remaining == 0, result
        assert "caller:200/BYE" in survivor.events and "caller:408/INVITE" not in survivor.events, result
        assert "caller:408/INVITE" in expired.events and "caller:200/INVITE" not in expired.events, result


if __name__ == "__main__":
    main(Path(sys.argv[1]))
