"""Verify the SIP teardown when RTPengine rejects COMMIT for codec quota."""

from contextlib import ExitStack
import json
from pathlib import Path
from runpy import run_path
import select
import sys
import time

from rtpengine_ng import request

HERE = Path(__file__).resolve().parent
policy = run_path(str(HERE / "check-p2-deferred-codec-policy.py"))
sip = policy["SIP"]


def exercise(codec, audio):
    with ExitStack() as stack:
        call = sip["Call"](stack)
        call.setup(codec)
        session, = call.session_ids
        origin, peer = call.legs
        selection = f"{codec.lower()}-to-g729"
        cseq, branch = origin.send_request("INVITE", body=origin.sdp("sendrecv", codec=codec),
                                          headers=(f"{policy['HEADER']}: {selection}",))
        invite = sip["forwarded_invite"](origin, peer, peer.call_id)
        policy["check_sdp"](invite.body, "G729", peer.relay_port)
        media = policy["sample"](call, session, codec, audio, False)
        peer.send_reply(invite, "200 OK", body=policy["sdp_as"](peer.sdp("sendrecv"), "PCMA", "G729"))
        got = set()
        sockets = [leg.sip for leg in call.legs]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            for channel in select.select(sockets, [], [], .08)[0]:
                leg = origin if channel is origin.sip else peer
                msg = sip["Message"].receive(channel, 0)
                if msg.fields["call-id"] != leg.call_id:
                    continue
                if msg.method == "BYE":
                    if leg is peer:
                        assert "peer-ack" in got
                    leg.send_reply(msg, "200 OK")
                    got.add("origin-bye" if leg is origin else "peer-bye")
                elif msg.method == "ACK" and leg is peer:
                    assert msg.fields["cseq"] == invite.fields["cseq"].replace("INVITE", "ACK")
                    got.add("peer-ack")
                elif leg is origin and msg.fields["cseq"] == f"{cseq} INVITE" and msg.status is not None and msg.status >= 200:
                    assert msg.status == 503 and not msg.body, msg.start
                    origin.send_request("ACK", cseq=cseq, branch=branch)
                    got.add("origin-503")
            if {"origin-503", "peer-ack", "peer-bye", "origin-bye"} <= got and not request("list")["calls"]:
                break
        print(json.dumps({"codec": codec, "sip": sorted(got), "remaining": request("list")["calls"], **media}), flush=True)
        assert {"origin-503", "peer-ack", "peer-bye", "origin-bye"} <= got
        assert not request("list")["calls"]


def audit(directory):
    decode = run_path(str(HERE / "check-p2-deferred-reinvite-wire.py"))["decode"]
    sent = {}
    phases = []
    for row in (directory / "signaling-wire.tsv").read_text().splitlines():
        _, _, _, source, dest, payload = row.split("\t")
        if "2223" not in (source, dest):
            continue
        cookie, _, body = bytes.fromhex(payload).partition(b" ")
        message = decode(body)
        if dest == "2223":
            sent[cookie] = message
        elif cookie in sent:
            query = sent.pop(cookie)
            if query.get("codec-transaction") == 2 or query.get("command") == "delete":
                if query["command"] == "answer":
                    assert message["error-reason"] == "Codec conversion limit reached", message
                phases.append((query["command"], message["result"], message.get("codec-phase")))
    expected = [("offer", "ok", "prepared"), ("answer", "error", None), ("delete", "ok", None)]
    print(json.dumps(phases), flush=True)
    assert phases == expected * 2


if sys.argv[1] == "--check-wire":
    audit(Path(sys.argv[2]))
else:
    g729 = Path(sys.argv[1]).read_bytes()
    for codec, filename in (("PCMA", "source.alaw"), ("PCMU", "source.mulaw")):
        exercise(codec, (Path(filename).read_bytes(), g729))
