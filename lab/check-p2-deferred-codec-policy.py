"""Exercise the real B2B request policy and audit the resulting NG generations."""

import argparse
from collections import defaultdict
from contextlib import ExitStack
import io
import json
from pathlib import Path
from queue import Queue
from runpy import run_path
import select
import struct

from rtpengine_ng import exchange, request

HERE = Path(__file__).resolve().parent
SIP = run_path(str(HERE / "check-p2-deferred-reinvite-sip.py"))
MEDIA = run_path(str(HERE / "check-p2-ng-rollback.py"))
HEADER = "X-Luminor-Test-Codec-Transition"
EMPTY_QUOTA = dict.fromkeys(MEDIA["EXPECTED_USAGE"], 0)


def sdp_as(body, source, target):
    def media_type(codec):
        return {"PCMA": 8, "PCMU": 0, "G729": 18}[codec]

    old_pt, new_pt = media_type(source), media_type(target)
    mapping = f"a=rtpmap:{new_pt} {target}/8000"
    if target == "G729":
        mapping += "\r\na=fmtp:18 annexb=no"
    return body.replace(f"RTP/AVP {old_pt}", f"RTP/AVP {new_pt}").replace(
        f"a=rtpmap:{old_pt} {source}/8000", mapping)


def check_sdp(body, codec, port):
    assert SIP["validate_sdp"](sdp_as(body, codec, "PCMA"), "sendrecv") == port, body
    if codec == "G729":
        assert "a=fmtp:18 annexb=no" in body.splitlines(), body


def change(call, codec, target, selection=None, *, side=0, cancel=False, retransmit=False):
    origin, peer = call.legs[side], call.legs[1 - side]
    headers = (f"{HEADER}: {selection}",) if selection else ()
    body = sdp_as(origin.sdp("sendrecv"), "PCMA", codec)
    cseq, branch = origin.send_request("INVITE", body=body, headers=headers)
    invite = SIP["forwarded_invite"](origin, peer, call_id=peer.call_id)
    check_sdp(invite.body, target, peer.relay_port)
    assert f";tag={peer.local_tag}" in invite.fields["to"]
    expect = SIP["expect"]
    peer.send_reply(invite, "180 Ringing")
    expect(origin.sip, "SIP/2.0", status=180, call_id=origin.call_id, cseq=f"{cseq} INVITE")
    if retransmit:
        stale = (f"{HEADER}: g729-to-{codec.lower()}",)
        origin.send_request("INVITE", branch=branch, cseq=cseq, body=body, headers=stale)
        expect(origin.sip, "SIP/2.0", status=180, call_id=origin.call_id, cseq=f"{cseq} INVITE")
    yield "prepared"
    if cancel:
        origin.send_request("CANCEL", cseq=cseq, branch=branch)
        forwarded = expect(peer.sip, "CANCEL", call_id=peer.call_id,
                           cseq=invite.fields["cseq"].replace("INVITE", "CANCEL"))
        assert forwarded.fields["via"] == invite.fields["via"]
        peer.send_reply(forwarded, "200 OK")
        expect(origin.sip, "SIP/2.0", status=200, call_id=origin.call_id, cseq=f"{cseq} CANCEL")
        yield "cancelling"
        peer.send_reply(invite, "487 Request Terminated")
        expect(origin.sip, "SIP/2.0", status=487, call_id=origin.call_id, cseq=f"{cseq} INVITE")
        origin.send_request("ACK", cseq=cseq, branch=branch)
    else:
        peer.send_reply(invite, "200 OK", body=sdp_as(peer.sdp("sendrecv"), "PCMA", target))
        response = expect(origin.sip, "SIP/2.0", status=200, call_id=origin.call_id,
                          cseq=f"{cseq} INVITE")
        check_sdp(response.body, codec, origin.relay_port)
        origin.send_request("ACK", cseq=cseq)
    expect(peer.sip, "ACK", call_id=peer.call_id, cseq=invite.fields["cseq"].replace("INVITE", "ACK"))
    yield "aborted" if cancel else "committed"


