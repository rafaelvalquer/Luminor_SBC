"""Verify NG identity and delete-delay at the native wire boundary of the lab."""
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import sys


scenario, capture = sys.argv[1:]
controls = ("remote-503", "early-503", "no-200", "timeout-cancel", "timeout-direct", "admin-cancel")
delays = {"delay-global": 7, "delay-leg": 9, "delay-both-positive": 9, "delay-both-zero": 0,
          "delay-indexed-leg": 9, "delay-indexed-positive": 9, "delay-indexed-zero": 0}
faults = ("drop-ack", "ok-warning")
assert scenario in ("identity", "retained-failover", "non-b2b", "reinvite-503", "reinvite-503-same", "reinvite-bye", *controls, *delays, *faults)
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
commands = [
    (frame, message, response) for frame, message, _, response in ng_exchanges(Path(capture))
    if message.get("command") in ("offer", "answer", "delete")
]
if scenario == "non-b2b":
    assert not commands, "non-B2B local transaction generated media commands"
    print(json.dumps({"scenario": scenario, "ng_media_commands": 0, "wire_contract": "PASS"}))
    sys.exit(0)
if scenario.startswith("reinvite-503") or scenario == "reinvite-bye":
    assert commands[0][1]["command"] == "offer" and commands[-1][1]["command"] == "delete"
    assert len({message["call-id"] for _, message, _ in commands}) == 1
    assert all("delete-delay" not in message for _, message, _ in commands if message["command"] == "delete")
    print(json.dumps({"scenario": scenario, "wire_contract": "PASS"}))
    sys.exit(0)
expected = {"identity": ["offer", "answer", "delete"] * 2,
            "retained-failover": ["offer", "delete", "offer", "answer", "delete"],
            "early-503": ["offer", "answer", "delete"]}.get(scenario, ["offer", "delete"])
assert [message["command"] for _, message, _ in commands] == expected
assert all(response.get("result") == "ok" for _, _, response in commands)
ids = [message["call-id"] for _, message, _ in commands]
assert all(re.fullmatch(r"[0-9]+\.[0-9]+~[0-9a-f]{32}", value) for value in ids), "missing context-owned NG identity"

if scenario == "identity":
    assert len(set(ids[:3])) == len(set(ids[3:])) == 1 and ids[0] != ids[3], "identity changed or was reused"
    assert all("delete-delay" not in commands[index][1] for index in (2, 5)), "terminal delay overridden"
elif scenario == "retained-failover":
    assert len(set(ids)) == 1, "the NG identity changed on retry"
    assert commands[1][1].get("delete-delay") == 0, "failed setup did not request immediate deletion"
    assert "delete-delay" not in commands[-1][1], "terminal delay overridden"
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
