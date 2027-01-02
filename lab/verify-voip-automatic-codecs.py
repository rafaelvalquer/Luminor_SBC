"""Prove automatic VoIP codec selection in one isolated Standard/W2 composition."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
import subprocess
import time

from rtpengine_ng import exchange

from test_routing_plan_v2 import number_filter, route


LAB = Path(__file__).resolve().parent
SIP_TEST = run_path(str(LAB / "check-transcode-profile-sip.py"))
SIP = SIP_TEST["SIP"]
RTCP = run_path(str(LAB / "check-w2-fixed-transcode-media.py"))["sample_rtcp"]
HOLD = run_path(str(LAB / "verify-trunk-hold.py"))
SUPPORT = HOLD["SUPPORT"]
PBX, MIXED = SIP["ENDPOINTS"]
G729_ONLY = "192.168.56.31"
ALTERNATE = "192.168.56.32"
SBC = SIP["SBC"][0]
COMPILER_ARGS = ("--w2-standard-affinity", "--ng-context-identity", "--negotiated-v5")


def render(args):
    rtp = {"caller": "rtp", "callee": "rtp"}
    profile = {
        "listener": SBC, "voip_mode": "transcoding",
        "trunks": [
            {"id": "pbx", "direction": "inbound", "address": PBX, "port": 5060,
             "caller_id": {"allowed": ["6000"]}, "voip_profile": "pbx_audio"},
            {"id": "mixed", "direction": "outbound", "address": MIXED, "port": 5060, "voip_profile": "mixed_audio"},
            {"id": "g729", "direction": "outbound", "address": G729_ONLY, "port": 5060, "voip_profile": "g729_audio"},
            {"id": "alternate", "direction": "outbound", "address": ALTERNATE, "port": 5060, "voip_profile": "g729_audio"},
        ],
        "route_groups": {"pair": {
            "strategy": "priority", "currency": "BRL",
            "members": [{"trunk": name, "priority": priority, "cost_micros_per_minute": 0}
                        for priority, name in enumerate(("g729", "alternate"), start=1)],
            "failover": {"retries": 1, "responses": [503]},
        }},
        "media_profiles": {
            "pbx_audio": {**rtp, "allowed_codecs": ["PCMA", "PCMU"], "preferred_codecs": ["PCMA"]},
            "mixed_audio": {**rtp, "allowed_codecs": ["PCMA", "G729"]},
            "g729_audio": {**rtp, "allowed_codecs": ["G729"]},
            "route_audio": {**rtp, "telephone_event": False},
        },
        "routing_v2": {"routes": [
            route("auto_" + number, target={"trunk": trunk}, media_profile="route_audio",
                  b=number_filter("exact", source="original", value=number))
            for number, trunk in (("7000", "mixed"), ("7001", "g729"))
        ] + [route("auto_retry", target={"group": "pair"}, media_profile="route_audio",
                   b=number_filter("exact", source="original", value="7002"))]},
    }
    source, cfg = args.out / "profile.json", args.out / "opensips.cfg"
    source.write_text(json.dumps(profile), encoding="utf-8")
    subprocess.run(["python3", "-B", HOLD["COMPILER"], source, "--out", cfg, *COMPILER_ARGS], check=True)
    body = cfg.read_text(encoding="utf-8")
    activation = ('loadmodule "rtp_relay.so"\nmodparam("rtp_relay", "codec_transactions", 1)\n'
                  'modparam("rtp_relay", "codec_deferred_reoffers", 1)')
    cfg.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' +
                   body.replace('loadmodule "rtp_relay.so"', activation, 1), encoding="utf-8")
    with (args.out / "check.log").open("wb") as check:
        subprocess.run([args.opensips, "-C", "-f", cfg], stdout=check, stderr=check, check=True)
    preview = json.loads(subprocess.check_output([
        "python3", "-B", HOLD["COMPILER"], source, "--simulate-v2", "pbx", "6000", "7000", *COMPILER_ARGS,
    ]))
    assert preview["attempts"][0]["outbound"] == "mixed" and preview["effective_voip"]["automatic_relay"] == "w2"
    assert preview["effective_voip"]["allowed_codecs"] == ["PCMA"]
    assert preview["effective_voip"]["transcode_to"] is None
    assert preview["effective_voip"]["automatic_fallbacks"] == [
        {"source": "PCMA", "target": "G729"}, {"source": "PCMU", "target": "G729"},
    ], preview
    (args.out / "simulation.json").write_text(json.dumps(preview), encoding="utf-8")
    return cfg


def test_call(args, number, offer, accepted, target, *, invalid_answer=False):
    with ExitStack() as stack:
        address = {"7000": MIXED, "7001": G729_ONLY, "7002": ALTERNATE}[number]
        call = SIP["Call"](stack, endpoints=(PBX, address))
        caller, peer = call.legs
        caller.uri = caller.uri.replace("7000@", f"{number}@")
        caller.origin = f"<sip:6000@{PBX}>;tag={caller.local_tag}"
        caller.destination = f"<{caller.uri}>"
        seq, branch = caller.send_request("INVITE", body=SIP_TEST["make_sdp"](caller, offer))
        if target is None:
            rejected = SIP["expect"](caller.sip, "SIP/2.0", status=488, cseq=f"{seq} INVITE", call_id=caller.call_id)
            caller.destination = rejected.fields["to"]
            caller.send_request("ACK", cseq=seq, branch=branch)
            assert not select.select([peer.sip], [], [], .15)[0]
            SIP["wait_empty_media"]()
            return {"number": number, "offered": offer, "status": 488, "egress": None}
        if number == "7002":
            primary = SIP["Leg"](stack, 1, (PBX, G729_ONLY))
            first = SIP["forwarded_invite"](caller, primary)
            SIP["validate_sdp"](first.body, "sendrecv", target)
            primary.send_reply(first, "503 Service Unavailable")
            SIP["expect"](primary.sip, "ACK", call_id=first.fields["call-id"],
                          cseq=first.fields["cseq"].replace("INVITE", "ACK"))
        forwarded = SIP["forwarded_invite"](caller, peer)
        peer.relay_port = SIP["validate_sdp"](forwarded.body, "sendrecv", target)
        peer.call_id = forwarded.fields["call-id"]
        peer.origin = f"{forwarded.fields['to']};tag={peer.local_tag}"
        peer.destination = forwarded.fields["from"]
        peer.uri = SIP["contact"](forwarded.fields)
        peer.send_reply(forwarded, "200 OK", body=SIP_TEST["make_sdp"](peer, [0 if invalid_answer else target]))
        if invalid_answer:
            SIP_TEST["finish_rejected_answer"](peer, forwarded, caller, seq, branch, established=False)
            return {"number": number, "offered": offer, "status": 488, "peer_answer": [0], "egress": target}
        final = SIP["expect"](caller.sip, "SIP/2.0", status=200, cseq=f"{seq} INVITE", call_id=caller.call_id)
        caller.relay_port = SIP["validate_sdp"](final.body, "sendrecv", accepted)
        caller.destination = final.fields["to"]
        caller.uri = SIP["contact"](final.fields)
        caller.send_request("ACK", cseq=seq)
        SIP["expect"](peer.sip, "ACK", call_id=peer.call_id)
        sessions = SIP["request"]("list")["calls"]
        assert len(sessions) == 1, sessions
        assert not exchange({"command": "list", "limit": 4}, port=2224)["calls"]
        call.session_ids = sessions
        result = {"number": number, "offered": offer, "ingress": accepted, "egress": target, "status": 200,
                  "failover": number == "7002"}
        if accepted != target:
            folder = args.out / f"tones-{accepted}-{number}"
            folder.mkdir()
            result["tones"] = SIP_TEST["verify_audio"](call, accepted, args.tones, folder, offset=0)
            result["rtcp"] = RTCP(call, 1)
            SIP_TEST["reoffer"](call, 0, (accepted, target))
            SIP_TEST["reoffer"](call, 1, (accepted, target))
        else:
            call.sample("pcma-pass-through")
            assert call.received["pcma-pass-through"] == [SIP["WIDTH"], SIP["WIDTH"]]
            call.renegotiate(0, "resume")
            result["rtp_rtcp_bidirectional"] = True
        call.finish()
        result["drained"] = True
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--tones", required=True, type=Path)
    for field in ("opensips", "modules", "w2", "standard"):
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    for address in (PBX, MIXED, G729_ONLY, ALTERNATE, SBC):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    cfg = render(args)
    with ExitStack() as runtime:
        for name, executable, control, first in (
            ("w2", args.w2, 2223, 20000), ("standard", args.standard, 2224, 22000),
        ):
            flags = ["--codec-direction-limits=2,2,1,1"] if name == "w2" else []
            process = SUPPORT["start"](runtime, [executable, "--config-file=none", "--foreground", "--table=-1",
                f"--interface={SBC}", f"--listen-ng=127.0.0.1:{control}", f"--port-min={first}",
                f"--port-max={first + 199}", "--delete-delay=0", "--log-stderr", *flags], args.out / (name + ".log"))
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    if exchange({"command": "ping"}, port=control).get("result") == "pong":
                        break
                except OSError:
                    time.sleep(.05)
            else:
                raise RuntimeError(f"{name} did not become ready")
        sip = SUPPORT["start"](runtime, [args.opensips, "-F", "-f", cfg], args.out / "opensips.log")
        HOLD["wait_for_sip"](sip)
        vectors = [
            ("7000", (0, 8), 8, 8, False),
            ("7000", (0,), 0, 18, False),
            ("7001", (0, 8), 8, 18, False),
            ("7002", (8,), 8, 18, False),
            ("7000", (18,), None, None, False),
            ("7000", (0, 8), 8, 8, True),
        ]
        for number, offer, source, target, invalid_answer in vectors:
            print(json.dumps(test_call(args, number, offer, source, target, invalid_answer=invalid_answer)), flush=True)


if __name__ == "__main__":
    main()
