"""Verify selection of the called number, routing and HMR in an isolated SIP lab."""

import argparse
from contextlib import ExitStack
import json
import os
import re
from pathlib import Path
from runpy import run_path
import select
import subprocess

from rtpengine_ng import request
from test_routing_plan_v2 import number_filter, route


PAI = run_path(str(Path(__file__).with_name("verify-trunk-pai.py")))
HOLD, SIP, SUPPORT, MUX, SECRET = (PAI[key] for key in ("HOLD", "SIP", "SUPPORT", "MUX", "SECRET"))
CALLER, CALLEE = SIP["ENDPOINTS"]
LEGACY = "192.168.56.11"
SBC = SIP["SBC"][0]


def compile_config(args):
    profile = args.out / "profile.json"
    config = args.out / "opensips.cfg"
    trunks = [
        {"id": "incoming", "direction": "inbound", "address": CALLER,
         "called_number_source": "to", "port": 5060,
         "digest": {"username": "pbx", "realm": "called-number-lab", "secret_env": "LUMINOR_SIP_FIXTURE_PASSWORD"}},
        {"id": "legacy", "direction": "inbound", "address": LEGACY, "port": 5060},
        {"id": "provider", "direction": "outbound", "address": CALLEE, "port": 5060},
    ]
    numbers = (("incoming", "7100"), ("legacy", "7000"))
    data = {"listener": SBC, "trunks": trunks}
    if args.v2:
        for trunk in trunks[:2]:
            trunk["caller_id"] = {"allowed": ["6000", "6001"] if args.compare_simulator else ["6000"]}
        data["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
        if args.voip_mode:
            data["voip_mode"] = args.voip_mode
            data["media_profiles"].update({
                "pbx_codecs": {"caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMU", "PCMA"]},
                "carrier_codecs": {"caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMA"]},
            })
            trunks[0]["voip_profile"] = "pbx_codecs"
            trunks[2]["voip_profile"] = "carrier_codecs"
        data["routing_v2"] = {"routes": [
            route(name, inbound=name, target={"trunk": "provider"},
                  b=number_filter("exact", source="original", value=number))
            for name, number in numbers
        ]}
        if args.compare_simulator:
            for policy in data["routing_v2"]["routes"]:
                policy["a"]["filter"] = number_filter("exact", source="original", value="6000")
                policy["a"]["manipulation"] = {"source": "original", "kind": "replace", "value": "6001"}
                policy["b"]["manipulation"] = {"source": "normalized", "kind": "affix", "strip": 0,
                                                 "prepend": "9", "append": ""}
    else:
        data["routes"] = [{"inbound": name, "number": number, "outbound": "provider"} for name, number in numbers]
    data["header_rules"] = [{
        "name": f"observe-{name}", "priority": index, "direction": "outbound", "message": "request",
        "method": "INVITE", "inbound": name, "prefix": number, "header": "X-SBC-Called-Number-Rule",
        "operation": "add", "value": number, "enabled": True,
    } for index, (name, number) in enumerate(numbers, 1)]
    profile.write_text(json.dumps(data), encoding="utf-8")
    subprocess.run(["python3", "-B", HOLD["COMPILER"], profile, "--out", config], check=True)
    content = config.read_text(encoding="utf-8")
    config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + content, encoding="utf-8")
    subprocess.run([args.opensips, "-C", "-f", config], check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    return config


def verify(stack, to, expected, *, legacy=False, headers=(), status=200, simulation=None, offer_codecs=(), incompatible_answer=False):
    call = SIP["Call"](stack, endpoints=(LEGACY if legacy else CALLER, CALLEE))
    caller, callee = call.legs
    caller.destination = to
    caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
    sdp = caller.sdp("sendrecv", codec=offer_codecs[0] if offer_codecs else "PCMA")
    if len(offer_codecs) > 1:
        sdp = sdp.replace("RTP/AVP 0\r\n", "RTP/AVP 0 8\r\n")
        sdp = sdp.replace("a=rtpmap:0 PCMU/8000\r\n", "a=rtpmap:0 PCMU/8000\r\na=rtpmap:8 PCMA/8000\r\n")
        assert "RTP/AVP 0 8" in sdp, sdp
    if legacy:
        cseq, branch = caller.send_request("INVITE", body=sdp)
    else:
        cseq, branch = PAI["authenticated_invite"](caller, callee, headers, offer=sdp)
    if status != 200 and not incompatible_answer:
        final = SIP["expect"](caller.sip, "SIP/2.0", status=status, call_id=caller.call_id, cseq=f"{cseq} INVITE")
        caller.destination = final.fields["to"]
        caller.send_request("ACK", cseq=cseq, branch=branch)
        assert not select.select([callee.sip], [], [], .1)[0]
        SIP["wait_empty_media"]()
        return
    invite = SIP["forwarded_invite"](caller, callee)
    if incompatible_answer:
        SIP["validate_sdp"](invite.body, "sendrecv", 8, relay_address=call.relay_address)
        callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv", codec="PCMU"))
        rejected = SIP["expect"](caller.sip, "SIP/2.0", status=488, call_id=caller.call_id, cseq=f"{cseq} INVITE")
        caller.destination = rejected.fields["to"]
        caller.send_request("ACK", cseq=cseq, branch=branch)
        SIP["wait_empty_media"]()
        return
    outbound, expected_a, expected_b = simulation if simulation else ("provider", "6000", expected)
    wire_a = re.search(r"<sip:([^@]+)@", invite.fields["from"])
    assert wire_a is not None and wire_a[1] == expected_a, invite.fields["from"]
    assert invite.start == f"INVITE sip:{expected_b}@{CALLEE}:5060 SIP/2.0", invite.start
    if simulation:
        assert outbound == "provider", simulation
    assert invite.fields.get("x-sbc-called-number-rule") == expected, invite.fields
    assert "proxy-authorization" not in invite.fields
    MUX["set_callee_dialog"](callee, invite)
    callee.relay_port = SIP["validate_sdp"](invite.body, "sendrecv", call.payload_type, relay_address=call.relay_address)
    callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"))
    final = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} INVITE")
    assert final.fields["to"].rsplit(";tag=", 1)[0] == to, final.fields
    caller.relay_port = SIP["validate_sdp"](final.body, "sendrecv", call.payload_type, relay_address=call.relay_address)
    caller.destination = final.fields["to"]
    caller.uri = SIP["contact"](final.fields)
    caller.send_request("ACK", cseq=cseq)
    SIP["expect"](callee.sip, "ACK", call_id=callee.call_id)
    call.session_ids = request("list")["calls"]
    assert len(call.session_ids) == 1
    call.sample("answered")
    assert call.received["answered"] == [SIP["WIDTH"], SIP["WIDTH"]]
    if len(offer_codecs) > 1:
        seq, retry_branch = caller.send_request("INVITE", body=caller.sdp("sendrecv", codec="PCMU"))
        SIP["expect"](caller.sip, "SIP/2.0", status=488, call_id=caller.call_id, cseq=f"{seq} INVITE")
        caller.send_request("ACK", cseq=seq, branch=retry_branch)
        assert not select.select([callee.sip], [], [], .1)[0], "incompatible re-INVITE reached peer"
        call.renegotiate(0, "resume")
    call.finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    for component in ("opensips", "modules", "rtpengine"):
        parser.add_argument("--" + component, required=True)
    parser.add_argument("--v2", action="store_true")
    parser.add_argument("--compare-simulator", action="store_true",
                        help="compare real V2 egress digits, media profile and trunk with the CLI simulator")
    parser.add_argument("--voip-mode", choices=("bridge", "pass_through"))
    args = parser.parse_args()
    if args.voip_mode and not args.compare_simulator:
        parser.error("--voip-mode requires --compare-simulator")
    if args.compare_simulator and not args.v2:
        parser.error("--compare-simulator requires --v2")
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    os.environ["LUMINOR_SIP_FIXTURE_PASSWORD"] = SECRET
    SIP["expect"].__globals__["Message"] = PAI["FROM"]["RawMessage"]
    args.out.mkdir()
    for address in (CALLER, CALLEE, LEGACY, SBC):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    subprocess.run(["ip", "addr", "replace", "127.0.0.1/8", "dev", "lo"], check=True)
    cases = [
        ("legacy-request-uri", "<sip:7100@pbx.invalid>", "7000", {"legacy": True}),
        ("to-sip", "<sip:7100@pbx.invalid>", "7100", {}),
        ("to-tel", "<tel:7100>", "7100", {}),
        ("to-no-route", "<sip:7000@pbx.invalid>", None, {"status": 404}),
        ("to-not-numeric", "<sip:recepcao@pbx.invalid>", None, {"status": 400}),
        ("to-duplicate-compact", "<sip:7100@pbx.invalid>", None,
         {"status": 400, "headers": ("t: <sip:7000@pbx.invalid>",)}),
    ]
    if args.voip_mode:
        cases.append(("no-common-codec", "<sip:7100@pbx.invalid>", None,
                      {"status": 488, "offer_codecs": ("PCMU",)}))
        cases.append(("incompatible-answer", "<sip:7100@pbx.invalid>", None,
                      {"status": 488, "incompatible_answer": True}))
    with ExitStack() as stack:
        config = compile_config(args)
        media = SUPPORT["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SBC}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        sip = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], args.out / "sip.log")
        HOLD["wait_for_sip"](sip)
        for name, to, expected, options in cases:
            simulation = None
            if args.compare_simulator and expected is not None:
                inbound = "legacy" if options.get("legacy") else "incoming"
                decision = json.loads(subprocess.check_output(
                    ["python3", "-B", HOLD["COMPILER"], args.out / "profile.json",
                     "--simulate-v2", inbound, "6000", expected],
                ))
                if args.voip_mode:
                    assert decision["effective_voip"]["allowed_codecs"] == ["PCMA"], decision
                    assert decision["effective_voip"]["mode"] == args.voip_mode, decision
                    assert decision["effective_voip"]["transcode_to"] is None, decision
                    options["offer_codecs"] = ("PCMU", "PCMA")
                else:
                    assert decision["media_profile"] == "plain", decision
                attempt, = decision["attempts"]
                simulation = (attempt["outbound"], attempt["a"], attempt["b"])
                assert simulation == ("provider", "6001", "9" + expected), decision
                (args.out / f"{name}-simulation.json").write_text(json.dumps(decision), encoding="utf-8")
            with ExitStack() as call:
                verify(call, to, expected, simulation=simulation, **options)
            result = {"case": name, "routing_v2": args.v2, "status": options.get("status", 200),
                      "rtp_rtcp_bidirectional": expected is not None, "drained": True}
            if simulation is not None:
                trunk, a, b = simulation
                result["simulator_matches_wire"] = {"trunk": trunk, "a": a, "b": b,
                                                    "media_profile": decision["media_profile"]}
            if args.voip_mode:
                result["voip_mode"] = args.voip_mode
                result["offered_codecs"] = options.get("offer_codecs", ())
                if expected is not None:
                    result["negotiated_codec"] = "PCMA"
                    result["reinvite"] = {"rejected": "PCMU", "accepted": "PCMA"}
            print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
