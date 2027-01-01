"""Exercise per-trunk source authorization on the stock OpenSIPS in an empty namespace."""

import argparse
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import time


LAB = Path(__file__).resolve().parent
UDP = run_path(str(LAB / "verify-named-sip-listeners.py"))
Call = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))["Call"]
PRIMARY = UDP["PRIMARY"]
FRONT, REAR = UDP["FRONT"], UDP["REAR"]
CALLER, OTHER = UDP["CALLER"], UDP["SECOND_CALLER"]
COMPILER = LAB.parent / "engines/opensips/compile-trunks.py"


def invite(stack, source, target, name, uri_user, from_user, to_user, expected):
    client = UDP["endpoint"](stack, source)
    host, port = source
    domain = f"{target[0]}:{target[1]}"
    ru = f"{uri_user}@{domain}" if uri_user else domain
    fu = f"{from_user}@{host}" if from_user else host
    tu = f"{to_user}@{domain}" if to_user else domain
    UDP["send"](client, target, [
        f"INVITE sip:{ru} SIP/2.0",
        f"Via: SIP/2.0/UDP {host}:{port};branch=z9hG4bK-{name};rport",
        "Max-Forwards: 70", f"From: <sip:{fu}>;tag={name}", f"To: <sip:{tu}>",
        f"Call-ID: {name}@lab.invalid", "CSeq: 1 INVITE", f"Contact: <sip:6000@{host}:{port}>",
    ], "")
    start, headers, _, sender = UDP["receive"](client)
    assert sender == target and headers["call-id"] == f"{name}@lab.invalid", (name, sender, headers)
    assert start == f"SIP/2.0 {expected}", (name, start)
    client.close()


def compile_config(args, work, settings):
    work.mkdir()
    source, generated = work / "profile.json", work / "opensips.cfg"
    source.write_text(json.dumps(settings), encoding="utf-8")
    subprocess.run([sys.executable, "-B", COMPILER, source, "--out", generated], check=True)
    generated.write_text(f'mpath="{args.modules}"\n' + generated.read_text(), encoding="utf-8")
    with (work / "parser.log").open("xb") as log:
        subprocess.run([args.opensips, "-C", "-f", generated], stdout=log, stderr=log, check=True)
    return generated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--opensips", required=True)
    parser.add_argument("--modules", required=True)
    parser.add_argument("--rtpengine", required=True)
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run with unshare --net")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    args.out.mkdir()
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for ip in {FRONT[0], REAR[0], CALLER[0], OTHER[0], PRIMARY[0]}:
        subprocess.run(["ip", "addr", "add", f"{ip}/32", "dev", "lo"], check=True)
    allowed = "404 Unknown Trunk Destination"
    missing = "403 SIP Source User Required"
    forbidden = "403 Forbidden"
    cases = {
        "always": [("", "", "", allowed)],
        "from": [("9001", "", "7000", missing), ("9001", "6000", "", allowed)],
        "to": [("9001", "6000", "", missing), ("9001", "", "7000", allowed)],
        "request_uri": [("", "6000", "7000", missing), ("9001", "", "", allowed)],
        "from_or_to": [("9001", "", "", missing), ("9001", "", "7000", allowed),
                       ("9001", "6000", "", allowed)],
    }
    settings = UDP["profile"]()
    del settings["route_groups"]
    settings["routes"] = [{"inbound": "pbx", "number": "7000", "outbound": "primary"}]
    for mode, checks in cases.items():
        candidate = deepcopy(settings)
        candidate["trunks"][0].update(source_user_match=mode, ignore_source_port=(mode != "always"))
        work = args.out / mode
        config = compile_config(args, work, candidate)
        with ExitStack() as stack:
            if mode == "from_or_to":
                media = UDP["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
                                     "--table=-1", f"--interface={FRONT[0]}",
                                     "--listen-ng=127.0.0.1:2223", "--port-min=20000",
                                     "--port-max=20999", "--delete-delay=0", "--log-stderr"],
                                     work / "rtpengine.log")
                UDP["wait_for_ng"](media)
            sip = UDP["start"](stack, [args.opensips, "-F", "-f", config], work / "opensips.log")
            for _ in range(100):
                assert sip.poll() is None
                if f"{FRONT[0]}:{FRONT[1]}" in subprocess.check_output(["ss", "-Hlun"], text=True):
                    break
                time.sleep(0.03)
            else:
                raise AssertionError("SIP listener unavailable")
            for index, (uri, sender, to, expected) in enumerate(checks):
                invite(stack, CALLER, FRONT, f"{mode}-{index}", uri, sender, to, expected)
            changed_port = (CALLER[0], CALLER[1] + 1)
            invite(stack, changed_port, FRONT, f"{mode}-changed-port", "9001", "6000", "7000",
                   forbidden if mode == "always" else allowed)
            invite(stack, OTHER, FRONT, f"{mode}-wrong-ip", "9001", "6000", "7000", forbidden)
            invite(stack, changed_port, REAR, f"{mode}-wrong-socket", "9001", "6000", "7000", forbidden)
            if mode == "from_or_to":
                capture = UDP["start"](stack, ["tcpdump", "--immediate-mode", "-ni", "lo", "-U",
                                       "-w", str(work / "call.pcap"), "udp and not port 2223"],
                                       work / "tcpdump.log")
                for _ in range(100):
                    assert capture.poll() is None
                    if "listening on lo" in (work / "tcpdump.log").read_text():
                        break
                    time.sleep(0.03)
                else:
                    raise AssertionError("capture did not start")
                call = Call(stack, endpoints=(CALLER[0], PRIMARY[0]), signaling=FRONT,
                            callee_signaling=REAR, relay_address=FRONT[0])
                call.setup()
                call.sample("pcma")
                call.sample_rtcp("pcma")
                assert call.received["pcma"] == [8, 8]
                call.finish()
                assert not UDP["rtpengine_ng"].request("list")["calls"]
    capture_dir = args.out / "from_or_to"
    assert (capture_dir / "call.pcap").stat().st_size > 24
    assert "0 packets dropped by kernel" in (capture_dir / "tcpdump.log").read_text()
    print("PASS: source user modes, UDP source port, preserved authorization, PCMA/RTCP both ways and BYE")


if __name__ == "__main__":
    main()
