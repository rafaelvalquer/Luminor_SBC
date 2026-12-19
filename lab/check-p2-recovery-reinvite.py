from contextlib import ExitStack
from hashlib import sha256
import json
import os
import re
from pathlib import Path
from runpy import run_path
import select
import sys
import time

fixture = run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip-reliable-media.py")))
sip, rack = fixture["sip"], fixture["rack"]


def send_hold_with_reliable_answer(origin, peer, rseq):
    cseq, _ = origin.send_request("INVITE", body=origin.sdp("sendonly"), headers=("Supported: 100rel",))
    invite = sip.forwarded_invite(origin, peer, call_id=peer.call_id)
    assert sip.validate_sdp(invite.body, "sendonly") == peer.relay_port
    peer.send_reply(invite, "183 Session Progress", body=peer.sdp("recvonly"),
                    headers=("Require: 100rel", f"RSeq: {rseq}"))
    early = sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=183, call_id=origin.call_id)
    assert sip.validate_sdp(early.body, "recvonly") == origin.relay_port
    assert "100rel" in early.fields["require"]
    return cseq, invite, early


def before_ack(origin, peer, cseq):
    deadline = time.monotonic() + 1.1
    while time.monotonic() < deadline:
        for channel in select.select([origin.sip, peer.sip], [], [],
                                     max(0, deadline - time.monotonic()))[0]:
            message = sip.Message.receive(channel, 0)
            assert channel is origin.sip and message.status == 200
            assert message.fields["cseq"] == f"{cseq} INVITE"


def receive_offers(call):
    offers = {}
    channels = {leg.sip: leg for leg in call.legs}
    deadline = time.monotonic() + 5
    while len(offers) != 2:
        ready = select.select(list(channels), [], [], max(0, deadline - time.monotonic()))[0]
        assert ready, offers
        for channel in ready:
            leg = channels[channel]
            message = sip.Message.receive(channel, 0)
            if message.status == 200:
                continue
            assert message.method == "INVITE" and leg.side not in offers
            assert message.fields["call-id"] == leg.call_id
            assert f";tag={leg.local_tag}" in message.fields["to"]
            assert message.fields["from"].split(";tag=")[1] == leg.destination.split(";tag=")[1]
            assert sip.validate_sdp(message.body, "sendrecv") == leg.relay_port
            offers[leg.side] = message
    return offers


def reply_and_ack(leg, invite, accept):
    if accept:
        leg.send_reply(invite, "200 OK", body=leg.sdp("sendrecv"))
    else:
        leg.send_reply(invite, "488 Not Acceptable Here")
    ack = sip.expect(leg.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"),
                     call_id=leg.call_id)
    if not accept:
        assert ack.fields["via"] == invite.fields["via"]


def wait_media(call):
    for sample in range(18):
        name = f"recovered-{sample}"
        call.sample(name)
        if call.received[name] == [sip.WIDTH, sip.WIDTH]:
            return
    raise AssertionError(call.received)


def wait_deletion():
    deadline = time.monotonic() + 3
    while sip.request("list")["calls"] and time.monotonic() < deadline:
        time.sleep(.05)
    assert not sip.request("list")["calls"]


def confirmations():
    return Path("opensips.log").read_text().count("recovery confirmed generation")


def wait_for_confirmation(previous_count):
    deadline = time.monotonic() + 8
    while confirmations() == previous_count and time.monotonic() < deadline:
        time.sleep(.05)
    assert confirmations() == previous_count + 1


def expect_termination(call, timeout):
    waiting = {leg.sip: leg for leg in call.legs}
    deadline = time.monotonic() + timeout
    while waiting:
        ready = select.select(list(waiting), [], [], max(0, deadline - time.monotonic()))[0]
        assert ready, "SBC did not send BYE on each dialogue before the test deadline"
        for channel in ready:
            leg = waiting.pop(channel)
            bye = sip.Message.receive(channel, 0)
            assert bye.method == "BYE" and bye.fields["call-id"] == leg.call_id
            leg.send_reply(bye, "200 OK")
    wait_deletion()


def rejection_ticks():
    return [int(tick) for tick in re.findall(
        r"luminor lab conditional recovery termination unavailable tick=(\d+)",
        Path("opensips.log").read_text())]


