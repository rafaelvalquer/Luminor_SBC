"""Verify NG identity and delete-delay at the native wire boundary of the lab."""
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import sys


scenario, capture = sys.argv[1:]
assert scenario in ("identity", "retained-failover")
ng_exchanges = runpy.run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))["ng_exchanges"]
commands = [
    (frame, message, response) for frame, message, _, response in ng_exchanges(Path(capture))
    if message.get("command") in ("offer", "answer", "delete")
]
expected = (["offer", "answer", "delete"] * 2 if scenario == "identity"
            else ["offer", "delete", "offer", "answer", "delete"])
assert [message["command"] for _, message, _ in commands] == expected
assert all(response.get("result") == "ok" for _, _, response in commands)
ids = [message["call-id"] for _, message, _ in commands]
assert all(re.fullmatch(r"[0-9]+\.[0-9]+~[0-9a-f]{32}", value) for value in ids), "missing context-owned NG identity"

if scenario == "identity":
    assert len(set(ids[:3])) == len(set(ids[3:])) == 1 and ids[0] != ids[3], "identity changed or was reused"
    assert all("delete-delay" not in commands[index][1] for index in (2, 5)), "terminal delay overridden"
else:
    assert len(set(ids)) == 1, "the NG identity changed on retry"
    assert commands[1][1].get("delete-delay") == 0, "failed setup did not request immediate deletion"
    assert "delete-delay" not in commands[-1][1], "terminal delay overridden"

print(json.dumps({"scenario": scenario, "ng_id_digests": sorted(sha256(value.encode()).hexdigest() for value in set(ids)),
                  "wire_contract": "PASS"}))
