"""Measure RTP continuity during real SIP renegotiations on a disposable loopback lab."""

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from runpy import run_path
import secrets
import select
import socket
import struct
import time

from rtpengine_ng import request
from sip_cancel import wire


SBC = ("192.168.56.20", 5060)
ENDPOINTS = ("192.168.56.10", "192.168.56.30")
MEDIA = (21000, 22000)
WIDTH = 8


@dataclass
class Message:
    start: str
    fields: dict
    body: str

    @classmethod
    def receive(cls, channel, timeout):
        if isinstance(channel, TCPPeer) and channel.pending():
            ready = [channel]
        else:
            ready, _, _ = select.select([channel], [], [], timeout)
        if not ready:
            raise TimeoutError(f"no SIP message at {channel.getsockname()}")
        head, separator, body = channel.recv(65535).decode("ascii").partition("\r\n\r\n")
        assert separator
        start, *lines = head.split("\r\n")
        fields = {line.split(":", 1)[0].lower(): line.split(":", 1)[1].strip() for line in lines}
        assert len(body) == int(fields.get("content-length", 0)), start
        return cls(start, fields, body)

    @property
    def method(self):
        return self.start.split()[0]

    @property
    def status(self):
        return int(self.start.split()[1]) if self.method == "SIP/2.0" else None


def expect(channel, method, *, cseq=None, status=None, call_id=None):
    deadline = time.monotonic() + 4
    while True:
        message = Message.receive(channel, max(0, deadline - time.monotonic()))
        assert message.method != "BYE" or method == "BYE", f"premature {message.start}"
        if message.status is not None and 100 <= message.status < 200 and message.status != status:
            continue
        if message.method == method and (cseq is None or message.fields["cseq"] == cseq):
            if status is not None:
                assert message.status == status, (message.start, message.fields.get("cseq"))
            if call_id is not None:
                assert message.fields["call-id"] == call_id, message.fields
            return message
        # Only a retransmission of an earlier INVITE is allowed while waiting for its ACK.
        if (method != "ACK" or message.method != "INVITE" or
                message.fields.get("cseq") != cseq.replace("ACK", "INVITE")):
            raise AssertionError(f"expected {method} {cseq or ''}, received {message.start}")


def contact(headers):
    match = re.search(r"sips?:[^>\s]+", headers["contact"])
    assert match, headers["contact"]
    return match.group()


def forwarded_invite(origin, peer, call_id=None):
    # TLS control records can make the caller readable before the peer handshake.
    if origin.transport == "tls":
        return expect(peer.sip, "INVITE", call_id=call_id)
    deadline = time.monotonic() + 4
    while True:
        ready, _, _ = select.select([origin.sip, peer.sip], [], [], max(0, deadline - time.monotonic()))
        if peer.sip in ready:
            return expect(peer.sip, "INVITE", call_id=call_id)
        if not ready:
            raise TimeoutError("peer did not receive INVITE")
        response = Message.receive(origin.sip, 0)
        assert response.status and 100 <= response.status < 200, ("before peer INVITE", response.start)


def validate_sdp(body, direction, payload_type=8, *, relay_address=None):
    relay_address = relay_address or SBC[0]
    lines = body.splitlines()
    assert f"c=IN IP4 {relay_address}" in lines, body
    media, = [line.split() for line in lines if line.startswith("m=audio ")]
    assert media[2:] == ["RTP/AVP", str(payload_type)], body
    observed = [line.removeprefix("a=") for line in lines if line in (
        "a=sendrecv", "a=sendonly", "a=recvonly", "a=inactive")]
    assert observed in ([direction], []) and (observed or direction == "sendrecv"), body
    rtp_port = int(media[1])
    rtcp_ports = [int(line.split()[0].removeprefix("a=rtcp:")) for line in lines if line.startswith("a=rtcp:")]
    assert not rtcp_ports or rtcp_ports == [rtp_port + 1], body
    return rtp_port


