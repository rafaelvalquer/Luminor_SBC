"""Verify one SIP/PCMA/RTCP dialog on tagged veth between disposable namespaces."""

import argparse
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
from runpy import run_path
import subprocess
import sys
import time

from rtpengine_ng import request as ng


LAB = Path(__file__).resolve().parent
COMMON = run_path(str(LAB / "verify-named-sip-listeners.py"))
Call = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))["Call"]
VID = 173
SIGNAL = ("192.168.56.20", 5062)
MEDIA = "192.168.56.22"
PEERS = ("192.168.56.10", "192.168.56.30")
SBC_PARENT, PEER_PARENT = "sbc-wire", "peer-wire"


def run(*command):
    subprocess.run(command, check=True)


def read(*command):
    return subprocess.check_output(command, text=True)


def make_vlan(prefix, parent, addresses):
    child = f"{parent}.{VID}"
    run(*prefix, "ip", "link", "set", "lo", "up")
    run(*prefix, "ip", "link", "set", parent, "up")
    run(*prefix, "ip", "link", "add", "link", parent, "name", child, "type", "vlan", "id", str(VID))
    run(*prefix, "ip", "link", "set", child, "up")
    for address in addresses:
        run(*prefix, "ip", "address", "add", f"{address}/24", "dev", child)


def setup_network(stack, out):
    peer = COMMON["start"](stack, ["unshare", "--net", "--", "sleep", "60"], out / "peer-netns.log")
    namespace = Path(f"/proc/{peer.pid}/ns/net")
    local = Path("/proc/self/ns/net").stat().st_ino
    deadline = time.monotonic() + 5
    while namespace.stat().st_ino == local:
        assert peer.poll() is None and time.monotonic() < deadline, "peer namespace did not start"
        time.sleep(0.025)
    run("ip", "link", "add", SBC_PARENT, "type", "veth", "peer", "name", PEER_PARENT)
    run("ip", "link", "set", PEER_PARENT, "netns", str(peer.pid))
    peer_prefix = ["nsenter", f"--net={namespace}", "--"]
    make_vlan([], SBC_PARENT, (SIGNAL[0], MEDIA))
    make_vlan(peer_prefix, PEER_PARENT, PEERS)
    sbc = read("ip", "-d", "address", "show")
    endpoints = read(*peer_prefix, "ip", "-d", "address", "show")
    for parent, output in ((SBC_PARENT, sbc), (PEER_PARENT, endpoints)):
        assert re.search(rf"(?m)^\d+: {parent}\.{VID}@[^:]+: <[^>]*LOWER_UP", output), output
    (out / "topology.txt").write_text(f"SBC netns {local}\n{sbc}\nPeer netns {namespace.stat().st_ino}\n{endpoints}")
    return namespace


