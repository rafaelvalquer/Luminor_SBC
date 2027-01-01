"""Verify per-trunk From, dialog tags, and fallback on real SIP in a disposable namespace."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
from runpy import run_path
import secrets
import select
import subprocess

from rtpengine_ng import request


MUX = run_path(str(Path(__file__).with_name("verify-trunk-rtcp-mux.py")))
HOLD, SIP, SUPPORT = MUX["HOLD"], MUX["SIP"], MUX["SUPPORT"]
IDENTITY = "sip:551140001234@operadora.example"
PRIMARY = MUX["PRIMARY"]
DIGEST = run_path(str(Path(__file__).with_name("sipp") / "check-p1-digest.py"))["digest"]
SIP_SECRET = secrets.token_hex(20)


class RawMessage(SIP["Message"]):
    @classmethod
    def receive(cls, channel, timeout):
        readable, _, _ = select.select([channel], [], [], timeout)
        if not readable:
            raise TimeoutError(f"no SIP message at {channel.getsockname()}")
        header, separator, body = channel.recv(65535).decode("ascii").partition("\r\n\r\n")
        assert separator
        start, *lines = header.split("\r\n")
        fields = {name.lower(): value.strip() for name, _, value in (line.partition(":") for line in lines)}
        assert len(body) == int(fields.get("content-length", 0)), start
        message = cls(start, fields, body)
        message.header = header
        message.from_lines = re.findall(r"(?im)^(?:From|f):[ \t]*(.+)\r?$", header)
        return message


def verify_identity(message, identity, tag=None):
    assert len(message.from_lines) == 1, message.start
    origin = message.from_lines[0].strip()
    assert f"<{identity}>" in origin, origin
    matched_tag = re.search(r";tag=([^;\s]+)", origin)
    assert matched_tag is not None, origin
    if tag is not None:
        assert matched_tag[1] == tag, origin
    return matched_tag[1]


def verify_call(stack, *, direct, override_first, override_final, digest=False):
    call = SIP["Call"](stack)
    caller, callee = call.legs
    original = re.search(r"<([^>]+)>", caller.origin)[1]
    cseq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    if digest:
        original_to = caller.destination
        for secret in (SIP_SECRET + "invalid", SIP_SECRET):
            challenge = SIP["expect"](caller.sip, "SIP/2.0", status=407, call_id=caller.call_id, cseq=f"{cseq} INVITE")
            assert not select.select([callee.sip], [], [], 0.15)[0]
            caller.destination = challenge.fields["to"]
            caller.send_request("ACK", cseq=cseq, branch=branch)
            caller.destination = original_to
            credential = DIGEST(challenge.header, secret, caller.uri).strip()
            cseq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"), headers=(credential,))
    if not direct:
        primary = SIP["Leg"](stack, 1, (caller.address, PRIMARY))
        first = SIP["forwarded_invite"](caller, primary)
        first_tag = verify_identity(first, IDENTITY if override_first else original)
        primary.send_reply(first, "503 Service Unavailable")
        ack = SIP["expect"](primary.sip, "ACK", call_id=first.fields["call-id"])
        verify_identity(ack, IDENTITY if override_first else original, first_tag)
    invite = SIP["forwarded_invite"](caller, callee)
    egress = IDENTITY if override_final else original
    tag = verify_identity(invite, egress)
    assert invite.fields["x-sbc-from-test"] == "enabled-route"
    assert "proxy-authorization" not in invite.fields
    MUX["set_callee_dialog"](callee, invite)
    callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"))
    final = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} INVITE")
    verify_identity(final, original, caller.local_tag)
    caller.destination = final.fields["to"]
    caller.uri = SIP["contact"](final.fields)
    caller.send_request("ACK", cseq=cseq)
    verify_identity(SIP["expect"](callee.sip, "ACK", call_id=callee.call_id), egress, tag)

    seq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    updated = SIP["forwarded_invite"](caller, callee, call_id=callee.call_id)
    verify_identity(updated, egress, tag)
    callee.send_reply(updated, "200 OK", body=callee.sdp("sendrecv"))
    response = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{seq} INVITE")
    verify_identity(response, original, caller.local_tag)
    caller.send_request("ACK", cseq=seq)
    verify_identity(SIP["expect"](callee.sip, "ACK", call_id=callee.call_id), egress, tag)

    seq, _ = caller.send_request("BYE")
    bye = SIP["expect"](callee.sip, "BYE", call_id=callee.call_id)
    verify_identity(bye, egress, tag)
    callee.send_reply(bye, "200 OK")
    response = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{seq} BYE")
    verify_identity(response, original, caller.local_tag)
    SIP["wait_empty_media"]()
    assert request("list")["calls"] == []


def verify_required_privacy(stack):
    caller, callee = SIP["Call"](stack).legs
    cseq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"), headers=("Require: privacy",))
    response = SIP["expect"](caller.sip, "SIP/2.0", status=420, call_id=caller.call_id, cseq=f"{cseq} INVITE")
    assert response.fields["unsupported"] == "privacy"
    caller.send_request("ACK", cseq=cseq, branch=branch)
    assert not select.select([callee.sip], [], [], 0.2)[0]
    assert request("list")["calls"] == []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    for component in ("opensips", "modules", "rtpengine"):
        parser.add_argument("--" + component, required=True)
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    SIP["expect"].__globals__["Message"] = RawMessage
    for ip in (*SIP["ENDPOINTS"], SIP["SBC"][0], PRIMARY):
        subprocess.run(["ip", "addr", "add", f"{ip}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    with ExitStack() as runtime:
        media = SUPPORT["start"](runtime, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SIP['SBC'][0]}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        for name, primary, final in (
            ("legacy", None, False), ("override-direct", None, True),
            ("override-alternate", False, True), ("restore-legacy-alternate", True, False),
            ("override-after-digest", None, True),
        ):
            out = args.out / name
            out.mkdir()
            config, _ = MUX["compile_profile"](out, args.modules, primary is not None, primary, False)
            path = out / "profile.json"
            profile = json.loads(path.read_text(encoding="utf-8"))
            for trunk in profile["trunks"]:
                if (primary and trunk["id"] == "primary") or (final and trunk["id"] == "provider"):
                    trunk["egress_from"] = IDENTITY
            digest = name == "override-after-digest"
            if digest:
                profile["trunks"][0]["digest"] = {"username": "pbx", "realm": "nap-fixture",
                    "secret_env": "LUMINOR_SIP_FIXTURE_PASSWORD"}
                os.environ["LUMINOR_SIP_FIXTURE_PASSWORD"] = SIP_SECRET
            profile["header_rules"] = [{
                "name": "from-observation", "priority": 1, "direction": "outbound", "message": "request",
                "method": "INVITE", "inbound": "incoming", "prefix": "7000", "header": "X-SBC-From-Test",
                "operation": "add", "value": "enabled-route", "enabled": True,
            }]
            path.write_text(json.dumps(profile), encoding="utf-8")
            rendered = out / "compiled.cfg"
            subprocess.run(["python3", "-B", HOLD["COMPILER"], path, "--out", rendered], check=True)
            raw = rendered.read_text(encoding="utf-8")
            config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + raw, encoding="utf-8")
            with ExitStack() as stack:
                sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], out / "sip.log")
                HOLD["wait_for_sip"](sip)
                with ExitStack() as call:
                    verify_call(call, direct=primary is None, override_first=primary, override_final=final, digest=digest)
                if name == "override-direct":
                    with ExitStack() as privacy:
                        verify_required_privacy(privacy)
            print(json.dumps({"case": name, "sip_from_by_leg": True, "sessions_remaining": 0}), flush=True)


if __name__ == "__main__":
    main()
