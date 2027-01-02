"""Verify paired UDP/TCP ingress listeners with real SIP and a fixed UDP egress."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
from socket import AF_INET, SOCK_DGRAM, socket
import subprocess
from types import SimpleNamespace


PAI = run_path(str(Path(__file__).with_name("verify-trunk-pai.py")))
HOLD, SIP, SUPPORT, MUX, SECRET = (PAI[key] for key in ("HOLD", "SIP", "SUPPORT", "MUX", "SECRET"))
CALLER, CALLEE = SIP["ENDPOINTS"]
SBC = SIP["SBC"][0]
UNKNOWN = "192.168.56.11"
OTHER_PEER = "192.168.56.31"
PROXY = "192.168.56.12"


def compile_config(args, out, *, enabled):
    out.mkdir()
    profile = out / "profile.json"
    config = out / "opensips.cfg"

    def listener(protocol, port):
        return {"bind": SBC, "transport": protocol, "port": port}

    incoming = {"id": "incoming", "direction": "inbound", "address": CALLER, "port": 5060,
                "listener": "udp_access",
                "digest": {"username": "pbx", "realm": "transport-lab", "secret_env": "LUMINOR_SIP_FIXTURE_PASSWORD"}}
    provider = {"id": "provider", "direction": "outbound", "address": CALLEE, "port": 5060,
                "listener": "udp_access"}
    if args.tcp_primary:
        incoming.update(transport="tcp", listener="tcp_access")
        provider.update(transport="tcp", listener="tcp_access")
    if enabled:
        incoming["additional_ingress_listener"] = "udp_access" if args.tcp_primary else "tcp_access"
    data = {
        "listener": SBC,
        "sip_listeners": {"udp_access": listener("udp", 5060), "tcp_access": listener("tcp", 5062),
                          "other_tcp": listener("tcp", 5063)},
        "trunks": [incoming,
            provider,
            {"id": "udp_peer", "direction": "outbound", "address": OTHER_PEER, "port": 5062, "listener": "udp_access"},
            {"id": "tcp_peer", "direction": "outbound", "address": OTHER_PEER, "port": 5060,
             "transport": "tcp", "listener": "tcp_access"},
            {"id": "other_peer", "direction": "outbound", "address": OTHER_PEER, "port": 5061,
             "transport": "tcp", "listener": "other_tcp"},
        ],
        "routes": [{"inbound": "incoming", "number": "7000", "outbound": "provider"}],
    }
    if args.force_ingress_proxy:
        incoming.update(force_ingress_proxy=True, source_group="trusted_proxy")
        data["network_groups"] = {"trusted_proxy": ["proxy.invalid"]}
        data["resolved_endpoints"] = {"proxy.invalid": PROXY}
    profile.write_text(json.dumps(data), encoding="utf-8")
    subprocess.run(["python3", "-B", HOLD["COMPILER"], profile, "--out", config], check=True)
    content = config.read_text(encoding="utf-8")
    config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + content, encoding="utf-8")
    with (out / "parser.log").open("wb") as log:
        subprocess.run([args.opensips, "-C", "-f", config], check=True, stdout=log, stderr=log)
    return config


def verify(stack, transport, port, *, tcp_egress, origin=CALLER, status=200, source_port=None, domain=SBC):
    caller = SIP["Leg"](stack, 0, (origin, CALLEE), signaling=(SBC, port), transport=transport)
    egress_protocol, egress_port = ("tcp", 5062) if tcp_egress else ("udp", 5060)
    callee = SIP["Leg"](stack, 1, (origin, CALLEE), signaling=(SBC, egress_port), transport=egress_protocol)
    if source_port is not None:
        assert transport == "udp"
        caller.sip.close()
        caller.sip = stack.enter_context(socket(AF_INET, SOCK_DGRAM))
        caller.sip.bind((origin, source_port))
        caller.sip.connect((SBC, port))
        caller.signaling_port = source_port
    if domain != SBC:
        caller.uri = f"sip:7000@{domain}:{port}"
        caller.destination = f"<{caller.uri}>"
    if status != 200:
        cseq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
        final = SIP["expect"](caller.sip, "SIP/2.0", status=status, call_id=caller.call_id, cseq=f"{cseq} INVITE")
        caller.destination = final.fields["to"]
        caller.send_request("ACK", cseq=cseq, branch=branch)
        assert not select.select([callee.sip], [], [], .1)[0]
        SIP["wait_empty_media"]()
        return
    cseq, _ = PAI["authenticated_invite"](caller, callee, ())
    offer = SIP["forwarded_invite"](caller, callee)
    assert offer.fields["via"].startswith(f"SIP/2.0/{egress_protocol.upper()} {SBC}:{egress_port};"), offer.fields["via"]
    assert "proxy-authorization" not in offer.fields
    MUX["set_callee_dialog"](callee, offer)
    callee.send_reply(offer, "200 OK", body=callee.sdp("sendrecv"))
    final = SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} INVITE")
    caller.destination = final.fields["to"]
    caller.uri = SIP["contact"](final.fields)
    caller.send_request("ACK", cseq=cseq)
    SIP["expect"](callee.sip, "ACK", call_id=callee.call_id)
    call = SimpleNamespace(legs=(caller, callee), relay_address=SBC)
    MUX["exchange_media"](call, offer, final, offer_mux=False, negotiated_mux=False, sequence=1)
    cseq, _ = caller.send_request("BYE")
    bye = SIP["expect"](callee.sip, "BYE", call_id=callee.call_id)
    callee.send_reply(bye, "200 OK")
    SIP["expect"](caller.sip, "SIP/2.0", status=200, call_id=caller.call_id, cseq=f"{cseq} BYE")
    SIP["wait_empty_media"]()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    for component in ("opensips", "modules", "rtpengine"):
        parser.add_argument("--" + component, required=True)
    parser.add_argument("--tcp-primary", action="store_true")
    parser.add_argument("--force-ingress-proxy", action="store_true")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    os.environ["LUMINOR_SIP_FIXTURE_PASSWORD"] = SECRET
    SIP["expect"].__globals__["Message"] = PAI["FROM"]["RawMessage"]
    args.out.mkdir()
    for address in (CALLER, CALLEE, UNKNOWN, SBC, OTHER_PEER, PROXY):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    subprocess.run(["ip", "addr", "replace", "127.0.0.1/8", "dev", "lo"], check=True)
    cases = {
        "enabled": [
            ("udp-ingress", "udp", 5060, {}),
            ("tcp-ingress", "tcp", 5062, {}),
            ("udp-wrong-source-port", "udp", 5060, {"source_port": 5098, "status": 403}),
            ("tcp-wrong-domain", "tcp", 5062, {"domain": "192.168.56.21", "status": 404}),
            ("tcp-wrong-source", "tcp", 5062, {"origin": UNKNOWN, "status": 403}),
            ("tcp-wrong-listener", "tcp", 5063, {"status": 403}),
        ],
        "disabled": [("udp-not-enabled-for-trunk", "udp", 5060, {"status": 403})] if args.tcp_primary
                    else [("tcp-not-enabled-for-trunk", "tcp", 5062, {"status": 403})],
    }
    if args.force_ingress_proxy:
        cases["enabled"].extend([
            ("proxy-required-direct-udp", "udp", 5060, {"origin": CALLER, "status": 403}),
            ("proxy-required-direct-tcp", "tcp", 5062, {"origin": CALLER, "status": 403}),
        ])
    with ExitStack() as runtime:
        media = SUPPORT["start"](runtime, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={SBC}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](media)
        for mode, tests in cases.items():
            folder = args.out / mode
            config = compile_config(args, folder, enabled=mode == "enabled")
            with ExitStack() as engine:
                sip = SUPPORT["start"](engine, [args.opensips, "-F", "-f", config], folder / "sip.log")
                HOLD["wait_for_sip"](sip)
                for name, transport, port, options in tests:
                    credentials = {"origin": PROXY} if args.force_ingress_proxy else {}
                    with ExitStack() as call:
                        verify(call, transport, port, tcp_egress=args.tcp_primary, **(credentials | options))
                    status = options.get("status", 200)
                    print(json.dumps({"case": name, "tcp_primary": args.tcp_primary,
                                      "force_ingress_proxy": args.force_ingress_proxy, "status": status,
                                      "rtp_rtcp_bidirectional": status == 200,
                                      "drained": True}), flush=True)


if __name__ == "__main__":
    main()
