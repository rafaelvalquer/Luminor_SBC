"""Verify SIP and NG teardown when BYE ends a pending codec re-INVITE."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from runpy import run_path
import select
import time

from rtpengine_ng import request

here = Path(__file__).resolve().parent
policy = run_path(str(here / "check-p2-deferred-codec-policy.py"))
sip = policy["SIP"]
message = sip["Message"]
MODES = ("487", "crossed-200", "silent-cancel", "silent-invite", "silent-bye")


def teardown_pending(codec, audio, returning, mode):
    with ExitStack() as stack:
        call = sip["Call"](stack)
        call.setup(codec)
        origin, peer = call.legs
        session, = call.session_ids
        transition = f"{codec.lower()}-to-g729"
        if returning:
            for _ in policy["change"](call, codec, "G729", transition):
                pass
            transition = f"g729-to-{codec.lower()}"
        invite_cseq, branch = origin.send_request("INVITE", body=origin.sdp("sendrecv", codec=codec),
                                                  headers=(f"{policy['HEADER']}: {transition}",))
        invite = sip["forwarded_invite"](origin, peer, peer.call_id)
        policy["check_sdp"](invite.body, codec if returning else "G729", peer.relay_port)
        peer.send_reply(invite, "180 Ringing")
        sip["expect"](origin.sip, "SIP/2.0", status=180, cseq=f"{invite_cseq} INVITE")
        media = policy["sample"](call, session, codec, audio, returning)
        bye_started = time.monotonic()
        bye_cseq, _ = origin.send_request("BYE")
        events = set()
        remote_cseq = invite.fields["cseq"].split()[0]
        bye_transaction = None
        bye_sent_at = None
        remote_final = False
        final_time = None
        silent_invite = mode in ("silent-cancel", "silent-invite")
        deadline = bye_started + 13
        sockets = [origin.sip, peer.sip]
        while time.monotonic() < deadline:
            if final_time is not None and not remote_final and time.monotonic() >= final_time:
                if mode == "crossed-200":
                    body = policy["sdp_as"](peer.sdp("sendrecv"), "PCMA", codec if returning else "G729")
                    peer.send_reply(invite, "200 OK", body=body)
                else:
                    peer.send_reply(invite, "487 Request Terminated")
                remote_final = True
            for channel in select.select(sockets, [], [], .04)[0]:
                event = message.receive(channel, 0)
                leg = origin if channel is origin.sip else peer
                if event.fields["call-id"] != leg.call_id:
                    continue
                sequence = event.fields["cseq"]
                if leg is origin:
                    assert event.method != "BYE", "the origin already left the call"
                    if event.status == 200 and sequence == f"{bye_cseq} BYE":
                        events.add("bye-ok")
                    elif event.status == 487 and sequence == f"{invite_cseq} INVITE":
                        origin.send_request("ACK", cseq=invite_cseq, branch=branch)
                        events.add("invite-final")
                elif event.method == "CANCEL":
                    assert (sequence, event.fields["via"]) == (f"{remote_cseq} CANCEL", invite.fields["via"])
                    events.add("peer-cancel")
                    if mode != "silent-cancel":
                        peer.send_reply(event, "200 OK")
                    # A CANCEL final alone cannot complete the re-INVITE.
                    if not silent_invite and final_time is None:
                        final_time = time.monotonic() + .15
                elif event.method == "ACK" and sequence == f"{remote_cseq} ACK":
                    assert remote_final, "ACK preceded the re-INVITE final"
                    if mode != "crossed-200":
                        assert event.fields["via"] == invite.fields["via"]
                    events.add("peer-ack")
                elif event.method == "BYE":
                    assert "peer-cancel" in events
                    assert silent_invite or (remote_final and "peer-ack" in events)
                    if silent_invite:
                        assert time.monotonic() - bye_started >= 2, "BYE sent before the INVITE timeout"
                    assert int(sequence.split()[0]) > int(remote_cseq)
                    transaction = (sequence, event.fields["via"])
                    assert bye_transaction in (None, transaction), "duplicate BYE transaction"
                    if bye_transaction is None:
                        bye_sent_at = time.monotonic()
                    bye_transaction = transaction
                    events.add("peer-bye")
                    if mode != "silent-bye":
                        peer.send_reply(event, "200 OK")
            if bye_transaction and not request("list")["calls"]:
                if mode == "silent-bye":
                    assert time.monotonic() - bye_sent_at >= 1, "NG DELETE preceded the BYE timeout"
                break
        deadline = time.monotonic() + 2
        remaining = request("list")["calls"]
        while remaining and time.monotonic() < deadline:
            time.sleep(.05)
            remaining = request("list")["calls"]
        required = {"bye-ok", "invite-final", "peer-bye", "peer-cancel"}
        if not silent_invite:
            required.add("peer-ack")
        assert required == events, (codec, returning, mode, events, required)
        assert remaining == [], (codec, returning, mode, "NG session still active")
        print(json.dumps({"codec": codec, "returning": returning, "mode": mode, "events": sorted(events),
                          "origin": origin.call_id, "peer": peer.call_id, "session": session,
                          "invite_cseq": invite_cseq, "remote_cseq": int(remote_cseq),
                          "bye_cseq": bye_cseq, "remote_bye_cseq": int(bye_transaction[0].split()[0]),
                          **media}), flush=True)


def capture(directory):
    decode = run_path(str(here / "check-p2-deferred-reinvite-wire.py"))["decode"]
    operations = {}
    sip = {}
    for line in (directory / "signaling-wire.tsv").read_text().splitlines():
        index, source, dest, sport, dport, encoded = line.split("\t")
        frame = int(index)
        packet = bytes.fromhex(encoded)
        if "2223" in (sport, dport):
            cookie, _, data = packet.partition(b" ")
            msg = decode(data)
            if dport == "2223" and msg.get("command") in ("offer", "answer", "codec abort", "delete"):
                entry = operations.setdefault(cookie, [frame, msg, None])
                assert entry[1] == msg
            elif sport == "2223" and cookie in operations:
                operations[cookie][2] = msg
            continue
        if "5060" not in (sport, dport):
            continue
        head, _, _ = packet.partition(b"\r\n\r\n")
        start, *lines = head.decode("ascii").split("\r\n")
        fields = {key.lower(): value.strip() for key, value in
                  (header.split(":", 1) for header in lines)}
        if "call-id" in fields:
            sip.setdefault(fields["call-id"], []).append((frame, source, dest, start, fields))
    return list(operations.values()), sip


def check_legs(row, dialogs, abort, delete):
    caller, callee = sip["ENDPOINTS"]
    origin = dialogs[row["origin"]]
    assert not any(start.startswith("BYE ") and dst == caller for _, _, dst, start, _ in origin)
    ingress_invite = next(fields for _, src, _, start, fields in origin
                          if src == caller and start.startswith("INVITE ") and
                          fields["cseq"] == f"{row['invite_cseq']} INVITE")
    origin_ack = [fields for _, src, _, start, fields in origin
                  if src == caller and start.startswith("ACK ") and
                  fields["cseq"] == f"{row['invite_cseq']} ACK"]
    assert origin_ack and all(ack["via"] == ingress_invite["via"] for ack in origin_ack)
    assert any(dst == caller and start.startswith("SIP/2.0 487 ") and
               fields["cseq"] == f"{row['invite_cseq']} INVITE" for _, _, dst, start, fields in origin)
    assert any(dst == caller and start.startswith("SIP/2.0 200 ") and
               fields["cseq"] == f"{row['bye_cseq']} BYE" for _, _, dst, start, fields in origin)
    peer = dialogs[row["peer"]]
    egress = [entry for entry in peer if entry[2] == callee]
    invite = next(fields for _, _, _, start, fields in egress
                  if start.startswith("INVITE ") and fields["cseq"] == f"{row['remote_cseq']} INVITE")
    cancels = [fields for _, _, _, start, fields in egress if start.startswith("CANCEL ")]
    assert cancels and all(fields["cseq"] == f"{row['remote_cseq']} CANCEL" and
                           fields["via"] == invite["via"] for fields in cancels)
    byes = [entry for entry in egress if entry[3].startswith("BYE ")]
    assert byes and len({(fields["cseq"], fields["via"]) for _, _, _, _, fields in byes}) == 1
    assert all(fields["cseq"] == f"{row['remote_bye_cseq']} BYE" for _, _, _, _, fields in byes)
    assert abort < byes[0][0] < delete
    peer_invite_final = [frame for frame, src, _, start, fields in peer if src == callee and
                         start.split()[:2] in (["SIP/2.0", "200"], ["SIP/2.0", "487"]) and
                         fields["cseq"] == f"{row['remote_cseq']} INVITE"]
    if row["mode"] in ("silent-cancel", "silent-invite"):
        assert not peer_invite_final
    else:
        peer_ack = [frame for frame, _, _, start, fields in egress if start.startswith("ACK ") and
                    fields["cseq"] == f"{row['remote_cseq']} ACK"]
        assert peer_ack and peer_invite_final and peer_invite_final[0] < peer_ack[0] < byes[0][0]
    bye_ok = [frame for frame, src, _, start, fields in peer
              if src == callee and start.startswith("SIP/2.0 200 ") and
              fields["cseq"] == f"{row['remote_bye_cseq']} BYE"]
    if row["mode"] == "silent-bye":
        assert not bye_ok
    else:
        assert bye_ok and bye_ok[0] < delete


def audit(directory):
    rows = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    expected = [(codec, returning, mode) for codec in ("PCMA", "PCMU")
                for returning in (False, True) for mode in MODES]
    assert [(row["codec"], row["returning"], row["mode"]) for row in rows] == expected
    operations, sip = capture(directory)
    cursor = 0
    for row in rows:
        commands = ["offer", "answer"] * (1 + row["returning"]) + ["offer", "codec abort", "delete"]
        entries = operations[cursor:cursor + len(commands)]
        cursor += len(commands)
        assert [req["command"] for _, req, _ in entries] == commands
        assert all(req["call-id"] == row["session"] and reply and reply["result"] == "ok"
                   for _, req, reply in entries)
        (_, pending, prepared), (abort_frame, abort, aborted), (delete_frame, _, _) = entries[-3:]
        assert pending["codec-transaction"] == abort["codec-transaction"] == 2 + row["returning"]
        assert prepared["codec-phase"] == "prepared" and aborted["codec-phase"] == "aborted"
        assert (pending["from-tag"], pending["to-tag"]) == (abort["from-tag"], abort["to-tag"])
        check_legs(row, sip, abort_frame, delete_frame)
    assert cursor == len(operations)
    print(json.dumps({"calls": len(rows), "operations": cursor, "matrix": rows}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--check-wire", action="store_true")
    args = parser.parse_args()
    if args.check_wire:
        audit(args.path)
        return
    g729 = args.path.read_bytes()
    for codec, format_name in (("PCMA", "alaw"), ("PCMU", "mulaw")):
        audio = (Path(f"source.{format_name}").read_bytes(), g729)
        for returning in (False, True):
            for mode in MODES:
                teardown_pending(codec, audio, returning, mode)


if __name__ == "__main__":
    main()
