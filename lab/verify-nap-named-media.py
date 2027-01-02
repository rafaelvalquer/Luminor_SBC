"""Verify named RTP interfaces through SIP with a translated external media address."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
import subprocess
import time

from rtpengine_ng import request


LAB = Path(__file__).resolve().parent
HOLD = run_path(str(LAB / "verify-trunk-hold.py"))
SIP = HOLD["SIP"]
SUPPORT = HOLD["SUPPORT"]
MUX = run_path(str(LAB / "verify-trunk-rtcp-mux.py"))
INTERNAL = SIP["SBC"][0]
EXTERNAL_BIND = "192.168.57.20"
EXTERNAL_ANNOUNCED = "198.51.100.20"


def network(stack, out):
    here = os.readlink("/proc/self/ns/net")
    if here == os.readlink("/proc/1/ns/net"):
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    router, peer = [
        SUPPORT["start"](stack, ["unshare", "--net", "sleep", "infinity"], out / f"{name}.log")
        for name in ("router", "peer")
    ]
    for process in (router, peer):
        deadline = time.monotonic() + 3
        while os.readlink(f"/proc/{process.pid}/ns/net") == here:
            assert process.poll() is None and time.monotonic() < deadline
            time.sleep(0.02)
    router_net, peer_net = (["nsenter", "-t", str(p.pid), "-n", "--"] for p in (router, peer))
    caller_ip, peer_ip = SIP["ENDPOINTS"]

    commands = [
        ["ip", "link", "add", "sbc-wan", "type", "veth", "peer", "name", "nat-wan", "netns", str(router.pid)],
        [*router_net, "ip", "link", "add", "nat-lan", "type", "veth", "peer", "name", "peer-lan", "netns", str(peer.pid)],
        ["ip", "addr", "add", f"{caller_ip}/32", "dev", "lo"],
        ["ip", "addr", "add", f"{INTERNAL}/32", "dev", "lo"],
        ["ip", "addr", "add", f"{MUX['PRIMARY']}/32", "dev", "lo"],
        ["ip", "addr", "add", f"{EXTERNAL_BIND}/24", "dev", "sbc-wan"],
        ["ip", "link", "set", "lo", "up"],
        ["ip", "link", "set", "sbc-wan", "up"],
        ["ip", "route", "add", f"{peer_ip}/32", "via", "192.168.57.1"],
        [*router_net, "ip", "addr", "add", "192.168.57.1/24", "dev", "nat-wan"],
        [*router_net, "ip", "addr", "add", "192.168.58.1/24", "dev", "nat-lan"],
        [*router_net, "ip", "link", "set", "nat-wan", "up"],
        [*router_net, "ip", "link", "set", "nat-lan", "up"],
        [*router_net, "ip", "route", "add", f"{INTERNAL}/32", "via", EXTERNAL_BIND],
        [*router_net, "ip", "route", "add", f"{peer_ip}/32", "via", "192.168.58.30"],
        [*peer_net, "ip", "addr", "add", "192.168.58.30/24", "dev", "peer-lan"],
        [*peer_net, "ip", "addr", "add", f"{peer_ip}/32", "dev", "peer-lan"],
        [*peer_net, "ip", "link", "set", "peer-lan", "up"],
        [*peer_net, "ip", "route", "add", f"{INTERNAL}/32", "via", "192.168.58.1"],
        [*peer_net, "ip", "route", "add", f"{EXTERNAL_ANNOUNCED}/32", "via", "192.168.58.1"],
        [*router_net, "sysctl", "-qw", "net.ipv4.ip_forward=1"],
    ]
    for command in commands:
        subprocess.run(command, check=True)
    for prefix in ([], router_net, peer_net):
        assert not subprocess.check_output([*prefix, "ip", "route", "show", "default"]).strip()
    subprocess.run([*router_net, "nft", "-f", "-"], text=True, check=True, input=f"""
