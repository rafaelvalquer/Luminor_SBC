"""Check an installed quota refusal and a subsequent PCMA call in an isolated guest."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
import select
import time
from urllib.parse import urlencode


LAB = Path(__file__).resolve().parent
SIP = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
DEPLOY = run_path(str(LAB / "check-routing-v2-deploy.py"))
API = DEPLOY["call"]
CONFIG = Path("/etc/luminor/sbc/opensips.cfg")
RUNTIME = Path("/run/luminor-sbc-signaling/opensips.cfg")
EXECUTOR = "luminor-sbc-deploy.service"


def refused_call():
    with ExitStack() as stack:
        call = SIP["Call"](stack, endpoints=("192.168.56.10", "192.168.56.30"))
        caller, callee = call.legs
        assert not SIP["request"]("list")["calls"]
        seq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv", codec="PCMA"))
        reply = SIP["expect"](caller.sip, "SIP/2.0", status=503,
                              cseq=f"{seq} INVITE", call_id=caller.call_id)
        caller.destination = reply.fields["to"]
        caller.send_request("ACK", cseq=seq, branch=branch)
        assert not select.select([callee.sip], [], [], .25)[0], "quota refusal reached egress"
        assert not SIP["request"]("list")["calls"], "quota refusal left a media session"
        return caller.call_id


def media_fact(journal, format, call_id, token):
    cdr = journal.parent.parent / "cdr" / "events.log"
    origin = sha256(call_id.encode("ascii")).hexdigest()
    for _ in range(60):
        identities = set()
        for line in cdr.read_text().splitlines():
            fields = line.split("|")
            if fields[0] == "@LUMINOR-CDR/2@":
                fields = fields[2:-1]
            if len(fields) == 12 and fields[3] == origin:
                identities.add(tuple(fields[:3]))
        assert len(identities) <= 1, identities
        rows = [row.split("|") for row in journal.read_text().splitlines()
                if row.startswith(format + "|")]
        rows = [row for row in rows if tuple(row[1:4]) in identities]
        if rows:
            row, = rows
            identity = dict(zip(("node", "boot", "logical_call"), row[1:4]))
            try:
                history = API("GET", "call-intelligence/calls/media?" + urlencode(identity), 200, token=token)
            except DEPLOY["UnexpectedStatus"] as error:
                if error.status != 404:
                    raise
            else:
                for attempt in history["attempts"]:
                    if attempt["attempt"] == int(row[4]):
                        return row, attempt
        time.sleep(.25)
    raise AssertionError(f"{format} history missing for {call_id}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("journal", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}, "isolated guest required"
    baseline_profile = json.loads(args.profile.read_text())
    assert baseline_profile["observability"]["media_offer_refusal_history"] is True
    assert baseline_profile["observability"]["media_codec_history"] is True
    profile = {**baseline_profile, "media_profiles": {
        "pcma-opus": {"caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMA"],
                      "transcode_to": "opus", "telephone_event": False},
    }, "routes": [
        {"inbound": "pbx", "outbound": "operator_a", "number": "7000", "media_profile": "pcma-opus"},
    ]}
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = API("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    try:
        assert API("GET", "config/deployments", 200, token=token)["active"] is None
        baseline = DEPLOY["draft"](baseline_profile, "Ponte PCMA para controle", token)
        active = DEPLOY["publish"]("publish", baseline, None, EXECUTOR, CONFIG, token)
        revision = DEPLOY["draft"](profile, "Conversão PCMA para Opus com quota zero", token)
        active = DEPLOY["publish"]("publish", revision, active, EXECUTOR, CONFIG, token)
        assert 'modparam("rtp_relay", "media_offer_refusal", 1)' in RUNTIME.read_text().splitlines()
        refused = refused_call()
        row, attempt = media_fact(args.journal, "mf1", refused, token)
        assert len(row) == 8 and row[7] == attempt["offer_refusal"] == "transcoding_quota", (row, attempt)

        DEPLOY["publish"]("rollback", baseline, active, EXECUTOR, CONFIG, token)
        with ExitStack() as stack:
            call = SIP["Call"](stack, endpoints=("192.168.56.10", "192.168.56.30"))
            call.setup(codec="PCMA")
            call.sample("pcma-control")
            assert all(count > 0 for count in call.received["pcma-control"]), call.received
            call.finish()
            bridged = call.legs[0].call_id
        bridge_row, bridge = media_fact(args.journal, "m3", bridged, token)
        assert bridge["ingress"]["received_audio_codec"] == bridge["egress"]["received_audio_codec"] == "PCMA/8000", bridge
        assert not bridge.get("offer_refusal"), bridge
        journal = [row.split("|") for row in args.journal.read_text().splitlines()]
        assert not any(line[0] == "m3" and line[1:4] == row[1:4] for line in journal)
        assert not any(line[0] == "mf1" and line[1:4] == bridge_row[1:4] for line in journal)
        args.evidence.write_text(json.dumps({
            "refusal": {"sip_status": 503, "row": row, "attempt": attempt},
            "bridge": {"row": bridge_row, "attempt": bridge, "rtp": call.received},
        }, indent=2) + "\n")
    finally:
        API("POST", "auth/logout", 204, token=token)
    print("MF1_INSTALLED_CALL=PASS")


if __name__ == "__main__":
    main()
