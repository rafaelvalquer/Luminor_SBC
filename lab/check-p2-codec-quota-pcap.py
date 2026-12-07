"""Attribute the lab's SIP 503 to the initial NG codec quota refusal."""

import argparse
import json
from pathlib import Path
import re
import subprocess


def rows(pcap, display_filter, *fields):
    command = ["tshark", "-n", "-r", str(pcap), "-Y", display_filter, "-T", "fields"]
    for field in fields:
        command.extend(("-e", field))
    return [line.split("\t") for line in subprocess.check_output(command, text=True).splitlines()]


def verify(pcap, denied):
    if not re.fullmatch(r"[a-f0-9]{32}@192\.168\.56\.10", denied):
        raise ValueError("expected the rejected synthetic SIP Call-ID")
    transaction = f'sip.Call-ID == "{denied}" && sip.CSeq.seq == 1 && sip.CSeq.method == "INVITE"'
    inbound = "ip.src == 192.168.56.10 && ip.dst == 192.168.56.20"
    outbound = "ip.src == 192.168.56.20 && ip.dst == 192.168.56.10"
    (invite_frame, payload), = rows(pcap, f'{transaction} && sip.Method == "INVITE" && {inbound}',
                                    "frame.number", "udp.payload")
    (final_frame,), = rows(pcap, f"{transaction} && sip.Status-Code == 503 && {outbound}", "frame.number")
    if int(invite_frame) >= int(final_frame):
        raise ValueError("SIP final response preceded the ingress INVITE")
    _, separator, sdp = bytes.fromhex(payload).partition(b"\r\n\r\n")
    if not separator or not sdp:
        raise ValueError("missing SDP in the rejected ingress INVITE")
    # The pinned OpenSIPS serializer emits the SDP first in this bencoded offer.
    prefix = b"d3:sdp" + str(len(sdp)).encode("ascii") + b":" + sdp
    interval = f"frame.number > {invite_frame} && frame.number < {final_frame}"
    requests = rows(pcap, f"{interval} && udp.dstport == 2223", "frame.number", "udp.srcport", "udp.payload")
    offers = []
    for frame, source, payload in requests:
        cookie, _, body = bytes.fromhex(payload).partition(b" ")
        if body.startswith(prefix):
            flags = body[len(prefix):]
            if b"7:command5:offer" in flags and b"20:codec-transcode-G729" in flags:
                offers.append((frame, source, cookie))
    if len(offers) != 1:
        raise ValueError(f"expected one initial NG G.729 offer with the ingress SDP, got {len(offers)}")
    offer, source, cookie = offers[0]
    # This SIP integration uses the pinned daemon's two-field bencoded error form.
    reason = b"d6:result5:error12:error-reason39:Codec transcoding session limit reachede"
    replies = rows(pcap, f"{interval} && frame.number > {offer} && udp.srcport == 2223 && udp.dstport == {source}",
                   "frame.number", "udp.payload")
    refusals = [frame for frame, data in replies if bytes.fromhex(data) == cookie + b" " + reason]
    if len(refusals) != 1:
        raise ValueError(f"expected one NG quota refusal matching the offer cookie, got {len(refusals)}")
    refusal = refusals[0]
    print(json.dumps({"sip_invite_frame": int(invite_frame), "ng_offer_frame": int(offer),
                      "ng_quota_refusal_frame": int(refusal), "sip_503_frame": int(final_frame)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path)
    parser.add_argument("denied_call_id")
    args = parser.parse_args()
    verify(args.pcap, args.denied_call_id)
