"""Exercise SIP OPTIONS for inbound and bidirectional trunks in an isolated namespace."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
from runpy import run_path
import select
import subprocess
import sys
import time

from rtpengine_ng import request as ng


LAB = Path(__file__).resolve().parent
UDP = run_path(str(LAB / "verify-named-sip-listeners.py"))
TCP = run_path(str(LAB / "verify-named-stream-sip-listeners.py"))
FRONT, REAR = UDP["FRONT"], UDP["REAR"]
PEER, OTHER, EGRESS = UDP["CALLER"], UDP["SECOND_CALLER"], UDP["PRIMARY"]
DIRECT_WITH_PROXY = "192.168.56.12"
ALIAS = UDP["FRONT_ALIAS"]
READINESS = ("127.0.0.1", 15060)


class ProbePeer:
    def __init__(self, stack, transport):
        self.stack = stack
        self.transport = transport
        self.listener = UDP["endpoint"](stack, PEER) if transport == "udp" else TCP["listener"](stack, *PEER)
        self.channels = {}
        self.seen = set()
        suffix = ";transport=tcp" if transport == "tcp" else ""
        self.uri = f"sip:{PEER[0]}:{PEER[1]}{suffix}"

    def accept_probe(self):
        if self.transport == "udp":
            start, headers, body, sender = UDP["receive"](self.listener)
            assert sender == FRONT, sender
            assert start == f"OPTIONS {self.uri} SIP/2.0", start
            return headers, body, self.listener
        while True:
            buffered = [sock for sock, channel in self.channels.items() if b"\r\n\r\n" in channel.pending]
            ready = buffered or select.select([self.listener, *self.channels], [], [], 8)[0]
            assert ready, "SIP OPTIONS did not arrive on the ingress TCP peer"
            if self.listener in ready:
                channel = TCP["accept"](self.stack, self.listener, FRONT, None)
                self.channels[channel.sock] = channel
                continue
            channel = self.channels[ready[0]]
            headers, body = channel.read("OPTIONS")
            return headers, body, channel

    def reply_to_new(self, status):
        while True:
            headers, body, channel = self.accept_probe()
            assert not body and headers["cseq"].endswith(" OPTIONS"), headers
            assert headers["via"].startswith(f"SIP/2.0/{self.transport.upper()} {ALIAS};"), headers
            assert f"sip:health@{ALIAS.split(':')[0]}" in headers["from"], headers
            assert self.uri in headers["to"], headers
            call_id = headers["call-id"]
            if call_id not in self.seen:
                self.seen.add(call_id)
                break
        if self.transport == "udp":
            UDP["answer"](channel, FRONT, headers, status)
        else:
            TCP["reply"](channel, headers, status, self.uri)
        print(f"{self.transport.upper()} OPTIONS Call-ID={call_id} received {status}", flush=True)


def prepare_config(out, modules, transport, force_ingress_proxy, bidirectional):
    profile = UDP["profile"]()
    profile["trunks"] = [row for row in profile["trunks"] if row["id"] != "alternate"]
    profile["routes"] = [profile["routes"][1]]
    del profile["route_groups"]
    trunks = {row["id"]: row for row in profile["trunks"]}
    profile["sip_listeners"]["front"]["transport"] = transport
    trunks["pbx"].update(address="ingress.invalid", transport=transport)
    if transport == "udp":
        trunks["pbx"]["ignore_source_port"] = True
    else:
        profile["sip_listeners"]["egress"] = {"bind": REAR[0], "transport": "tcp", "port": REAR[1] + 1}
        trunks["primary"].update(listener="egress", transport=transport)
    profile["resolved_endpoints"] = {"ingress.invalid": PEER[0]}
    if force_ingress_proxy:
        trunks["pbx"].update(address=DIRECT_WITH_PROXY, source_group="trusted_proxy", force_ingress_proxy=True)
        profile["network_groups"] = {"trusted_proxy": ["ingress.invalid"]}
    probe_id = "pbx"
    if bidirectional:
        probe_id = "pbx_out"
        profile["trunks"].append({
            "id": probe_id, "direction": "outbound", "address": trunks["pbx"]["address"],
            "port": PEER[1], "transport": transport, "listener": "front",
        })
        profile["trunk_pairs"] = {"pbx": {"ingress": "pbx", "egress": probe_id}}
    profile["trunk_probes"] = {
        "interval": 30, "trunks": [probe_id], "intervals": {probe_id: 3}, "report_state": True,
    }
    source, config = out / "profile.json", out / "opensips.cfg"
    source.write_text(json.dumps(profile), encoding="utf-8")
    subprocess.run([sys.executable, "-B", LAB.parent / "engines/opensips/compile-trunks.py",
                    source, "--out", config], check=True)
    text = config.read_text(encoding="utf-8")
    assert "ingress.invalid" not in text
    assert text.count('t_new_request("OPTIONS"') == 1, "expected one periodic OPTIONS probe"
    config.write_text(f'mpath="{modules.rstrip("/")}/"\n' + text, encoding="utf-8")
    return config, probe_id


def observe(sock, serial, destination=READINESS, domain="127.0.0.1:15060"):
    call = f"observe-{serial}"
    UDP["request"](sock, destination, "OPTIONS", domain, call, number="luminor-trunk-probes")
    packet, sender = sock.recvfrom(4096)
    head = packet.decode("ascii").split("\r\n\r\n", 1)[0]
    assert sender == destination and head.startswith("SIP/2.0 200 "), (sender, head)
    assert f"Call-ID: {call}@lab.invalid" in head
    pairs = re.findall(r"(?im)^X-Luminor-Trunk-Probe: ([a-z0-9_-]+) (up|down|pending)\r?$", head)
    assert len(dict(pairs)) == len(pairs), pairs
    return dict(pairs)


def verify(stack, peer, other, probe_id):
    client = UDP["endpoint"](stack, ("127.0.0.1", 0))
    serial = 0

    def state():
        nonlocal serial
        serial += 1
        observed = observe(client, serial)
        assert set(observed) == {probe_id}, observed
        return observed[probe_id]

    def wait_for(expected, timeout=12):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            current = state()
            if current == expected:
                return True
            time.sleep(0.08)
        return False

    assert state() == "pending"
    # The ordinary named listener receives OPTIONS as before. It never exports
    # the private probe state, even from a configured peer.
    assert observe(other, "external", REAR, UDP["REAR_ALIAS"]) == {}
    peer.reply_to_new("200 OK")
    assert wait_for("up"), "SIP 200 did not set ingress probe UP"
    peer.reply_to_new("503 Service Unavailable")
    assert wait_for("down"), "SIP 503 did not set ingress probe DOWN"
    peer.reply_to_new("200 OK")
    assert wait_for("up"), "ingress probe did not recover from SIP 503"
    assert wait_for("down"), "ingress probe did not expire without a reply"
    print("PASS: silence set ingress probe DOWN", flush=True)
    # Some timed-out requests can still be queued at the peer. Their late
    # responses are ignored. Only a current transaction may restore UP.
    for _ in range(6):
        peer.reply_to_new("200 OK")
        if wait_for("up", 0.4):
            break
    else:
        raise AssertionError("a fresh SIP 200 did not recover the ingress probe")
    assert not ng("list")["calls"], "OPTIONS created a media session"
    direction = "inbound-only" if probe_id == "pbx" else "bidirectional"
    print(f"PASS: {peer.transport.upper()} {direction} OPTIONS, 200/503, timeout and recovery", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--transport", choices=("udp", "tcp"), required=True)
    parser.add_argument("--opensips", required=True)
    parser.add_argument("--modules", required=True)
    parser.add_argument("--rtpengine", required=True)
    parser.add_argument("--force-ingress-proxy", action="store_true")
    parser.add_argument("--bidirectional", action="store_true")
    args = parser.parse_args()
    if args.bidirectional and args.force_ingress_proxy:
        parser.error("--force-ingress-proxy in this test requires an inbound-only trunk")
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run with unshare --net in the dedicated lab")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for ip in {FRONT[0], REAR[0], PEER[0], OTHER[0], EGRESS[0], DIRECT_WITH_PROXY}:
        subprocess.run(["ip", "address", "add", f"{ip}/32", "dev", "lo"], check=True)
    args.out.mkdir()
    config, probe_id = prepare_config(args.out, args.modules, args.transport, args.force_ingress_proxy, args.bidirectional)
    with (args.out / "opensips-check.log").open("xb") as output:
        subprocess.run([args.opensips, "-C", "-f", config], stdout=output, stderr=output, check=True)
    with ExitStack() as stack:
        peer = ProbePeer(stack, args.transport)
        other = UDP["endpoint"](stack, OTHER)
        media = UDP["start"](stack, [args.rtpengine, "--foreground", "--table=-1", f"--interface={FRONT[0]}",
                                     "--listen-ng=127.0.0.1:2223", "--port-min=20000", "--port-max=20999",
                                     "--delete-delay=0", "--log-stderr"], args.out / "rtpengine.log")
        UDP["wait_for_ng"](media)
        sip = UDP["start"](stack, [args.opensips, "-F", "-f", config], args.out / "opensips.log")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            udp = subprocess.check_output(["ss", "-Hlun"], text=True)
            selected = udp if args.transport == "udp" else subprocess.check_output(["ss", "-Hltn"], text=True)
            if f"{FRONT[0]}:{FRONT[1]}" in selected and "127.0.0.1:15060" in udp:
                break
            assert sip.poll() is None, "OpenSIPS exited during startup"
            time.sleep(0.05)
        else:
            raise AssertionError("listeners did not open")
        if args.force_ingress_proxy:
            direct = (UDP["endpoint"](stack, (DIRECT_WITH_PROXY, PEER[1])) if args.transport == "udp"
                      else TCP["listener"](stack, DIRECT_WITH_PROXY, PEER[1]))
        verify(stack, peer, other, probe_id)
        if args.force_ingress_proxy:
            assert not select.select([direct], [], [], 0)[0], "SIP OPTIONS targeted the direct peer"


if __name__ == "__main__":
    main()
