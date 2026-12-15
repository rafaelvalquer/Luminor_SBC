"""Verify actual probe refusals, retransmissions and their stateless journal keys."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import runpy
import secrets
import socket
import sys
import time

from rtpengine_ng import request
from sip_cancel import SBC, invite, wire


def sha256(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def records(path, prefix=b""):
    return [row for row in path.read_bytes().splitlines() if row.startswith(prefix)] if path.exists() else []


def exercise(journal, commercial, route, group, caller_user):
    prior_attempts = records(journal, b"r1|")
    prior_commercial = records(commercial)
    prior_admission = records(journal, b"a3|")
    sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
    source = "192.168.56.10"
    packet, headers, uri, call_header = invite("7000", source, caller_user=caller_user)
    via = headers[0]
    call_id = call_header.split(": ", 1)[1]
    tag = headers[1].rsplit(";tag=", 1)[1]
    original_branch = via.split(";branch=", 1)[1].split(";", 1)[0]
    expected = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller:
        caller.bind((source, 5060))
        caller.connect(SBC)
        for branch in (original_branch, "z9hG4bK" + secrets.token_hex(16)):
            branch_via = via.replace(original_branch, branch, 1)
            datagram = packet.replace(via.encode(), branch_via.encode(), 1)
            for _ in range(2):
                caller.send(datagram)
                response = sip["expect"](caller, "SIP/2.0", cseq="1 INVITE", status=503, call_id=call_id)
                assert response.start == "SIP/2.0 503 No Healthy Trunk"
                time.sleep(.05)
            caller.send(wire([f"ACK {uri} SIP/2.0", branch_via, *headers[1:],
                              "To: " + response.fields["to"], "CSeq: 1 ACK"]))
            seed = ":".join(("unavailable-v1", route, group, "pbx", sha256(call_id), sha256(tag),
                             sha256(branch), sha256(source), "5060", "1"))
            expected[sha256(seed)] = 2

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        admissions = records(journal, b"a3|")
        if len(admissions) >= len(prior_admission) + 4:
            break
        time.sleep(.05)
    assert admissions[:len(prior_admission)] == prior_admission
    rows = [line.decode("ascii").split("|") for line in admissions[len(prior_admission):]]
    assert Counter(row[3] for row in rows) == expected
    assert all(row[6:] == ["pbx", route, group, "routing", "route_group", "no_healthy_trunk", "503"] for row in rows)
    assert records(journal, b"r1|") == prior_attempts and records(commercial) == prior_commercial
    assert not request("list")["calls"]
    return {"route": route, "group": group, "sip_503": 4, "observations": len(rows),
            "transaction_digests": sorted(expected), "cdr_delta": 0, "egress_attempt_delta": 0, "rtp_sessions": 0}


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    print(json.dumps(exercise(directory / "routing.log", directory / "cdr.log", "legacy-1", "probe", "case-unavailable")))