def timed_fallback(call, origin, peer, previous_ticks):
    deadline = time.monotonic() + 8
    observed_pending = False
    while time.monotonic() < deadline:
        sessions = sip.request("list")["calls"]
        if not sessions:
            break
        assert sessions == call.session_ids
        observed_pending |= len(rejection_ticks()) > previous_ticks
        assert not select.select([origin.sip, peer.sip], [], [], .04)[0]
    else:
        raise AssertionError("RTPengine kept the session after the recovery deadline")
    ticks = rejection_ticks()[previous_ticks:]
    assert observed_pending and len(ticks) >= 2 and ticks[-1] - ticks[0] >= 3, ticks

    digest = sha256(call.session_ids[0].encode()).hexdigest()
    ingress_hash = sha256(call.legs[0].call_id.encode()).hexdigest()
    identity, = {tuple(fields[:3]) for fields in read_journal(Path("journal")) if fields[3] == ingress_hash}
    while time.monotonic() < deadline:
        media = [fields for fields in read_journal(Path("routing"))
                 if fields[0] == "m1" and tuple(fields[1:4]) == identity]
        if media:
            observation, = media
            assert observation[7] == digest
            break
        assert not select.select([origin.sip, peer.sip], [], [], .04)[0]
    else:
        raise AssertionError("No terminal media observation before the endpoint BYE")

    cseq, _ = origin.send_request("BYE")
    bye = sip.expect(peer.sip, "BYE", call_id=peer.call_id)
    peer.send_reply(bye, "200 OK")
    sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} BYE", status=200, call_id=origin.call_id)
    wait_deletion()
    return {"fallback_ticks": ticks, "bye_cseq": cseq,
            "ng_id_sha256": digest}


def probe(side, partial_failure, mode, fallback):
    with ExitStack() as stack:
        call = sip.Call(stack)
        call.setup()
        origin, peer = call.legs[side], call.legs[1 - side]
        origin.cseq = 40 + side * 10
        rseq = 1971 + side
        cseq, pending, early = send_hold_with_reliable_answer(origin, peer, rseq)
        call.sample("before-488")
        early_rejection = mode == "early"
        prack_in = f"{early.fields['rseq']} {cseq} INVITE"
        prack_out = f"{rseq} {pending.fields['cseq']}"
        if not early_rejection:
            assert rack.exchange_prack(origin, peer, prack_in, prack_out)["status"] == 200
        peer.send_reply(pending, "488 Not Acceptable Here")
        rejected_ack = sip.expect(peer.sip, "ACK", cseq=pending.fields["cseq"].replace("INVITE", "ACK"),
                                  call_id=peer.call_id)
        assert rejected_ack.fields["via"] == pending.fields["via"]
        if early_rejection:
            assert not select.select([origin.sip], [], [], .15)[0]
            prack_cseq, _ = origin.send_request("PRACK", headers=(f"RAck: {prack_in}",))
            forwarded = sip.expect(peer.sip, "PRACK", call_id=peer.call_id)
            assert forwarded.fields["rack"] == prack_out
        final = sip.expect(origin.sip, "SIP/2.0", status=200, cseq=f"{cseq} INVITE",
                           call_id=origin.call_id)
        assert not final.body
        if early_rejection:
            peer.send_reply(forwarded, "200 OK")
            sip.expect(origin.sip, "SIP/2.0", status=200, cseq=f"{prack_cseq} PRACK",
                       call_id=origin.call_id)
        before_ack(origin, peer, cseq)
        origin.send_request("ACK", cseq=cseq)
        origin.send_request("ACK", cseq=cseq)
        offers = receive_offers(call)
        if mode == "asymmetric":
            origin.version += 19
            peer.version += 37
        reply_and_ack(origin, offers[side], True)
        call.sample("one-answer")
        assert call.received["one-answer"] == call.received["before-488"]
        confirmed_before = confirmations()
        previous_ticks = len(rejection_ticks()) if fallback else 0
        reply_and_ack(peer, offers[1 - side], not partial_failure)
        evidence = {}
        if fallback:
            evidence = timed_fallback(call, origin, peer, previous_ticks)
        elif partial_failure:
            expect_termination(call, 5)
        else:
            wait_for_confirmation(confirmed_before)
            wait_media(call)
            if mode == "asymmetric":
                call.renegotiate(side, "hold")
                call.renegotiate(side, "resume")
                assert call.received["hold-settled"] == call.received["before-488"]
                assert call.received["resume-settled"] == [sip.WIDTH, sip.WIDTH]
            call.finish()
        print(json.dumps({"side": side, "partial_failure": partial_failure, "mode": mode, "origin_cseq": cseq,
                          "calls": [leg.call_id for leg in call.legs],
                          "addresses": [leg.address for leg in call.legs],
                          "out_cseqs": [int(offers[i].fields["cseq"].split()[0]) for i in range(2)],
                          "rtp": call.received, "sessions_remaining": 0, **evidence}), flush=True)


def read_journal(path):
    if not path.exists():
        return []
    data = path.read_text()
    return [line.split("|") for line in data[:data.rfind("\n") + 1].splitlines()]


def audit_fallback(row, frames, rejected, exchanges, journal, routing):
    side = row["side"]
    ingress_bye, forwarded_bye = [
        f for f in frames if f["method"] == "BYE" and f["status"] is None and f["call_id"] in row["calls"]
    ]
    assert ingress_bye["call_id"] == row["calls"][side]
    assert ingress_bye["source"] == row["addresses"][side] and ingress_bye["cseq"] == row["bye_cseq"]
    assert forwarded_bye["call_id"] == row["calls"][1 - side]
    deletion, = [(request, response) for request, command, response, reply in exchanges
                 if command["command"] == "delete" and rejected < request < response < ingress_bye["frame"]
                 and sha256(command["call-id"].encode()).hexdigest() == row["ng_id_sha256"]
                 and reply["result"] == "ok" and "warning" not in reply]
    ingress_hash = sha256(row["calls"][0].encode()).hexdigest()
    call, = {tuple(fields[:3]) for fields in journal if fields[3] == ingress_hash}
    observation, = [fields for fields in routing if fields[0] == "m1" and tuple(fields[1:4]) == call]
    assert observation[7] == row["ng_id_sha256"]
    return {"delete": deletion[0], "delete_reply": deletion[1], "ingress_bye": ingress_bye["frame"],
            "fallback_ticks": row["fallback_ticks"], "ng_id_sha256": row["ng_id_sha256"]}


