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
INTERNAL = SIP["SBC"][0]
EXTERNAL_BIND = "192.168.57.20"
EXTERNAL_ANNOUNCED = "198.51.100.20"


def network():
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    for address in (*SIP["ENDPOINTS"], INTERNAL, EXTERNAL_BIND, EXTERNAL_ANNOUNCED):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    subprocess.run(["nft", "-f", "-"], text=True, check=True, input=f"""
table ip luminor_lab_media {{
    chain output {{
        type nat hook output priority dstnat; policy accept;
        ip saddr {SIP["ENDPOINTS"][1]} ip daddr {EXTERNAL_ANNOUNCED} udp dport 20000-20199 dnat to {EXTERNAL_BIND}
    }}
    chain postrouting {{
        type nat hook postrouting priority srcnat; policy accept;
        ip saddr {EXTERNAL_BIND} ip daddr {SIP["ENDPOINTS"][1]} udp sport 20000-20199 snat to {EXTERNAL_ANNOUNCED}
    }}
}}
""")


def compile_config(args, name, selected):
    work = args.out / name
    compiled = HOLD["compile_config"](work, None).decode()
    if selected:
        anchor = '    if (!rtp_relay_engage("rtpengine")) {'
        assert compiled.count(anchor) == 1
        # The generated INVITE creates the first indexed B2B media leg.
        interfaces = (
            '    $rtp_relay(iface) = "internal";\n'
            '    $(rtp_relay(iface)[1]) = "external";\n'
        )
        compiled = compiled.replace(anchor, interfaces + anchor)
    config = work / "opensips.cfg"
    config.write_text(f'mpath="{args.modules.rstrip("/")}/"\n' + compiled, encoding="utf-8")
    with (work / "parser.log").open("wb") as log:
        subprocess.run([args.opensips, "-C", "-f", config], stdout=log, stderr=log, check=True)
    return work, config


def call(args, name, selected):
    work, config = compile_config(args, name, selected)
    addresses = (INTERNAL, EXTERNAL_ANNOUNCED if selected else INTERNAL)
    with ExitStack() as stack:
        signaling = SUPPORT["start"](stack, [args.opensips, "-F", "-f", config], work / "sip.log")
        HOLD["wait_for_sip"](signaling)
        session = SIP["Call"](stack, relay_addresses=addresses)
        session.setup()
        session.sample("initial")
        if args.reinvite == name:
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
    parser.add_argument("--expect-named-reoffer-refusal", action="store_true")
    args = parser.parse_args()
    if args.expect_named_reoffer_refusal and args.reinvite == "named":
        parser.error("choose named re-offer acceptance or refusal")
    os.umask(0o077)
    args.out.mkdir()
    network()
    with ExitStack() as stack:
        capture_log = args.out / "capture.log"
        capture = SUPPORT["start"](stack, [
            "tcpdump", "--immediate-mode", "-ni", "lo", "-U", "-s0", "-w", args.out / "sip-rtp.pcap",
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
            "--delete-delay=0", "--log-stderr",
        ], args.out / "rtp.log")
        SUPPORT["wait_for_ng"](relay)
        results = {name: call(args, name, selected) for name, selected in (("default", False), ("named", True))}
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