class TCPPeer:
    """Fixture endpoint for a single SIP connection."""

    def __init__(self, stack, address, remote=None, *, tls_context=None):
        self.stack = stack
        self.tls_context = tls_context
        self.channel = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        self.channel.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.channel.bind(address)
        self.channel.settimeout(4)
        self.connection = None
        if remote is None:
            self.channel.listen(1)
        else:
            self.channel.connect(remote)
            self.connection = self.channel
            if tls_context:
                self.connection = stack.enter_context(tls_context.wrap_socket(self.channel, server_hostname="sbc"))

    def fileno(self):
        return (self.connection or self.channel).fileno()

    def getsockname(self):
        return (self.connection or self.channel).getsockname()

    def pending(self):
        return self.connection.pending() if self.tls_context and self.connection else 0

    def recv(self, limit):
        deadline = time.monotonic() + 4
        if self.connection is None:
            connection, _ = self.channel.accept()
            self.connection = self.stack.enter_context(connection)
            if self.tls_context:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("no time left for the SIP TLS handshake")
                connection.settimeout(remaining)
                self.connection = self.stack.enter_context(self.tls_context.wrap_socket(connection, server_side=True))

        def receive(size):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("incomplete SIP TCP message")
            self.connection.settimeout(remaining)
            data = self.connection.recv(size)
            assert data, "SIP TCP peer closed before completing its message"
            return data

        frame = bytearray()
        while not frame.endswith(b"\r\n\r\n"):
            assert len(frame) < limit, "SIP TCP headers exceeded fixture limit"
            frame.extend(receive(1))
        length = re.search(rb"(?im)^Content-Length:[ \t]*(\d+)[ \t]*\r$", frame)
        assert length, "SIP TCP message must declare Content-Length"
        expected = len(frame) + int(length[1])
        assert expected <= limit, "SIP TCP message exceeded fixture limit"
        while len(frame) < expected:
            frame.extend(receive(expected - len(frame)))
        return frame

    def send(self, message):
        self.connection.sendall(message)


class Leg:
    def __init__(self, stack, side, endpoints=ENDPOINTS, *, signaling=None, transport="udp", tls_context=None):
        signaling = signaling or SBC
        self.side = side
        self.address = endpoints[side]
        self.transport = transport
        self.local_tag = secrets.token_hex(6)
        self.origin = f"<sip:lab{side}@{self.address}>;tag={self.local_tag}"
        scheme = "sips" if transport == "tls" else "sip"
        self.uri = f"{scheme}:7000@{signaling[0]}:{signaling[1]}"
        self.destination = f"<{self.uri}>"
        self.call_id = f"{secrets.token_hex(10)}@{self.address}"
        self.cseq = 0
        self.version = 0
        self.route = None
        if transport == "tls":
            assert tls_context is not None
            self.sip = TCPPeer(stack, (self.address, 5061), signaling if side == 0 else None,
                               tls_context=tls_context)
        elif transport == "tcp":
            self.sip = TCPPeer(stack, (self.address, 0), signaling) if side == 0 else TCPPeer(stack, (self.address, 5060))
        else:
            self.sip = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            self.sip.bind((self.address, 5060))
            self.sip.connect(signaling)
        self.signaling_port = self.sip.getsockname()[1]
        contact_transport = ";transport=tcp" if transport == "tcp" else ""
        self.contact = f"<{scheme}:lab{side}@{self.address}:{self.signaling_port}{contact_transport}>"
        self.rtp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.rtp.bind((self.address, MEDIA[side]))
        self.rtp.setblocking(False)
        self.rtcp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.rtcp.bind((self.address, MEDIA[side] + 1))
        self.rtcp.settimeout(1)
        self.relay_port = None

    def sdp(self, direction, *, codec="PCMA"):
        self.version += 1
        payload_type = {"PCMA": 8, "PCMU": 0}[codec]
        return "\r\n".join(("v=0", f"o=lab {9000 + self.side} {self.version} IN IP4 {self.address}",
                            "s=luminor-reinvite", f"c=IN IP4 {self.address}", "t=0 0",
                            f"m=audio {MEDIA[self.side]} RTP/AVP {payload_type}",
                            f"a=rtpmap:{payload_type} {codec}/8000",
                            f"a={direction}", ""))

    def send_request(self, method, *, branch=None, body="", cseq=None, uri=None, headers=()):
        if cseq is None:
            self.cseq += 1
            cseq = self.cseq
        branch = branch or f"z9hG4bK{secrets.token_hex(10)}"
        fields = [f"{method} {uri or self.uri} SIP/2.0",
                  f"Via: SIP/2.0/{self.transport.upper()} {self.address}:{self.signaling_port};branch={branch};rport",
                  f"From: {self.origin}", f"To: {self.destination}", f"Call-ID: {self.call_id}",
                  f"CSeq: {cseq} {method}", f"Contact: {self.contact}", "Max-Forwards: 70"]
        if self.route:
            fields.append(f"Route: {self.route}")
        fields.extend(headers)
        if body:
            fields.append("Content-Type: application/sdp")
        self.sip.send(wire(fields, body))
        return cseq, branch

    def send_reply(self, invite, status, *, body="", headers=()):
        fields = [f"SIP/2.0 {status}"]
        for name in ("via", "from", "to", "call-id", "cseq"):
            value = invite.fields[name]
            if name == "to" and ";tag=" not in value:
                value += f";tag={self.local_tag}"
            fields.append(f"{name}: {value}")
        fields.append(f"Contact: {self.contact}")
        fields.extend(headers)
        if body:
            fields.append("Content-Type: application/sdp")
        self.sip.send(wire(fields, body))