def audit(directory):
    rows = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    fallback = os.environ.get("LUMINOR_LAB_RECOVERY_TERMINATION_FAILURE") == "1"
    expected = 2 if fallback or os.environ.get("LUMINOR_TEST_RECOVERY_MODE") == "asymmetric" else 4
    if "LUMINOR_TEST_RECOVERY_SIDE" in os.environ:
        expected //= 2
    assert len(rows) == expected
    frames = list(rack.read_sip_frames(directory / "signaling-wire.tsv"))
    wire = {int(fields[0]): bytes.fromhex(fields[-1]) for line in
            (directory / "signaling-wire.tsv").read_text().splitlines() if (fields := line.split("\t"))}
    if fallback:
        correlate = run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))
        exchanges = correlate["ng_exchanges"](directory / "call.pcap")
        journal = read_journal(directory / "journal")
        routing = read_journal(directory / "routing")
        assert sum(fields[0] == "m1" for fields in routing) == len(rows)
        assert exchanges[-1][1]["command"] == "list" and exchanges[-1][3]["calls"] == []
    report = []
    for row in rows:
        origin_index = row["side"]
        origin = row["addresses"][origin_index]
        origin_id = row["calls"][origin_index]
        sbc = "192.168.56.20"
        acknowledgements = [f for f in frames if f["source"] == origin and f["dest"] == sbc
                            and f["call_id"] == origin_id and f["method"] == "ACK"
                            and f["cseq"] == row["origin_cseq"]]
        assert len(acknowledgements) == 2
        legs = []
        for leg, call_id in enumerate(row["calls"]):
            address, cseq = row["addresses"][leg], row["out_cseqs"][leg]
            request, = [f for f in frames if f["source"] == sbc and f["dest"] == address
                        and f["method"] == "INVITE" and f["call_id"] == call_id and f["cseq"] == cseq]
            assert request["frame"] > acknowledgements[0]["frame"]
            last_request_cseq = max((f["cseq"] for f in frames if f["source"] == sbc
                                     and f["call_id"] == call_id and f["status"] is None
                                     and f["method"] not in ("ACK", "CANCEL")
                                     and f["frame"] < request["frame"]), default=0)
            assert cseq > last_request_cseq
            answer, = [f for f in frames if f["source"] == address and f["call_id"] == call_id
                       and f["cseq"] == cseq and f["method"] == "INVITE"
                       and (f["status"] or 0) >= 200]
            assert answer["frame"] > request["frame"]
            assert answer["status"] == (488 if row["partial_failure"] and leg != origin_index else 200)
            if row["mode"] == "asymmetric":
                versions = []
                for event in frames:
                    if (event["call_id"] == call_id and event["source"] == sbc
                            and event["frame"] >= request["frame"] and event["method"] == "INVITE"):
                        sdp = wire[event["frame"]].partition(b"\r\n\r\n")[2]
                        match = re.search(rb"(?m)^o=\S+ (\d+) (\d+)", sdp)
                        if match:
                            versions.append((int(match[1]), int(match[2])))
                assert len(versions) >= 3, versions
                assert len({item[0] for item in versions}) == 1 and all(
                    left[1] < right[1] for left, right in zip(versions, versions[1:])), versions
            legs.append({"recovery_invite": request["frame"], "answer": answer["frame"], "cseq": cseq})
        evidence = {}
        if fallback:
            evidence = audit_fallback(row, frames, legs[1 - origin_index]["answer"], exchanges, journal, routing)
        report.append({"mode": row["mode"], "origin_ack": acknowledgements[0]["frame"], "legs": legs, **evidence})
    print(json.dumps(report))


def main():
    if len(sys.argv) > 1:
        audit(Path(sys.argv[2]))
        return
    mode = os.environ.get("LUMINOR_TEST_RECOVERY_MODE", "normal")
    sides = (int(os.environ["LUMINOR_TEST_RECOVERY_SIDE"]),) if "LUMINOR_TEST_RECOVERY_SIDE" in os.environ else (0, 1)
    assert mode in ("normal", "early", "asymmetric"), mode
    fallback = os.environ.get("LUMINOR_LAB_RECOVERY_TERMINATION_FAILURE") == "1"
    if fallback:
        assert mode == "normal" and sides == (0, 1)
    cases = (True,) if fallback else (False,) if mode == "asymmetric" else (False, True)
    for partial_failure in cases:
        for side in sides:
            probe(side, partial_failure, mode, fallback)


if __name__ == "__main__":
    main()
