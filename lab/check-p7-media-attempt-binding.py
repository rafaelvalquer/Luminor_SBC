"""Verify native media-attempt bindings against the concurrent SIP/NG capture."""

import argparse
import json
from pathlib import Path
import re


BINDING = re.compile(
    r"P7_MEDIA_BIND node=(?P<node>[A-Za-z0-9_.-]+) generation=(?P<generation>[a-f0-9]{32}) "
    r"call=(?P<call>[a-f0-9]{64}) attempt=(?P<attempt>[0-9]+) "
    r"ng_sha256=(?P<ng>[a-f0-9]{64}) branch=(?P<branch>-?[0-9]+)(?:\s|$)"
)


def verify(report_path, log_path, disabled):
    report = json.loads(report_path.read_text())
    assert len(report["calls"]) == 2 and report["remaining_ng_sessions"] == 0
    diagnostic = [line for line in log_path.read_text().splitlines() if "P7_MEDIA_BIND" in line]
    if disabled:
        assert not diagnostic, "binding diagnostic ran with the opt-in disabled"
        return {"bindings": 0, "binding_enabled": False}
    expected = {}
    for call in report["calls"]:
        key = call["call"]
        for attempt in call["attempts"]:
            identity = (key["node"], key["generation"], key["logical_call"], attempt["attempt"])
            expected[identity] = (call["ng_id_sha256"], attempt.get("ng_branch"))
    bindings = {}
    for line in diagnostic:
        match = BINDING.search(line)
        assert match, "invalid native binding diagnostic"
        node, generation, call = (match[key] for key in ("node", "generation", "call"))
        identity = (node, generation, call, int(match["attempt"]))
        assert identity in expected and identity not in bindings, "unexpected or duplicate media-attempt binding"
        digest, branch = expected[identity]
        assert match["ng"] == digest, "the TM attempt was bound to the other NG session"
        if branch is not None:
            assert f"br{match['branch']}" == branch, "the TM attempt was bound to the wrong NG branch"
        bindings[identity] = int(match["branch"])
    assert bindings.keys() == expected.keys(), "missing media-attempt bindings"
    assert all(bindings[key[:3] + (1,)] != bindings[key] for key in bindings if key[3] == 2)
    return {"binding_enabled": True, "bindings": len(bindings), "distinct_ng_sessions": 2}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("correlation", type=Path)
    parser.add_argument("opensips_log", type=Path)
    parser.add_argument("--disabled", action="store_true")
    args = parser.parse_args()
    print(json.dumps(verify(args.correlation, args.opensips_log, args.disabled), indent=2))
