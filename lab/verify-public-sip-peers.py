"""Exercise named SIP listeners and TEST-NET source groups in an empty network namespace."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import time

from rtpengine_ng import request as ng


LAB = Path(__file__).resolve().parent
UDP = run_path(str(LAB / "verify-named-sip-listeners.py"))
Call = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))["Call"]
SIP = ("198.51.100.20", 5062)
OTHER = ("198.51.100.21", 5072)
MEDIA = "198.51.100.22"
CIDR = "192.0.2.66"
PRIMARY = ("203.0.113.30", 5060)
ALTERNATE = ("203.0.113.31", 5060)


def check_options(ip, port, listener, status, name):
    with ExitStack() as stack:
        client = UDP["endpoint"](stack, (ip, port))
        UDP["options"](client, listener, f"{listener[0]}:{listener[1]}", name, status)


def fail_primary(peer):
    line, fields, _, source = UDP["receive"](peer)
    assert line == f"INVITE sip:7000@{PRIMARY[0]}:{PRIMARY[1]} SIP/2.0"
    assert source == SIP and f"{SIP[0]}:{SIP[1]}" in fields["via"]
    UDP["answer"](peer, source, fields, "503 Service Unavailable")
    line, ack, _, source = UDP["receive"](peer)
    assert source == SIP and line.startswith("ACK ") and ack["call-id"] == fields["call-id"]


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
    out = args.out.resolve()
    out.mkdir()
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for ip in (SIP[0], OTHER[0], MEDIA, PRIMARY[0], ALTERNATE[0],
               CIDR, "192.0.2.10", "192.0.2.12", "192.0.2.13", "192.0.2.16", "192.0.2.67", "192.0.2.72"):
        subprocess.run(["ip", "address", "add", f"{ip}/32", "dev", "lo"], check=True)
    settings = run_path(str(LAB / "test_network_group_compiler.py"))["profile"]()
    settings["sip_listeners"]["access"] = {"bind": SIP[0], "port": SIP[1], "transport": "udp"}
    settings["sip_listeners"]["other"] = {"bind": OTHER[0], "port": OTHER[1], "transport": "udp"}
    del settings["trunks"][0]["digest"]
    settings["trunks"].append({"id": "other", "direction": "inbound", "address": "192.0.2.12",
                               "port": 5060, "listener": "other"})
    source, generated = out / "profile.json", out / "opensips.cfg"
    source.write_text(json.dumps(settings), encoding="utf-8")
    compiler = LAB.parent / "engines/opensips/compile-trunks.py"
    subprocess.run([sys.executable, compiler, source, "--out", generated], check=True)
    generated.write_text(f'mpath="{args.modules}"\n' + generated.read_text(), encoding="utf-8")
    with (out / "opensips-check.log").open("xb") as log:
        subprocess.run([args.opensips, "-C", "-f", generated], stdout=log, stderr=log, check=True)
    start = UDP["start"]
    with ExitStack() as stack:
        media = start(stack, [args.rtpengine, "--foreground", "--table=-1", f"--interface={MEDIA}",
                              "--listen-ng=127.0.0.1:2223", "--port-min=20000", "--port-max=20999",
                              "--delete-delay=0", "--log-stderr"], out / "rtpengine.log")
        UDP["wait_for_ng"](media)
        sip = start(stack, [args.opensips, "-F", "-f", generated], out / "opensips.log")
        capture = start(stack, ["tcpdump", "--immediate-mode", "-ni", "lo", "-U", "-w",
                                str(out / "call.pcap"), "udp and not port 2223"], out / "tcpdump.log")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            sockets = subprocess.check_output(["ss", "-Hlun"], text=True)
            assert sip.poll() is None and capture.poll() is None
            if (all(f"{ip}:{port}" in sockets for ip, port in (SIP, OTHER))
                    and "listening on lo" in (out / "tcpdump.log").read_text()):
                break
            time.sleep(0.05)
        else:
            raise AssertionError("SIP sockets or capture did not start")
        for ip, port, listener, status, name in (
            ("192.0.2.10", 5060, SIP, 200, "primary-source"),
            ("192.0.2.13", 5060, SIP, 200, "literal-source"),
            ("192.0.2.16", 5060, SIP, 200, "fqdn-source"),
            ("192.0.2.67", 5060, SIP, 200, "cidr-source"),
            ("192.0.2.72", 5060, SIP, 403, "outside-cidr"),
            ("192.0.2.67", 5061, SIP, 403, "wrong-source-port"),
            ("192.0.2.67", 5060, OTHER, 403, "wrong-listener"),
            ("192.0.2.12", 5060, OTHER, 200, "other-listener"),
        ):
            check_options(ip, port, listener, status, name)
        primary = UDP["endpoint"](stack, PRIMARY)
        call = Call(stack, endpoints=(CIDR, ALTERNATE[0]), signaling=SIP, relay_address=MEDIA)
        with ThreadPoolExecutor(max_workers=1) as worker:
            declined = worker.submit(fail_primary, primary)
            invite = call.setup()
            declined.result()
        assert invite.start == f"INVITE sip:7000@{ALTERNATE[0]}:{ALTERNATE[1]} SIP/2.0"
        assert f"{SIP[0]}:{SIP[1]}" in invite.fields["via"] and f"{SIP[0]}:{SIP[1]}" in invite.fields["contact"]
        call.sample("public")
        assert call.received["public"] == [8, 8]
        call.finish()
        assert not ng("list")["calls"]
        (out / "result.json").write_text(json.dumps({
            "sip_bind": SIP, "sources": settings["network_groups"]["customers"], "primary": PRIMARY,
            "alternate": ALTERNATE, "media_bind": MEDIA, "relay_ports": [leg.relay_port for leg in call.legs],
            "pcma_received": call.received["public"], "rtcp_received": [1, 1], "sessions_after_bye": [],
        }, indent=2))
    assert (out / "call.pcap").stat().st_size > 24
    assert "0 packets dropped by kernel" in (out / "tcpdump.log").read_text()
    with (out / "SHA256SUMS").open("w") as checksum:
        for file in ("call.pcap", "profile.json", "opensips.cfg", "opensips-check.log", "result.json", "tcpdump.log"):
            print(f"{hashlib.sha256((out / file).read_bytes()).hexdigest()}  {file}", file=checksum)
    print("PASS: public TEST-NET peers, pinned sources, listener and port ACL, explicit failover, PCMA/RTCP and BYE")


if __name__ == "__main__":
    main()
