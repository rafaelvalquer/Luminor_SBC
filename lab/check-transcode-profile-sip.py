"""Verify the published G.711/G.729 profile with loopback SIP and reference tones."""

import argparse
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
from queue import Queue
from runpy import run_path
import select
import subprocess
import wave


LAB = Path(__file__).resolve().parent
SIP = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
NG = run_path(str(LAB / "check-p2-ng-rollback.py"))
TONES = run_path(str(LAB / "sipp/check-pcma-tones.py"))
expect = SIP["expect"]


def make_sdp(leg, payloads):
    codecs = {0: "PCMU", 8: "PCMA", 18: "G729", 101: "telephone-event"}
    lines = [line for line in leg.sdp("sendrecv").splitlines() if not line.startswith("a=rtpmap:")]
    media = " ".join(str(pt) for pt in payloads)
    lines = [line.rsplit(" ", 1)[0] + " " + media if line.startswith("m=audio ") else line for line in lines]
    lines.extend(f"a=rtpmap:{pt} {codecs[pt]}/8000" for pt in payloads)
    return "\r\n".join([*lines, ""])


def finish_rejected_answer(answerer, invite, origin, seq, branch, *, established):
    failure = expect(origin.sip, "SIP/2.0", status=488, cseq=f"{seq} INVITE", call_id=origin.call_id)
    assert not failure.body
    origin.destination = failure.fields["to"]
    origin.send_request("ACK", cseq=seq, branch=branch)
    expect(answerer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=answerer.call_id)
    for leg in (answerer, origin) if established else (answerer,):
        bye = expect(leg.sip, "BYE", call_id=leg.call_id)
        leg.send_reply(bye, "200 OK")
    SIP["wait_empty_media"]()