class Call:
    def __init__(self, stack, endpoints=ENDPOINTS, *, ssrc_base=0x12340000, signaling=None,
                 relay_address=None, transport="udp", caller_netns=None, callee_signaling=None, callee_netns=None,
                 tls_contexts=(None, None), relay_addresses=None):
        signaling = signaling or SBC
        def leg_in_namespace(side, target, namespace):
            options = dict(signaling=target, transport=transport, tls_context=tls_contexts[side])
            if namespace is None:
                return Leg(stack, side, endpoints, **options)
            with open("/proc/self/ns/net", "rb") as current, open(namespace, "rb") as isolated:
                os.setns(isolated.fileno(), os.CLONE_NEWNET)
                try:
                    return Leg(stack, side, endpoints, **options)
                finally:
                    os.setns(current.fileno(), os.CLONE_NEWNET)
        self.legs = [leg_in_namespace(0, signaling, caller_netns),
                     leg_in_namespace(1, callee_signaling or signaling, callee_netns)]
        self.relay_address = relay_address or signaling[0]
        self.relay_addresses = relay_addresses or (self.relay_address, self.relay_address)
        self.ssrc_base = ssrc_base
        self.samples = (0x55 ^ (ssrc_base & 0xff), 0xd5 ^ (ssrc_base & 0xff))
        self.sequence = 1000
        self.received = {}
        self.codec = "PCMA"
        self.payload_type = 8

    def setup(self, codec="PCMA"):
        invite = self.establish(codec)
        self.session_ids = request("list")["calls"]
        assert len(self.session_ids) == 1, self.session_ids
        return invite

    def establish(self, codec="PCMA"):
        caller, callee = self.legs
        self.codec = codec
        self.payload_type = {"PCMA": 8, "PCMU": 0}[codec]
        cseq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv", codec=codec))
        invite = forwarded_invite(caller, callee)
        callee.relay_port = validate_sdp(invite.body, "sendrecv", self.payload_type, relay_address=self.relay_addresses[1])
        callee.call_id = invite.fields["call-id"]
        assert caller.call_id != callee.call_id
        callee.origin = f"{invite.fields['to']};tag={callee.local_tag}"
        callee.destination = invite.fields["from"]
        callee.uri = contact(invite.fields)
        callee.route = invite.fields.get("record-route")
        callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv", codec=codec))
        response = expect(caller.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=200, call_id=caller.call_id)
        caller.relay_port = validate_sdp(response.body, "sendrecv", self.payload_type, relay_address=self.relay_addresses[0])
        caller.destination = response.fields["to"]
        caller.uri = contact(response.fields)
        caller.route = response.fields.get("record-route")
        caller.send_request("ACK", cseq=cseq)
        expect(callee.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=callee.call_id)
        return invite

    def source_id(self, side):
        return self.ssrc_base + side

    def sample(self, name):
        hits = [set(), set()]
        first = self.sequence
        for seq in range(first, first + WIDTH):
            for index, leg in enumerate(self.legs):
                packet = struct.pack("!BBHII", 0x80, self.payload_type, seq, seq * 160, self.source_id(index))
                packet += bytes([self.samples[index]]) * 160
                leg.rtp.sendto(packet, (self.relay_addresses[index], leg.relay_port))
            deadline = time.monotonic() + .02
            while True:
                ready, _, _ = select.select([leg.rtp for leg in self.legs], [], [], max(0, deadline - time.monotonic()))
                if not ready:
                    break
                for index, leg in enumerate(self.legs):
                    if leg.rtp not in ready:
                        continue
                    packet, source = leg.rtp.recvfrom(8192)
                    assert source == (self.relay_addresses[index], leg.relay_port), (name, source, leg.relay_port)
                    v, payload, received, timestamp, ssrc = struct.unpack("!BBHII", packet[:12])
                    if received < first:
                        continue
                    expected = (0x80, self.payload_type, received * 160, self.source_id(1 - index))
                    assert (v, payload, timestamp, ssrc) == expected, (name, packet[:12].hex())
                    assert packet[12:] == bytes([self.samples[1 - index]]) * 160
                    assert received not in hits[index] and first <= received <= seq, (name, index, received)
                    hits[index].add(received)
        self.sequence += WIDTH
        self.received[name] = list(map(len, hits))
        self.sample_rtcp(name)
        assert set(request("list")["calls"]) == set(self.session_ids), name

    def sample_rtcp(self, name):
        for index, leg in enumerate(self.legs):
            payload = struct.pack("!BBHI", 0x80, 201, 1, self.source_id(index))
            leg.rtcp.sendto(payload, (self.relay_addresses[index], leg.relay_port + 1))
        for index, leg in enumerate(self.legs):
            payload, source = leg.rtcp.recvfrom(2048)
            assert source == (self.relay_addresses[index], leg.relay_port + 1), (name, source)
            assert payload == struct.pack("!BBHI", 0x80, 201, 1, self.source_id(1 - index)), (name, payload.hex())

    def renegotiate(self, side, kind, *, rejected=488, cancel=False, proposed=None):
        origin, peer = (self.legs[side], self.legs[1 - side])
        if proposed is None:
            proposed = "sendrecv" if kind == "resume" else "sendonly"
        cseq, branch = origin.send_request("INVITE", body=origin.sdp(proposed, codec=self.codec))
        invite = forwarded_invite(origin, peer, call_id=peer.call_id)
        assert validate_sdp(
            invite.body, proposed, self.payload_type, relay_address=self.relay_addresses[1 - side]
        ) == peer.relay_port, invite.body
        assert f";tag={peer.local_tag}" in invite.fields["to"], invite.fields
        self.sample(f"{kind}-pending")
        response_code = rejected if kind == "reject" else 200
        if cancel:
            peer.send_reply(invite, "180 Ringing")
            expect(origin.sip, "SIP/2.0", status=180, call_id=origin.call_id, cseq=f"{cseq} INVITE")
            origin.send_request("CANCEL", cseq=cseq, branch=branch)
            cancellation = expect(peer.sip, "CANCEL", cseq=invite.fields["cseq"].replace("INVITE", "CANCEL"),
                                  call_id=peer.call_id)
            assert cancellation.fields["via"] == invite.fields["via"], (cancellation.fields, invite.fields)
            peer.send_reply(cancellation, "200 OK")
            cancel_response = expect(origin.sip, "SIP/2.0", status=200, call_id=origin.call_id, cseq=f"{cseq} CANCEL")
            assert cancel_response.fields["to"] == origin.destination, cancel_response.fields
            self.sample("cancel-pending")
        if kind == "reject":
            status = {488: "488 Not Acceptable Here", 487: "487 Request Terminated", 503: "503 Service Unavailable"}[rejected]
            peer.send_reply(invite, status)
        else:
            direction = "recvonly" if kind == "hold" else "sendrecv"
            peer.send_reply(invite, "200 OK", body=peer.sdp(direction, codec=self.codec))
        response = expect(origin.sip, "SIP/2.0", status=response_code, call_id=origin.call_id, cseq=f"{cseq} INVITE")
        assert response.fields["to"] == origin.destination, response.fields
        if kind == "reject":
            assert response.body == "", response.body
        else:
            assert validate_sdp(
                response.body, direction, self.payload_type, relay_address=self.relay_addresses[side]
            ) == origin.relay_port, response.body
        origin.send_request("ACK", cseq=cseq, branch=branch if kind == "reject" else None)
        ack = expect(peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=peer.call_id)
        if kind == "reject":
            assert ack.fields["via"] == invite.fields["via"], (ack.fields, invite.fields)
        self.sample(f"{kind}-settled")

    def finish(self):
        self.hangup()
        wait_empty_media()

    def hangup(self):
        origin, peer = self.legs
        cseq, _ = origin.send_request("BYE")
        bye = expect(peer.sip, "BYE", call_id=peer.call_id)
        peer.send_reply(bye, "200 OK")
        expect(origin.sip, "SIP/2.0", cseq=f"{cseq} BYE", status=200, call_id=origin.call_id)


