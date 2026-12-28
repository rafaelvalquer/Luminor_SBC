"""Verify installed W2 PCMA/Opus with API publication and two SIP endpoints."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
import subprocess
from tempfile import NamedTemporaryFile
import time

from rtpengine_ng import exchange


LAB = Path(__file__).resolve().parent
SIP = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
DEPLOY = run_path(str(LAB / "check-routing-v2-deploy.py"))
AUDIO = run_path(str(LAB / "check-deferred-pcma-opus.py"))
OPUS, PCMA = AUDIO["OPUS"], AUDIO["PCMA"]
EXPECT = SIP["expect"]
CALL = DEPLOY["call"]
CONFIG = Path("/etc/luminor/sbc/opensips.cfg")
MEDIA = Path("/etc/luminor/sbc/rtpengine.conf")
RUNTIME = Path("/run/luminor-sbc-signaling/opensips.cfg")
EXECUTOR = "luminor-sbc-deploy.service"
LADDER_TABLE = "luminor.sip_trace_message"


def sdp(leg, pt, codec, *, mixed=False):
    lines = []
    for line in leg.sdp("sendrecv").splitlines():
        if line.startswith("a=rtpmap:"):
            continue
        if line.startswith("m=audio "):
            line = line.rsplit(" ", 1)[0] + f" {pt}" + (" 0" if mixed else "")
        lines.append(line)
    lines.append(f"a=rtpmap:{pt} {codec}")
    if mixed:
        lines.append("a=rtpmap:0 PCMU/8000")
    return "\r\n".join([*lines, ""])


def negotiated(body, codec):
    media, = [line.split() for line in body.splitlines() if line.startswith("m=audio ")]
    assert len(media) == 4, body
    pt = int(media[-1])
    assert (pt == 8 if codec == PCMA else 96 <= pt <= 127), body
    rtpmaps = [line.lower() for line in body.splitlines() if line.startswith("a=rtpmap:")]
    assert rtpmaps == [f"a=rtpmap:{pt} {codec}".lower()], body
    return pt, SIP["validate_sdp"](body, "sendrecv", pt)


def establish(call, destination, codecs):
    caller, callee = call.legs
    caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
    caller.uri = caller.uri.replace("7000@", f"{destination}@")
    caller.destination = f"<{caller.uri}>"
    source_pt = 8 if codecs[0] == PCMA else 111
    seq, _ = caller.send_request("INVITE", body=sdp(caller, source_pt, codecs[0], mixed=True))
    invite = SIP["forwarded_invite"](caller, callee)
    callee_pt, callee.relay_port = negotiated(invite.body, codecs[1])
    callee.call_id = invite.fields["call-id"]
    callee.origin = f"{invite.fields['to']};tag={callee.local_tag}"
    callee.destination = invite.fields["from"]
    callee.uri = SIP["contact"](invite.fields)
    callee.route = invite.fields.get("record-route")
    callee.send_reply(invite, "200 OK", body=sdp(callee, callee_pt, codecs[1]))
    answer = EXPECT(caller.sip, "SIP/2.0", status=200, cseq=f"{seq} INVITE", call_id=caller.call_id)
    answered_pt, caller.relay_port = negotiated(answer.body, codecs[0])
    assert answered_pt == source_pt
    caller.destination = answer.fields["to"]
    caller.uri = SIP["contact"](answer.fields)
    caller.route = answer.fields.get("record-route")
    caller.send_request("ACK", cseq=seq)
    EXPECT(callee.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=callee.call_id)
    return source_pt, callee_pt


def reoffer(call, audio, codecs, payloads, side, *, abort):
    sender, receiver = call.legs[side], call.legs[1 - side]
    seq, branch = sender.send_request("INVITE", body=sdp(sender, payloads[side], codecs[side], mixed=True))
    invite = SIP["forwarded_invite"](sender, receiver, call_id=receiver.call_id)
    assert negotiated(invite.body, codecs[1 - side]) == (payloads[1 - side], receiver.relay_port)
    pending = audio.sample()
    if abort:
        receiver.send_reply(invite, "488 Not Acceptable Here")
    else:
        receiver.send_reply(invite, "200 OK", body=sdp(receiver, payloads[1 - side], codecs[1 - side]))
    answer = EXPECT(sender.sip, "SIP/2.0", status=488 if abort else 200,
                    cseq=f"{seq} INVITE", call_id=sender.call_id)
    if abort:
        assert not answer.body
    else:
        assert negotiated(answer.body, codecs[side]) == (payloads[side], sender.relay_port)
    sender.send_request("ACK", cseq=seq, branch=branch if abort else None)
    EXPECT(receiver.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=receiver.call_id)
    return {"offerer": side, "aborted": abort, "pending": pending, "after": audio.sample()}


def verify(route, endpoint, codecs, *, callee_signaling=None):
    with ExitStack() as stack:
        call = SIP["Call"](stack, endpoints=("192.168.56.10", endpoint), callee_signaling=callee_signaling)
        payloads = establish(call, route, codecs)
        audio = AUDIO["Audio"](stack, codecs, payloads, [leg.relay_port for leg in call.legs],
                               rtp_sockets=[leg.rtp for leg in call.legs],
                               rtcp_sockets=[leg.rtcp for leg in call.legs], relay_address=SIP["SBC"][0])
        evidence = {"route": route, "codecs": codecs, "pt": payloads, "established": audio.sample(),
                    "reoffers": [reoffer(call, audio, codecs, payloads, side, abort=abort)
                                 for side in (0, 1) for abort in (True, False)]}
        calls = SIP["request"]("list")["calls"]
        assert len(calls) == 1
        query = exchange({"command": "query", "call-id": calls[0], "codec-usage": 1, "codec-reservation": 1})
        assert query["result"] == "ok", query
        assert query["codec-usage"] == query["codec-reservation"] == AUDIO["ZERO"], query
        call.finish()
        evidence["sessions_remaining"] = 0
        return evidence


def check_named_listeners(revision, token, evidence):
    with NamedTemporaryFile(dir="/run") as credential:
        credential.write(token.encode("ascii"))
        credential.flush()
        result = subprocess.run([
            "/opt/luminor/sbc/bin/luminorctl", "--json", "network", "check",
            "--revision", str(revision), "--token-file", credential.name,
        ], check=False, capture_output=True, text=True, timeout=12)
    (evidence / "named-listeners.json").write_text(result.stdout)
    result.check_returncode()
    observed = json.loads(result.stdout)["expected_revision"]["sockets"]
    for port in (5060, 5062):
        socket, = [item for item in observed if item["port"] == port and item["transport"] == "udp"]
        assert socket["in_local_inventory"] and socket["observed_socket"] == "exact", socket


def ladder_query(query):
    return subprocess.check_output(["runuser", "-u", "postgres", "--", "psql", "-XAtq",
                                    "-d", "luminor_alpha", "-v", "ON_ERROR_STOP=1", "-c", query], text=True, timeout=5)


def confirm_named_ladder(after_id, evidence):
    expected = {(leg, direction, method) for leg, direction in (("ingress", "in"), ("egress", "out"))
                for method in ("INVITE", "ACK", "BYE")}
    until = time.monotonic() + 15
    while time.monotonic() < until:
        rows = ladder_query(f"SELECT trace_id, leg, direction, method FROM {LADDER_TABLE} "
                            f"WHERE id > {after_id} AND status IS NULL ORDER BY id")
        traces = {}
        for line in rows.splitlines():
            trace, leg, direction, method = line.split("|")
            traces.setdefault(trace, set()).add((leg, direction, method))
        if len(traces) == 2 and all(expected <= observed for observed in traces.values()):
            (evidence / "named-ladder.txt").write_text(rows)
            return
        time.sleep(.25)
    (evidence / "named-ladder.txt").write_text(rows)
    raise AssertionError("SIP Ladder did not record both named-dialog legs and directions")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--named-fqdn", action="store_true")
    parser.add_argument("--check-b2-rollback", action="store_true")
    args = parser.parse_args()
    if args.check_b2_rollback and not args.named_fqdn:
        parser.error("--check-b2-rollback requires --named-fqdn")
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}, "isolated guest required"
    baseline_profile = json.loads(args.profile.read_text())
    profile = {**baseline_profile, "media_profiles": {
        "pcma-opus": {"caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMA"],
                      "transcode_to": "opus", "telephone_event": False},
        "opus-pcma": {"caller": "rtp", "callee": "rtp", "allowed_codecs": ["opus"],
                      "transcode_to": "PCMA", "telephone_event": False},
    }, "routes": [
        {"inbound": "pbx", "outbound": "operator_a", "number": "7000", "media_profile": "pcma-opus"},
        {"inbound": "pbx", "outbound": "operator_b", "number": "7001", "media_profile": "opus-pcma"},
    ]}
    callee_signaling = None
    if args.named_fqdn:
        callee_signaling = ("192.168.56.21", 5062)
        profile["sip_listeners"] = {
            "access": {"bind": SIP["SBC"][0], "transport": "udp", "port": SIP["SBC"][1]},
            "carrier": {"bind": callee_signaling[0], "transport": "udp", "port": callee_signaling[1]},
        }
        profile["resolved_endpoints"] = {}
        profile["trunks"] = []
        for trunk in baseline_profile["trunks"]:
            hostname = trunk["id"].replace("_", "-") + ".invalid"
            profile["resolved_endpoints"][hostname] = trunk["address"]
            listener = "access" if trunk["direction"] == "inbound" else "carrier"
            profile["trunks"].append({**trunk, "address": hostname, "listener": listener})
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    token = CALL("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
    active = CALL("GET", "config/deployments", 200, token=token)["active"]
    assert active is None, "use a fresh fixture with no managed deployment"
    baseline = DEPLOY["draft"](baseline_profile, "Opus: baseline da bancada", token)
    try:
        active = DEPLOY["publish"]("publish", baseline, active, EXECUTOR, CONFIG, token)
    except subprocess.CalledProcessError:
        subprocess.run([
            "curl", "--silent", "--show-error", "--max-time", "8",
            "--unix-socket", "/run/luminor-sbc-agent/control.sock",
            "--header", "Content-Type: application/json",
            "--header", f"X-Luminor-Artifact-SHA256: {baseline['opensips_sha256']}",
            "--data-binary", "@-", "--write-out", "\nNode Agent HTTP %{http_code} em %{time_total}s\n",
            "http://localhost/v1/config/validate",
        ], input=json.dumps(baseline_profile), text=True, check=False)
        raise
    media_hash = sha256(MEDIA.read_bytes()).hexdigest()
    revision = DEPLOY["draft"](profile, "Opus: conversão fixa nas duas orientações", token)
    active = DEPLOY["publish"]("publish", revision, active, EXECUTOR, CONFIG, token)
    assert "# luminor-requires: fixed-transcode-opus-v3" in CONFIG.read_text()
    if args.named_fqdn:
        check_named_listeners(revision["id"], token, args.evidence)
        after_id = int(ladder_query(f"SELECT coalesce(max(id), 0) FROM {LADDER_TABLE}"))

    for route, endpoint, codecs in (
        ("7000", "192.168.56.30", (PCMA, OPUS)),
        ("7001", "192.168.56.31", (OPUS, PCMA)),
    ):
        report = verify(route, endpoint, codecs, callee_signaling=callee_signaling)
        (args.evidence / f"opus-{route}.json").write_text(json.dumps(report, indent=2) + "\n")
    if args.named_fqdn:
        confirm_named_ladder(after_id, args.evidence)
    active = DEPLOY["publish"]("rollback", baseline, active, EXECUTOR, CONFIG, token)
    if args.check_b2_rollback:
        assert "# luminor-ladder-bind-context: b1" in RUNTIME.read_text().splitlines()
        active = DEPLOY["publish"]("rollback", revision, active, EXECUTOR, CONFIG, token)
        assert "# luminor-ladder-bind-context: b2" in RUNTIME.read_text().splitlines()
        DEPLOY["publish"]("rollback", baseline, active, EXECUTOR, CONFIG, token)
        assert "# luminor-ladder-bind-context: b1" in RUNTIME.read_text().splitlines()
    assert "# luminor-requires: fixed-transcode-opus-v3" not in CONFIG.read_text()
    assert media_hash == sha256(MEDIA.read_bytes()).hexdigest()
    CALL("POST", "auth/logout", 204, token=token)
    print("W2_OPUS_SIP=PASS")


if __name__ == "__main__":
    main()