def establish(call, source, *, primary=None, bad_answer=False, extra_answer_payloads=False):
    caller, callee = call.legs
    caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
    if source == 0:
        caller.uri = caller.uri.replace("7000@", "7001@")
        caller.destination = f"<{caller.uri}>"
    other = 0 if source == 8 else 8
    seq, branch = caller.send_request("INVITE", body=make_sdp(caller, [101, 18, source, other]))
    invite = SIP["forwarded_invite"](caller, primary or callee)
    if primary is not None:
        SIP["validate_sdp"](invite.body, "sendrecv", 18)
        primary.send_reply(invite, "503 Service Unavailable")
        expect(primary.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"))
        invite = SIP["forwarded_invite"](caller, callee)
    callee.relay_port = SIP["validate_sdp"](invite.body, "sendrecv", 18)
    callee.call_id = invite.fields["call-id"]
    callee.origin = f"{invite.fields['to']};tag={callee.local_tag}"
    callee.destination = invite.fields["from"]
    callee.uri = SIP["contact"](invite.fields)
    callee.route = invite.fields.get("record-route")
    answer_payloads = [18, 0, 101] if extra_answer_payloads else [8 if bad_answer else 18]
    callee.send_reply(invite, "200 OK", body=make_sdp(callee, answer_payloads))
    if bad_answer:
        finish_rejected_answer(callee, invite, caller, seq, branch, established=False)
        return
    reply = expect(caller.sip, "SIP/2.0", status=200, cseq=f"{seq} INVITE", call_id=caller.call_id)
    caller.relay_port = SIP["validate_sdp"](reply.body, "sendrecv", source)
    caller.destination = reply.fields["to"]
    caller.uri = SIP["contact"](reply.fields)
    caller.route = reply.fields.get("record-route")
    caller.send_request("ACK", cseq=seq)
    expect(callee.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=callee.call_id)


def reoffer(call, side, payloads, *, bad_answer=False):
    origin, peer = call.legs[side], call.legs[1 - side]
    seq, branch = origin.send_request("INVITE", body=make_sdp(origin, [payloads[side]]))
    offer = SIP["forwarded_invite"](origin, peer, call_id=peer.call_id)
    peer.relay_port = SIP["validate_sdp"](offer.body, "sendrecv", payloads[1 - side])
    answer_pt = payloads[side] if bad_answer else payloads[1 - side]
    peer.send_reply(offer, "200 OK", body=make_sdp(peer, [answer_pt]))
    if bad_answer:
        finish_rejected_answer(peer, offer, origin, seq, branch, established=True)
        return
    answer = expect(origin.sip, "SIP/2.0", status=200, cseq=f"{seq} INVITE", call_id=origin.call_id)
    origin.relay_port = SIP["validate_sdp"](answer.body, "sendrecv", payloads[side])
    origin.send_request("ACK", cseq=seq)
    expect(peer.sip, "ACK", cseq=offer.fields["cseq"].replace("INVITE", "ACK"), call_id=peer.call_id)


def decode_g729_window(path, payload, history):
    # Each 10-byte G.729 frame yields 80 signed 16-bit samples. Decode the
    # received prefix first so the new window starts with the call's state.
    assert len(payload) % 10 == 0 and len(history) % 10 == 0
    decoded = subprocess.run(["ffmpeg", "-v", "error", "-f", "g729", "-i", "pipe:0",
                              "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"],
                             input=bytes(history) + payload, stdout=subprocess.PIPE, check=True).stdout
    assert len(decoded) == 16 * (len(history) + len(payload))
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(decoded[len(history) * 16:])
    history.extend(payload)


def verify_audio(call, source, inputs, out, *, offset, min_spacing=False, g729_history=None):
    codecs = ("alaw" if source == 8 else "mulaw", "g729")
    samples = [(inputs / f"input.{codec}").read_bytes() for codec in codecs]
    captured = [BytesIO(), BytesIO()]
    counters = NG["transmit"]([leg.rtp for leg in call.legs], [leg.relay_port for leg in call.legs],
                              samples, Queue(), capture=captured, offset=offset, frames=200,
                              payload_types=(source, 18), frame_lengths=(160, 20), min_spacing=min_spacing)
    for codec, buffer, expected_hz, result in zip(codecs, captured, (880, 440), counters, strict=True):
        assert result["packets"] >= 190 and result["unexpected"] == 0 and not result["discontinuities"], result
        decoded = out / f"{codec}-{offset}.wav"
        if codec == "g729" and g729_history is not None:
            decode_g729_window(decoded, buffer.getvalue(), g729_history)
        else:
            source_args = ["-f", codec] if codec == "g729" else ["-f", codec, "-ar", "8000", "-ac", "1"]
            subprocess.run(["ffmpeg", "-v", "error", *source_args, "-i", "pipe:0", str(decoded)],
                           input=buffer.getvalue(), check=True)
        result["tone"] = TONES["verify"](str(decoded), expected_hz)
        with wave.open(str(decoded)) as audio:
            result["samples"] = audio.getnframes()
    return counters


def endpoints(stack, source, retry):
    alternate = source == 0 or retry
    egress = "192.168.56.31" if alternate else "192.168.56.30"
    call = SIP["Call"](stack, endpoints=("192.168.56.10", egress))
    primary = SIP["Leg"](stack, 1, ("192.168.56.10", "192.168.56.30")) if retry else None
    return call, primary


def check_negative_offer(call, side):
    origin, peer = call.legs[side], call.legs[1 - side]
    seq, branch = origin.send_request("INVITE", body=make_sdp(origin, [0 if side == 0 else 8]))
    reply = expect(origin.sip, "SIP/2.0", status=488, cseq=f"{seq} INVITE", call_id=origin.call_id)
    assert not reply.body
    origin.send_request("ACK", cseq=seq, branch=branch)
    assert not select.select([peer.sip], [], [], .2)[0]


def check_quota(stack, call):
    rival = SIP["Leg"](stack, 0, ("192.168.56.11", "192.168.56.30"))
    rival.origin = f"<sip:6000@{rival.address}>;tag={rival.local_tag}"
    active = SIP["request"]("list")["calls"]
    assert len(active) == 1, active
    seq, branch = rival.send_request("INVITE", body=make_sdp(rival, [8]))
    failure = expect(rival.sip, "SIP/2.0", status=503, cseq=f"{seq} INVITE", call_id=rival.call_id)
    rival.destination = failure.fields["to"]
    rival.send_request("ACK", cseq=seq, branch=branch)
    assert not select.select([call.legs[1].sip], [], [], .25)[0]
    assert SIP["request"]("list")["calls"] == active


def check_cancel(call):
    caller, callee = call.legs
    caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
    seq, branch = caller.send_request("INVITE", body=make_sdp(caller, [8]))
    invite = SIP["forwarded_invite"](caller, callee)
    SIP["validate_sdp"](invite.body, "sendrecv", 18)
    callee.send_reply(invite, "180 Ringing")
    expect(caller.sip, "SIP/2.0", status=180, cseq=f"{seq} INVITE")
    caller.send_request("CANCEL", cseq=seq, branch=branch)
    cancellation = expect(callee.sip, "CANCEL", cseq=invite.fields["cseq"].replace("INVITE", "CANCEL"))
    callee.send_reply(cancellation, "200 OK")
    callee.send_reply(invite, "487 Request Terminated")
    expect(caller.sip, "SIP/2.0", status=200, cseq=f"{seq} CANCEL")
    failure = expect(caller.sip, "SIP/2.0", status=487, cseq=f"{seq} INVITE")
    caller.destination = failure.fields["to"]
    caller.send_request("ACK", cseq=seq, branch=branch)
    expect(callee.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"))
    SIP["wait_empty_media"]()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tones", type=Path)
    parser.add_argument("audio_evidence", type=Path)
    args = parser.parse_args()
    args.audio_evidence.mkdir()
    for source, retry in ((8, False), (0, False), (8, True)):
        with ExitStack() as stack:
            call, primary = endpoints(stack, source, retry)
            primary_pcma = source == 8 and not retry
            establish(call, source, primary=primary, extra_answer_payloads=primary_pcma)
            if primary_pcma:
                check_quota(stack, call)
            folder = args.audio_evidence / f"{source}-{int(retry)}"
            folder.mkdir()
            g729_history = bytearray()
            media = [verify_audio(call, source, args.tones, folder, offset=0, g729_history=g729_history)]
            for side in (0, 1):
                reoffer(call, side, (source, 18))
                media.append(verify_audio(call, source, args.tones, folder, offset=225 * (side + 1),
                                          g729_history=g729_history))
                if source == 8:
                    check_negative_offer(call, side)
            call.finish()
            print(json.dumps({"source": source, "retry": retry, "audio_by_exchange": media,
                              "extra_answer_payloads": primary_pcma, "quota_refusal": primary_pcma,
                              "sessions_remaining": 0}), flush=True)
    with ExitStack() as stack:
        call, _ = endpoints(stack, 8, False)
        check_cancel(call)
        print(json.dumps({"cancel": 487, "sessions_remaining": 0}), flush=True)
    for retry in (False, True):
        with ExitStack() as stack:
            call, primary = endpoints(stack, 8, retry)
            establish(call, 8, primary=primary, bad_answer=True)
            print(json.dumps({"incompatible_initial_answer": 488, "retry": retry}), flush=True)
    for side in (0, 1):
        with ExitStack() as stack:
            call, _ = endpoints(stack, 8, False)
            establish(call, 8)
            reoffer(call, side, (8, 18), bad_answer=True)
            print(json.dumps({"incompatible_reoffer_answer": 488, "offerer": side}), flush=True)


if __name__ == "__main__":
    main()