table ip luminor_lab_media {{
    chain prerouting {{
        type nat hook prerouting priority dstnat; policy accept;
        iifname "nat-lan" ip saddr {peer_ip} ip daddr {EXTERNAL_ANNOUNCED} udp dport 20000-20199 dnat to {EXTERNAL_BIND}
    }}
    chain postrouting {{
        type nat hook postrouting priority srcnat; policy accept;
        oifname "nat-lan" ip saddr {EXTERNAL_BIND} ip daddr {peer_ip} udp sport 20000-20199 snat to {EXTERNAL_ANNOUNCED}
    }}
}}
""")
    return f"/proc/{peer.pid}/ns/net"

def compile_config(args, name, selected):
    work = args.out / name
    if name == "failover":
        work.mkdir()
        _, compiled = MUX["compile_profile"](work, args.modules, False, False, False)
    else:
        compiled = HOLD["compile_config"](work, None).decode()
    if args.production:
        profile_path = work / "profile.json"
        profile = json.loads(profile_path.read_text())
        profile["voip_mode"] = "bridge"
        profile["media_profiles"] = {"pcma": {"caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMA"],
                                               "telephone_event": False}}
        profile["routes"][0]["media_profile"] = "pcma"
        for trunk in profile["trunks"]:
            if selected and trunk["address"] == SIP["ENDPOINTS"][1]:
                trunk["media_interface"] = "external"
        profile_path.write_text(json.dumps(profile))
        generated = work / "compiled.cfg"
        subprocess.run([
            "python3", "-B", HOLD["COMPILER"], profile_path, "--out", generated,
            "--w2-standard-affinity", "--ng-context-identity", "--negotiated-v5",
            "--rtp-interface", "internal", "--rtp-interface", "external",
        ], check=True)
        compiled = generated.read_text(encoding="utf-8")
        anchor = 'loadmodule "rtp_relay.so"'
        modes = ("codec_transactions", "codec_deferred_reoffers", "codec_reliable_reoffers")
        compiled = compiled.replace(anchor, anchor + "".join(
            f'\nmodparam("rtp_relay", "{mode}", 1)' for mode in modes
        ), 1)
        entities = 'loadmodule "b2b_entities.so"'
        compiled = compiled.replace(entities, entities + '\nmodparam("b2b_entities", "passthru_prack", 1)', 1)
        assert ("# luminor-requires: nap-rtp-interface-v1 internal,external" in compiled.splitlines()) == selected
    elif selected:
        anchor = '    if (!rtp_relay_engage("rtpengine")) {'
        assert compiled.count(anchor) == 1
        interfaces = '    $rtp_relay(iface) = "internal";\n'
        if args.indexed:
            interfaces += '    $(rtp_relay(iface)[1]) = "external";\n'
        else:
            interfaces += '    $b2b_logic.ctx(lab_named_media) = "1";\n'
            local = "local_route {"
            if local not in compiled:
                compiled += "\nlocal_route {\n}\n"
            egress = """
    if (is_method("INVITE") && !has_totag() && $b2b_logic.ctx(lab_named_media) == "1") {
        if ($rd == "192.168.56.30") {
            $rtp_relay(iface) = "external";
        } else {
            $rtp_relay(iface) = "internal";
        }
    }
