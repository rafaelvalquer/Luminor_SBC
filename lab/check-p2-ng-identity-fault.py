"""Send one lab INVITE and verify its local rejection on a dedicated loopback PCAP."""

import argparse
import json
from pathlib import Path
import re
import runpy
import socket
import subprocess
import time

from rtpengine_ng import request
from sip_cancel import CALLER, SBC, invite, reply_fields, wire


POINTS = ("nonce", "top-context", "context", "bind-shm", "request-register", "reply-shm", "reply-register", "peer-after-engage")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def send(args):
    route = subprocess.check_output(["ip", "-4", "route", "get", SBC[0]], text=True)
    require(re.search(r"\blocal\b.*\bdev lo\b", route), "expected local SBC on lo")
    packet, headers, uri, call_id = invite(args.number, CALLER[0], args.caller_user)
    if args.without_sdp:
        packet = wire([f"INVITE {uri} SIP/2.0", *headers, f"To: <{uri}>", "CSeq: 1 INVITE",
                       f"Contact: <sip:lab@{CALLER[0]}:5060>"])
    require(request("list")["calls"] == [], "nonempty initial NG list")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller:
        caller.bind(CALLER)
        caller.connect(SBC)
        caller.send(packet)
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            caller.settimeout(max(0.001, deadline - time.monotonic()))
            reply = caller.recv(65535)
            if not reply.startswith(b"SIP/2.0 "):
                continue
            fields = reply_fields(reply)
            if fields.get("call-id") != call_id or fields.get("cseq") != "CSeq: 1 INVITE":
                continue
            code = int(reply.split(b" ", 2)[1])
            if code >= 200:
                require(500 <= code < 600 and (args.status is None or code == args.status),
                        f"unexpected final SIP status {code}")
                caller.send(wire([f"ACK {uri} SIP/2.0", *headers, fields["to"], "CSeq: 1 ACK"]))
                break
        else:
            raise TimeoutError("missing final INVITE response")
    require(request("list")["calls"] == [], "nonempty final NG list")
    with args.result.open("x", encoding="utf-8") as output:
        json.dump({"call_id": call_id, "status": code, "without_sdp": args.without_sdp}, output)


def param(header, name):
    match = re.search(rf";{name}=([^;,\s]+)", header)
    require(match, f"missing SIP {name}")
    return match.group(1)


def sip_flow(rows, result):
    stage = 0
    first = last = None
    for frame, src, sport, dst, dport, payload in rows:
        packet = bytes.fromhex(payload)
        began = packet.split(b"\r\n", 1)[0]
        incoming = (src, int(sport), dst, int(dport)) == (*CALLER, *SBC)
        outgoing = (src, int(sport), dst, int(dport)) == (*SBC, *CALLER)
        if began.startswith(b"INVITE "):
            require(incoming, f"egress or unrelated INVITE in frame {frame}")
        if not (incoming or outgoing):
            continue
        fields = reply_fields(packet)
        if fields.get("call-id") != result["call_id"]:
            require(not began.startswith(b"INVITE "), "unexpected concurrent call")
            continue
        cseq = fields["cseq"]
        if incoming and began.startswith(b"INVITE "):
            require(stage == 0 and cseq == "CSeq: 1 INVITE", "unexpected initial INVITE")
            body = packet.split(b"\r\n\r\n", 1)[1]
            require(not body if result["without_sdp"] else body.startswith(b"v=0\r\n"),
                    "unexpected INVITE body")
            branch, from_tag = param(fields["via"], "branch"), param(fields["from"], "tag")
            stage, first = 1, int(frame)
        elif outgoing and began.startswith(b"SIP/2.0 ") and int(began.split()[1]) >= 200:
            require(stage in (1, 2) and cseq == "CSeq: 1 INVITE" and
                    int(began.split()[1]) == result["status"], "unexpected final response")
            require((param(fields["via"], "branch"), param(fields["from"], "tag")) == (branch, from_tag),
                    "final response is for a different transaction")
            new_tag = param(fields["to"], "tag")
            require(stage == 1 or new_tag == to_tag, "inconsistent final To tag")
            to_tag, stage = new_tag, 2
        elif incoming and began.startswith(b"ACK "):
            require(stage == 2 and cseq == "CSeq: 1 ACK" and
                    (param(fields["via"], "branch"), param(fields["from"], "tag"), param(fields["to"], "tag")) ==
                    (branch, from_tag, to_tag), "unmatched caller ACK")
            stage, last = 3, int(frame)
    require(stage == 3, "missing ingress INVITE, local final, or ACK")
    return first, last


def verify(args):
    result = json.loads(args.result.read_text(encoding="utf-8"))
    require(500 <= result["status"] < 600, "expected server error")
    drops = re.findall(r"(?m)^(\d+) packets dropped by kernel\s*$", args.capture_log.read_text())
    require(drops == ["0"], "incomplete or lossy capture")
    points = re.findall(r"luminor NG identity lab fault ([\w-]+)", args.opensips_log.read_text(errors="replace"))
    require(set(points) == {args.point}, "wrong or absent fault sentinel in the per-case log")
    tools = runpy.run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))
    rows = tools["fields"](args.pcap, "udp.port == 5060", "frame.number", "ip.src", "udp.srcport",
                          "ip.dst", "udp.dstport", "udp.payload")
    first, last = sip_flow(rows, result)
    exchanges = tools["ng_exchanges"](args.pcap)
    require(all(message["command"] in ("ping", "list") for _, message, _, _ in exchanges),
            "unexpected NG operation during injected failure")
    brackets = [(start, end) for start, msg, end, response in exchanges
                if msg["command"] == "list" and response.get("result") == "ok" and response.get("calls") == []]
    require(any(end < first for _, end in brackets) and any(start > last for start, _ in brackets),
            "missing empty NG-list exchanges bracketing INVITE through ACK")
    print(json.dumps({**result, "fault": args.point, "egress_invites": 0, "ng_offers": 0, "wire": "PASS"}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    caller = commands.add_parser("send", help="send one INVITE inside the isolated network namespace")
    caller.add_argument("--result", type=Path, required=True)
    caller.add_argument("--number", default="7000")
    caller.add_argument("--caller-user", default="lab")
    caller.add_argument("--without-sdp", action="store_true")
    caller.add_argument("--status", type=int, choices=range(500, 600), metavar="5xx")
    caller.add_argument("--timeout", type=int, choices=range(1, 61), default=10, metavar="SECONDS")
    check = commands.add_parser("verify", help="check PCAP and per-case tcpdump/OpenSIPS logs")
    for flag in ("--result", "--pcap", "--capture-log", "--opensips-log"):
        check.add_argument(flag, type=Path, required=True)
    check.add_argument("--point", required=True, choices=POINTS)
    args = parser.parse_args()
    (send if args.command == "send" else verify)(args)


if __name__ == "__main__":
    main()