def wait_empty_media():
    deadline = time.monotonic() + 2
    while request("list")["calls"]:
        assert time.monotonic() < deadline, "RTPengine kept a session after BYE"
        time.sleep(.05)


def run(mode, side, status, cancel=False, *, codec="PCMA", call_factory=Call):
    with ExitStack() as stack:
        call = call_factory(stack)
        call.setup(codec)
        call.sample("original")
        call.renegotiate(side, "reject", rejected=status, cancel=cancel)
        call.renegotiate(side, "hold")
        call.renegotiate(side, "resume")
        call.finish()
        bi = [WIDTH, WIDTH]
        held = [0, WIDTH] if side == 0 else [WIDTH, 0]
        expected = {"original": bi, "reject-pending": bi, "reject-settled": bi,
                    "hold-pending": bi, "hold-settled": held, "resume-pending": held, "resume-settled": bi}
        if cancel:
            expected["cancel-pending"] = bi
        print(json.dumps({"offerer": ("caller", "callee")[side], "peer_rejection": status, "real_cancel": cancel,
                          "codec": codec,
                          "relay_ports": [leg.relay_port for leg in call.legs],
                          "rtp": call.received, "rtcp_bidirectional": True, "sessions_remaining": 0,
                          "expected_deferred_rtp": expected}), flush=True)
        if mode == "deferred":
            assert call.received == expected, call.received
        else:
            # Legacy may apply an offer early, but must remain functional after settling.
            for phase in ("original", "reject-settled", "hold-settled", "resume-settled"):
                assert call.received[phase] == expected[phase], (phase, call.received)