def check_wire(out, relay_ports):
    pcap = out / "vlan-wire.pcap"
    assert re.search(r"(?m)^0 packets dropped by kernel$", (out / "tcpdump.log").read_text())
    fields = ("frame.number", "eth.type", "vlan.id", "ip.src", "udp.srcport", "ip.dst", "udp.dstport", "udp.payload")
    decode = [option for field in fields for option in ("-e", field)]
    data = read("tshark", "-r", str(pcap), "-Y", "ip && udp", "-T", "fields", *decode)
    media_routes = {}
    for peer, peer_rtp, relay_rtp in zip(PEERS, (21000, 22000), relay_ports, strict=True):
        for name, offset in (("PCMA", 0), ("RTCP", 1)):
            peer_tuple = peer, peer_rtp + offset
            relay_tuple = MEDIA, relay_rtp + offset
            media_routes[peer_tuple, relay_tuple] = name, peer, "to-rtpengine"
            media_routes[relay_tuple, peer_tuple] = name, peer, "from-rtpengine"
    counts = Counter()
    lines = ["frame\tethertype\tvid\tsrc\tsport\tdst\tdport\ttraffic"]
    for line in data.splitlines():
        frame, eth_type, vid, src, sport, dst, dport, payload = line.split("\t")
        assert eth_type == "0x8100" and vid == str(VID), line
        source, target = (src, int(sport)), (dst, int(dport))
        raw = bytes.fromhex(payload.replace(":", ""))
        if (source, target) in media_routes:
            kind, peer, direction = media_routes[source, target]
            if kind == "PCMA":
                assert len(raw) == 172 and raw[:2] == bytes((0x80, 8)), line
            else:
                assert len(raw) == 8 and raw[:2] == bytes((0x80, 201)), line
            counts[kind, peer, direction] += 1
            label = f"{kind} {direction}"
        else:
            assert SIGNAL in (source, target) and {src, dst} & set(PEERS), line
            start = raw.split(b"\r\n", 1)[0].decode("ascii")
            label = " ".join(start.split()[:2]) if start.startswith("SIP/2.0") else start.split()[0]
            counts["SIP", src, dst, label] += 1
        lines.append("\t".join((frame, eth_type, vid, src, sport, dst, dport, label)))
    for kind, peer, direction in media_routes.values():
        assert counts[kind, peer, direction] >= (8 if kind == "PCMA" else 1), counts
    for peer in PEERS:
        tx, rx = (peer, SIGNAL[0]) if peer == PEERS[0] else (SIGNAL[0], peer)
        for label in ("INVITE", "ACK", "BYE"):
            assert counts["SIP", tx, rx, label] == 1, counts
        assert counts["SIP", rx, tx, "SIP/2.0 200"] == 2, counts
    (out / "wire.tsv").write_text("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--opensips", required=True)
    parser.add_argument("--modules", required=True)
    parser.add_argument("--rtpengine", required=True)
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run via unshare --net")
    links = json.loads(read("ip", "-j", "link", "show"))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    out = args.out.resolve()
    out.mkdir()
    profile = {
        "listener": SIGNAL[0],
        "sip_listeners": {"access": {"bind": SIGNAL[0], "transport": "udp", "port": SIGNAL[1]}},
        "trunks": [
            {"id": "pbx", "direction": "inbound", "address": PEERS[0], "port": 5060, "listener": "access"},
            {"id": "carrier", "direction": "outbound", "address": PEERS[1], "port": 5060, "listener": "access"},
        ],
        "routes": [{"inbound": "pbx", "outbound": "carrier", "number": "7000"}],
    }
    source, config = out / "profile.json", out / "opensips.cfg"
    source.write_text(json.dumps(profile), encoding="utf-8")
    run(sys.executable, str(LAB.parent / "engines/opensips/compile-trunks.py"), str(source), "--out", str(config))
    config.write_text(f'mpath="{args.modules}"\n' + config.read_text(), encoding="utf-8")
    start = COMMON["start"]
    with ExitStack() as stack:
        peer_ns = setup_network(stack, out)
        with (out / "opensips-check.log").open("xb") as log:
            subprocess.run([args.opensips, "-C", "-f", config], stdout=log, stderr=log, check=True)
        rtp = start(stack, [args.rtpengine, "--foreground", "--table=-1", f"--interface={MEDIA}",
                            "--listen-ng=127.0.0.1:2223", "--port-min=20000", "--port-max=20999",
                            "--delete-delay=0", "--log-stderr"], out / "rtpengine.log")
        COMMON["wait_for_ng"](rtp)
        sip = start(stack, [args.opensips, "-F", "-f", config], out / "opensips.log")
        capture = start(stack, ["tcpdump", "--immediate-mode", "-ni", SBC_PARENT, "-U",
                                "-w", str(out / "vlan-wire.pcap")], out / "tcpdump.log")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            listens = read("ss", "-Hlun")
            if f"{SIGNAL[0]}:{SIGNAL[1]}" in listens and f"listening on {SBC_PARENT}" in (out / "tcpdump.log").read_text():
                break
            assert sip.poll() is None and capture.poll() is None
            time.sleep(0.05)
        else:
            raise AssertionError("SIP socket or capture did not start")
        call = Call(stack, endpoints=PEERS, signaling=SIGNAL, relay_address=MEDIA,
                    caller_netns=peer_ns, callee_netns=peer_ns)
        invite = call.setup()
        assert f"{SIGNAL[0]}:{SIGNAL[1]}" in invite.fields["via"] and f"{SIGNAL[0]}:{SIGNAL[1]}" in invite.fields["contact"]
        relay_ports = [leg.relay_port for leg in call.legs]
        active = read("ss", "-Hlun")
        assert all(f"{MEDIA}:{port}" in active for rtp_port in relay_ports for port in (rtp_port, rtp_port + 1)), active
        (out / "active-sockets.txt").write_text(active)
        call.sample("vlan")
        assert call.received["vlan"] == [8, 8], call.received
        call.finish()
        calls = ng("list")["calls"]
        assert calls == [], calls
        (out / "result.json").write_text(json.dumps({
            "vid": VID, "sip": SIGNAL, "rtpengine": MEDIA, "relay_rtp": relay_ports,
            "relay_rtcp": [port + 1 for port in relay_ports],
            "pcma_received": call.received["vlan"], "rtcp_received": [1, 1], "sessions_after_bye": calls,
        }, indent=2) + "\n")
    check_wire(out, relay_ports)
    with (out / "SHA256SUMS").open("w") as sums:
        for filename in ("vlan-wire.pcap", "wire.tsv", "topology.txt", "active-sockets.txt", "result.json",
                         "profile.json", "opensips.cfg", "opensips-check.log", "tcpdump.log"):
            print(f"{hashlib.sha256((out / filename).read_bytes()).hexdigest()}  {filename}", file=sums)
    print(f"PASS: VLAN {VID}, SIP at {SIGNAL}, RTP/RTCP at {MEDIA}, tagged PCMA/RTCP and no sessions after BYE")


if __name__ == "__main__":
    main()
