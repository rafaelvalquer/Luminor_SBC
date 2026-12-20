"""Drive overlapping failover calls in the disposable P7 loopback lab."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import runpy
import select
import struct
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


class QualityCall(SIP["Call"]):
    """Emit SR/RR pairs with distinct loss and jitter per reporter."""

    switched_source = False

    def source_id(self, side):
        if self.switched_source and side == 0:
            return self.ssrc_base + 2
        return super().source_id(side)

    def sample_rtcp(self, name):
        ssrcs = [self.source_id(side) for side in range(2)]
        # Distinct SR timestamps on both legs and in successive samples.
        ntp = [self.sequence * 2 + side + 1 for side in range(2)]
        last_seq = self.sequence - 1
        sent = sum(self.received[phase][0] for phase in self.received)
        packet_counts = [SIP["WIDTH"] if self.switched_source else sent, sent]
        self.forward_rtcp(name, [
            struct.pack("!BBH6I", 0x80, 200, 6, ssrc, 0xE0080000, stamp << 16,
                        last_seq * 160, count, count * 160)
            for ssrc, stamp, count in zip(ssrcs, ntp, packet_counts, strict=True)
        ])
        time.sleep(.045)
        # Synthetic reports exercise the NG observation independently of the loss-free RTP.
        lane = (self.ssrc_base >> 8) & 1
        self.forward_rtcp(name, [
            struct.pack("!BBH7I", 0x81, 201, 7, ssrc, ssrcs[1 - side],
                        ((16 + 16 * lane + 8 * side) << 24) | (side + 1),
                        last_seq, 160 + 80 * lane + 40 * side, ntp[1 - side], 1311)
            for side, ssrc in enumerate(ssrcs)
        ])

    def forward_rtcp(self, name, packets):
        for leg, packet in zip(self.legs, packets, strict=True):
            leg.rtcp.sendto(packet, (SIP["SBC"][0], leg.relay_port + 1))
        for side, leg in enumerate(self.legs):
            packet, source = leg.rtcp.recvfrom(2048)
            assert source == (SIP["SBC"][0], leg.relay_port + 1), (name, source)
            assert packet == packets[1 - side], (name, packet.hex())


class Lane:
    def __init__(self, stack, addresses, ssrc_base, quality=False):
        caller, primary, alternate = addresses
        call = QualityCall if quality else SIP["Call"]
        self.call = call(stack, (caller, primary), ssrc_base=ssrc_base)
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


def drive(quality=False, source_switch=False, window_reinvite=False):
    with ExitStack() as stack:
        first = Lane(stack, LANES[0], 0x12340000, quality)
        second = Lane(stack, LANES[1], 0x12340001 + 0x100, quality)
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
        if window_reinvite:
            first.call.renegotiate(0, "resume")
        second.sample("both-active", active=active, quiet=first.call.legs + [first.primary])
        if window_reinvite:
            second.call.renegotiate(1, "resume")
        request("query", first.ng_id)
        first.finish(surviving={second.ng_id})
        if quality:
            # The relay admits one quality sample per reporting SSRC per second.
            time.sleep(1.05)
        if source_switch:
            second.call.switched_source = True
        second.sample("surviving", active={second.ng_id}, quiet=first.call.legs + [first.primary])
        request("query", second.ng_id)
        second.finish(surviving=set())
        print(json.dumps({"lanes": [first.evidence(), second.evidence()], "remaining_ng_sessions": 0}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--rtcp-quality", action="store_true")
    parser.add_argument("--rtcp-source-switch", action="store_true")
    parser.add_argument("--rtcp-window-reinvite", action="store_true")
    args = parser.parse_args()
    if args.rtcp_window_reinvite and (not args.rtcp_quality or args.profile is not None):
        parser.error("--rtcp-window-reinvite requires the RTCP call fixture")
    if args.rtcp_source_switch and (not args.rtcp_quality or args.profile is not None):
        parser.error("--rtcp-source-switch requires the RTCP call fixture")
    if args.profile is None:
        drive(args.rtcp_quality, args.rtcp_source_switch, args.rtcp_window_reinvite)
    else:
        profile(args.profile)
