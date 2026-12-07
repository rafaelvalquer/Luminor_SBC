"""Send transient NG offers in the isolated P2 relay test namespace."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
from threading import Barrier
import time
import uuid

from rtpengine_ng import exchange, request
from sip_cancel import CALLER, cancel_call, finish, invite


def sip_saturation(number):
    active = request("list")["calls"]
    if len(active) != 1:
        raise RuntimeError("SIP saturation test requires one active call")
    token = uuid.uuid4().hex
    source, target = "192.168.56.41", "192.168.56.20"
    uri = f"sip:{number}@{target}:5060"
    call_id = f"saturation-{token}@{source}"
    sdp = (f"v=0\r\no=lab 1 1 IN IP4 {source}\r\ns=P2\r\nc=IN IP4 {source}\r\n"
           "t=0 0\r\nm=audio 24000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n")
    headers = (f"Via: SIP/2.0/UDP {source}:5060;branch=z9hG4bK{token}\r\n"
               f"From: <sip:6100@{source}>;tag={token}\r\n")
    invite = (f"INVITE {uri} SIP/2.0\r\n" + headers + f"To: <{uri}>\r\nCall-ID: {call_id}\r\nCSeq: 1 INVITE\r\n"
              f"Contact: <sip:6100@{source}:5060>\r\nMax-Forwards: 70\r\nContent-Type: application/sdp\r\n"
              f"Content-Length: {len(sdp)}\r\n\r\n" + sdp)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.bind((source, 5060))
        client.connect((target, 5060))
        client.send(invite.encode("ascii"))
        deadline = time.monotonic() + 2
        status = None
        while (remaining := deadline - time.monotonic()) > 0:
            client.settimeout(remaining)
            try:
                response = client.recv(8192).decode("ascii")
            except TimeoutError:
                break
            code = int(response.split(" ", 2)[1])
            if f"Call-ID: {call_id}\r\n" not in response or code < 200:
                continue
            status = code
            if 300 <= code <= 699:
                to = next(line for line in response.split("\r\n") if line.lower().startswith("to:"))
                ack = (f"ACK {uri} SIP/2.0\r\n" + headers + f"{to}\r\nCall-ID: {call_id}\r\n"
                       "CSeq: 1 ACK\r\nMax-Forwards: 70\r\nContent-Length: 0\r\n\r\n")
                client.send(ack.encode("ascii"))
            break
    preserved = request("list")["calls"] == active
    print(json.dumps({"case": "sip-saturated", "call_id": call_id, "status": status, "preserved": preserved}))
    if status != 503 or not preserved:
        raise RuntimeError(f"expected SIP 503 and preserved call, got status={status}, preserved={preserved}")


def sip_cancel_recovery(number):
    if request("list")["calls"]:
        raise RuntimeError("expected no sessions before the pending INVITE")
    occupied = []

    def check_pending_capacity(_caller):
        occupied.extend(request("list")["calls"])
        sip_saturation(number)
        if len(occupied) != 1 or request("list")["calls"] != occupied:
            raise RuntimeError(f"expected one pending session during saturation: {occupied}")

    start = time.monotonic()
    callee = "192.168.56.30" if number == "7000" else "192.168.56.31"
    egress_call = cancel_call(callee, number, check_pending_capacity)
    deadline = time.monotonic() + 2
    while (remaining := request("list")["calls"]) and time.monotonic() < deadline:
        time.sleep(.05)
    elapsed = time.monotonic() - start
    if remaining or elapsed >= 10:
        raise RuntimeError(f"CANCEL did not release the reserved slot promptly: {remaining} after {elapsed:.3f}s")
    print(json.dumps({"case": "cancel-released", "session": occupied[0], "egress_call_id": egress_call,
                      "seconds_from_invite": round(elapsed, 3), "calls": []}))


def codec_offer(call_id, transcode, to_tag=None):
    message = {
        "command": "offer", "call-id": call_id, "from-tag": "lab-offer", "supports": ["load limit"],
        "sdp": "v=0\r\no=lab 1 1 IN IP4 192.168.56.40\r\ns=codec-cac\r\nc=IN IP4 192.168.56.40\r\n"
               "t=0 0\r\nm=audio 24000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n",
    }
    if transcode:
        message["codec"] = {"mask": ["PCMA"], "transcode": ["G729"]}
    if to_tag is not None:
        message["to-tag"] = to_tag
    return exchange(message)


def codec_denied(reply):
    return reply.get("result") == "load limit" and reply.get("message") == "Codec transcoding session limit reached"


def codec_cancel(callee):
    if request("list")["calls"]:
        raise RuntimeError("expected an empty relay before the CANCEL scenario")
    held = []

    def check_pending(caller):
        active, = request("list")["calls"]
        held.append(active)
        blocked = invite("7000", CALLER[0])
        caller.send(blocked[0])
        finish(caller, blocked, 503)
        if request("list")["calls"] != [active]:
            raise RuntimeError("saturation changed the media session of the pending INVITE")
        rejected = blocked[3].split(": ", 1)[1]
        print(json.dumps({"case": "codec-cancel-saturated", "rejected_call_id": rejected, "session": active}))

    egress = cancel_call(callee, before_cancel=check_pending, expected_payload=18)
    end = time.monotonic() + 2
    while (active := request("list")["calls"]) and time.monotonic() < end:
        time.sleep(.025)
    if active:
        raise RuntimeError(f"CANCEL did not clear the pending media session: {active}")
    recovered = "luminor-codec-after-cancel-" + uuid.uuid4().hex
    response = codec_offer(recovered, True)
    if response.get("result") != "ok":
        raise RuntimeError(f"CANCEL did not return the codec slot: {response}")
    codec_delete(recovered)
    if request("list")["calls"]:
        raise RuntimeError("codec CANCEL probe left media sessions")
    print(json.dumps({"case": "codec-cancel-released", "session": held[0], "egress_call_id": egress,
                      "calls": [], "readmitted": recovered}))


def codec_delete(call_id):
    reply = exchange({"command": "delete", "call-id": call_id, "from-tag": "lab-offer", "delete delay": 0})
    if reply.get("result") != "ok":
        raise RuntimeError(f"could not delete lab session: {reply}")


def has_transcoding(call_id):
    reply = exchange({"command": "query", "call-id": call_id})
    if reply.get("result") != "ok":
        raise RuntimeError(f"could not query session: {reply}")
    return any("transcoding" in media.get("flags", ())
               for tag in reply["tags"].values() for media in tag.get("medias", ()))


def codec_zero():
    bridge, = request("list")["calls"]
    if has_transcoding(bridge):
        raise RuntimeError("the SIP control call must be a bridge")
    probe = "luminor-codec-zero-" + uuid.uuid4().hex
    refusal = codec_offer(probe, True)
    if not codec_denied(refusal):
        raise RuntimeError(f"zero quota did not return the codec limit: {refusal}")
    if request("list")["calls"] != [bridge] or has_transcoding(bridge):
        raise RuntimeError("the codec refusal changed the active bridge")
    print(json.dumps({"case": "codec-zero", "bridge_preserved": bridge, "refusal": refusal}))


def codec_saturation():
    original, = request("list")["calls"]
    if not has_transcoding(original):
        raise RuntimeError("original SIP call is not transcoding")
    sip_saturation("7000")
    bridge = "luminor-bridge-" + uuid.uuid4().hex
    offer = codec_offer(bridge, False)
    if offer.get("result") != "ok":
        raise RuntimeError(f"bridge offer was refused while transcoding was saturated: {offer}")
    try:
        answer = exchange({
            "command": "answer", "call-id": bridge, "from-tag": "lab-offer", "to-tag": "lab-answer",
            "sdp": "v=0\r\no=lab 1 1 IN IP4 192.168.56.30\r\ns=bridge\r\nc=IN IP4 192.168.56.30\r\n"
                   "t=0 0\r\nm=audio 24002 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n",
        })
        if answer.get("result") != "ok" or has_transcoding(bridge):
            raise RuntimeError(f"bridge failed or unexpectedly transcoded: {answer}")
        rejected = codec_offer(bridge, True)
        if not codec_denied(rejected) or has_transcoding(bridge) or not has_transcoding(original):
            raise RuntimeError(f"recusal changed an established call or returned the wrong result: {rejected}")
        if set(request("list")["calls"]) != {original, bridge}:
            raise RuntimeError("unexpected session list while the transcoding call and bridge coexist")
    finally:
        codec_delete(bridge)
    print(json.dumps({"case": "codec-saturation", "transcoding_preserved": original, "bridge_preserved": bridge,
                      "renegotiation_rejected": rejected}))


def codec_race():
    if request("list")["calls"]:
        raise RuntimeError("SIP BYE did not clear the original relay session")
    bridge = "luminor-bad-dialogue-" + uuid.uuid4().hex
    if codec_offer(bridge, False).get("result") != "ok":
        raise RuntimeError("could not create the bridge used to test reservation rollback")
    try:
        malformed = codec_offer(bridge, True, "lab-offer")
        if malformed.get("error-reason") != "Invalid dialogue association":
            raise RuntimeError(f"expected a failed dialogue lookup: {malformed}")
        if request("list")["calls"] != [bridge] or has_transcoding(bridge):
            raise RuntimeError("failed dialogue lookup changed the bridge")
        probe = "luminor-codec-probe-" + uuid.uuid4().hex
        if codec_offer(probe, True).get("result") != "ok":
            raise RuntimeError("failed bridge negotiation did not return the reserved slot")
        codec_delete(probe)
    finally:
        codec_delete(bridge)
    ids = ["luminor-codec-" + uuid.uuid4().hex for _ in range(2)]
    barrier = Barrier(2, timeout=2)

    def offer(call_id):
        barrier.wait()
        return codec_offer(call_id, True)

    with ThreadPoolExecutor(max_workers=2) as executor:
        replies = list(executor.map(offer, ids))
    winner, = [call for call, reply in zip(ids, replies) if reply.get("result") == "ok"]
    loser, = [reply for reply in replies if codec_denied(reply)]
    if request("list")["calls"] != [winner]:
        raise RuntimeError(f"expected only the winning codec offer to be published: {replies}")
    if codec_offer(winner, True).get("result") != "ok" or request("list")["calls"] != [winner]:
        raise RuntimeError("same Call-ID unexpectedly required another slot")
    # The unanswered winning offer expires and the releasing path must allow a new offer.
    deadline = time.monotonic() + 15
    while (active := request("list")["calls"]) and time.monotonic() < deadline:
        time.sleep(.1)
    if active:
        raise RuntimeError(f"unanswered codec offer did not expire: {active}")
    retry_id = "luminor-codec-" + uuid.uuid4().hex
    retry = codec_offer(retry_id, True)
    if retry.get("result") != "ok":
        raise RuntimeError(f"codec slot did not recover after offer timeout: {retry}")
    codec_delete(retry_id)
    if request("list")["calls"]:
        raise RuntimeError("codec race left a session")
    print(json.dumps({"case": "codec-race", "winner": winner, "rejected": loser, "readmitted_after_timeout": True}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("saturated", "sip-saturated", "sip-cancel", "expire",
                                            "codec-saturation", "codec-race", "codec-cancel", "codec-zero"))
    parser.add_argument("--number", choices=("7000", "7001"), default="7000")
    parser.add_argument("--callee-ip", choices=("192.168.56.30", "192.168.56.31"), default="192.168.56.30")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        parser.exit(1, "Run the test only in an isolated net namespace\n")
    if args.scenario == "sip-saturated":
        sip_saturation(args.number)
        return
    if args.scenario == "sip-cancel":
        sip_cancel_recovery(args.number)
        return
    if args.scenario == "codec-saturation":
        codec_saturation()
        return
    if args.scenario == "codec-zero":
        codec_zero()
        return
    if args.scenario == "codec-race":
        codec_race()
        return
    if args.scenario == "codec-cancel":
        codec_cancel(args.callee_ip)
        return
    calls = request("list")["calls"]
    call_id = "luminor-test-" + uuid.uuid4().hex
    if args.scenario == "saturated" and len(calls) != 1:
        raise RuntimeError(f"expected exactly one SIP call before saturation, got {len(calls)}")
    if args.scenario == "expire" and calls:
        raise RuntimeError("relay did not release the earlier SIP session")
    response = exchange({
        "command": "offer", "call-id": call_id, "from-tag": "lab-offer", "supports": ["load limit"],
        "sdp": "v=0\r\no=lab 1 1 IN IP4 192.168.56.40\r\ns=P2\r\nc=IN IP4 192.168.56.40\r\n"
               "t=0 0\r\nm=audio 24000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n",
    })
    if args.scenario == "saturated":
        if response.get("result") != "load limit" or request("list")["calls"] != calls:
            raise RuntimeError(f"second session was not rejected with the original preserved: {response}")
        print(json.dumps({"case": "saturated", "result": response, "active": request("query", calls[0])}))
        return
    if response.get("result") != "ok" or request("list")["calls"] != [call_id]:
        raise RuntimeError("relay did not accept the new offer after BYE")
    start = time.monotonic()
    deadline = start + 20
    while time.monotonic() < deadline and request("list")["calls"] == [call_id]:
        time.sleep(0.25)
    if request("list")["calls"]:
        raise RuntimeError("unanswered offer did not expire")
    print(json.dumps({"case": "expired", "seconds": round(time.monotonic() - start, 2), "calls": []}))


if __name__ == "__main__":
    main()
