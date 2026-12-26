"""Verify NG identity and delete-delay at the native wire boundary of the lab."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import sys


scenario, capture = sys.argv[1:]
controls = ("remote-503", "early-503", "no-200", "timeout-cancel", "timeout-direct", "admin-cancel")
delays = {"delay-global": 7, "delay-leg": 9, "delay-both-positive": 9, "delay-both-zero": 0,
          "delay-indexed-leg": 9, "delay-indexed-positive": 9, "delay-indexed-zero": 0}
faults = ("drop-ack", "ok-warning")
reinvites = ("reinvite-503", "reinvite-503-same", "reinvite-503-deferred", "reinvite-bye")
assert scenario in ("identity", "retained-failover", "retained-failover-deferred", "non-b2b", *reinvites, *controls, *delays, *faults)
wire = runpy.run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))
ng_exchanges = wire["ng_exchanges"]

if scenario in faults:
    packets = wire["fields"](Path(capture), "udp.port == 2223 || udp.port == 2224", "udp.srcport", "udp.dstport", "udp.payload")
    messages = [(src, dst, bytes.fromhex(raw).split(b" ", 1)[0], wire["decode"](bytes.fromhex(raw).split(b" ", 1)[1]))
                for src, dst, raw in packets]
    sent = [message for _, dst, _, message in messages if dst == "2223" and message.get("command") == "offer"]
    assert len(sent) == 1, "retry emitted an offer after uncertain deletion"
    deletes = {(cookie, message["call-id"]) for _, dst, cookie, message in messages
               if dst == "2223" and message.get("command") == "delete" and message.get("delete-delay") == 0}
    cookie, call_id = next(iter(deletes))
    assert len(deletes) == 1 and call_id == sent[0]["call-id"]
    upstream = [message for src, _, key, message in messages if src == "2224" and key == cookie]
    returned = [message for src, _, key, message in messages if src == "2223" and key == cookie]
    assert len(upstream) == 1 and upstream[0].get("result") == "ok" and "warning" not in upstream[0]
    if scenario == "drop-ack":
        assert not returned, "the NG ACK was delivered"
    else:
        assert len(returned) == 1 and returned[0].get("result") == "ok" and "warning" in returned[0]
    assert not wire["fields"](Path(capture), 'ip.dst == 192.168.56.31 && sip.Method == "INVITE"', "frame.number")
    print(json.dumps({"scenario": scenario, "ng_offer_count": len(sent), "upstream_delete": "ok", "wire_contract": "PASS"}))
    sys.exit(0)
exchanges = ng_exchanges(Path(capture))
commands = [
    (frame, message, response) for frame, message, _, response in exchanges
    if message.get("command") in ("offer", "answer", "delete")
]
if scenario == "non-b2b":
    assert not commands, "non-B2B local transaction generated media commands"
    print(json.dumps({"scenario": scenario, "ng_media_commands": 0, "wire_contract": "PASS"}))
    sys.exit(0)
if scenario in reinvites:
    assert commands[0][1]["command"] == "offer" and commands[-1][1]["command"] == "delete"
    assert len({message["call-id"] for _, message, _ in commands}) == 1
    assert all("delete-delay" not in message for _, message, _ in commands if message["command"] == "delete")
    evidence = {"scenario": scenario, "wire_contract": "PASS"}
    if scenario == "reinvite-503-deferred":
        prepared, aborted = [exchange for exchange in exchanges if exchange[1].get("codec-defer") == 1
                             or exchange[1].get("command") == "codec abort"]
        prepare_frame, offer, prepare_reply, prepare_result = prepared
        abort_frame, abort, abort_reply, abort_result = aborted
        assert [message["command"] for _, message, _ in commands] == ["offer", "answer", "offer", "delete"]
        assert prepare_frame == commands[2][0]
        assert offer["command"] == "offer" and abort["command"] == "codec abort"
        for key in ("call-id", "from-tag", "to-tag", "codec-transaction"):
            assert offer[key] == abort[key]
        generation = offer["codec-transaction"]
        initial_generation = commands[0][1]["codec-transaction"]
        assert 0 < initial_generation < generation
        for _, message, response in commands[:2]:
            assert message["codec-transaction"] == response["codec-transaction"] == initial_generation
            assert response.get("result") == "ok"
        ng_id = offer["call-id"]
        assert ng_id == commands[0][1]["call-id"]
        identity = os.environ.get("LUMINOR_LAB_NG_CONTEXT_IDENTITY", "0")
        assert identity in ("0", "1")
        pattern = r"[0-9]+\.[0-9]+~[0-9a-f]{32}" if identity == "1" else r"[0-9]+\.[0-9]+"
        assert re.fullmatch(pattern, ng_id)
        assert "a=sendonly" in offer["sdp"] and "sdp" not in abort
        for result, phase in ((prepare_result, "prepared"), (abort_result, "aborted")):
            assert result.get("codec-phase") == phase and result.get("result") == "ok"
            assert result.get("codec-transaction") == generation and result.get("codec-final") == 0
        rejected = wire["fields"](Path(capture), 'sip.Status-Code == 503 && sip.CSeq.method == "INVITE"',
                                  "frame.number", "ip.src")
        (peer_frame, peer), (caller_frame, sbc) = rejected
        assert (peer, sbc) == ("192.168.56.30", "192.168.56.20")
        assert prepare_frame < prepare_reply < int(peer_frame) < abort_frame < abort_reply < int(caller_frame)
        bye, = wire["fields"](Path(capture), 'ip.src == 192.168.56.10 && sip.Method == "BYE"', "frame.number")
        bye_frame = int(bye[0])
        assert int(caller_frame) < bye_frame < commands[-1][0]
        assert commands[-1][2].get("result") == "ok"
        evidence.update(identity=identity, initial_generation=initial_generation, generation=generation,
                        prepare=prepare_frame, prepared=prepare_reply, peer_503=int(peer_frame),
                        abort=abort_frame, aborted=abort_reply, caller_503=int(caller_frame),
                        caller_bye=bye_frame, terminal_delete=commands[-1][0])
    print(json.dumps(evidence))
    sys.exit(0)
expected = {"identity": ["offer", "answer", "delete"] * 2,
            "retained-failover": ["offer", "delete", "offer", "answer", "delete"],
            "retained-failover-deferred": ["offer", "delete", "offer", "answer", "delete"],
            "early-503": ["offer", "answer", "delete"]}.get(scenario, ["offer", "delete"])
assert [message["command"] for _, message, _ in commands] == expected
assert all(response.get("result") == "ok" for _, _, response in commands)
ids = [message["call-id"] for _, message, _ in commands]
assert all(re.fullmatch(r"[0-9]+\.[0-9]+~[0-9a-f]{32}", value) for value in ids), "missing context-owned NG identity"

if scenario == "identity":
    assert len(set(ids[:3])) == len(set(ids[3:])) == 1 and ids[0] != ids[3], "identity changed or was reused"
    assert all("delete-delay" not in commands[index][1] for index in (2, 5)), "terminal delay overridden"
elif scenario in ("retained-failover", "retained-failover-deferred"):
    assert len(set(ids)) == 1, "the NG identity changed on retry"
    assert commands[1][1].get("delete-delay") == 0, "failed setup did not request immediate deletion"
    assert "delete-delay" not in commands[-1][1], "terminal delay overridden"
    if scenario == "retained-failover-deferred":
        _, first_offer, first_prepared = commands[0]
        _, retry_offer, retry_prepared = commands[2]
        _, answer, confirmed = commands[3]
        assert 0 < first_offer["codec-transaction"] < retry_offer["codec-transaction"]
        assert first_prepared["codec-transaction"] == first_offer["codec-transaction"]
        assert retry_prepared["codec-transaction"] == answer["codec-transaction"] == retry_offer["codec-transaction"]
        assert confirmed["codec-transaction"] == retry_offer["codec-transaction"]
        assert first_prepared["codec-final"] == retry_prepared["codec-final"] == 0
        assert answer["codec-final"] == confirmed["codec-final"] == 1
else:
    assert len(set(ids)) == 1, "setup identity changed before the final"
    if scenario in ("remote-503", "timeout-direct"):
        assert commands[-1][1].get("delete-delay") == 0, "exclusive failed setup kept the default delay"
    elif scenario in delays:
        assert commands[-1][1].get("delete-delay") == delays[scenario], "operator delay changed"
    else:
        assert "delete-delay" not in commands[-1][1], "retention overridden outside exclusive failed setup"

print(json.dumps({"scenario": scenario, "ng_id_digests": sorted(sha256(value.encode()).hexdigest() for value in set(ids)),
                  "wire_contract": "PASS"}))