"""
            compiled = compiled.replace(local, local + "\n" + egress, 1)
        compiled = compiled.replace(anchor, interfaces + anchor)
    config = work / "opensips.cfg"
    config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + compiled, encoding="utf-8")
    with (work / "parser.log").open("wb") as log:
        subprocess.run([args.opensips, "-C", "-f", config], stdout=log, stderr=log, check=True)
    return work, config


def setup_failover(stack, session):
    caller, callee = session.legs
    primary = SIP["Leg"](stack, 1, (caller.address, MUX["PRIMARY"]))
    cseq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    first = SIP["forwarded_invite"](caller, primary)
    SIP["validate_sdp"](first.body, "sendrecv", relay_address=INTERNAL)
    primary.send_reply(first, "503 Service Unavailable")
    SIP["expect"](primary.sip, "ACK", cseq=first.fields["cseq"].replace("INVITE", "ACK"))
    retry = SIP["forwarded_invite"](caller, callee)
    assert retry.fields["call-id"] != first.fields["call-id"]
    callee.relay_port = SIP["validate_sdp"](retry.body, "sendrecv", relay_address=EXTERNAL_ANNOUNCED)
    MUX["set_callee_dialog"](callee, retry)
    callee.route = retry.fields.get("record-route")
    callee.send_reply(retry, "200 OK", body=callee.sdp("sendrecv"))
    answer = SIP["expect"](caller.sip, "SIP/2.0", status=200, cseq=f"{cseq} INVITE", call_id=caller.call_id)
    caller.relay_port = SIP["validate_sdp"](answer.body, "sendrecv", relay_address=INTERNAL)
    caller.destination = answer.fields["to"]
    caller.uri = SIP["contact"](answer.fields)
    caller.route = answer.fields.get("record-route")
    caller.send_request("ACK", cseq=cseq)
    SIP["expect"](callee.sip, "ACK", cseq=retry.fields["cseq"].replace("INVITE", "ACK"), call_id=callee.call_id)
    session.session_ids = request("list")["calls"]
    assert len(session.session_ids) == 1

def call(args, name, selected, peer_netns):
    work, config = compile_config(args, name, selected)
    addresses = (INTERNAL, EXTERNAL_ANNOUNCED if selected else INTERNAL)
    with ExitStack() as stack:
        signaling = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], work / "sip.log")
        HOLD["wait_for_sip"](signaling)
        session = SIP["Call"](stack, relay_addresses=addresses, callee_netns=peer_netns)
        if name == "failover":
            setup_failover(stack, session)
        else:
            session.setup()
        session.sample("initial")
        if args.reinvite == name or name == "failover":
            for side in (0, 1):
                session.renegotiate(side, f"refresh-{side}", proposed="sendrecv")
        if selected and args.expect_named_reoffer_refusal:
            caller = session.legs[0]
            cseq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
            SIP["expect"](caller.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=503, call_id=caller.call_id)
            caller.send_request("ACK", cseq=cseq, branch=branch)
            assert not select.select([session.legs[1].sip], [], [], 0.1)[0]
            session.sample("after-refusal")
        session.finish()
        expected = [SIP["WIDTH"], SIP["WIDTH"]]
        assert all(sample == expected for sample in session.received.values()), session.received
        return {"sdp_addresses": addresses, "rtp_samples": session.received, "rtcp_bidirectional": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    for component in ("opensips", "modules", "rtpengine"):
        parser.add_argument("--" + component, required=True)
    parser.add_argument("--reinvite", choices=("default", "named"), help="require re-offers on both legs of this case")
    parser.add_argument("--companion-rtpengine", help="Standard relay on NG port 2224 for the paired test")
    parser.add_argument("--production", action="store_true", help="use the compiler policy instead of the lab hook")
    parser.add_argument("--indexed", action="store_true", help="provision the outbound interface by numeric index")
    parser.add_argument("--expect-named-reoffer-refusal", action="store_true")
    parser.add_argument("--failover", action="store_true", help="verify a retry to the external interface")
    args = parser.parse_args()
    if args.production and not args.companion_rtpengine:
        parser.error("production requires a paired Standard relay")
    if args.production and args.indexed:
        parser.error("production uses native interface selection")
    if args.failover and args.indexed:
        parser.error("failover requires native interface selection")
    if args.expect_named_reoffer_refusal and args.reinvite == "named":
        parser.error("choose named re-offer acceptance or refusal")
    os.umask(0o077)
    args.out.mkdir()
    with ExitStack() as stack:
        peer_netns = network(stack, args.out)
        capture_log = args.out / "capture.log"
        capture = SUPPORT["start"](stack, [
            "tcpdump", "--immediate-mode", "-ni", "any", "-U", "-s0", "-w", args.out / "sip-rtp.pcap",
            "udp and (port 5060 or portrange 20000-20199)",
        ], capture_log)
        deadline = time.monotonic() + 3
        while "listening on" not in capture_log.read_text(encoding="utf-8"):
            assert capture.poll() is None and time.monotonic() < deadline, "capture failed to start"
            time.sleep(0.05)
        relay = SUPPORT["start"](stack, [
            args.rtpengine, "--config-file=none", "--foreground", "--table=-1",
            f"--interface=internal/{INTERNAL}", f"--interface=external/{EXTERNAL_BIND}!{EXTERNAL_ANNOUNCED}",
            "--listen-ng=127.0.0.1:2223", "--port-min=20000", "--port-max=20199",
            *(["--codec-direction-limits=2,2,2,2"] if args.production else ()),
            "--delete-delay=0", "--log-stderr",
        ], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](relay)
        if args.companion_rtpengine:
            standard = SUPPORT["start"](stack, [
                args.companion_rtpengine, "--config-file=none", "--foreground", "--table=-1",
                f"--interface=internal/{INTERNAL}", f"--interface=external/{EXTERNAL_BIND}!{EXTERNAL_ANNOUNCED}",
                "--listen-ng=127.0.0.1:2224", "--port-min=20200", "--port-max=20399",
                "--delete-delay=0", "--log-stderr",
            ], args.out / "rtp-standard.log")
            SUPPORT["wait_for_ng"](standard, port=2224)
        results = {name: call(args, name, selected, peer_netns) for name, selected in (("default", False), ("named", True))}
        if args.failover:
            results["failover"] = call(args, "failover", True, peer_netns)
        assert request("list")["calls"] == []
    assert "0 packets dropped by kernel" in capture_log.read_text(encoding="utf-8")
    if args.expect_named_reoffer_refusal:
        assert "no established RTP leg for local re-INVITE" in (args.out / "named/sip.log").read_text(encoding="utf-8")
    packet_stats = (args.out / "rtp.log").read_text(encoding="utf-8")
    assert f"Port   {EXTERNAL_BIND}:" in packet_stats
    results["external_rtp_bind"] = EXTERNAL_BIND
    results["named_reoffer_refused"] = args.expect_named_reoffer_refusal
    results["sessions_remaining"] = 0
    print(json.dumps(results), flush=True)


if __name__ == "__main__":
    main()