def sample_rtcp(legs, transcode):
    timestamp = 0xFFEEDDAA

    def report(side):
        return struct.pack("!BBH6I", 0x80, 200, 6, 0x417000 + side, 0xE0080000, 0, timestamp, 1, 1)

    for side, leg in enumerate(legs):
        leg.rtcp.sendto(report(side), (SIP["SBC"][0], leg.relay_port + 1))
    for side, leg in enumerate(legs):
        data, address = leg.rtcp.recvfrom(2048)
        assert address == (SIP["SBC"][0], leg.relay_port + 1), address
        if transcode:
            version, kind, length, ssrc, _, _, mapped, count, octets = struct.unpack("!BBH6I", data)
            assert (version, kind, length, ssrc) == (0x80, 200, 6, 0x417000 + 1 - side), data.hex()
            assert mapped != timestamp and count > 1 and octets > count, data.hex()
        else:
            assert data == report(1 - side), data.hex()


def sample(call, session, codec, audio, transcode):
    port_pair = [leg.relay_port for leg in call.legs]
    pt = 8 if codec == "PCMA" else 0
    frames = 32 if transcode else 8
    raw = (audio[0], audio[1] if transcode else audio[0])
    with io.BytesIO() as left, io.BytesIO() as right:
        pairs = MEDIA["transmit"]([leg.rtp for leg in call.legs], port_pair, raw, Queue(),
                                  frames=frames, offset=call.sequence - 100, capture=(left, right),
                                  payload_types=(pt, 18 if transcode else pt),
                                  frame_lengths=(160, 20 if transcode else 160))
        assert all(row["packets"] == frames and not row["unexpected"] and not row["discontinuities"]
                   for row in pairs), pairs
        if not transcode:
            assert left.getvalue() == right.getvalue() == raw[0][:frames * 160]
    call.sequence += frames
    sample_rtcp(call.legs, transcode)
    quota = exchange({"command": "query", "call-id": session, "codec-usage": 1, "codec-reservation": 1})
    expected = {**EMPTY_QUOTA, f"{codec.lower()}-to-g729": 1, f"g729-to-{codec.lower()}": 1}
    assert quota["codec-usage"] == quota["codec-reservation"] == (expected if transcode else EMPTY_QUOTA), quota
    assert request("list")["calls"] == [session]
    return {"rtp": [row["packets"] for row in pairs], "rtcp": "translated" if transcode else "unchanged",
            "quota": quota["codec-usage"]}


def exercise(codec, audio):
    with ExitStack() as stack:
        call = SIP["Call"](stack)
        call.setup(codec)
        session, = call.session_ids
        forward = f"{codec.lower()}-to-g729"
        reverse = f"g729-to-{codec.lower()}"
        scenarios = (
            ("ida-cancel", "G729", forward, False, True, 0, False),
            ("ida", "G729", forward, False, False, 0, True),
            ("volta-cancel", codec, reverse, True, True, 0, False),
            ("volta", codec, reverse, True, False, 0, False),
            ("sem-selecao", codec, None, False, False, 0, False),
            ("origem-sem-autorizacao", codec, forward, False, False, 1, False),
        )
        initial = sample(call, session, codec, audio, False)
        print(json.dumps({"codec": codec, "session": session, "step": "initial", **initial}))
        for name, target, selection, active, cancel, side, retransmit in scenarios:
            for phase in change(call, codec, target, selection, cancel=cancel, side=side, retransmit=retransmit):
                transcode = target == "G729" if phase == "committed" else active
                record = sample(call, session, codec, audio, transcode)
                print(json.dumps({"codec": codec, "session": session, "step": name, "phase": phase, **record}))
        origin, peer = call.legs
        body = origin.sdp("sendrecv", codec=codec)
        cseq, branch = origin.send_request("INVITE", body=body, headers=(f"{HEADER}: {reverse}",))
        SIP["expect"](origin.sip, "SIP/2.0", status=503, call_id=origin.call_id, cseq=f"{cseq} INVITE")
        origin.send_request("ACK", cseq=cseq, branch=branch)
        assert not select.select([peer.sip], [], [], .1)[0], "rejected PREPARE reached the peer"
        record = sample(call, session, codec, audio, False)
        print(json.dumps({"codec": codec, "session": session, "step": "incompatible", "status": 503, **record}))
        call.finish()


