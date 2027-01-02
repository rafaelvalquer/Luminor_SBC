"""Verify trusted P-Asserted-Identity over mTLS in a fresh network namespace."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
from runpy import run_path
import select
import ssl
import subprocess
import sys
import time


LAB = Path(__file__).resolve().parent
STREAM = run_path(str(LAB / "verify-named-stream-sip-listeners.py"))
SIP = STREAM["COMMON"]
FRONT, REAR = STREAM["FRONT"], STREAM["REAR"]
CALLER, PRIMARY = STREAM["CALLER"], STREAM["PRIMARY"]
FRONT_ALIAS = STREAM["FRONT_ALIAS"]
PRIMARY_PORT = 5061
SCHEME, TRANSPORT = "sips", "tls"
ORIGINAL_USER, ASSERTED_USER = "6000", "6100"
DIRECT_WITH_PROXY = "192.168.56.12"


def make_profile(out, force_ingress_proxy=False):
    pki = out / "pki"
    STREAM["generate_pki"](pki)
    profile = SIP["profile"]()
    del profile["route_groups"]
    profile["routes"] = [{"inbound": "pbx", "number": "7000", "outbound": "primary"}]
    profile["trunks"] = [row for row in profile["trunks"] if row["id"] in ("pbx", "primary")]
    for row in profile["sip_listeners"].values():
        row["transport"] = TRANSPORT
    for row in profile["trunks"]:
        row.update(transport=TRANSPORT, port=PRIMARY_PORT)
    profile["trunks"][0].update(
        reuse_tls_flow=True, trust_asserted_identity=True, caller_id={"allowed": [ORIGINAL_USER, ASSERTED_USER]},
    )
    if force_ingress_proxy:
        profile["trunks"][0].update(address=DIRECT_WITH_PROXY, source_group="proxy", force_ingress_proxy=True)
        profile["network_groups"] = {"proxy": [CALLER]}
    profile["tls"] = {
        "certificate": str(pki / "sbc/sbc.pem"),
        "private_key": str(pki / "sbc/sbc-key.pem"),
        "ingress_ca": str(pki / "ingress/ca.pem"),
        "egress_ca": str(pki / "egress/ca.pem"),
    }
    source = out / "profile.json"
    source.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    return pki, source


def invite(channel, label, asserted):
    ip, port = channel.sock.getsockname()
    uri = f"sips:7000@{FRONT_ALIAS}"
    origin = f"<sips:{ORIGINAL_USER}@{ip}>;tag=caller-{label}"
    asserted_fields = [] if asserted is None else [f"P-Asserted-Identity: {asserted}"]
    channel.send([
        f"INVITE {uri} SIP/2.0", f"Via: SIP/2.0/TLS {ip}:{port};branch=z9hG4bK-{label};rport",
        "Max-Forwards: 70", f"From: {origin}", f"To: <{uri}>", f"Call-ID: {label}",
        "CSeq: 1 INVITE", f"Contact: <sips:{ORIGINAL_USER}@{ip}:{port}>", *asserted_fields,
    ], SIP["wire_sdp"](ip))
    return origin


def call(client_context, peer_context, out, name, asserted, expected):
    with ExitStack() as call_stack:
        receiver = STREAM["listener"](call_stack, PRIMARY, PRIMARY_PORT)
        caller = STREAM["open_client"](call_stack, CALLER, FRONT, client_context)
        origin = invite(caller, name, asserted)
        peer = STREAM["accept"](call_stack, receiver, REAR, peer_context)
        forwarded, offer = peer.read("INVITE")
        assert re.search(rf"<sips?:{expected}@", forwarded["from"]), forwarded["from"]
        assert forwarded["call-id"] != name and ";tag=" in forwarded["from"], forwarded
        assert "p-asserted-identity" not in forwarded, forwarded
        assert "a=rtpmap:8 PCMA/8000" in offer, offer
        peer_uri = f"sips:7000@{PRIMARY}:{PRIMARY_PORT}"
        STREAM["reply"](peer, forwarded, "200 OK", peer_uri, body=SIP["wire_sdp"](PRIMARY))
        final, answer = caller.read(status=200)
        assert final["from"] == origin and final["call-id"] == name, final
        assert "p-asserted-identity" not in final, final
        assert "a=rtpmap:8 PCMA/8000" in answer, answer
        target = STREAM["destination"](final)
        parties = (final["from"], final["to"])
        STREAM["send_request"](caller, "ACK", target, TRANSPORT, parties, name)
        ack, _ = peer.read("ACK")
        assert ack["call-id"] == forwarded["call-id"] and ack["from"] == forwarded["from"], ack
        caller_media = SIP["endpoint"](call_stack, (CALLER, 30000))
        peer_media = SIP["endpoint"](call_stack, (PRIMARY, 30000))
        SIP["verify_media"](caller_media, peer_media, SIP["media_destination"](answer), SIP["media_destination"](offer))
        STREAM["send_request"](caller, "BYE", target, TRANSPORT, parties, name, seq=2)
        bye, _ = peer.read("BYE")
        assert bye["call-id"] == forwarded["call-id"] and bye["from"] == forwarded["from"], bye
        STREAM["reply"](peer, bye, "200 OK", peer_uri)
        ended, _ = caller.read(status=200)
        assert ended["call-id"] == name and ended["cseq"] == "2 BYE", ended
        (out / f"{name}.json").write_text(json.dumps({
            "ingress_call_id": name, "egress_call_id": forwarded["call-id"],
            "ingress_from": final["from"], "egress_from": forwarded["from"],
            "p_asserted_identity_egress": False, "bidirectional_pcma": True, "bye_status": 200,
        }, indent=2) + "\n", encoding="utf-8")
    STREAM["wait_cleanup"](out, name)


def reject_ingress(out, client_context, name, address, asserted):

    with ExitStack() as stack:
        receiver = STREAM["listener"](stack, PRIMARY, PRIMARY_PORT)
        caller = STREAM["open_client"](stack, address, FRONT, client_context)
        origin = invite(caller, name, asserted)
        rejected, _ = caller.read(status=403)
        assert rejected["call-id"] == name and rejected["from"] == origin, rejected
        STREAM["send_request"](caller, "ACK", f"sips:7000@{FRONT_ALIAS}", TRANSPORT,
                                (origin, rejected["to"]), name, branch=f"z9hG4bK-{name}")
        readable, _, _ = select.select([receiver], [], [], 0.25)
        assert not readable, "unexpected outbound TLS connection for a rejected ingress request"
    STREAM["wait_cleanup"](out, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--opensips", required=True)
    parser.add_argument("--modules", required=True)
    parser.add_argument("--rtpengine", required=True)
    parser.add_argument("--force-ingress-proxy", action="store_true")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run via unshare --net")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    os.umask(0o077)
    out = args.out.resolve()
    out.mkdir()
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for address in (FRONT[0], REAR[0], CALLER, PRIMARY, DIRECT_WITH_PROXY):
        subprocess.run(["ip", "address", "add", f"{address}/32", "dev", "lo"], check=True)
    pki, source = make_profile(out, args.force_ingress_proxy)
    config = out / "opensips.cfg"
    subprocess.run([sys.executable, "-B", LAB.parent / "engines/opensips/compile-trunks.py",
                    source, "--out", config], check=True)
    config.write_text(f'mpath="{args.modules}"\n' + config.read_text(encoding="utf-8"), encoding="utf-8")
    with (out / "opensips-check.log").open("xb") as log:
        subprocess.run([args.opensips, "-C", "-f", config], stdout=log, stderr=log, check=True)
    client_context = STREAM["context"](pki, "ingress", "pbx", ssl.Purpose.SERVER_AUTH)
    peer_context = STREAM["context"](pki, "egress", "primary", ssl.Purpose.CLIENT_AUTH)
    no_cert = STREAM["context"](pki, "ingress", "pbx", ssl.Purpose.SERVER_AUTH, export_certificate=False)
    with ExitStack() as stack:
        media = SIP["start"](stack, [
            args.rtpengine, "--foreground", "--table=-1", f"--interface={FRONT[0]}",
            "--listen-ng=127.0.0.1:2223", "--port-min=20000", "--port-max=20999",
            "--delete-delay=0", "--timeout=5", "--silent-timeout=5", "--log-stderr",
        ], out / "rtpengine.log")
        SIP["wait_for_ng"](media)
        sip = SIP["start"](stack, [args.opensips, "-F", "-f", config], out / "opensips.log")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            listeners = subprocess.check_output(["ss", "-Hltn"], text=True)
            if all(f"{ip}:{port}" in listeners for ip, port in (FRONT, REAR)):
                break
            assert sip.poll() is None, "OpenSIPS exited before opening the TLS listeners"
            time.sleep(0.05)
        else:
            raise AssertionError("TLS listeners did not start")
        with ExitStack() as refused:
            receiver = STREAM["listener"](refused, PRIMARY, PRIMARY_PORT)
            try:
                caller = STREAM["open_client"](refused, CALLER, FRONT, no_cert)
                invite(caller, "uncertified", f"<sip:{ASSERTED_USER}@trusted.example>")
                caller.sock.recv(4096)
            except ssl.SSLError as error:
                assert error.reason in {"TLSV13_ALERT_CERTIFICATE_REQUIRED", "SSLV3_ALERT_HANDSHAKE_FAILURE",
                                        "TLSV1_ALERT_UNKNOWN_CA", "SSLV3_ALERT_BAD_CERTIFICATE"}, error
                print(f"TLS client without a certificate rejected: {error.reason}", flush=True)
            else:
                raise AssertionError("client without a certificate was not rejected")
            readable, _, _ = select.select([receiver], [], [], 0.25)
            assert not readable, "unexpected outbound TLS connection after client rejection"
        STREAM["wait_cleanup"](out, "uncertified")
        reject_ingress(out, client_context, "unlisted-pai", CALLER, "<sip:6199@trusted.example>")
        if args.force_ingress_proxy:
            reject_ingress(out, client_context, "proxy-required-direct-tls", DIRECT_WITH_PROXY, None)
            print("PASS: direct TLS was rejected even with a valid client certificate", flush=True)
        call(client_context, peer_context, out, "trusted-pai", f"<sip:{ASSERTED_USER}@trusted.example>",
             ASSERTED_USER)
        call(client_context, peer_context, out, "no-pai", None, ORIGINAL_USER)
    print("PASS: authenticated mTLS PAI, missing-certificate rejection, fallback and BYE cleanup", flush=True)


if __name__ == "__main__":
    main()
