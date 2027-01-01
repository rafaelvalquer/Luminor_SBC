"""Verify RTCP multiplexing selected by SIP trunk, including failover and reverse offers."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import struct
import subprocess
import sys

from rtpengine_ng import request


LAB = Path(__file__).resolve().parent
HOLD = run_path(str(LAB / "verify-trunk-hold.py"))
SIP, SUPPORT = HOLD["SIP"], HOLD["SUPPORT"]
PRIMARY = "192.168.56.31"


def compile_profile(out, modules, enabled, primary_enabled, deferred):
    trunks = [
        {"id": name, "direction": direction, "address": address, "port": 5060}
        for name, direction, address in zip(
            ("incoming", "provider"), ("inbound", "outbound"), SIP["ENDPOINTS"], strict=True
        )
    ]
    route = {"inbound": "incoming", "number": "7000", "outbound": "provider"}
    profile = {"listener": SIP["SBC"][0], "trunks": trunks, "routes": [route]}
    if enabled is not None:
        trunks[1]["rtcp_mux"] = enabled
    if primary_enabled is not None:
        trunks.append({"id": "primary", "direction": "outbound", "address": PRIMARY, "port": 5060,
                       "rtcp_mux": primary_enabled})
        route.pop("outbound")
        route["route_group"] = "egress"
        profile["route_groups"] = {"egress": {
            "strategy": "priority", "currency": "BRL",
            "members": [{"trunk": name, "priority": rank, "cost_micros_per_minute": rank}
                        for rank, name in enumerate(("primary", "provider"), start=1)],
            "failover": {"retries": 1, "responses": [503]},
        }}
        if enabled:
            route["request_domain"] = "carrier.invalid"
            profile["sip_listeners"] = {"access": {
                "bind": SIP["SBC"][0], "port": SIP["SBC"][1], "transport": "udp",
            }}
            for trunk in trunks:
                trunk["listener"] = "access"
            profile["header_rules"] = [{
                "name": "mux-observation", "priority": 1, "direction": "outbound", "message": "request",
                "method": "INVITE", "inbound": "incoming", "prefix": "7000", "header": "X-SBC-Mux-Test",
                "operation": "add", "value": "enabled-route", "enabled": True,
            }]
    source, artifact = out / "profile.json", out / "opensips.cfg"
    source.write_text(json.dumps(profile), encoding="utf-8")
    compile_flags = ["--ng-context-identity", "--negotiated-v5"] if deferred else []
    subprocess.run([sys.executable, "-B", HOLD["COMPILER"], source, "--out", artifact, *compile_flags], check=True)
    raw = artifact.read_text(encoding="utf-8")
    if deferred:
        anchor = 'loadmodule "rtp_relay.so"'
        modes = ('codec_transactions', 'codec_deferred_reoffers', 'codec_reliable_reoffers')
        raw = raw.replace(anchor, anchor + "".join(f'\nmodparam("rtp_relay", "{mode}", 1)' for mode in modes), 1)
        entities = 'loadmodule "b2b_entities.so"'
        raw = raw.replace(entities, entities + '\nmodparam("b2b_entities", "passthru_prack", 1)', 1)
    artifact.write_text(f'mpath="{modules.rstrip("/")}/"\n' + raw, encoding="utf-8")
    return artifact, raw


def set_callee_dialog(callee, invite):
    callee.call_id = invite.fields["call-id"]
    callee.origin = f"{invite.fields['to']};tag={callee.local_tag}"
    callee.destination = invite.fields["from"]
    callee.uri = SIP["contact"](invite.fields)


def media_ports(message, relay, mux):
    lines = message.body.splitlines()
    assert f"c=IN IP4 {relay}" in lines, message.body
    assert ("a=rtcp-mux" in lines) == mux, message.body
    description, = [line.split() for line in lines if line.startswith("m=audio ")]
    assert description[2:] == ["RTP/AVP", "8"], message.body
    port = int(description[1])
    return port, port if mux else port + 1


def exchange_media(call, offer_to_callee, answer_to_caller, *, offer_mux, negotiated_mux, sequence):
    caller, callee = call.legs
    a_rtp, a_rtcp = media_ports(answer_to_caller, call.relay_address, False)
    b_rtp, _ = media_ports(offer_to_callee, call.relay_address, offer_mux)
    b_rtcp = b_rtp if negotiated_mux else b_rtp + 1
    rtcp_at_callee = callee.rtp if negotiated_mux else callee.rtcp

    def exchange(channels, ports, packets):
        for channel, port, packet in zip(channels, ports, packets, strict=True):
            channel.sendto(packet, (call.relay_address, port))
        for index, (channel, port) in enumerate(zip(channels, ports, strict=True)):
            channel.settimeout(1)
            assert channel.recvfrom(2048) == (packets[1 - index], (call.relay_address, port))

    rtp = tuple(struct.pack("!BBHII", 0x80, 8, sequence, sequence * 160, 90 + index)
                + bytes([33 + index]) * 160 for index in range(2))
    reports = tuple(struct.pack("!BBHI", 0x80, 201, 1, 90 + index) for index in range(2))
    exchange((caller.rtp, callee.rtp), (a_rtp, b_rtp), rtp)
    exchange((caller.rtcp, rtcp_at_callee), (a_rtcp, b_rtcp), reports)


def verify_call(stack, *, offered_mux, accepted_mux, primary_enabled, deferred=False):
    call = SIP["Call"](stack)
    caller, callee = call.legs
    primary = (SIP["Leg"](stack, 1, (caller.address, PRIMARY)) if primary_enabled is not None else None)
    cseq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    if primary is not None:
        first = SIP["forwarded_invite"](caller, primary)
        if offered_mux:
            assert first.fields.get("x-sbc-mux-test") == "enabled-route"
        media_ports(first, call.relay_address, primary_enabled)
        primary.send_reply(first, "503 Service Unavailable")
        SIP["expect"](primary.sip, "ACK", call_id=first.fields["call-id"])
    invite = SIP["forwarded_invite"](caller, callee)
    if primary_enabled is not None and offered_mux:
        assert "sip:7000@carrier.invalid:5060" in invite.start
        assert invite.fields.get("x-sbc-mux-test") == "enabled-route"
    media_ports(invite, call.relay_address, offered_mux)
    set_callee_dialog(callee, invite)
    answer = callee.sdp("sendrecv")
    if accepted_mux:
        answer += "a=rtcp-mux\r\n"
    callee.send_reply(invite, "200 OK", body=answer)
    final = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} INVITE")
    caller.destination = final.fields["to"]
    caller.uri = SIP["contact"](final.fields)
    caller.send_request("ACK", cseq=cseq)
    SIP["expect"](callee.sip, "ACK", call_id=callee.call_id)
    exchange_media(call, invite, final, offer_mux=offered_mux, negotiated_mux=accepted_mux, sequence=1)

    next_seq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    next_offer = SIP["forwarded_invite"](caller, callee, call_id=callee.call_id)
    next_mux = accepted_mux if deferred else offered_mux
    media_ports(next_offer, call.relay_address, next_mux)
    next_answer = callee.sdp("sendrecv")
    if accepted_mux:
        next_answer += "a=rtcp-mux\r\n"
    callee.send_reply(next_offer, "200 OK", body=next_answer)
    next_final = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{next_seq} INVITE")
    caller.send_request("ACK", cseq=next_seq)
    SIP["expect"](callee.sip, "ACK", call_id=callee.call_id)
    exchange_media(call, next_offer, next_final, offer_mux=next_mux, negotiated_mux=accepted_mux, sequence=2)

    reverse_sdp = callee.sdp("sendrecv")
    if accepted_mux:
        reverse_sdp += "a=rtcp-mux\r\n"
    reverse_seq, _ = callee.send_request("INVITE", body=reverse_sdp)
    reverse = SIP["forwarded_invite"](callee, caller, call_id=caller.call_id)
    media_ports(reverse, call.relay_address, False)
    caller.send_reply(reverse, "200 OK", body=caller.sdp("sendrecv"))
    reverse_answer = SIP["expect"](callee.sip, "SIP/2.0", status=200, call_id=callee.call_id,
                                   cseq=f"{reverse_seq} INVITE")
    callee.send_request("ACK", cseq=reverse_seq)
    SIP["expect"](caller.sip, "ACK", call_id=caller.call_id)
    exchange_media(call, reverse_answer, reverse, offer_mux=accepted_mux, negotiated_mux=accepted_mux, sequence=3)
    if accepted_mux:
        rejected_seq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
        rejected = SIP["forwarded_invite"](caller, callee, call_id=callee.call_id)
        callee.send_reply(rejected, "488 Not Acceptable Here")
        SIP["expect"](callee.sip, "ACK", call_id=callee.call_id)
        SIP["expect"](caller.sip, "SIP/2.0", status=488, call_id=caller.call_id,
                      cseq=f"{rejected_seq} INVITE")
        caller.send_request("ACK", cseq=rejected_seq, branch=branch)
        exchange_media(call, reverse_answer, reverse, offer_mux=True, negotiated_mux=True, sequence=4)
    call.finish()
    assert request("list")["calls"] == []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--opensips", required=True)
    parser.add_argument("--modules", required=True)
    parser.add_argument("--rtpengine", required=True)
    parser.add_argument("--deferred", action="store_true")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    for ip in (*SIP["ENDPOINTS"], SIP["SBC"][0], PRIMARY):
        subprocess.run(["ip", "addr", "add", f"{ip}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    media_settings = ["--codec-direction-limits=2,2,1,1"] if args.deferred else []
    with ExitStack() as runtime_stack:
        media = SUPPORT["start"](runtime_stack, [args.rtpengine, "--config-file=none",
            "--foreground", "--table=-1", f"--interface={SIP['SBC'][0]}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr", *media_settings],
            args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        legacy = None
        for name, enabled, accepted, primary in (
            ("legacy", None, False, None), ("explicit-off", False, False, None),
            ("direct-accepted", True, True, None), ("direct-declined", True, False, None),
            ("failover-enables", True, True, False), ("failover-disables", False, False, True),
        ):
            out = args.out / name
            out.mkdir()
            artifact, raw = compile_profile(out, args.modules, enabled, primary, args.deferred)
            if name == "legacy":
                legacy = raw
            if name == "explicit-off":
                assert raw == legacy
            with ExitStack() as stack:
                sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", artifact], out / "sip.log")
                HOLD["wait_for_sip"](sip)
                verify_call(stack, offered_mux=bool(enabled), accepted_mux=accepted,
                            primary_enabled=primary, deferred=args.deferred)
            print(json.dumps({"case": name, "accepted_mux": accepted, "rtp_rtcp_bidirectional": True,
                              "sessions_remaining": 0}), flush=True)


if __name__ == "__main__":
    main()
