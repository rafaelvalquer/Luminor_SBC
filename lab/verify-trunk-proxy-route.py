"""Verify Route on outgoing SIP INVITEs in a disposable network namespace."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
from runpy import run_path
import secrets
import subprocess
import sys

FROM = run_path(str(Path(__file__).with_name("verify-trunk-egress-from.py")))
HOLD, SIP, SUPPORT, MUX = (FROM[name] for name in ("HOLD", "SIP", "SUPPORT", "MUX"))
PRIMARY = FROM["PRIMARY"]
CARRIER = "carrier.invalid"


def assert_route(message, expected):
    routes = re.findall(r"(?im)^Route:[ \t]*(.+)$", message.header)
    assert [value.strip() for value in routes] == expected, (message.start, routes, expected)


def expect_transaction_ack(peer, invite, routes):
    ack = SIP["expect"](peer.sip, "ACK", call_id=invite.fields["call-id"],
                         cseq=invite.fields["cseq"].replace("INVITE", "ACK"))
    assert ack.start == invite.start.replace("INVITE ", "ACK ", 1), ack.start
    assert ack.fields["via"] == invite.fields["via"], (ack.fields["via"], invite.fields["via"])
    assert_route(ack, routes)


def verify(stack, case):
    call = SIP["Call"](stack)
    caller, callee = call.legs
    cseq, branch = caller.send_request("INVITE", body="" if case == "digest" else caller.sdp("sendrecv"))
    if case.startswith("retry"):
        primary = SIP["Leg"](stack, 1, (caller.address, PRIMARY))
        initial = SIP["forwarded_invite"](caller, primary)
        assert initial.start == f"INVITE sip:7000@{CARRIER}:5060 SIP/2.0", initial.start
        assert_route(initial, [f"<sip:{PRIMARY}:5060;lr>"])
        primary.send_reply(initial, "503 Service Unavailable")
        expect_transaction_ack(primary, initial, [f"<sip:{PRIMARY}:5060;lr>"])
    expected = [] if case in ("off", "retry-off") else [f"<sip:{callee.address}:5060;lr>"]
    invite = SIP["forwarded_invite"](caller, callee)
    assert invite.start == f"INVITE sip:7000@{CARRIER}:5060 SIP/2.0", invite.start
    assert_route(invite, expected)
    if case == "digest":
        challenge = ('Proxy-Authenticate: Digest realm="nap-route-test", '
                     f'nonce="{secrets.token_hex(20)}", algorithm=SHA-256, qop="auth"')
        callee.send_reply(invite, "407 Proxy Authentication Required", headers=(challenge,))
        expect_transaction_ack(callee, invite, expected)
        invite = SIP["forwarded_invite"](caller, callee, call_id=invite.fields["call-id"])
        assert_route(invite, expected)
        assert 'username="trunk-route-test"' in invite.fields["proxy-authorization"]
        callee.send_reply(invite, "486 Busy Here")
        expect_transaction_ack(callee, invite, expected)
        rejected = SIP["expect"](caller.sip, "SIP/2.0", status=486, call_id=caller.call_id, cseq=f"{cseq} INVITE")
        caller.destination = rejected.fields["to"]
        caller.send_request("ACK", cseq=cseq, branch=branch)
    else:
        route_set = f"<sip:{callee.address}:5060;lr;test=learned>"
        MUX["set_callee_dialog"](callee, invite)
        callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"), headers=(f"Record-Route: {route_set}",))
        answer = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} INVITE")
        caller.destination = answer.fields["to"]
        caller.uri = SIP["contact"](answer.fields)
        caller.send_request("ACK", cseq=cseq)
        assert_route(SIP["expect"](callee.sip, "ACK", call_id=callee.call_id), [route_set])
        MUX["exchange_media"](call, invite, answer, offer_mux=False, negotiated_mux=False, sequence=1)
        bye_cseq, _ = caller.send_request("BYE")
        bye = SIP["expect"](callee.sip, "BYE", call_id=callee.call_id)
        assert_route(bye, [route_set])
        callee.send_reply(bye, "200 OK")
        SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{bye_cseq} BYE")
    SIP["wait_empty_media"]()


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
    with ExitStack() as runtime:
        media = SUPPORT["start"](runtime, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SIP['SBC'][0]}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        for case in ("off", "on", "digest", "retry-on", "retry-off"):
            out = args.out / case
            out.mkdir()
            retry = case.startswith("retry")
            config, _ = MUX["compile_profile"](out, args.modules, False, False if retry else None, False)
            path = out / "profile.json"
            profile = json.loads(path.read_text(encoding="utf-8"))
            profile["routes"][0]["request_domain"] = CARRIER
            for trunk in profile["trunks"]:
                if trunk["id"] == "primary" or (trunk["id"] == "provider" and case not in ("off", "retry-off")):
                    trunk["include_proxy_route"] = True
            path.write_text(json.dumps(profile), encoding="utf-8")
            compiled = out / "compiled.cfg"
            subprocess.run([sys.executable, "-B", HOLD["COMPILER"], path, "--out", compiled], check=True)
            raw = compiled.read_text(encoding="utf-8")
            if case == "digest":
                auth = ('loadmodule "uac_auth.so"\n'
                        f'modparam("uac_auth", "credential", "trunk-route-test:nap-route-test:{secrets.token_hex(24)}")\n')
                raw = raw.replace('loadmodule "b2b_entities.so"', auth + 'loadmodule "b2b_entities.so"', 1)
                raw, disabled = re.subn(r'(?m)^    \$rtp_relay(?:_peer)? = [^\n]*\n', "", raw)
                assert disabled == 2
                raw, disabled = re.subn(r'(?m)^    if \(!rtp_relay_engage\("rtpengine"\)\) \{\n(?:        [^\n]*\n)+    \}\n',
                                        "", raw)
                assert disabled == 1
            config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + raw, encoding="utf-8")
            with (out / "check.log").open("wb") as check:
                subprocess.run([args.opensips, "-C", "-f", config], stdout=check, stderr=check, check=True)
            with ExitStack() as stack:
                sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], out / "sip.log")
                HOLD["wait_for_sip"](sip)
                verify(stack, case)
            print(f"PASS: {case}, Route and next hop; no residual sessions", flush=True)


if __name__ == "__main__":
    main()