def check_prack_transaction():
    with ExitStack() as stack:
        call = Call(stack)
        call.setup()
        offerer, peer = call.legs
        cseq, branch = offerer.send_request("INVITE", body=offerer.sdp("sendonly"),
                                           headers=("Supported: 100rel",))
        invite = forwarded_invite(offerer, peer, call_id=peer.call_id)
        assert "100rel" in invite.fields["supported"], invite.fields
        peer.send_reply(invite, "183 Session Progress", body=peer.sdp("recvonly"),
                        headers=("Require: 100rel", "RSeq: 971"))
        early = expect(offerer.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=183,
                       call_id=offerer.call_id)
        prack_cseq, _ = offerer.send_request("PRACK", headers=(f"RAck: {early.fields['rseq']} {cseq} INVITE",))
        prack = expect(peer.sip, "PRACK", call_id=peer.call_id)
        rack = prack.fields.get("rack")
        # Even a negative answer to PRACK must leave the INVITE transaction intact.
        peer.send_reply(prack, "481 Call/Transaction Does Not Exist")
        expect(offerer.sip, "SIP/2.0", cseq=f"{prack_cseq} PRACK", status=481, call_id=offerer.call_id)
        peer.send_reply(invite, "488 Not Acceptable Here")
        expect(offerer.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=488, call_id=offerer.call_id)
        offerer.send_request("ACK", cseq=cseq, branch=branch)
        expect(peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=peer.call_id)
        call.sample("after-prack-and-invite-rejections")
        assert call.received["after-prack-and-invite-rejections"] == [WIDTH, WIDTH], call.received
        call.finish()
        print(json.dumps({"prack_status": 481, "invite_status": 488, "outbound_rack": rack,
                          "rtp": call.received, "sessions_remaining": 0}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("legacy", "deferred"))
    parser.add_argument("extra_cancel", type=int, choices=(0, 1))
    parser.add_argument("--prack-transaction", action="store_true")
    parser.add_argument("--codec", choices=("PCMA", "PCMU"), default="PCMA")
    parser.add_argument("--cancel-side", choices=("caller", "callee"), default="caller")
    parser.add_argument("--rtcp-report-blocks", action="store_true")
    args = parser.parse_args()
    if args.cancel_side == "callee" and (args.mode != "deferred" or not args.extra_cancel or args.prack_transaction):
        parser.error("--cancel-side callee requires the deferred CANCEL scenario")
    if args.prack_transaction:
        if args.codec != "PCMA" or args.rtcp_report_blocks:
            parser.error("--prack-transaction requires the standard PCMA fixture")
        check_prack_transaction()
    else:
        call_factory = Call
        if args.rtcp_report_blocks:
            quality_call = run_path(str(Path(__file__).with_name("check-p7-media-concurrent-fixture.py")))["QualityCall"]

            class PacedQualityCall(quality_call):
                def sample(self, name):
                    settled = name.endswith("-settled")
                    if settled:
                        time.sleep(1.05)
                    super().sample(name)
                    if settled or name == "original":
                        time.sleep(1.05)

            call_factory = PacedQualityCall
        run(args.mode, 0, 488, codec=args.codec, call_factory=call_factory)
        run(args.mode, 1, 487, codec=args.codec, call_factory=call_factory)
        if args.extra_cancel:
            side = int(args.cancel_side == "callee")
            run(args.mode, side, 487, cancel=True, codec=args.codec, call_factory=call_factory)
