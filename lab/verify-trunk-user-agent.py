"""Exercise per-leg User-Agent policy on forwarded SIP in an isolated namespace."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
from runpy import run_path
import secrets
import subprocess

from rtpengine_ng import request


FROM = run_path(str(Path(__file__).with_name("verify-trunk-egress-from.py")))
HOLD, SIP, SUPPORT, MUX = (FROM[name] for name in ("HOLD", "SIP", "SUPPORT", "MUX"))
PRIMARY = FROM["PRIMARY"]
SOURCE = "Fixture PBX/1.0"
REVERSE = "Fixture Operadora/2.0"
EGRESS_OVERRIDE = "Luminor Egresso/3.0"
INGRESS_OVERRIDE = "Luminor Ingresso/4.0"
RECEIVED_OVERRIDE = "Origem Normalizada/5.0"
AUTH_SECRET = secrets.token_hex(24)


def agent(message):
    values = re.findall(r"(?im)^User-Agent:[ \t]*([^\r\n]*)", message.header)
    assert len(values) <= 1, (message.start, values)
    return values[0].strip() if values else None


def headers(value):
    return (f"User-Agent: {value}",)


def assert_agent(message, value):
    assert agent(message) == value, (message.start, agent(message), value)


def forwarded_request(origin, peer, method, expected, sent):
    offer = origin.sdp("sendrecv") if method == "INVITE" else ""
    cseq, _ = origin.send_request(method, body=offer, headers=headers(sent))
    converted = SIP["expect"](peer.sip, method, call_id=peer.call_id)
    assert_agent(converted, expected)
    peer.send_reply(converted, "200 OK", body=peer.sdp("sendrecv") if offer else "")
    SIP["expect"](origin.sip, "SIP/2.0", status=200, call_id=origin.call_id, cseq=f"{cseq} {method}")
    if offer:
        origin.send_request("ACK", cseq=cseq, headers=headers(sent))
        ack = SIP["expect"](peer.sip, "ACK", call_id=peer.call_id, cseq=converted.fields["cseq"].replace("INVITE", "ACK"))
        assert_agent(ack, expected)


def verify(stack, case, default, *, first=None, final=None, directional=None):
    call = SIP["Call"](stack)
    caller, callee = call.legs
    received = headers(SOURCE)
    if case == "duplicate":
        received += headers("Second header")
    cseq, branch = caller.send_request("INVITE", body="" if case == "digest" else caller.sdp("sendrecv"), headers=received)
    if first is not None:
        primary = SIP["Leg"](stack, 1, (caller.address, PRIMARY))
        initial = SIP["forwarded_invite"](caller, primary)
        assert_agent(initial, first)
        primary.send_reply(initial, "503 Service Unavailable")
        automatic_ack = SIP["expect"](primary.sip, "ACK", call_id=initial.fields["call-id"],
                                      cseq=initial.fields["cseq"].replace("INVITE", "ACK"))
        assert_agent(automatic_ack, first)
    invite = SIP["forwarded_invite"](caller, callee)
    assert invite.fields["x-sbc-ua-test"] == "preserved"
    if case == "retry-override":
        FROM["verify_identity"](invite, FROM["IDENTITY"])
    if case == "legacy":
        default = agent(invite)
        assert default is not None and default != SOURCE
    else:
        assert_agent(invite, final if final is not None else default)
    if case == "digest":
        nonce = secrets.token_hex(20)
        challenge = f'Proxy-Authenticate: Digest realm="nap-ua-test", nonce="{nonce}", algorithm=SHA-256, qop="auth"'
        callee.send_reply(invite, "407 Proxy Authentication Required", headers=(challenge,))
        acknowledgement = SIP["expect"](callee.sip, "ACK", call_id=invite.fields["call-id"],
                                         cseq=invite.fields["cseq"].replace("INVITE", "ACK"))
        assert_agent(acknowledgement, final)
        invite = SIP["forwarded_invite"](caller, callee, call_id=invite.fields["call-id"])
        assert_agent(invite, final)
        assert 'username="trunk-ua-test"' in invite.fields["proxy-authorization"]
        callee.send_reply(invite, "486 Busy Here")
        assert_agent(SIP["expect"](callee.sip, "ACK", call_id=invite.fields["call-id"],
                                  cseq=invite.fields["cseq"].replace("INVITE", "ACK")), final)
        rejected = SIP["expect"](caller.sip, "SIP/2.0", status=486, call_id=caller.call_id, cseq=f"{cseq} INVITE")
        caller.destination = rejected.fields["to"]
        caller.send_request("ACK", cseq=cseq, branch=branch)
        SIP["wait_empty_media"]()
        return default
    MUX["set_callee_dialog"](callee, invite)
    callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"))
    response = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} INVITE")
    caller.destination = response.fields["to"]
    caller.uri = SIP["contact"](response.fields)
    caller.send_request("ACK", cseq=cseq, headers=headers(SOURCE))
    ack = SIP["expect"](callee.sip, "ACK", call_id=callee.call_id, cseq=invite.fields["cseq"].replace("INVITE", "ACK"))
    inferred = SOURCE if case == "duplicate" else final if final is not None else default
    assert_agent(ack, inferred)
    if case == "probe":
        options_peer = SIP["Leg"](stack, 1, (caller.address, PRIMARY))
        probe = SIP["expect"](options_peer.sip, "OPTIONS")
        assert_agent(probe, default)
        options_peer.send_reply(probe, "200 OK")
    if directional is not None:
        forward, reverse = directional
        for method in ("INVITE", "UPDATE"):
            forwarded_request(caller, callee, method, forward, SOURCE)
            forwarded_request(callee, caller, method, reverse, REVERSE)
        hangup = callee, caller, reverse, REVERSE
    else:
        hangup = caller, callee, inferred, SOURCE
    origin, peer, expected, value = hangup
    cseq, _ = origin.send_request("BYE", headers=headers(value))
    bye = SIP["expect"](peer.sip, "BYE", call_id=peer.call_id)
    assert_agent(bye, expected)
    peer.send_reply(bye, "200 OK")
    SIP["expect"](origin.sip, "SIP/2.0", status=200, call_id=origin.call_id, cseq=f"{cseq} BYE")
    SIP["wait_empty_media"]()
    assert request("list")["calls"] == []
    return default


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
    SIP["expect"].__globals__["Message"] = FROM["RawMessage"]
    for ip in (*SIP["ENDPOINTS"], SIP["SBC"][0], PRIMARY):
        subprocess.run(["ip", "addr", "add", f"{ip}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    cases = (
        ("legacy", {}, {}, {}, None, None, None),
        ("forward", {"forward": True}, {"forward": True}, {}, None, SOURCE, (SOURCE, REVERSE)),
        ("duplicate", {"forward": True}, {}, {}, None, None, None),
        ("normalize", {"received": RECEIVED_OVERRIDE}, {}, {}, None, RECEIVED_OVERRIDE, None),
        ("override", {"forward": True, "received": RECEIVED_OVERRIDE, "sent": INGRESS_OVERRIDE},
         {"forward": True, "received": RECEIVED_OVERRIDE, "sent": EGRESS_OVERRIDE},
         {}, None, EGRESS_OVERRIDE, (EGRESS_OVERRIDE, INGRESS_OVERRIDE)),
        ("retry-restore", {"forward": True}, {}, {"sent": EGRESS_OVERRIDE}, EGRESS_OVERRIDE, SOURCE, None),
        ("retry-override", {"forward": True}, {"sent": EGRESS_OVERRIDE}, {"sent": SOURCE},
         SOURCE, EGRESS_OVERRIDE, None),
        ("digest", {}, {"sent": EGRESS_OVERRIDE}, {}, None, EGRESS_OVERRIDE, None),
        ("probe", {}, {"sent": EGRESS_OVERRIDE}, {}, None, EGRESS_OVERRIDE, None),
    )
    with ExitStack() as runtime:
        media = SUPPORT["start"](runtime, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SIP['SBC'][0]}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        default = None
        for case, ingress, egress, alternate, first, final, directional in cases:
            out = args.out / case
            out.mkdir()
            config, _ = MUX["compile_profile"](out, args.modules, first is not None, True if first else None, False)
            path = out / "profile.json"
            profile = json.loads(path.read_text(encoding="utf-8"))
            policies = {"incoming": ingress, "provider": egress, "primary": alternate}
            for trunk in profile["trunks"]:
                if policy := policies.get(trunk["id"]):
                    trunk["user_agent"] = policy
                if case == "retry-override" and trunk["id"] == "provider":
                    trunk["egress_from"] = FROM["IDENTITY"]
            if case == "probe":
                profile["trunks"].append({"id": "monitor", "direction": "outbound", "address": PRIMARY, "port": 5060})
                profile["trunk_probes"] = {"trunks": ["monitor"], "interval": 5, "intervals": {"monitor": 1}}
            profile["header_rules"] = [{
                "name": "ua-observation", "priority": 1, "direction": "outbound", "message": "request",
                "method": "INVITE", "inbound": "incoming", "prefix": "7000", "header": "X-SBC-UA-Test",
                "operation": "add", "value": "preserved", "enabled": True,
            }]
            path.write_text(json.dumps(profile), encoding="utf-8")
            rendered = out / "compiled.cfg"
            subprocess.run(["python3", "-B", HOLD["COMPILER"], path, "--out", rendered], check=True)
            raw = rendered.read_text(encoding="utf-8")
            if case == "digest":
                auth = ('loadmodule "uac_auth.so"\n'
                        f'modparam("uac_auth", "credential", "trunk-ua-test:nap-ua-test:{AUTH_SECRET}")\n')
                raw = raw.replace('loadmodule "b2b_entities.so"', auth + 'loadmodule "b2b_entities.so"', 1)
                # Exercise the UAC Digest replay without the media anchor's setup lifecycle.
                raw, disabled = re.subn(r'(?m)^    \$rtp_relay(?:_peer)? = [^\n]*\n', "", raw)
                assert disabled == 2
                raw, disabled = re.subn(r'(?m)^    if \(!rtp_relay_engage\("rtpengine"\)\) \{\n(?:        [^\n]*\n)+    \}\n', "", raw)
                assert disabled == 1
            config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + raw, encoding="utf-8")
            with ExitStack() as stack:
                sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], out / "sip.log")
                HOLD["wait_for_sip"](sip)
                default = verify(stack, case, default, first=first, final=final, directional=directional)
            print(json.dumps({"case": case, "single_user_agent": True, "sessions_remaining": 0}), flush=True)


if __name__ == "__main__":
    main()