def audit(directory):
    decode = run_path(str(HERE / "check-p2-deferred-reinvite-wire.py"))["decode"]
    sessions = [row for line in (directory / "endpoints.jsonl").read_text().splitlines()
                if (row := json.loads(line))["step"] == "initial"]
    assert [row["codec"] for row in sessions] == ["PCMA", "PCMU"]
    operations = defaultdict(list)
    instances = defaultdict(int)
    requests = {}
    settled = set()
    for row in (directory / "signaling-wire.tsv").read_text().splitlines():
        frame, _, _, source, dest, payload = row.split("\t")
        if "2223" not in (source, dest):
            continue
        cookie, _, body = bytes.fromhex(payload).partition(b" ")
        message = decode(body)
        if dest == "2223":
            if cookie in requests:
                assert requests[cookie][1] == message
            else:
                requests[cookie] = (int(frame), message)
            continue
        if cookie not in requests or cookie in settled:
            continue
        sent, query = requests[cookie]
        settled.add(cookie)
        command = query.get("command")
        if command in ("offer", "answer", "codec abort", "delete"):
            call_id = query["call-id"]
            operations[call_id, instances[call_id]].append((sent, query, message))
            if command == "delete":
                instances[call_id] += 1

    report = []
    assert len(operations) == len(sessions)
    for session, ((call_id, _), commands) in zip(sessions, operations.items(), strict=True):
        codec = session["codec"]
        assert call_id == session["session"]
        commands.sort()
        assert [entry[1]["command"] for entry in commands[:2]] == ["offer", "answer"]
        assert commands[-1][1]["command"] == "delete"
        assert all("codec" not in entry[1] for entry in (*commands[:2], commands[-1]))
        phases = commands[2:-2]
        assert len(phases) == 12, phases
        for generation, target in enumerate(("G729", "G729", codec, codec, None, None), 2):
            offset = (generation - 2) * 2
            (_, prepare, prepared), (_, final, finalized) = phases[offset:offset + 2]
            aborted = generation in (2, 4)
            expected = {"mask": [codec if target == "G729" else "G729"], "transcode": [target]} if target else None
            assert prepare["command"] == "offer" and prepare["codec-defer"] == 1 and prepare["codec-final"] == 0
            assert prepare.get("codec") == expected, prepare
            assert final["command"] == ("codec abort" if aborted else "answer") and "codec" not in final
            assert (final["from-tag"], final["to-tag"]) == (prepare["from-tag"], prepare["to-tag"])
            assert prepared["codec-phase"] == "prepared" and prepared["result"] == "ok"
            final_phase = "aborted" if aborted else "committed"
            assert finalized["codec-phase"] == final_phase and finalized["result"] == "ok"
            assert all(record["codec-transaction"] == generation for record in (prepare, prepared, final, finalized))
            report.append({"codec": codec, "generation": generation, "prepare": expected, "final": final_phase})
        _, rejected, error = commands[-2]
        assert rejected["command"] == "offer" and rejected["codec-defer"] == 1 and rejected["codec-transaction"] == 8
        assert rejected["codec"] == {"mask": ["G729"], "transcode": [codec]} and error["result"] == "error"
        report.append({"codec": codec, "generation": 8, "prepare": rejected["codec"], "final": "rejected"})
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="G.729 sample, or evidence directory for --check-wire")
    parser.add_argument("--check-wire", action="store_true")
    args = parser.parse_args()
    if args.check_wire:
        audit(args.input)
    else:
        g729 = args.input.read_bytes()
        assert len(g729) >= 32 * 20
        for law, format_name in (("PCMA", "alaw"), ("PCMU", "mulaw")):
            exercise(law, (Path(f"source.{format_name}").read_bytes(), g729))
