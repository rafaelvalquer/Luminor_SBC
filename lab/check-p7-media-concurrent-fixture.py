"""Drive overlapping failover calls in the disposable P7 loopback lab."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import runpy
import select
import time

from rtpengine_ng import request


SIP = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
LANES = (
    ("192.168.56.10", "192.168.56.30", "192.168.56.31"),
    ("192.168.56.11", "192.168.56.32", "192.168.56.33"),
)


def profile(path):
    trunks, groups, routes = [], {}, []
    for index, (caller, primary, alternate) in enumerate(LANES, start=1):
        pbx, first, second, group = (f"{name}_{index}" for name in ("pbx", "primary", "alternate", "operators"))
        for name, direction, address in ((pbx, "inbound", caller), (first, "outbound", primary),
                                         (second, "outbound", alternate)):
            trunks.append({"id": name, "direction": direction, "address": address, "port": 5060})
        groups[group] = {
            "strategy": "least_cost",
            "currency": "BRL",
            "members": [
                {"trunk": first, "priority": 0, "cost_micros_per_minute": 10},
                {"trunk": second, "priority": 1, "cost_micros_per_minute": 20},
            ],
            "failover": {"retries": 1, "responses": [503]},
        }
        routes.append({"inbound": pbx, "number": "7000", "route_group": group})
    path.write_text(json.dumps({
        "listener": SIP["SBC"][0], "trunks": trunks, "routes": routes, "route_groups": groups,
        "observability": {"level": "standard", "sip_ladder_trunks": ["pbx_1", "pbx_2"]},
    }))


class Lane:
    def __init__(self, stack, addresses, ssrc_base):
        caller, primary, alternate = addresses
        self.call = SIP["Call"](stack, (caller, primary), ssrc_base=ssrc_base)
        self.caller, self.primary = self.call.legs
        self.alternate = SIP["Leg"](stack, 1, (caller, alternate))

    def offer(self):
        previous_ids = set(request("list")["calls"])
        self.sequence, _ = self.caller.send_request("INVITE", body=self.caller.sdp("sendrecv"))
        self.first = SIP["forwarded_invite"](self.caller, self.primary)
        current_ids = set(request("list")["calls"])
        assert previous_ids <= current_ids, "the initial offer took over a prior relay session"
        self.ng_id, = current_ids - previous_ids

    def retry(self):
        self.primary.send_reply(self.first, "503 Service Unavailable")
        SIP["expect"](self.primary.sip, "ACK", cseq=self.first.fields["cseq"].replace("INVITE", "ACK"),
                      call_id=self.first.fields["call-id"])
        self.second = SIP["forwarded_invite"](self.caller, self.alternate)

    def answer(self):
        caller, alternate = self.caller, self.alternate
        alternate.relay_port = SIP["validate_sdp"](self.second.body, "sendrecv")
        alternate.call_id = self.second.fields["call-id"]
        assert len({caller.call_id, self.first.fields["call-id"], alternate.call_id}) == 3
        alternate.origin = f"{self.second.fields['to']};tag={alternate.local_tag}"
        alternate.destination = self.second.fields["from"]
        alternate.uri = SIP["contact"](self.second.fields)
        alternate.route = self.second.fields.get("record-route")
        alternate.send_reply(self.second, "200 OK", body=alternate.sdp("sendrecv"))
        answer = SIP["expect"](caller.sip, "SIP/2.0", cseq=f"{self.sequence} INVITE", status=200, call_id=caller.call_id)
        caller.relay_port = SIP["validate_sdp"](answer.body, "sendrecv")
        caller.destination = answer.fields["to"]
        caller.uri = SIP["contact"](answer.fields)
        caller.route = answer.fields.get("record-route")
        caller.send_request("ACK", cseq=self.sequence)
        SIP["expect"](alternate.sip, "ACK", cseq=self.second.fields["cseq"].replace("INVITE", "ACK"),
                      call_id=alternate.call_id)
        self.call.legs = [caller, alternate]

    def sample(self, phase, *, active, quiet):
        self.call.session_ids = active
        self.call.sample(phase)
        assert self.call.received[phase] == [SIP["WIDTH"]] * 2, self.call.received
        sockets = [channel for endpoint in [self.primary, *quiet] for channel in (endpoint.rtp, endpoint.rtcp)]
        ready, _, _ = select.select(sockets, [], [], .05)
        assert not ready, "media reached a rejected or inactive endpoint"

    def finish(self, *, surviving):
        self.call.hangup()
        deadline = time.monotonic() + 2
        while set(request("list")["calls"]) != surviving:
            assert time.monotonic() < deadline, "retired and surviving NG sessions did not separate"
            time.sleep(.025)

    def evidence(self):
        return {
            "caller": self.caller.address,
            "primary": self.primary.address,
            "alternate": self.alternate.address,
            "sip_ingress_sha256": sha256(self.caller.call_id.encode()).hexdigest(),
            "ng_id_sha256": sha256(self.ng_id.encode()).hexdigest(),
            "rtp": self.call.received,
        }


def drive():
    with ExitStack() as stack:
        first = Lane(stack, LANES[0], 0x12340000)
        second = Lane(stack, LANES[1], 0x12340001 + 0x100)
        first.offer()
        second.offer()
        active = {first.ng_id, second.ng_id}
        assert len(active) == 2
        second.retry()
        first.retry()
        first.answer()
        second.answer()
        assert set(request("list")["calls"]) == active
        first.sample("both-active", active=active, quiet=second.call.legs + [second.primary])
        second.sample("both-active", active=active, quiet=first.call.legs + [first.primary])
        request("query", first.ng_id)
        first.finish(surviving={second.ng_id})
        second.sample("surviving", active={second.ng_id}, quiet=first.call.legs + [first.primary])
        request("query", second.ng_id)
        second.finish(surviving=set())
        print(json.dumps({"lanes": [first.evidence(), second.evidence()], "remaining_ng_sessions": 0}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path)
    args = parser.parse_args()
    if args.profile is None:
        drive()
    else:
        profile(args.profile)
