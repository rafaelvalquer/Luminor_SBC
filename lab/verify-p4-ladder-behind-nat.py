#!/usr/bin/env python3
"""Exercise a published SBC listener with a source-NATed PBX in an offline guest."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
from runpy import run_path
import signal
import subprocess
import time


LAB = Path(__file__).resolve().parent
CLIENT = "10.61.0.2"
GATEWAY = "192.168.56.10"
OPERATOR = "192.168.56.30"
MEDIA_PUBLIC = "198.51.100.50"
MEDIA_BIND = "192.168.56.20"
ROUTER_NS = "ladder-nat-router"
CLIENT_NS = "ladder-nat-pbx"
ANNOUNCED = {"192.168.56.20": "198.51.100.20", "192.168.56.21": "198.51.100.21"}


def run_command(*args):
    subprocess.run(args, check=True, timeout=5)


@contextmanager
def nat_network(advertised, advertised_media):
    assert subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip() == "qemu"
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}
    assert not subprocess.check_output(["ip", "route", "show", "default"], text=True).strip()
    assert not subprocess.check_output(["ip", "-6", "route", "show", "default"], text=True).strip()
    router = ("ip", "-n", ROUTER_NS)
    client = ("ip", "-n", CLIENT_NS)
    run_command("ip", "netns", "add", ROUTER_NS)
    created_client = False
    moved_addresses = []
    try:
        run_command("ip", "netns", "add", CLIENT_NS)
        created_client = True
        run_command("ip", "addr", "del", f"{GATEWAY}/32", "dev", "lo")
        moved_addresses.append(GATEWAY)
        run_command("ip", "link", "add", "ladder-wan", "type", "veth", "peer", "name", "nat-wan", "netns", ROUTER_NS)
        run_command(*router, "link", "add", "nat-lan", "type", "veth", "peer", "name", "pbx-lan", "netns", CLIENT_NS)
        for command, link, address in (
            (("ip",), "ladder-wan", "198.18.0.1/30"), (router, "nat-wan", "198.18.0.2/30"),
            (router, "nat-lan", "10.61.0.1/24"), (client, "pbx-lan", f"{CLIENT}/24"),
        ):
            run_command(*command, "addr", "add", address, "dev", link)
            run_command(*command, "link", "set", link, "up")
        run_command(*router, "addr", "add", f"{GATEWAY}/32", "dev", "nat-wan")
        run_command(*router, "route", "add", "192.168.56.20/31", "via", "198.18.0.1")
        run_command(*client, "route", "add", "192.168.56.20/31", "via", "10.61.0.1")
        if advertised:
            for address in ANNOUNCED.values():
                run_command(*client, "route", "add", f"{address}/32", "via", "10.61.0.1")
        run_command("ip", "route", "add", f"{GATEWAY}/32", "via", "198.18.0.2")
        if advertised_media:
            run_command("ip", "addr", "del", f"{OPERATOR}/32", "dev", "lo")
            moved_addresses.append(OPERATOR)
            run_command(*client, "link", "set", "lo", "up")
            run_command(*client, "addr", "add", f"{OPERATOR}/32", "dev", "pbx-lan")
            run_command(*client, "route", "add", f"{MEDIA_PUBLIC}/32", "via", "10.61.0.1")
            run_command(*router, "route", "add", f"{OPERATOR}/32", "via", CLIENT)
            run_command("ip", "route", "add", f"{OPERATOR}/32", "via", "198.18.0.2")
        run_command("ip", "netns", "exec", ROUTER_NS, "sysctl", "-qw", "net.ipv4.ip_forward=1")
        rules = f"""table ip ladder_lab_nat {{
    chain forward {{
        type filter hook forward priority filter; policy drop;
        ct state established accept
        iifname "nat-lan" oifname "nat-wan" ip saddr {CLIENT} ip daddr 192.168.56.20/31 \
            udp dport {{ 5060, 20000-20199 }} accept
    }}
    chain postrouting {{
        type nat hook postrouting priority srcnat; policy accept;
        oifname "nat-wan" ip saddr {CLIENT} udp sport 5060 snat to {GATEWAY}:5060
        oifname "nat-wan" ip saddr {CLIENT} udp sport 21000 snat to {GATEWAY}:41000
        oifname "nat-wan" ip saddr {CLIENT} udp sport 21001 snat to {GATEWAY}:41001
    }}
}}
"""
        if advertised or advertised_media:
            rules += "add chain ip ladder_lab_nat prerouting { type nat hook prerouting priority dstnat; policy accept; }\n"
        if advertised:
            for bind, public in ANNOUNCED.items():
                rules += (f"add rule ip ladder_lab_nat prerouting iifname nat-lan ip saddr {CLIENT} "
                          f"ip daddr {public} udp dport 5060 dnat to {bind}:5060\n")
        if advertised_media:
            rules += (f"add rule ip ladder_lab_nat prerouting iifname nat-lan ip saddr {{ {CLIENT}, {OPERATOR} }} "
                      f"ip daddr {MEDIA_PUBLIC} udp dport 20000-20199 dnat to {MEDIA_BIND}\n"
                      f"add rule ip ladder_lab_nat forward iifname nat-lan oifname nat-wan ip saddr {OPERATOR} "
                      "ip daddr 192.168.56.20/31 udp dport { 5060, 20000-20199 } accept\n"
                      f"add rule ip ladder_lab_nat forward iifname nat-wan oifname nat-lan ip saddr 192.168.56.20/31 "
                      f"ip daddr {OPERATOR} udp dport 5060 accept\n"
                      f"add rule ip ladder_lab_nat forward iifname nat-wan oifname nat-lan ip saddr {MEDIA_BIND} "
                      f"ip daddr {OPERATOR} udp sport 20000-20199 udp dport 22000-22001 accept\n"
                      f"add rule ip ladder_lab_nat postrouting oifname nat-lan ip saddr {MEDIA_BIND} "
                      f"ip daddr {OPERATOR} udp sport 20000-20199 udp dport 22000-22001 snat to {MEDIA_PUBLIC}\n")
        subprocess.run(["ip", "netns", "exec", ROUTER_NS, "nft", "-f", "-"], input=rules, text=True, check=True)
        yield rules
    finally:
        if created_client:
            run_command("ip", "netns", "del", CLIENT_NS)
        run_command("ip", "netns", "del", ROUTER_NS)
        for address in moved_addresses:
            run_command("ip", "addr", "add", f"{address}/32", "dev", "lo")


@contextmanager
def capture_inside(stage, advertised_media):
    log = stage / "inside-tcpdump.log"
    # In media mode both endpoints share the external namespace. Observe loopback as well as the veth.
    interface = "any" if advertised_media else "pbx-lan"
    with log.open("w") as stream:
        monitor = subprocess.Popen(["ip", "netns", "exec", CLIENT_NS, "tcpdump", "--immediate-mode", "-ni", interface,
                                    "-U", "-B", "4096", "-s", "8192", "-w", str(stage / "inside.pcap"), "udp"],
                                   stdout=stream, stderr=stream)
        try:
            deadline = time.monotonic() + 4
            while "listening on" not in log.read_text():
                assert monitor.poll() is None and time.monotonic() < deadline
                time.sleep(.05)
            yield
        finally:
            if monitor.poll() is None:
                monitor.send_signal(signal.SIGINT)
                monitor.wait(timeout=5)
    assert "0 packets dropped by kernel" in log.read_text().splitlines()


def capture_fields(capture, predicate, *fields):
    if not fields:
        fields = ("frame.number",)
    return subprocess.check_output(["tshark", "-n", "-r", str(capture), "-Y", predicate,
                                    "-T", "fields", *(item for field in fields for item in ("-e", field))],
                                   text=True).splitlines()


def verify_advertised_media(stage, listener):
    inside, outside = stage / "inside.pcap", stage / "call.pcap"
    legs = (
        (CLIENT, GATEWAY, 21000, 41000, f'ip.dst == {GATEWAY} && sip.Status-Code == 200 && sip.CSeq.method == "INVITE"'),
        (OPERATOR, OPERATOR, 22000, 22000, f'ip.dst == {OPERATOR} && sip.Method == "INVITE"'),
    )
    media = []
    for peer, translated, client_port, translated_port, sip in legs:
        rows = capture_fields(outside, f"ip.src == {listener} && sdp && {sip}",
                              "sdp.connection_info.address", "sdp.media.port")
        row, = set(rows)
        address, raw_port = row.split("\t")
        port = int(raw_port)
        assert address == MEDIA_PUBLIC and 20000 <= port <= 20198, rows
        for offset in (0, 1):
            own, wire, anchor = client_port + offset, translated_port + offset, port + offset
            assert capture_fields(inside, f"ip.src == {peer} && ip.dst == {MEDIA_PUBLIC} && udp.srcport == {own} && udp.dstport == {anchor}")
            assert capture_fields(inside, f"ip.src == {MEDIA_PUBLIC} && ip.dst == {peer} && udp.srcport == {anchor} && udp.dstport == {own}")
            assert capture_fields(outside, f"ip.src == {translated} && ip.dst == {MEDIA_BIND} && udp.srcport == {wire} && udp.dstport == {anchor}")
            assert capture_fields(outside, f"ip.src == {MEDIA_BIND} && ip.dst == {translated} && udp.srcport == {anchor} && udp.dstport == {wire}")
            assert not capture_fields(inside, f"ip.src == {peer} && udp.srcport == {own} && ip.dst != {MEDIA_PUBLIC}")
        media.append({"peer": peer, "translated_peer": translated, "endpoint_rtp": client_port,
                      "translated_rtp": translated_port, "relay_rtp": port, "relay_rtcp": port + 1})
    (stage / "media-translation.json").write_text(json.dumps({"advertised_media": MEDIA_PUBLIC, "media_bind": MEDIA_BIND,
                                                             "legs": media}, indent=2) + "\n")


def verify_wire(ladder, stage, listener, advertised, advertised_media):
    def packets(capture, predicate):
        return capture_fields(capture, predicate)

    inside_target = ANNOUNCED[listener] if advertised else listener
    for path, peer, rtp_port, sip_target in ((stage / "inside.pcap", CLIENT, 21000, inside_target),
                                           (stage / "call.pcap", GATEWAY, 41000, listener)):
        for method in ("INVITE", "ACK", "BYE"):
            assert packets(path, f'ip.src == {peer} && ip.dst == {sip_target} && sip.Method == "{method}"'), method
        assert packets(path, f"ip.src == {sip_target} && ip.dst == {peer} && sip.Status-Code == 200")
        if not advertised_media:
            for port in (rtp_port, rtp_port + 1):
                assert packets(path, f"ip.src == {peer} && ip.dst == {ladder['BASE']} && udp.srcport == {port}"), port
                assert packets(path, f"ip.dst == {peer} && ip.src == {ladder['BASE']} && udp.dstport == {port}"), port
    if advertised_media:
        verify_advertised_media(stage, listener)
    hep = list(ladder["hep_endpoints"](stage / "call.pcap", 17))
    assert hep.count((GATEWAY, "5060", inside_target, "5060")) == 3, hep
    assert hep.count((inside_target, "5060", GATEWAY, "5060")) == 2, hep
    assert not any(CLIENT in (src, dst) for src, _, dst, _ in hep)
    if advertised:
        headers = subprocess.check_output(["tshark", "-n", "-r", str(stage / "call.pcap"), "-Y",
                                           'ip.dst == 192.168.56.30 && sip.Method == "INVITE"',
                                           "-T", "fields", "-e", "sip.Contact", "-e", "sip.Via"], text=True)
        contact, via = headers.strip().split("\t")
        assert inside_target in contact and inside_target in via, (contact, via)
        response_contact = subprocess.check_output(["tshark", "-n", "-r", str(stage / "inside.pcap"), "-Y",
                                                    'sip.Status-Code == 200 && sip.CSeq.method == "INVITE"',
                                                    "-T", "fields", "-e", "sip.Contact"], text=True)
        assert inside_target in response_contact, response_contact
        for capture in ("inside.pcap", "call.pcap"):
            for method in ("ACK", "BYE"):
                peer = CLIENT if capture == "inside.pcap" else GATEWAY
                uri = subprocess.check_output(["tshark", "-n", "-r", str(stage / capture), "-Y",
                                               f'ip.src == {peer} && sip.Method == "{method}"',
                                               "-T", "fields", "-e", "sip.r-uri.host"], text=True)
                assert set(uri.splitlines()) == {inside_target}, (capture, method, uri)
    (stage / "nat-translation.json").write_text(json.dumps({"inside_sip": [CLIENT, 5060], "outside_sip": [GATEWAY, 5060],
                                                           "dialed_ip": inside_target, "bind_ip": listener,
                                                           "inside_media": [CLIENT, 21000, 21001],
                                                           "outside_media": [GATEWAY, 41000, 41001]}, indent=2) + "\n")


def run(profile_path, out, advertised, advertised_media):
    ladder = run_path(str(LAB / "verify-p4-listener-publication.py"))
    sip = run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
    deploy = run_path(str(LAB / "check-routing-v2-deploy.py"))
    api, draft, publish = (deploy[key] for key in ("call", "draft", "publish"))
    profile = json.loads(profile_path.read_text())
    base, next_listener = ladder["BASE"], ladder["NEXT"]
    assert profile["listener"] == base and "pbx" in profile["observability"]["sip_ladder_trunks"]
    next_profile = {**profile, "listener": next_listener}
    if advertised:
        profile["advertised_ip"] = ANNOUNCED[base]
        next_profile["advertised_ip"] = ANNOUNCED[next_listener]
    password = Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip()
    media_config = ladder["MEDIA"].read_bytes()
    if advertised_media:
        assert f"interface = {MEDIA_BIND}!{MEDIA_PUBLIC}\n".encode() in media_config
    with nat_network(advertised, advertised_media) as rules:
        (out / "nat-rules.txt").write_text(rules)
        token = api("POST", "auth/login", 200, {"username": "admin", "password": password})["access_token"]
        try:
            active = api("GET", "config/deployments", 200, token=token)["active"]
            reference = draft(profile, "PBX atrás de NAT em bancada", token)
            switched = draft(next_profile, "Listener alternativo com NAT", token)

            class NATCall(sip["Call"]):
                def __init__(self, stack, **options):
                    super().__init__(stack, endpoints=(CLIENT, OPERATOR), **options)

            for name, ip, operation, revision in (("baseline", base, "publish", reference),
                                                    ("switched", next_listener, "publish", switched),
                                                    ("restored", base, "rollback", reference)):
                stage = out / name
                stage.mkdir()
                active = publish(operation, revision, active, ladder["EXECUTOR"], ladder["INSTALLED"], token)
                public = ANNOUNCED[ip] if advertised else None
                assert ladder["MEDIA"].read_bytes() == media_config
                ladder["ensure_listener"](ip, stage, "udp", advertised_ip=public)
                ladder["ensure_bind_context"](public or ip, "udp")
                seen = ladder["trace_ids"](api, token)
                with capture_inside(stage, advertised_media):
                    ladder["capture_call"](ip, stage, NATCall, sip["WIDTH"], "udp",
                                           caller_netns=f"/run/netns/{CLIENT_NS}", advertised_ip=public,
                                           relay_address=MEDIA_PUBLIC if advertised_media else MEDIA_BIND,
                                           callee_netns=f"/run/netns/{CLIENT_NS}" if advertised_media else None)
                verify_wire(ladder, stage, ip, advertised, advertised_media)
                ladder["ensure_ladder_directions"](ladder["collect_ladder"](api, token, seen, stage))
            print("P4_LADDER_BEHIND_NAT=PASS", flush=True)
        finally:
            api("POST", "auth/logout", 204, token=token)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--advertised", action="store_true")
    parser.add_argument("--advertised-media", action="store_true")
    args = parser.parse_args()
    run(args.profile, args.output.resolve(strict=True), args.advertised, args.advertised_media)
