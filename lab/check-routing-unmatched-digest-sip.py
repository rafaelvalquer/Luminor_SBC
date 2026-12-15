"""Exercise no-route after standard SHA-256 Digest authentication in the SIP lab."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import select
import socket
import uuid

from rtpengine_ng import request as ng_request
from sip_cancel import wire


fixture = runpy.run_path(str(Path(__file__).with_name("sipp") / "check-p1-digest.py"))
source, sbc, peer = (fixture[key] for key in ("SOURCE", "SBC", "DESTINATION"))
uri = f"sip:7099@{sbc}:5060"


def invite(caller, call, sequence, expected, authorization=""):
    fixture["request"](caller, uri, call, sequence, authorization)
    status, reply = fixture["final_response"](caller, call, sequence)
    assert status == expected, (status, expected)
    to = re.search(r"^To: [^\r\n]+", reply, re.M | re.I)
    assert to is not None
    caller.send(wire([f"ACK {uri} SIP/2.0", f"Via: SIP/2.0/UDP {source}:5060;branch=z9hG4bK{call}{sequence}",
                      f"From: <sip:pbx@{source}>;tag={call}", to[0], f"Call-ID: {call}@{source}",
                      f"CSeq: {sequence} ACK", "Max-Forwards: 70"]))
    return reply


def observation_digest(call, sequence):
    def sha(value):
        return hashlib.sha256(value.encode("ascii")).hexdigest()

    return sha(":".join(("unmatched-v1", "pbx", sha(f"{call}@{source}"), sha(call),
                         sha(f"z9hG4bK{call}{sequence}"), sha(source), "5060", str(sequence))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secret-missing", action="store_true")
    args = parser.parse_args()
    with ExitStack() as stack:
        caller, primary, alternate = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                                      for _ in range(3)]
        for sock, address in zip((caller, primary, alternate), (source, peer, "192.168.56.31"), strict=True):
            sock.bind((address, 5060))
        caller.connect((sbc, 5060))
        caller.settimeout(3)
        if args.secret_missing:
            invite(caller, uuid.uuid4().hex, 1, 503)
            report = {"secret_missing": 503}
        else:
            password = os.environ["LUMINOR_SIP_PBX_PASSWORD"]
            accepted = []
            for authorized in (False, True, True):
                call = uuid.uuid4().hex
                challenge = invite(caller, call, 1, 407)
                credential = password if authorized else password + "-incorrect"
                authorization = fixture["digest"](challenge, credential, uri)
                invite(caller, call, 2, 404 if authorized else 407, authorization)
                if authorized:
                    accepted.append(observation_digest(call, 2))
            report = {"challenges": 3, "incorrect_secret": 407, "authenticated_unmatched": [404, 404],
                      "authenticated_digests": accepted}
        assert not select.select([primary, alternate], [], [], .25)[0], "unexpected SIP egress"
        assert not ng_request("list")["calls"]
    print(json.dumps({**report, "outgoing_invites": 0, "remaining_rtp_sessions": 0}))


if __name__ == "__main__":
    main()
